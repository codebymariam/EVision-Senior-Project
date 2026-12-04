"""Pure, testable rules for External Research streams.

Nothing here touches the database. The API layer loads rows and calls these
functions so the timing, join and metric rules can be unit-tested directly.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Iterable, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo


HOUR = timedelta(hours=1)
ACN_TIMEZONE = ZoneInfo("America/Los_Angeles")
# Aggregate metrics are shown only once at least this many matched,
# released forecast/outcome pairs exist at the selected horizon. This is a
# display rule to avoid presenting one or two errors as model performance; it
# is NOT a statistical sufficiency claim (pairs are serially dependent).
MIN_PAIRS_FOR_AGGREGATE_METRICS = 24
REPLAY_SPEEDS = (1.0, 2.0, 5.0, 10.0)  # replay hours per wall-clock second


def as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def floor_hour(value: datetime) -> datetime:
    value = as_utc(value)
    return value.replace(minute=0, second=0, microsecond=0)


def acn_iso(value: Optional[datetime]) -> Optional[str]:
    """Render an instant in ACN's documented source zone with explicit offset."""
    if value is None:
        return None
    return as_utc(value).astimezone(ACN_TIMEZONE).isoformat()


def utc_iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return as_utc(value).isoformat()


# ---------------------------------------------------------------- replay clock

def effective_replay_clock(
    anchor_clock: datetime,
    anchor_wall: datetime,
    is_playing: bool,
    speed_hours_per_second: float,
    start: datetime,
    end: datetime,
    now: datetime,
) -> tuple[datetime, bool]:
    """Return (clock, finished). Clock advances only while playing and is
    floored to whole replay hours so availability boundaries are discrete."""
    anchor_clock = as_utc(anchor_clock)
    start = as_utc(start)
    end = as_utc(end)
    clock = anchor_clock
    if is_playing:
        elapsed = max(0.0, (as_utc(now) - as_utc(anchor_wall)).total_seconds())
        clock = anchor_clock + timedelta(hours=elapsed * float(speed_hours_per_second))
    clock = floor_hour(clock)
    if clock < start:
        clock = start
    finished = clock >= end
    if finished:
        clock = end
    return clock, finished


def apply_replay_control(
    state: Mapping,
    action: str,
    start: datetime,
    end: datetime,
    now: datetime,
    value=None,
) -> dict:
    """Return the new persisted replay state after a control action."""
    clock, finished = effective_replay_clock(
        state["anchor_clock"], state["anchor_wall"], state["is_playing"],
        state["speed_hours_per_second"], start, end, now,
    )
    new = dict(state)
    new["anchor_wall"] = as_utc(now)
    action = action.lower()
    if action == "play":
        if finished:
            clock = as_utc(start)
        new.update(anchor_clock=clock, is_playing=True)
    elif action == "pause":
        new.update(anchor_clock=clock, is_playing=False)
    elif action == "next":
        target = min(as_utc(end), clock + HOUR)
        new.update(anchor_clock=target, is_playing=False)
    elif action == "previous":
        target = max(as_utc(start), clock - HOUR)
        new.update(anchor_clock=target, is_playing=False)
    elif action == "reset":
        new.update(anchor_clock=as_utc(start), is_playing=False)
    elif action == "seek":
        if value is None:
            raise ValueError("seek requires a value (ISO timestamp with offset, or hour index)")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            target = as_utc(start) + timedelta(hours=int(value))
        else:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("seek timestamp must include an explicit UTC offset")
            target = as_utc(parsed)
        target = floor_hour(min(max(target, as_utc(start)), as_utc(end)))
        new.update(anchor_clock=target, is_playing=False)
    elif action == "speed":
        speed = float(value)
        if speed not in REPLAY_SPEEDS:
            raise ValueError(f"speed must be one of {REPLAY_SPEEDS}")
        new.update(anchor_clock=clock, speed_hours_per_second=speed)
    else:
        raise ValueError(f"unknown replay action {action!r}")
    return new


# ------------------------------------------------------------- ACN visibility

def acn_record_view(forecast: Mapping, outcome: Optional[Mapping], clock: datetime) -> Optional[dict]:
    """Return the forecast as visible at ``clock``; None if not yet issued.

    The outcome is revealed only when clock >= available_at. Otherwise the
    actual is withheld and reported as NOT_YET_AVAILABLE.
    """
    clock = as_utc(clock)
    issued = as_utc(forecast["issued_at"])
    if issued > clock:
        return None
    view = {
        "record_id": forecast["record_id"],
        "reconstruction": forecast["reconstruction"],
        "site": forecast["site"],
        "horizon_hours": forecast["horizon_hours"],
        "horizon_label": f"+{forecast['horizon_hours']}h target hour",
        "target_kind": forecast["target_kind"],
        "unit": forecast["energy_unit"],
        "issued_at": acn_iso(issued),
        "target_start": acn_iso(forecast["target_start"]),
        "target_end": acn_iso(forecast["target_end"]),
        "p50_kwh": forecast["p50"],
        "interval80_lower_kwh": forecast["interval80_lower"],
        "interval80_upper_kwh": forecast["interval80_upper"],
        "raw_quantiles": {"p10_kwh": forecast["p10"], "p90_kwh": forecast["p90"]},
        "emissions_proxy": {
            "label": "SCENARIO PROXY · 2024 REFERENCE",
            "p50_kg_co2": forecast.get("emissions_p50_kg"),
            "lower80_kg_co2": forecast.get("emissions_lower80_kg"),
            "upper80_kg_co2": forecast.get("emissions_upper80_kg"),
            "factor_kg_co2_per_kwh": forecast.get("emissions_factor_kg_per_kwh"),
            "factor_year": forecast.get("emissions_factor_year"),
            "scope": forecast.get("emissions_factor_scope"),
        },
        "transfer_action": "UNAVAILABLE",
        "infrastructure_action": "UNAVAILABLE",
        "decision_note": "Transfer and investment were not evaluated on ACN rows. Null means UNAVAILABLE, not ABSTAIN.",
        "data_mode": "REPLAYED EXTERNAL",
    }
    if outcome is None:
        view["outcome"] = {"status": "NO_OUTCOME_RECORD"}
        return view
    available = as_utc(outcome["available_at"])
    if available <= clock:
        actual = float(outcome["recorded_kwh"])
        error = actual - float(forecast["p50"])
        view["outcome"] = {
            "status": "RELEASED",
            "label": "HELD-OUT / REPLAYED ACTUAL DATA",
            "kind": outcome["kind"],
            "available_at": acn_iso(available),
            "actual_kwh": actual,
            "error_kwh": error,
            "absolute_error_kwh": abs(error),
            "inside_calibrated_interval": float(forecast["interval80_lower"]) <= actual <= float(forecast["interval80_upper"]),
        }
    else:
        view["outcome"] = {
            "status": "NOT_YET_AVAILABLE",
            "available_at": acn_iso(available),
            "message": "Outcome has not yet become available in this replay.",
        }
    return view


def forecast_metrics(pairs: Sequence[tuple[float, float, Optional[float], Optional[float]]],
                     min_pairs: int = MIN_PAIRS_FOR_AGGREGATE_METRICS) -> dict:
    """pairs = (actual, p50, lower80, upper80). Returns None metrics if too few."""
    n = len(pairs)
    base = {"n_matched": n, "min_pairs_required": min_pairs}
    if n < min_pairs:
        base.update(
            status="INSUFFICIENT_MATCHED_OBSERVATIONS",
            mae_kwh=None, rmse_kwh=None, smape_percent=None, interval80_coverage=None,
            note=f"Aggregate metrics are withheld until at least {min_pairs} matched pairs exist.",
        )
        return base
    errors = [actual - predicted for actual, predicted, _, _ in pairs]
    smape_terms = []
    for actual, predicted, _, _ in pairs:
        denominator = abs(actual) + abs(predicted)
        smape_terms.append(200.0 * abs(actual - predicted) / denominator if denominator else 0.0)
    covered = [lo <= actual <= hi for actual, _, lo, hi in pairs if lo is not None and hi is not None]
    base.update(
        status="OK",
        mae_kwh=sum(abs(e) for e in errors) / n,
        rmse_kwh=math.sqrt(sum(e * e for e in errors) / n),
        smape_percent=sum(smape_terms) / n,
        interval80_coverage=(sum(covered) / len(covered)) if covered else None,
        note="Replay-to-date summary over overlapping, serially dependent target hours; not an independent-sample accuracy estimate.",
    )
    return base


def emissions_total_single_horizon(points: Iterable[Mapping], factor_kg_per_kwh: float) -> dict:
    """Sum the P50 CO2 proxy over UNIQUE target hours of ONE horizon only.

    Mixing horizons (h1 + h6 + h24) would double count hours, so it is refused.
    Interval bounds are not summed: summed hourly bounds are not a valid
    period-wide 80% interval.
    """
    points = list(points)
    horizons = {int(point["horizon"]) for point in points}
    if len(horizons) > 1:
        raise ValueError("Emissions totals may only aggregate a single forecast horizon")
    seen = set()
    total_kwh = 0.0
    for point in points:
        target = as_utc(point["target"])
        if target in seen:
            continue
        seen.add(target)
        total_kwh += float(point["p50"])
    return {
        "horizon_hours": horizons.pop() if horizons else None,
        "unique_target_hours": len(seen),
        "p50_energy_kwh": total_kwh,
        "p50_co2_proxy_kg": total_kwh * float(factor_kg_per_kwh),
        "interval": None,
        "note": "Sum of P50 over unique target hours at one horizon. No aggregate 80% interval is claimed.",
    }


# ------------------------------------------------------------- UrbanEV gate

def urbanev_candidates(row: Mapping) -> dict:
    def candidate(prefix: str) -> dict:
        return {
            "source": prefix.upper(),
            "p50_kwh": row.get(f"{prefix}_p50"),
            "fixed_interval_lower_kwh": row.get(f"{prefix}_fixed_lo"),
            "fixed_interval_upper_kwh": row.get(f"{prefix}_fixed_hi"),
            "interval_label": "Fixed planning interval (historical planner input)",
            "raw_quantiles": {
                "p10_kwh": row.get(f"{prefix}_p10"),
                "p90_kwh": row.get(f"{prefix}_p90"),
            },
            "rolling_comparison_intervals": {
                "rolling168": [row.get(f"{prefix}_rolling168_lo"), row.get(f"{prefix}_rolling168_hi")],
                "rolling336": [row.get(f"{prefix}_rolling336_lo"), row.get(f"{prefix}_rolling336_hi")],
                "note": "Comparison outputs only; not the historical planner's input.",
            },
        }

    return {"LOCAL": candidate("local"), "TRANSFER": candidate("transfer")}


def urbanev_gate_selection(row: Mapping) -> dict:
    """Apply Team 1's exported gate_action exactly (a RULE, not a probability)."""
    action = str(row.get("gate_action") or "").strip().upper()
    selection = {
        "trust_action": action or "UNAVAILABLE",
        "trust_action_kind": "FORECAST TRUST ACTION (rule, not a probability of correctness)",
        "selected_source": None,
        "selected": None,
        "status": None,
        "fallback": None,
    }
    if action in {"TRANSFER", "LOCAL"}:
        prefix = action.lower()
        p50 = row.get(f"{prefix}_p50")
        lower = row.get(f"{prefix}_fixed_lo")
        upper = row.get(f"{prefix}_fixed_hi")
        if any(value is None or (isinstance(value, float) and not math.isfinite(value)) for value in (p50, lower, upper)):
            selection["status"] = f"{action} supplied but its required fixed-interval fields are missing; no forecast selected."
            return selection
        selection.update(
            selected_source=action,
            selected={
                "p50_kwh": float(p50),
                "interval_lower_kwh": float(lower),
                "interval_upper_kwh": float(upper),
                "interval_kind": "Fixed planning interval",
            },
            status=f"{action} met the exported validation rule for this case; using {action}_p50 and {action}_fixed_lo/hi.",
        )
        return selection
    if action == "ABSTAIN":
        selection["status"] = (
            "INSUFFICIENT FORECAST CONFIDENCE — MONITOR / REVIEW. Neither forecast source has sufficient evidence "
            "for a confident selection; no investment action may be issued from this case."
        )
        seasonal = row.get("seasonal24")
        if seasonal is not None:
            selection["fallback"] = {
                "source": "Seasonal24",
                "p50_kwh": float(seasonal),
                "trusted": False,
                "interval": None,
                "label": "UNTRUSTED FALLBACK — no calibrated interval (does not inherit a rejected model's interval)",
            }
        return selection
    selection["status"] = "UNAVAILABLE — no gate decision was supplied for this record."
    return selection


# ---------------------------------------------------------- joined series

def join_forecasts_to_observations(
    forecasts: Iterable[Mapping],
    observations: Mapping[datetime, Mapping],
    horizon: int,
) -> list[dict]:
    """Join forecasts at ONE horizon to observations at the SAME target instant.

    ``forecasts`` items need: target (aware dt), issued (aware dt), horizon,
    p50, lower, upper, plus optional id fields. ``observations`` maps the
    aware target instant to {"value", "available_at"}. A pair is matched only
    when the observation exists for that exact instant and became available
    no earlier than the forecast was issued. Rows are never aligned by
    position, nearest time, or array order. Missing observations stay None.
    """
    points = []
    seen_targets = set()
    for item in forecasts:
        if int(item["horizon"]) != int(horizon):
            continue
        target = as_utc(item["target"])
        if target in seen_targets:
            # Exactly one forecast per (origin, horizon) means one per target;
            # a second one indicates a duplicate and is not plotted twice.
            continue
        seen_targets.add(target)
        observation = observations.get(target)
        matched = False
        value = None
        if observation is not None:
            available = as_utc(observation.get("available_at")) if observation.get("available_at") else None
            issued = as_utc(item["issued"])
            if available is None or available >= issued:
                matched = True
                value = float(observation["value"])
        point = {
            "target": target,
            "issued": as_utc(item["issued"]),
            "horizon": int(horizon),
            "p50": float(item["p50"]),
            "lower": item.get("lower"),
            "upper": item.get("upper"),
            "observed": value,
            "matched": matched,
            "error": (value - float(item["p50"])) if matched else None,
            "absolute_error": abs(value - float(item["p50"])) if matched else None,
        }
        for key in ("forecast_id", "record_id", "model_run_id"):
            if key in item:
                point[key] = item[key]
        points.append(point)
    points.sort(key=lambda row: row["target"])
    return points

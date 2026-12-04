"""Virtual charging site (SIMULATED): historical readings vs forecasts, revisions and accuracy over time (v19.2).

Pure functions over stored rows (readings, forecasts) so the behaviour can be unit-tested without a database.

Conventions (identical to the rest of the virtual site):
* Every value is the energy delivered in ONE completed hour, identified by the hour's END (UTC in storage),
  in kWh — "kWh in the hour ending at t". The iPad displays times in Asia/Dubai.
* +1 / +6 / +24 h are separate direct forecasts of one target hour each; they are never stitched or summed.
* A missing hour is reported as MISSING (null value). It is never zero-filled or interpolated.
* Only forecasts whose origin is at or before the site clock are used, and a forecast is scored against an actual
  only if that actual was received after the forecast was issued (no look-ahead).
* Forecasts are immutable: new readings add new forecast vintages; earlier vintages are kept and shown.
"""

from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from app.wording import by_n, n_of

HOUR = timedelta(hours=1)
HORIZONS = (1, 6, 24)
WINDOWS = {"24h": 24, "7d": 168, "30d": 720}
ROLLING_PAIRS = 24
PAST_REVISION_TARGETS = 6
RETRAIN_EVERY_HOURS = int(os.getenv("EVISION_TEAM1_RETRAIN_EVERY_HOURS", "24"))

CONVENTIONS = {
    "unit": "kWh in one completed hour (equivalently the average kW over that hour)",
    "timestamp": "Hour ENDING at the timestamp; stored in UTC, shown in Asia/Dubai time",
    "horizons": "+1 h, +6 h and +24 h are separate forecasts of ONE target hour each — not totals and never joined into a 24-hour curve",
    "missing": "A missing hour stays missing (shown as a gap). It is never set to zero or interpolated",
    "scoring": "A forecast is scored only against a reading received after the forecast was issued",
}
UPDATE_POLICY = {
    "reforecast": "New +1 h, +6 h and +24 h forecasts are issued after every new valid reading, using only readings up to that reading.",
    "retraining": f"The model itself is refitted every {RETRAIN_EVERY_HOURS} simulated hours (and after a reset). Between refits the same trained "
                  "model is re-applied to the newest readings — a new reading does not require retraining.",
    "preservation": "Every forecast is stored once and never overwritten; earlier forecasts stay available for comparison.",
}


def utc(v) -> Optional[datetime]:
    if v is None:
        return None
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc)


def iso(v) -> Optional[str]:
    v = utc(v)
    return v.isoformat() if v else None


def _r(v, nd=4):
    return None if v is None else round(float(v), nd)


def window_hours(key: str) -> int:
    if key not in WINDOWS:
        raise ValueError("window must be 24h, 7d or 30d")
    return WINDOWS[key]


# ----------------------------------------------------------------------------- observed slots
def observed_slots(readings: Iterable[Any], clock: datetime, hours: int) -> list[dict[str, Any]]:
    """One slot per clock hour in (clock − hours, clock]; missing hours are explicit nulls."""
    clock = utc(clock)
    start = clock - (hours - 1) * HOUR
    by_t = {utc(r.timestamp_hour): r for r in readings if start <= utc(r.timestamp_hour) <= clock}
    out = []
    t = start
    while t <= clock:
        r = by_t.get(t)
        if r is None:
            out.append({"t": t.isoformat(), "kwh": None, "status": "MISSING", "kind": None, "received_at": None})
        else:
            out.append({"t": t.isoformat(), "kwh": float(r.energy_kwh), "status": "OBSERVED",
                        "kind": "SIMULATED_HISTORY" if getattr(r, "is_bootstrap", False) else "SIMULATED_LIVE",
                        "received_at": iso(getattr(r, "received_at", None))})
        t += HOUR
    return out


def segments(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Contiguous observed runs (so a line is never drawn across a missing hour)."""
    segs, cur = [], None
    for s in slots:
        if s["status"] != "OBSERVED":
            cur = None
            continue
        if cur is None:
            cur = {"start": s["t"], "end": s["t"], "hours": 0}
            segs.append(cur)
        cur["end"] = s["t"]
        cur["hours"] += 1
    return segs


# ----------------------------------------------------------------------------- forecast ↔ actual
def forecast_item(f: Any, actual: Optional[Any], clock: datetime) -> dict[str, Any]:
    target = utc(f.target_hour_end)
    issued = utc(f.issued_at)
    lower, upper = float(f.interval80_lower_kwh), float(f.interval80_upper_kwh)
    item = {"forecast_id": f.id, "origin": iso(f.origin), "issued_at": iso(issued), "target_hour_end": target.isoformat(),
            "horizon_hours": int(f.horizon_hours), "p10_kwh": _r(f.p10_kwh), "p50_kwh": _r(f.p50_kwh), "p90_kwh": _r(f.p90_kwh),
            "lower_kwh": _r(lower), "upper_kwh": _r(upper), "model_run_id": f.model_run_id,
            "actual_kwh": None, "error_kwh": None, "abs_error_kwh": None, "inside": None}
    if target > utc(clock):
        item["status"] = "PENDING"
    elif actual is None:
        item["status"] = "ACTUAL_MISSING"
    elif getattr(actual, "received_at", None) is not None and utc(actual.received_at) < issued:
        # The reading existed before the forecast was issued (e.g. loaded history): not a genuine forecast test.
        item["status"] = "NOT_SCORED"
    else:
        a = float(actual.energy_kwh)
        e = a - float(f.p50_kwh)
        item.update(status="SCORED", actual_kwh=_r(a), error_kwh=_r(e), abs_error_kwh=_r(abs(e)), inside=lower <= a <= upper)
    return item


def stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    sc = [i for i in items if i["status"] == "SCORED"]
    if not sc:
        return {"n": 0, "mae_kwh": None, "rmse_kwh": None, "bias_kwh": None, "coverage80": None, "mean_width_kwh": None}
    e = [i["error_kwh"] for i in sc]
    return {"n": len(sc), "mae_kwh": _r(sum(abs(x) for x in e) / len(e)), "rmse_kwh": _r(math.sqrt(sum(x * x for x in e) / len(e))),
            "bias_kwh": _r(sum(e) / len(e)), "coverage80": _r(sum(1 for i in sc if i["inside"]) / len(sc)),
            "mean_width_kwh": _r(sum(i["upper_kwh"] - i["lower_kwh"] for i in sc) / len(sc))}


def rolling_accuracy(items: list[dict[str, Any]], n: int = ROLLING_PAIRS) -> list[dict[str, Any]]:
    """Accuracy over time: trailing MAE and 80 % coverage over the last ``n`` scored target hours."""
    sc = sorted((i for i in items if i["status"] == "SCORED"), key=lambda i: i["target_hour_end"])
    out = []
    for k in range(len(sc)):
        w = sc[max(0, k - n + 1):k + 1]
        out.append({"t": sc[k]["target_hour_end"], "error_kwh": sc[k]["error_kwh"], "inside": sc[k]["inside"],
                    "rolling_mae_kwh": _r(sum(abs(x["error_kwh"]) for x in w) / len(w)),
                    "rolling_coverage80": _r(sum(1 for x in w if x["inside"]) / len(w)), "rolling_n": len(w)})
    return out


def vintages_for(target: datetime, forecasts: list[Any], clock: datetime) -> list[Any]:
    target, clock = utc(target), utc(clock)
    v = [f for f in forecasts if utc(f.target_hour_end) == target and utc(f.origin) <= clock and int(f.horizon_hours) in HORIZONS]
    return sorted(v, key=lambda f: (utc(f.origin), f.id))


def revision_target(target: datetime, forecasts: list[Any], actual: Optional[Any], clock: datetime) -> dict[str, Any]:
    """All saved forecasts (vintages) for ONE target hour, oldest first, with the actual if it has arrived."""
    target, clock = utc(target), utc(clock)
    vs = [forecast_item(f, actual, clock) for f in vintages_for(target, forecasts, clock)]
    past = target <= clock
    out = {"target_hour_end": target.isoformat(), "past": past, "vintages": vs,
           "actual_kwh": float(actual.energy_kwh) if (past and actual is not None) else None,
           "actual_status": ("OBSERVED" if actual is not None else "MISSING") if past else "NOT_YET",
           "previous": vs[-2] if len(vs) >= 2 else None, "updated": vs[-1] if vs else None,
           "note": ("Forecasts issued at different times for this same hour. Earlier ones were made further ahead "
                    "(+24 h, then +6 h, then +1 h), so they are revisions — not a like-for-like accuracy contest.")}
    if out["previous"] and out["updated"]:
        out["change_kwh"] = _r(out["updated"]["p50_kwh"] - out["previous"]["p50_kwh"])
    return out


def build_history(readings: list[Any], forecasts: list[Any], clock: datetime, window: str = "24h", horizon: int = 1,
                  state: Any = None, control: Any = None, now: Optional[datetime] = None,
                  target: Optional[str] = None) -> dict[str, Any]:
    if horizon not in HORIZONS:
        raise ValueError("horizon must be 1, 6 or 24")
    hours = window_hours(window)
    clock = utc(clock)
    now = utc(now) or datetime.now(timezone.utc)
    start = clock - (hours - 1) * HOUR
    by_t = {utc(r.timestamp_hour): r for r in readings}
    fc = [f for f in forecasts if utc(f.origin) <= clock]                       # never anything issued after the clock

    slots = observed_slots(readings, clock, hours)
    missing = [s["t"] for s in slots if s["status"] == "MISSING"]
    first_reading = min(by_t) if by_t else None

    # selected-horizon forecasts for target hours in the window, plus the pending one(s) after the clock
    sel = [f for f in fc if int(f.horizon_hours) == horizon and start <= utc(f.target_hour_end) <= clock + horizon * HOUR]
    sel.sort(key=lambda f: (utc(f.target_hour_end), utc(f.origin)))
    # one forecast per target for this horizon (the batch is unique per origin, so per target too)
    items = [forecast_item(f, by_t.get(utc(f.target_hour_end)), clock) for f in sel]
    past_items = [i for i in items if i["status"] != "PENDING"]

    # latest reading check: every saved forecast for the newest hour, made before that reading arrived
    latest = by_t.get(clock)
    gap_before = 0
    t = clock - HOUR
    while first_reading is not None and t >= first_reading and t not in by_t and gap_before < 24 * 31:
        gap_before += 1
        t -= HOUR
    checks = [forecast_item(f, latest, clock) for f in vintages_for(clock, fc, clock)]
    fresh = sorted((f for f in fc if utc(f.origin) == clock), key=lambda f: int(f.horizon_hours))
    latest_check = {
        "t": clock.isoformat(), "actual_kwh": float(latest.energy_kwh) if latest else None,
        "received_at": iso(getattr(latest, "received_at", None)) if latest else None,
        "missing_hours_before": gap_before,
        "earlier_forecasts": checks,
        "updated_forecasts": [forecast_item(f, None, clock) for f in fresh],
        "note": (f"{n_of(gap_before, 'hour')} before this reading {by_n(gap_before, 'is', 'are')} missing; {by_n(gap_before, 'it stays', 'they stay')} missing. "
                 if gap_before else "") + ("No earlier forecast targeted this hour." if not checks else
                                           "Each earlier forecast is compared with this reading at its own horizon."),
    }

    # revision targets: the most recent hours (with actuals or explicitly missing) and the upcoming target hours
    past_targets = [clock - k * HOUR for k in range(PAST_REVISION_TARGETS - 1, -1, -1)]
    future_targets = [clock + h * HOUR for h in HORIZONS]
    rev = [revision_target(tt, fc, by_t.get(tt), clock) for tt in past_targets + future_targets]
    rev = [r for r in rev if r["vintages"] or r["past"]]
    selected = None
    if target:
        tt = utc(target)
        selected = revision_target(tt, fc, by_t.get(tt), clock) if tt <= clock + 24 * HOUR else None

    # freshness
    last_fc = max(fc, key=lambda f: (utc(f.issued_at), utc(f.origin)), default=None)
    sph = float(getattr(control, "seconds_per_hour", 0) or 0)
    playing = getattr(control, "status", None) == "PLAYING"
    last_ok = utc(getattr(state, "last_successful_update_at", None)) if state is not None else None
    age = (now - last_ok).total_seconds() if last_ok else None
    stale_after = max(300.0, 3 * sph) if sph else 300.0
    reasons = []
    if not fresh:
        reasons.append("No forecast has been issued for the newest reading yet.")
    if getattr(state, "service_status", None) == "ERROR":
        reasons.append("The forecast service reported an error: " + (getattr(state, "last_error", None) or "see Alerts") + ".")
    if playing and (age is None or age > stale_after):
        reasons.append(f"No successful update for {int(age or 0)} s while the data source is playing (stale after {int(stale_after)} s).")
    freshness = {
        "last_reading_t": clock.isoformat(),
        "last_reading_received_at": iso(getattr(latest, "received_at", None)) if latest else None,
        "last_forecast_origin": iso(last_fc.origin) if last_fc else None,
        "last_forecast_issued_at": iso(last_fc.issued_at) if last_fc else None,
        "forecast_matches_latest_reading": bool(fresh),
        "service_status": getattr(state, "service_status", None) or "NOT_REPORTED",
        "data_source_status": getattr(control, "status", None),
        "seconds_since_last_update": None if age is None else round(age, 1),
        "stale": bool(reasons), "stale_reasons": reasons,
        "note": "The site clock is simulated time; 'received at' and 'issued at' are real computer time.",
    }

    return {
        "label": "SIMULATED DATA — VIRTUAL CHARGING SITE", "data_kind": "SIMULATED",
        "window": {"key": window, "hours": hours, "start": start.isoformat(), "end": clock.isoformat(),
                   "fully_covered": first_reading is not None and first_reading <= start,
                   "available_windows": [k for k, h in WINDOWS.items() if first_reading is not None and first_reading <= clock - (h - 1) * HOUR]},
        "clock": clock.isoformat(), "horizon_hours": horizon, "conventions": CONVENTIONS, "update_policy": UPDATE_POLICY,
        "observed": slots, "observed_segments": segments(slots),
        "missing_hours": missing, "missing_count": len(missing),
        "forecasts": items,
        "accuracy": {"window": stats(past_items), "recent_scored": stats(sorted((i for i in past_items if i["status"] == "SCORED"),
                                                                                 key=lambda i: i["target_hour_end"])[-ROLLING_PAIRS:]),
                     "over_time": rolling_accuracy(past_items),
                     "unscored_missing_actual": sum(1 for i in past_items if i["status"] == "ACTUAL_MISSING"),
                     "definition": f"Error = actual − forecast P50 (kWh). MAE / RMSE over scored target hours; 80 % coverage = share of actuals "
                                   f"inside the calibrated interval. Rolling values use the last {ROLLING_PAIRS} scored hours."},
        "latest_check": latest_check,
        "revisions": rev,
        "selected_revision": selected,
        "freshness": freshness,
        "model": {"model_run_id": getattr(state, "model_run_id", None), "last_trained_at": iso(getattr(state, "last_trained_at", None)),
                  "training_origin": iso(last_fc.training_origin) if last_fc is not None and getattr(last_fc, "training_origin", None) else None,
                  "retrain_every_hours": RETRAIN_EVERY_HOURS},
        "continuous_curve": None,
        "continuous_curve_note": "No continuous hourly forecast path exists: the model issues three separate target hours (+1, +6, +24 h).",
    }

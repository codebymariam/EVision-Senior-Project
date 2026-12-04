"""v19.2 explainability for the operator screens: "Why this forecast?" and "Why this decision?".

Principles:
* Only evidence that EVision can derive is shown: stored forecasts, observed readings, measured accuracy, the trust rule,
  the model's documented input contract, and (for the virtual site) two explanations of the SAME trained model run,
  both computed against its held-out simulated hours:
  - grouped permutation importance — a GLOBAL property of the run (how much its error grows when an input group is
    shuffled); never presented as the breakdown of one forecast;
  - grouped Shapley values — the LOCAL breakdown of one forecast: how much each input group moved its P50 away from the
    run's average P50 on the held-out hours. Exact (all group combinations), additive, and descriptive of the model's
    arithmetic only.
* No per-input SHAP values (only per input group) and no causal claims are produced for the hourly model.
* Explanations start in plain language; technical details follow in separate fields.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
from app.wording import by_n, n_of

HOUR = timedelta(hours=1)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_CACHE = PROJECT_ROOT / "var" / "team1_simulator" / "quantile_model.joblib"
IMPORTANCE_DIR = PROJECT_ROOT / "var" / "team1_simulator" / "explanations"
PERMUTATION_REPEATS = 5
PERMUTATION_SEED = 20261026
# Readings before the training origin that importance needs: the 14-day held-out window (CALIBRATION_DAYS in
# team1_simulator_forecast), one 168-hour input window before it, and a day of margin for the 3-hour gap fill.
# Older readings cannot change the result, so they are not parsed.
IMPORTANCE_LOOKBACK = timedelta(days=14, hours=168 + 24)

FEATURE_GROUPS = [
    ("RECENT_HOURS", "The last few hours (lags 1–3 h and the latest change)", ("lag_1", "lag_2", "lag_3", "diff_1")),
    ("EARLIER_TODAY", "Earlier in the day (lags 6 h and 12 h)", ("lag_6", "lag_12")),
    ("PREVIOUS_DAYS", "Same time on previous days (lags 24–72 h and the 24 h change)", ("lag_24", "lag_36", "lag_48", "lag_72", "diff_24")),
    ("LAST_WEEK", "Same time last week (lag 168 h)", ("lag_168",)),
    ("RECENT_LEVEL", "Recent averages, minimum, maximum and variability (3 h – 7 days)", None),   # roll_* columns
    ("CALENDAR", "Calendar of the target hour (hour of day, weekday, season)", None),            # everything else
]


def _utc(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc)


def _iso(v):
    v = _utc(v)
    return v.isoformat() if v else None


def _r(v, nd=3):
    return None if v is None else round(float(v), nd)


def feature_groups(columns: list[str]) -> list[tuple[str, str, list[str]]]:
    used: set[str] = set()
    out = []
    for key, label, cols in FEATURE_GROUPS:
        if cols is None and key == "RECENT_LEVEL":
            members = [c for c in columns if c.startswith("roll_")]
        elif cols is None:
            members = [c for c in columns if c not in used and not c.startswith("roll_")]
        else:
            members = [c for c in cols if c in columns]
        used.update(members)
        out.append((key, label, members))
    return out


# ============================================================================ held-out hours of a model run
def _held_out(records: list[dict[str, Any]], horizon: int):
    """Feature rows, actuals, origins and targets of a run's held-out hours.

    Held-out hours = the 14-day conformal calibration window before the run's training origin (the quantile models
    were fitted only on targets before that window). ``records`` must end at the training origin.
    """
    from app import team1_simulator_forecast as tf
    raw, filled = tf.prepare_hourly_series(records)
    origins, hist = tf._history_windows(raw, filled)
    latest = raw.index[-1]
    cal_start = latest - tf.pd.Timedelta(days=tf.CALIBRATION_DAYS)
    targets = origins + horizon * tf.HOUR
    actual = raw.reindex(targets).to_numpy(dtype=float)
    mask = (origins >= cal_start) & (targets <= latest) & np.isfinite(actual)
    if int(mask.sum()) < 48:
        raise ValueError(f"Only {int(mask.sum())} held-out hours are available for +{horizon} h (need ≥ 48).")
    return tf.feature_frame(hist, origins, horizon).loc[mask], actual[mask], origins[mask], targets[mask]


def _run_model(run_id: str, model_path: Path, what: str):
    """(model, None) for the run that issued the forecast, else (None, an 'unavailable' explanation)."""
    if not model_path.is_file():
        return None, {"available": False, "reason": "The trained model file is not available on this computer (var/team1_simulator)."}
    try:
        from app.team1_simulator_forecast import Team1QuantileForecaster
        model = Team1QuantileForecaster.load(model_path)
    except Exception as exc:  # noqa: BLE001
        return None, {"available": False, "reason": f"The trained model could not be loaded ({type(exc).__name__})."}
    if model.model_run_id != run_id:
        return None, {"available": False,
                      "reason": f"The model currently loaded (run {model.model_run_id}) is not the run that issued this forecast ({run_id}); "
                                f"{what} is only reported for the exact run."}
    return model, None


# ============================================================================ grouped permutation importance
def grouped_permutation_importance(model: Any, records: list[dict[str, Any]], horizon: int,
                                   repeats: int = PERMUTATION_REPEATS, seed: int = PERMUTATION_SEED) -> dict[str, Any]:
    """MAE increase of the P50 model when each input GROUP is shuffled jointly, on the model run's own held-out hours.
    Only readings up to the training origin are used.
    """
    X, y, held_origins, held_targets = _held_out(records, horizon)
    p50 = model.models[horizon][1]
    base_pred = np.maximum(0.0, p50.predict(X))
    base_mae = float(np.mean(np.abs(y - base_pred)))
    rng = np.random.default_rng(seed + horizon)
    groups = []
    for key, label, cols in feature_groups(list(X.columns)):
        if not cols:
            continue
        incs = []
        for _ in range(repeats):
            Xp = X.copy()
            perm = rng.permutation(len(Xp))
            Xp[cols] = Xp[cols].to_numpy()[perm]
            incs.append(float(np.mean(np.abs(y - np.maximum(0.0, p50.predict(Xp))))) - base_mae)
        groups.append({"key": key, "label": label, "features": cols, "mae_increase_kwh": round(float(np.mean(incs)), 4),
                       "mae_increase_sd_kwh": round(float(np.std(incs, ddof=1)) if len(incs) > 1 else 0.0, 4)})
    groups.sort(key=lambda g: -g["mae_increase_kwh"])
    return {"available": True, "horizon_hours": horizon, "model_run_id": model.model_run_id,
            "training_origin": _iso(model.training_origin), "held_out_hours": len(y),
            "held_out_period": {"from": held_origins[0].tz_convert("UTC").isoformat(), "to": held_targets[-1].tz_convert("UTC").isoformat()},
            "baseline_mae_kwh": round(base_mae, 4), "repeats": repeats, "groups": groups,
            "method": "Grouped permutation importance (P50 model): each input group is shuffled jointly across held-out hours and the "
                      "increase in mean absolute error is measured; averaged over repeats with a fixed seed.",
            "interpretation": "Shows which kinds of input this trained model relies on in general. It is not a breakdown of one "
                              "forecast, does not add up to the forecast, and is not a cause-and-effect statement. Correlated "
                              "groups can share importance.",
            "not_provided": "Per-input SHAP values are not computed; the breakdown of this one forecast by input group is shown separately."}


def model_importance(db_records_until_training: list[dict[str, Any]], run_id: str, horizon: int,
                     cache_dir: Path = IMPORTANCE_DIR, model_path: Path = MODEL_CACHE) -> dict[str, Any]:
    """Load the cached trained model if it is the run that produced the forecast; compute (or reuse) its importance."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"importance_{run_id}_h{horizon}.json"
    if cached.is_file():
        try:
            return json.loads(cached.read_text())
        except (OSError, ValueError):
            pass
    model, unavailable = _run_model(run_id, model_path, "importance")
    if model is None:
        return unavailable
    cutoff = _utc(model.training_origin)
    recs = [r for r in db_records_until_training if cutoff - IMPORTANCE_LOOKBACK <= _utc(r["timestamp_hour"]) <= cutoff]
    try:
        res = grouped_permutation_importance(model, recs, horizon)
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"Importance could not be computed: {exc}"}
    try:
        cached.write_text(json.dumps(res))
    except OSError:
        pass
    return res


# ============================================================================ grouped Shapley values (one forecast)
def shapley_over_groups(predict, x: np.ndarray, background: np.ndarray, groups: list[list[int]]) -> tuple[float, float, list[float]]:
    """Exact interventional Shapley values of ``predict`` at ``x`` over column ``groups``.

    v(S) = mean prediction over ``background`` rows when the columns of the groups in S take ``x``'s values. All 2^G
    combinations are predicted in one call. Returns (v(∅), v(all), φ); Σφ = v(all) − v(∅) exactly.
    """
    g = len(groups)
    rows = np.repeat(np.asarray(background, dtype=float)[None, :, :], 1 << g, axis=0)
    for m in range(1 << g):
        for i in range(g):
            if m >> i & 1:
                rows[m][:, groups[i]] = x[groups[i]]
    v = np.asarray(predict(rows.reshape(-1, rows.shape[-1]))).reshape(1 << g, len(background)).mean(axis=1)
    phi = []
    for i in range(g):
        total = 0.0
        for m in range(1 << g):
            if not m >> i & 1:
                k = bin(m).count("1")
                total += math.factorial(k) * math.factorial(g - k - 1) / math.factorial(g) * (v[m | 1 << i] - v[m])
        phi.append(float(total))
    return float(v[0]), float(v[-1]), phi


def grouped_shapley(model: Any, records: list[dict[str, Any]], horizon: int, origin: Any) -> dict[str, Any]:
    """Exact interventional Shapley values of the P50 model over the input GROUPS for the forecast issued at ``origin``.

    v(S) = mean P50 over the run's held-out hours when the groups in S take this forecast's values and the other groups
    keep each held-out hour's own values. All 2^G group combinations are evaluated, so the values are exact and add up
    to P50(this forecast) − v(∅) (the run's average P50 on the held-out hours).
    """
    from app import team1_simulator_forecast as tf
    import pandas as pd
    cutoff, origin = _utc(model.training_origin), _utc(origin)
    background, _, _, _ = _held_out([r for r in records if _utc(r["timestamp_hour"]) <= cutoff], horizon)
    raw, filled = tf.prepare_hourly_series([r for r in records if _utc(r["timestamp_hour"]) <= origin])
    origins, hist = tf._history_windows(raw, filled)
    if not len(origins) or origins[-1].tz_convert("UTC") != pd.Timestamp(origin):
        raise ValueError("The 168 input hours before this forecast are not all available.")
    x = tf.feature_frame(hist[-1:], origins[-1:], horizon)
    cols = list(x.columns)
    groups = [(key, label, members) for key, label, members in feature_groups(cols) if members]
    idx = [[cols.index(c) for c in members] for _, _, members in groups]
    g, bg = len(groups), background.to_numpy(dtype=float)
    p50 = model.models[horizon][1]
    average, output, phi = shapley_over_groups(lambda z: p50.predict(pd.DataFrame(z, columns=cols)),
                                               x.to_numpy(dtype=float)[0], bg, idx)
    contributions = sorted(({"key": key, "label": label, "features": members, "contribution_kwh": round(p, 4)}
                            for (key, label, members), p in zip(groups, phi)), key=lambda c: -abs(c["contribution_kwh"]))
    return {"available": True, "horizon_hours": horizon, "model_run_id": model.model_run_id, "origin": origin.isoformat(),
            "average_p50_kwh": round(average, 4), "model_p50_kwh": round(output, 4),
            "sum_check_kwh": round(average + sum(phi), 4), "held_out_hours": len(bg), "groups": contributions,
            "method": f"Exact grouped Shapley values (interventional): all {1 << g} combinations of the {g} input groups are "
                      f"evaluated against the run's {len(bg)} held-out hours; absent groups keep each held-out hour's own values.",
            "interpretation": "How much each kind of input moved THIS forecast away from the model's average forecast over the "
                              "held-out hours. The amounts add up exactly to the difference. They describe the model's "
                              "arithmetic, not cause and effect; correlated groups share credit.",
            "not_provided": "Values for individual model inputs (31 inputs); only the 6 input groups are reported."}


def model_contributions(records: list[dict[str, Any]], run_id: str, horizon: int, origin: Any, forecast_p50: Optional[float] = None,
                        cache_dir: Path = IMPORTANCE_DIR, model_path: Path = MODEL_CACHE) -> dict[str, Any]:
    """Grouped Shapley values for ONE forecast of the run that issued it (cached per run, horizon and origin)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"contributions_{run_id}_h{horizon}_{_utc(origin):%Y%m%dT%H%M}.json"
    res = None
    if cached.is_file():
        try:
            res = json.loads(cached.read_text())
        except (OSError, ValueError):
            res = None
    if res is None:
        model, unavailable = _run_model(run_id, model_path, "the breakdown of this forecast")
        if model is None:
            return unavailable
        cutoff = _utc(model.training_origin)
        recs = [r for r in records if cutoff - IMPORTANCE_LOOKBACK <= _utc(r["timestamp_hour"]) <= _utc(origin)]
        try:
            res = grouped_shapley(model, recs, horizon, origin)
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "reason": f"The breakdown could not be computed: {exc}"}
        try:
            cached.write_text(json.dumps(res))
        except OSError:
            pass
    # The issued P50 is the model output clipped at 0 kWh and ordered with P10/P90; say so when that changed it.
    if forecast_p50 is not None:
        res["forecast_p50_kwh"] = _r(forecast_p50, 4)
        res["matches_forecast"] = abs(float(forecast_p50) - res["model_p50_kwh"]) < 0.01
        if not res["matches_forecast"]:
            res["note"] = (f"The issued P50 ({float(forecast_p50):.2f} kWh) differs from the model output ({res['model_p50_kwh']:.2f} kWh) "
                           "because it was clipped at 0 kWh or re-ordered with P10/P90; the breakdown explains the model output.")
    return res


# ============================================================================ evidence sufficiency
def evidence_level(*, has_forecast: bool, stale: bool, service_error: bool, trust: Optional[str], coverage14: Optional[float],
                   n_scored: int, missing_inputs: int, simulated: bool = True) -> dict[str, Any]:
    """Declared rule (not a probability): INSUFFICIENT → LIMITED → ADEQUATE."""
    reasons = []
    if not has_forecast:
        return {"level": "INSUFFICIENT", "reasons": ["No forecast has been issued for the newest reading."], "rule": EVIDENCE_RULE}
    if service_error:
        return {"level": "INSUFFICIENT", "reasons": ["The forecast service reported an error."], "rule": EVIDENCE_RULE}
    if stale:
        reasons.append("The data feed or forecast is stale.")
    if trust != "LOCAL":
        reasons.append(f"The adapted trust rule returns {trust or 'UNAVAILABLE'} (the model has not been shown to beat simple seasonal baselines)."
                       if trust == "ABSTAIN" else f"The adapted trust rule returns {trust or 'UNAVAILABLE'} (not enough matured forecasts yet).")
    if n_scored < 48:
        reasons.append(f"Only {n_scored} scored forecasts at this horizon in the last 14 days (< 48).")
    if coverage14 is not None and coverage14 < 0.7:
        reasons.append(f"Only {coverage14:.0%} of recent actuals fell inside the 80 % interval (< 70 %).")
    if missing_inputs:
        reasons.append(f"{missing_inputs} of the 168 input hours were missing (short gaps carried forward for model inputs only).")
    level = "LIMITED" if reasons else "ADEQUATE"
    if simulated:
        reasons.append("All data are simulated: adequacy here describes the method on simulated data, not a real site.")
    return {"level": level, "reasons": reasons, "rule": EVIDENCE_RULE}


EVIDENCE_RULE = ("INSUFFICIENT if no current forecast or the service failed; LIMITED if the feed is stale, the trust rule is not LOCAL, "
                 "fewer than 48 forecasts were scored in 14 days, 80 % coverage is below 70 %, or input hours were missing; otherwise ADEQUATE. "
                 "A declared rule, not a probability of being correct.")


# ============================================================================ "Why this forecast?" (virtual site)
def site_forecast_explanation(*, forecast: dict[str, Any], readings: list[Any], forecasts: list[Any], clock: datetime,
                              perf: dict[str, Any], trust: dict[str, Any], freshness: dict[str, Any],
                              importance: Optional[dict[str, Any]], history_start: Optional[str],
                              contributions: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    from app import forecast_history as fh
    h = int(forecast["horizon_hours"])
    origin = _utc(forecast["origin"])
    target = _utc(forecast["target_hour_end"])
    by_t = {_utc(r.timestamp_hour): r for r in readings}

    # inputs actually available at the origin (168 h window)
    window = [origin - k * HOUR for k in range(167, -1, -1)]
    missing_inputs = [t for t in window if t not in by_t]
    long_gap = _longest_run(window, by_t)

    def val(t):
        r = by_t.get(t)
        return None if r is None or t > origin else float(r.energy_kwh)

    last24 = [float(by_t[t].energy_kwh) for t in window[-24:] if t in by_t]
    context = [
        {"label": "Latest reading (hour ending at the issue time)", "t": origin.isoformat(), "kwh": val(origin)},
        {"label": "Average of the 24 hours before issue", "t": None, "kwh": _r(sum(last24) / len(last24), 3) if last24 else None,
         "n_hours": len(last24)},
        {"label": "Same hour one day before the target", "t": (target - 24 * HOUR).isoformat(), "kwh": val(target - 24 * HOUR)},
        {"label": "Same hour one week before the target", "t": (target - 168 * HOUR).isoformat(), "kwh": val(target - 168 * HOUR)},
    ]

    # how/why it changed: previous vintage for the same target
    vs = fh.vintages_for(target, forecasts, clock)
    cur = next((f for f in vs if f.id == forecast["forecast_id"]), None)
    prev = None
    if cur is not None:
        earlier = [f for f in vs if _utc(f.origin) < _utc(cur.origin)]
        prev = earlier[-1] if earlier else None
    change: dict[str, Any] = {"available": prev is not None}
    if prev is not None:
        new_hours = []
        t = _utc(prev.origin) + HOUR
        while t <= origin:
            r = by_t.get(t)
            new_hours.append({"t": t.isoformat(), "kwh": None if r is None else float(r.energy_kwh), "status": "OBSERVED" if r else "MISSING"})
            t += HOUR
        retrained = prev.model_run_id != cur.model_run_id
        d = float(cur.p50_kwh) - float(prev.p50_kwh)
        wprev = float(prev.interval80_upper_kwh) - float(prev.interval80_lower_kwh)
        wcur = float(cur.interval80_upper_kwh) - float(cur.interval80_lower_kwh)
        change.update({
            "previous": {"origin": _iso(prev.origin), "issued_at": _iso(prev.issued_at), "horizon_hours": int(prev.horizon_hours),
                         "p50_kwh": _r(prev.p50_kwh), "lower_kwh": _r(prev.interval80_lower_kwh), "upper_kwh": _r(prev.interval80_upper_kwh),
                         "model_run_id": prev.model_run_id},
            "change_kwh": _r(d), "interval_width_change_kwh": _r(wcur - wprev),
            "new_readings": new_hours[-24:], "new_readings_count": sum(1 for x in new_hours if x["status"] == "OBSERVED"),
            "missing_in_between": sum(1 for x in new_hours if x["status"] == "MISSING"),
            "model_retrained_between": retrained,
            "summary": (f"Earlier forecast (+{int(prev.horizon_hours)} h, issued after the {_hhmm(prev.origin)} reading): {float(prev.p50_kwh):.2f} kWh. "
                        f"Now (+{h} h): {float(cur.p50_kwh):.2f} kWh ({d:+.2f} kWh). "
                        + (f"{n_of(sum(1 for x in new_hours if x['status'] == 'OBSERVED'), 'newer reading')} "
                           f"{by_n(sum(1 for x in new_hours if x['status'] == 'OBSERVED'), 'was', 'were')} used"
                           + (f"; {n_of(sum(1 for x in new_hours if x['status'] == 'MISSING'), 'hour')} "
                              f"{by_n(sum(1 for x in new_hours if x['status'] == 'MISSING'), 'was', 'were')} missing" if any(x['status'] == 'MISSING' for x in new_hours) else "")
                           + ". ")
                        + ("The model was also retrained in between, so part of the change can come from the refit."
                           if retrained else "The same trained model was used: the change comes from the newer readings, not from retraining.")),
            "limits": "EVision does not split the change between individual readings or inputs (that would require a counterfactual analysis "
                      "that is not computed). Earlier forecasts were made further ahead, so a change is expected.",
        })
    else:
        change["summary"] = "This is the first saved forecast for this target hour (no earlier forecast targeted it)."

    hp = (perf.get("horizons") or {}).get(str(h), {})
    recent = hp.get("last_14_days") or {}
    th = (trust.get("horizons") or {}).get(str(h), {})
    ev = evidence_level(has_forecast=True, stale=bool(freshness.get("stale")), service_error=freshness.get("service_status") == "ERROR",
                        trust=th.get("action"), coverage14=recent.get("coverage80"), n_scored=int(recent.get("n") or 0),
                        missing_inputs=len(missing_inputs))
    width = float(forecast["interval80_upper_kwh"]) - float(forecast["interval80_lower_kwh"])
    plain = [
        f"EVision expects about {float(forecast['p50_kwh']):.2f} kWh in the hour ending {_hhmm(target)} ({_day(target)}), "
        f"most likely between {float(forecast['interval80_lower_kwh']):.2f} and {float(forecast['interval80_upper_kwh']):.2f} kWh (80 % range).",
        f"It was issued right after the {_hhmm(origin)} reading, {n_of(h, 'hour')} ahead, using only readings up to that time.",
    ]
    if recent.get("n"):
        plain.append(f"Over the last 14 simulated days, +{h} h forecasts were off by {recent['mae_kwh']:.2f} kWh on average and "
                     f"{recent['coverage80']:.0%} of actual hours fell inside the range (target 80 %).")
    if contributions and contributions.get("available") and contributions.get("groups"):
        top = contributions["groups"][0]
        plain.append(f"Compared with the model's average forecast ({contributions['average_p50_kwh']:.2f} kWh), the biggest push came from "
                     f"{top['label'][0].lower() + top['label'][1:]} ({top['contribution_kwh']:+.2f} kWh).")
    plain.append(change["summary"])
    return {
        "kind": "FORECAST", "context": "SITE", "data_kind": "SIMULATED", "label": "SIMULATED DATA — VIRTUAL CHARGING SITE",
        "plain_summary": plain,
        "forecast": {"forecast_id": forecast["forecast_id"], "horizon_hours": h, "origin": origin.isoformat(), "issued_at": forecast["issued_at"],
                     "target_hour_end": target.isoformat(), "p10_kwh": _r(forecast["p10_kwh"]), "p50_kwh": _r(forecast["p50_kwh"]),
                     "p90_kwh": _r(forecast["p90_kwh"]), "lower_kwh": _r(forecast["interval80_lower_kwh"]),
                     "upper_kwh": _r(forecast["interval80_upper_kwh"]), "interval_width_kwh": _r(width),
                     "interval_kind": "Calibrated 80 % interval (P10/P90 widened by conformal calibration on the latest 14 days)",
                     "unit": "kWh in the target hour (not a total over the horizon)"},
        "model": {"name": forecast.get("model_name"), "label": forecast.get("model_label"), "version": forecast.get("model_version"),
                  "run_id": forecast.get("model_run_id"), "training_origin": forecast.get("training_origin"),
                  "method": "Direct quantile gradient boosting (scikit-learn HistGradientBoosting, 30 iterations, depth 3) — one model per horizon "
                            "for P10, P50 and P90 — with widening-only conformalized quantile regression (14-day calibration).",
                  "update_policy": fh.UPDATE_POLICY},
        "data": {"dataset": "Virtual EV Charging Site — Alia simulator (SIMULATED hourly energy)", "history_start": history_start,
                 "training_period_end": forecast.get("training_origin"),
                 "input_window": {"from": window[0].isoformat(), "to": origin.isoformat(), "hours": 168,
                                  "missing_hours": len(missing_inputs), "longest_gap_hours": long_gap,
                                  "missing_rule": "For model inputs only, gaps of up to 3 hours are carried forward from the previous reading; "
                                                  "longer gaps block the forecast. Missing readings are never stored or shown as values."}},
        "inputs": {"what_the_model_uses": [g[1] for g in FEATURE_GROUPS],
                   "context_values": context,
                   "context_note": "Observed values shown for orientation. The model uses lags relative to the issue time (1–168 h), "
                                   "rolling statistics and the target hour's calendar; these values are not contributions."},
        "importance": importance or {"available": False, "reason": "Not computed."},
        "contributions": contributions or {"available": False, "reason": "Not computed."},
        "performance": {"horizon_hours": h, "recent": recent, "all": hp.get("all"),
                        "trust": {"action": th.get("action"), "reason": th.get("reason"), "label": trust.get("label")}},
        "change": change,
        "evidence": ev,
        "freshness": freshness,
        "not_provided": ["Values for individual model inputs (the breakdown is per input group)", "Causal explanations",
                         "A continuous 24-hour forecast curve (only three separate target hours exist)"],
    }


def _longest_run(window, by_t) -> int:
    best = cur = 0
    for t in window:
        cur = cur + 1 if t not in by_t else 0
        best = max(best, cur)
    return best


def _hhmm(t) -> str:
    from zoneinfo import ZoneInfo
    return _utc(t).astimezone(ZoneInfo("Asia/Dubai")).strftime("%H:%M")


def _day(t) -> str:
    from zoneinfo import ZoneInfo
    return _utc(t).astimezone(ZoneInfo("Asia/Dubai")).strftime("%a %d %b")


# ============================================================================ "Why this decision?"
DECISION_LABELS = {"MONITOR": "MONITOR", "EXPAND_CONDITIONAL": "EXPAND · CONDITIONAL", "ABSTAIN": "ABSTAIN"}


def awareness_decision_explanation(aw: dict[str, Any]) -> dict[str, Any]:
    """Short-term (target-hour) status from the +1/+6/+24 h forecasts. Never an investment decision."""
    cap = aw.get("capacity") or {}
    rows = aw.get("target_hours") or []
    demand = [{"horizon_hours": r["horizon_hours"], "target_hour_end": r["target_hour_end"], "p50_kwh": _r(r["p50_kwh"]),
               "upper_kwh": _r(r["interval80_upper_kwh"]), "capacity_kwh": _r(r["capacity_kwh"]),
               "utilization_p50": _r(r["p50_kwh"] / r["capacity_kwh"], 3) if r.get("capacity_kwh") else None,
               "risk": r["risk"]} for r in rows]
    flagged = [d for d in demand if d["risk"] != "WITHIN_CAPACITY"]
    approaches = ("No forecast target hour reaches the assumed hourly capacity, even at the upper end of its 80 % range."
                  if demand and not flagged else
                  "; ".join(f"+{d['horizon_hours']} h: {d['risk'].replace('_', ' ').lower()}" for d in flagged) if flagged
                  else "No current forecast to compare with capacity.")
    change = []
    if aw.get("action") == "ABSTAIN":
        change.append("A current forecast and enough scored forecasts (≥ 48 per horizon) for the trust rule to be evaluated.")
    if aw.get("trust_action") == "ABSTAIN":
        change.append("The model beating the seasonal baselines by ≥ 2 % on recent hours (trust LOCAL).")
    change.append("Forecast target hours whose 80 % range reaches the declared hourly capacity (a capacity-risk flag; still MONITOR).")
    change.append("An investment (expansion) decision is never made from three single-hour forecasts — use the EV growth outlook.")
    return {
        "kind": "DECISION", "decision_type": "SHORT_TERM_TARGET_HOURS", "action": aw.get("action"),
        "action_label": DECISION_LABELS.get(aw.get("action"), aw.get("action")),
        "plain_summary": [aw.get("reason") or "", "This short-term status only looks at three single target hours (+1, +6, +24 h)."],
        "demand_used": {"description": "The latest +1 h, +6 h and +24 h forecasts (each is ONE target hour, kWh).", "rows": demand},
        "capacity": {"hourly_capacity_kwh": cap.get("hourly_capacity_kwh"), "usable_kw": cap.get("usable_kw"),
                     "electrical_limit_applied": cap.get("electrical_limit_applied"), "notes": cap.get("notes") or [],
                     "source": "Site setup (operator-declared)"},
        "approaches_capacity": approaches,
        "assumptions": aw.get("assumptions") or [],
        "uncertainty": "Risk flags use the calibrated 80 % interval of each target hour; actual demand can fall outside it about 1 hour in 5.",
        "constraints": [n for n in (cap.get("notes") or [])] + [f"Forecast trust: {aw.get('trust_action')} — {aw.get('trust_reason')}"],
        "why": f"Rule {aw.get('rule')}: {aw.get('trust_to_action')}. {aw.get('reason') or ''}".strip(),
        "what_would_change_it": change,
        "evidence_strength": "Conditional on the declared site setup and on simulated data. Not an investment recommendation.",
        "technical": {"rule": aw.get("rule"), "trust_action": aw.get("trust_action"), "trust_reason": aw.get("trust_reason"),
                      "withheld": aw.get("withheld"), "label": aw.get("label")},
    }


def outlook_decision_explanation(res: dict[str, Any], scenario_name: Optional[str] = None) -> dict[str, Any]:
    """Explain an EV growth outlook decision (MONITOR / EXPAND_CONDITIONAL / ABSTAIN) from the evaluated result only."""
    d = res["decision"]
    base = next(p for p in res["scenarios"] if p["key"] == "base")
    low = next(p for p in res["scenarios"] if p["key"] == "low")
    high = next(p for p in res["scenarios"] if p["key"] == "high")
    load, cap, bl = res["load"], res["capacity"], res["baseline"]
    thr = load["pressure_threshold"]

    def peak_pressure(p):
        vals = [r["capacity_pressure"] for r in p["rows"] if r.get("capacity_pressure") is not None]
        return max(vals) if vals else None

    pp = {k: peak_pressure(p) for k, p in (("low", low), ("base", base), ("high", high))}
    if pp["base"] is None:
        approaches = "Not assessed: an hourly load profile is needed to compare the busiest hour with capacity (profile UNKNOWN)."
    else:
        approaches = (f"Highest capacity pressure over the horizon — low {pp['low']:.0%}, baseline {pp['base']:.0%}, high {pp['high']:.0%} "
                      f"(threshold {thr:.0%}). "
                      + (f"The baseline scenario passes the threshold in {base['pressure_threshold_year']}." if base["pressure_threshold_year"]
                         else "The baseline scenario stays below the threshold."))
    constraints = []
    if cap.get("electrical_headroom_kw") is None:
        constraints.append("Electrical limit UNKNOWN — supply capacity is not checked; an engineering review is required before any expansion.")
    if bl["status"] == "PROVISIONAL":
        constraints.append("Baseline is PROVISIONAL (less than a year of observations) — the outlook cannot escalate to EXPAND.")
    if res["reconciliation"].get("status") == "MISMATCH":
        constraints.append("Declared drivers do not reconcile with the observed baseline — nothing is rescaled; decision ABSTAIN.")
    if load["profile_mode"] == "UNKNOWN":
        constraints.append("Hourly load profile UNKNOWN — busiest-hour, pressure and expansion comparison are withheld.")
    elif load["profile_mode"] == "HYPOTHETICAL":
        constraints.append("Hourly load profile is HYPOTHETICAL (operator-chosen), not measured.")
    lead = (res.get("scenario") or {}).get("costs", {}).get("lead_time_months")
    if lead:
        constraints.append(f"Installation lead time {lead} months — new chargers cannot help before then.")
    if res["expansion"]["status"] != "COMPUTED":
        constraints.append("Expansion comparison not computed: " + (res["expansion"].get("reason") or ""))
    change = []
    if d.get("trigger"):
        change.append(d["trigger"]["text"])
    if bl["status"] == "PROVISIONAL":
        change.append("A full year of observations (or a declared annual baseline with its source).")
    if load["profile_mode"] == "UNKNOWN":
        change.append("A measured or explicitly hypothetical hourly load profile.")
    if cap.get("electrical_headroom_kw") is None:
        change.append("The electrical limit and other site load from the utility / engineering.")
    change.append("Verified fleet counts, charging sessions per vehicle and energy per session (they replace the declared assumptions).")
    change.append("Changed chargers, availability, costs, lead time or pressure threshold in the scenario.")
    weights = {p["key"]: p["weight"] for p in res["scenarios"]}
    plain = [f"Decision: {DECISION_LABELS.get(d['action'], d['action'])} (conditional on the declared assumptions)."] + list(d.get("reasons") or [])
    return {
        "kind": "DECISION", "decision_type": "EV_GROWTH_OUTLOOK", "action": d["action"], "action_label": DECISION_LABELS.get(d["action"], d["action"]),
        "scenario_name": scenario_name, "plain_summary": plain,
        "demand_used": {"description": "Annual energy projected by the saved scenario (anchored to the observed baseline when available). "
                                       "Never derived from the +1 / +6 / +24 h forecasts.",
                        "baseline": {"status": bl["status"], "annual_kwh": bl["annual_kwh"], "note": bl.get("note"),
                                     "basis": bl.get("projection_basis_label")},
                        "end_of_horizon_annual_kwh": {"low": low["annual_kwh_end"], "base": base["annual_kwh_end"], "high": high["annual_kwh_end"]},
                        "end_year": base["rows"][-1]["year"]},
        "capacity": {"hourly_capacity_kwh": cap.get("current_kwh_per_hour"), "available_kw": cap.get("available_kw"),
                     "current_pressure": cap.get("current_pressure"), "electrical_headroom_kw": cap.get("electrical_headroom_kw"),
                     "source": cap.get("source")},
        "approaches_capacity": approaches,
        "assumptions": [f"Scenario weights low {weights.get('low', 0):.0%} / baseline {weights.get('base', 0):.0%} / high {weights.get('high', 0):.0%} "
                        "— the operator's judgement, not probabilities.",
                        f"Load profile: {load['profile_mode']}; design-day factor {load['design_day_factor']}; pressure threshold {thr:.0%}."],
        "uncertainty": "Spread between the low and high scenarios, plus one-at-a-time sensitivity of the drivers; no probabilities are claimed.",
        "constraints": constraints,
        "why": " ".join(d.get("reasons") or []),
        "what_would_change_it": change,
        "evidence_strength": "CONDITIONAL — operator-declared assumptions; never an operationally validated investment recommendation.",
        "technical": {"flags": d.get("flags"), "robustness": d.get("robustness"), "procure_by_year": d.get("procure_by_year"),
                      "added_chargers": d.get("added_chargers"), "input_checksum": res.get("input_checksum"),
                      "expansion_status": res["expansion"]["status"], "label": res.get("label")},
    }

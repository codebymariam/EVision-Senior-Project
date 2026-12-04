"""Versioned seasonal + ridge correction, strictly availability-gated at every origin.

Selection and interval calibration use only scored forecasts whose outcomes were
available at the selected cutoff. The revealed targets never select their model.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import numpy as np
from app.platform import forecasting as F
from app.platform.providers import Period, add_months

MODELS = ("Seasonal Baseline", "Machine Learning", "Hybrid")
VERSION = "seasonal-ridge-v1"
HORIZONS = {"MONTH": [1, 3, 6], "DAY": [1, 7, 14], "HOUR": [1, 6, 24]}


def step(t, unit, n):
    if unit == "MONTH":
        return datetime.combine(add_months(t.date().replace(day=1), n), datetime.min.time())
    return t + (timedelta(hours=n) if unit == "HOUR" else timedelta(days=n))


def history(periods, origin):
    return {p.start: float(p.energy_kwh) for p in periods
            if p.available_at <= origin and p.end <= origin and np.isfinite(p.energy_kwh)}


def seasonal(hist, origin, target, unit):
    if unit != "HOUR":
        return F._point({k.date(): v for k, v in hist.items()}, target.date(), unit, origin.date())
    same = [hist[target - timedelta(hours=168*k)] for k in range(1, 9)
            if target - timedelta(hours=168*k) in hist and target - timedelta(hours=168*k) < origin][:4]
    return float(np.mean(same if len(same) >= 2 else list(hist.values())[-24:])) if hist else None


def features(hist, origin, target, unit):
    vals = [hist[k] for k in sorted(hist)]
    cycle = 12 if unit == "MONTH" else 168 if unit == "HOUR" else 7
    phase = target.month - 1 if unit == "MONTH" else target.weekday()*24 + target.hour if unit == "HOUR" else target.weekday()
    lags = [1, 2, 3, 12] if unit == "MONTH" else [1, 2, 24, 168] if unit == "HOUR" else [1, 2, 7, 28]
    # Calendar lags, never future or imputed zeros. Missing lags use the observed recent mean.
    avg = float(np.mean(vals[-cycle:]))
    return [hist.get(step(origin, unit, -lag), avg) for lag in lags] + [avg, float(np.mean(vals[-3:])),
            np.sin(2*np.pi*phase/cycle), np.cos(2*np.pi*phase/cycle)]


def ridge(X, y, x):
    X, y, x = np.asarray(X), np.asarray(y), np.asarray(x)
    mean, scale = X.mean(axis=0), X.std(axis=0)
    scale[scale < 1e-8] = 1
    Z = np.column_stack([np.ones(len(X)), (X-mean)/scale])
    penalty = np.eye(Z.shape[1])*10.0
    penalty[0, 0] = 0
    beta = np.linalg.solve(Z.T@Z + penalty, Z.T@y)
    terms = np.r_[1, (x-mean)/scale]*beta
    return float(terms.sum()), terms.tolist()


def predict(periods, origin, unit, h):
    periods = [p for p in periods if p.available_at <= origin and p.end <= origin]
    # Bound rolling training cost while retaining the seasonal and lag lookback.
    periods = periods[-(900 if unit == "HOUR" else 730 if unit == "DAY" else 120):]
    hist = history(periods, origin)
    minimum = 3 if unit == "MONTH" else 14 if unit == "DAY" else 168
    if len(hist) < minimum:
        return None
    target = step(origin, unit, h-1)
    base = seasonal(hist, origin, target, unit)
    if base is None:
        return None
    result = {"target": target.isoformat(), "horizon": h, "predictions": {MODELS[0]: max(0., base)}, "terms": {}}
    X, y, residual = [], [], []
    # Bounded chronological training window. Labels and features each respect availability.
    for p in periods[-(600 if unit != "MONTH" else 120):]:
        if p.start not in hist:
            continue
        o = step(p.start, unit, -(h-1))
        past = history(periods, o)
        if len(past) < minimum:
            continue
        b = seasonal(past, o, p.start, unit)
        if b is None:
            continue
        X.append(features(past, o, p.start, unit))
        y.append(hist[p.start])
        residual.append(hist[p.start]-b)
    if len(X) >= (12 if unit == "MONTH" else 48):
        x = features(hist, origin, target, unit)
        ml, _ = ridge(X, y, x)
        correction, terms = ridge(X, residual, x)
        result["predictions"].update({MODELS[1]: max(0., ml), MODELS[2]: max(0., base+correction)})
        result["terms"] = {"seasonal": base, "correction": correction, "ridge_contributions": terms,
                           "features": ["Intercept", "Lag 1", "Lag 2", "Season lag", "Long lag", "Recent mean", "Last 3 mean", "Calendar sine", "Calendar cosine"],
                           "training_rows": len(X), "note": "Additive standardized ridge contributions explain arithmetic, not causes."}
    return result


def evaluation(periods, origin, unit, n=18):
    visible = [p for p in periods if p.available_at <= origin and p.end <= origin]
    candidates = sorted({p.end for p in visible if p.end < origin})[-n:]
    rows = []
    known = {p.start.isoformat(): p for p in visible}
    for o in candidates:
        for h in HORIZONS[unit]:
            target = step(o, unit, h-1).isoformat()
            if target not in known:
                continue
            f = predict(visible, o, unit, h)
            if f and len(f["predictions"]) == 3:
                rows.append({**f, "origin": o.isoformat(), "actual": known[target].energy_kwh, "actual_available_at": known[target].available_at.isoformat()})
    return rows


def run(periods, origin, unit, reveal=False):
    if unit not in HORIZONS or origin.tzinfo is not None:
        raise ValueError("Use a local period boundary without a timezone.")
    if origin != step(origin, unit, 0).replace(minute=0, second=0, microsecond=0) or (unit == "DAY" and origin.hour):
        raise ValueError("Choose the start of an hour, day or month for this series.")
    # Trim the engine's training universe before any fitting, so future edits cannot alter predictions.
    vis = sorted([p for p in periods if p.available_at <= origin and p.end <= origin], key=lambda p: p.start)
    bt = evaluation(vis, origin, unit)
    metrics = []
    for name in MODELS:
        errors = [abs(r["actual"]-r["predictions"][name]) for r in bt]
        wins = sum(abs(r["actual"]-r["predictions"][name]) <= min(abs(r["actual"]-v) for v in r["predictions"].values())+1e-9 for r in bt)
        # Walk-forward interval coverage: calibrate with earlier, already available targets only.
        covered = []
        for r in bt:
            residuals = [q["actual"]-q["predictions"][name] for q in bt
                         if q["horizon"] == r["horizon"] and datetime.fromisoformat(q["actual_available_at"]) <= datetime.fromisoformat(r["origin"])]
            if len(residuals) >= 8:
                lo, hi = np.quantile(residuals, [.1, .9])+r["predictions"][name]
                covered.append(max(0., lo) <= r["actual"] <= max(0., hi))
        metrics.append({"model": name, "mae": float(np.mean(errors)) if errors else None,
                        "count": len(errors), "win_rate": wins/len(errors) if errors else None,
                        "coverage": float(np.mean(covered)) if covered else None, "interval_count": len(covered)})
    chosen = MODELS[0]
    if len(bt) >= 8:
        best = min(metrics, key=lambda m: m["mae"])
        if best["mae"] < metrics[0]["mae"]*.98:
            chosen = best["model"]
    points = []
    actuals = {p.start.isoformat(): p for p in periods if p.available_at <= datetime.now(timezone.utc).replace(tzinfo=None) and p.end <= datetime.now(timezone.utc).replace(tzinfo=None)}
    for h in HORIZONS[unit]:
        f = predict(vis, origin, unit, h)
        if not f:
            continue
        f["ranges"] = {}
        for name, value in f["predictions"].items():
            res = [r["actual"]-r["predictions"][name] for r in bt if r["horizon"] == h]
            if len(res) >= 8:
                q = np.quantile(res, [.1, .9])
                f["ranges"][name] = [max(0., float(value+q[0])), max(0., float(value+q[1]))]
        p = actuals.get(f["target"])
        f["actual"] = p.energy_kwh if reveal and p else None
        if reveal and p:
            f["errors"] = {k: abs(v-p.energy_kwh) for k,v in f["predictions"].items()}
            best = min(f["errors"].values())
            f["winner"] = ", ".join(k for k, v in f["errors"].items() if v <= best+1e-9)
        points.append(f)
    worst = max((p for p in points if p["actual"] is not None), key=lambda p: p["errors"].get(chosen, 0), default=None)
    recent = [p.energy_kwh for p in vis[-(3 if unit == "MONTH" else 7 if unit == "DAY" else 24):]]
    level = float(np.mean(recent)) if recent else None
    first = points[0] if points else None
    expected = first["predictions"].get(chosen) if first else None
    decision = "ABSTAIN" if expected is None or len(bt) < 8 else "MONITOR"
    return {"version": VERSION, "origin": origin.isoformat(), "period": unit, "selected_model": chosen,
            "selection_reason": f"{chosen}: lowest paired historical MAE with a 2% improvement required to replace the baseline; at least 8 paired targets required. Selection uses only outcomes available at the cutoff. XAI explains this evidence-based choice.",
            "metrics": metrics, "points": points, "backtest_rows": bt,
            "history": [{"target": p.start.isoformat(), "value": p.energy_kwh} for p in vis[-48:]],
            "decision": {"action": decision, "expected": expected, "recent_mean": level,
                         "assumption_held": (first["actual"] >= level) if reveal and first and first["actual"] is not None and level is not None else None,
                         "reason": "Demand replay only: INVEST requires verified capacity, utilization and financial evidence. Demand alone supports MONITOR; insufficient backtest evidence means ABSTAIN.",
                         "assumption": "Target demand meets or exceeds the recent observed mean."},
            "worst_miss": ({"target": worst["target"], "expected": worst["predictions"].get(chosen), "actual": worst["actual"],
                            "evidence": "Forecast versus recorded demand. No verified event, weather or causal evidence is attached; a cause cannot be established."} if worst else None),
            "fingerprint": hashlib.sha256(json.dumps([(p.start.isoformat(), p.available_at.isoformat(), p.energy_kwh) for p in vis]).encode()).hexdigest(),
            "revealed": reveal, "note": "Ties count as wins for each tied model. Coverage is empirical, not guaranteed. ML/hybrid unavailable until enough training data exists."}

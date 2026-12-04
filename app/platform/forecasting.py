"""Platform forecasting — transparent, leak-free period forecasts for every workspace.

Targets (chosen to match what each dataset actually records):
* Session workspaces: DAILY energy (kWh, attributed to the session end date — DERIVED HISTORICAL) and DAILY sessions
  (arrivals, by start date). Horizons +1, +7 and +14 days, each a separate target day (never stitched into a curve).
* KU: MONTHLY metered energy. Horizons +1, +3, +6 months.
* External Research: DAILY research energy (ACN Caltech hourly aggregate). Horizons +1, +7, +14 days.

Model ``seasonal-profile-v1``
* DAY: P50 = mean of the last four observed values on the same weekday as the target (lags 7·k that are ≤ the origin);
  fewer than two → mean of the last 7 observed days.
* MONTH: P50 = same month last year × (last 3 months ÷ the same 3 months a year earlier), ratio clipped to [0.5, 2];
  without 15 months of history → mean of the last 3 months.
* Interval: empirical P10 / P90 of the model's own residuals from rolling-origin backtests strictly before the origin
  (DAY: last 120 origins, MONTH: last 18). With fewer than 20 (DAY) / 8 (MONTH) residuals no interval is given.
Baseline ``seasonal-naive``: DAY → value 7 days before the target (same weekday, ≤ origin); MONTH → last observed month.

Leakage rule: a forecast issued at ``origin`` only sees periods whose ``available_at <= origin``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np

from app.platform.providers import Period, add_months

MODEL = "seasonal-profile-v1"
BASELINE = "seasonal-naive"
HORIZONS = {"DAY": [1, 7, 14], "MONTH": [1, 3, 6]}


@dataclass
class Fcst:
    target: date
    horizon: int
    p50: float
    p10: Optional[float]
    p90: Optional[float]
    baseline: Optional[float]


def visible(periods: list[Period], origin: datetime) -> list[Period]:
    return [p for p in periods if p.available_at <= origin]


def _value(p: Period, measure: str) -> float:
    return float(p.sessions if measure == "sessions" else p.energy_kwh)


def target_start(origin: datetime, period: str, h: int) -> date:
    """Origin is a period boundary; h=1 is the period that starts at the origin."""
    d = origin.date()
    if period == "DAY":
        return d + timedelta(days=h - 1)
    return add_months(date(d.year, d.month, 1), h - 1)


def _point(hist: dict[date, float], tgt: date, period: str, cutoff: date) -> Optional[float]:
    """P50 for ``tgt`` using only keys < cutoff (cutoff = first period not yet known at the origin)."""
    if period == "DAY":
        same = []
        for k in range(1, 60):
            d = tgt - timedelta(days=7 * k)
            if d < cutoff and d in hist:
                same.append(hist[d])
                if len(same) == 4:
                    break
        if len(same) >= 2:
            return float(np.mean(same))
        recent = [hist[cutoff - timedelta(days=i)] for i in range(1, 15) if (cutoff - timedelta(days=i)) in hist][:7]
        return float(np.mean(recent)) if recent else None
    known = [k for k in hist if k < cutoff]
    if not known:
        return None
    last_key = max(known)
    ly = add_months(tgt, -12)
    if ly in hist and ly < cutoff:
        recent = [add_months(last_key, -i) for i in range(3)]
        before = [add_months(k, -12) for k in recent]
        if all(k in hist for k in recent + before) and sum(hist[k] for k in before) > 0:
            ratio = float(np.clip(sum(hist[k] for k in recent) / sum(hist[k] for k in before), 0.5, 2.0))
            return hist[ly] * ratio
    keys = sorted(known)[-3:]
    return float(np.mean([hist[k] for k in keys]))


def _baseline(hist: dict[date, float], tgt: date, period: str, cutoff: date) -> Optional[float]:
    if period == "DAY":
        for k in range(1, 60):
            d = tgt - timedelta(days=7 * k)
            if d < cutoff and d in hist:
                return hist[d]
        return None
    known = [k for k in hist if k < cutoff]
    return hist[max(known)] if known else None


def _hist(periods: list[Period], origin: datetime, measure: str) -> dict[date, float]:
    return {p.start.date(): _value(p, measure) for p in periods if p.available_at <= origin
            and (measure != "sessions" or p.sessions is not None)}


def _origin_at(origin: datetime, period: str, k: int) -> datetime:
    if period == "DAY":
        return origin - timedelta(days=k)
    return datetime.combine(add_months(origin.date(), -k), datetime.min.time())


def residuals(hist: dict[date, float], origin: datetime, period: str, h: int, n_origins: int) -> list[float]:
    """Residuals (actual − P50) of rolling-origin forecasts whose TARGET was already known at ``origin``.
    ``hist`` must already be restricted to what is visible at ``origin``."""
    out = []
    for k in range(h, h + n_origins):
        o = _origin_at(origin, period, k)
        tgt = target_start(o, period, h)
        if tgt not in hist:
            continue
        p = _point(hist, tgt, period, o.date())
        if p is not None:
            out.append(hist[tgt] - p)
    return out


def fingerprint(periods: list[Period], origin: datetime, measure: str) -> tuple[str, int, Optional[datetime]]:
    vis = [p for p in periods if p.available_at <= origin]
    h = hashlib.sha256()
    for p in vis:
        h.update(f"{p.start.isoformat()}|{_value(p, measure):.6f}\n".encode())
    return h.hexdigest(), len(vis), (max(p.available_at for p in vis) if vis else None)


def forecast(periods: list[Period], origin: datetime, period: str, measure: str = "energy_kwh",
             horizons: Optional[list[int]] = None, hist: Optional[dict[date, float]] = None) -> list[Fcst]:
    horizons = horizons or HORIZONS[period]
    hist = hist if hist is not None else _hist(periods, origin, measure)
    if len(hist) < (14 if period == "DAY" else 3):
        return []
    out = []
    n_bt, min_res = (120, 20) if period == "DAY" else (18, 8)
    cutoff = origin.date()
    for h in horizons:
        tgt = target_start(origin, period, h)
        p50 = _point(hist, tgt, period, cutoff)
        if p50 is None:
            continue
        res = residuals(hist, origin, period, h, n_bt)
        if len(res) >= min_res:
            q10, q90 = np.quantile(res, [0.1, 0.9])
            p10, p90 = max(0.0, p50 + float(q10)), max(0.0, p50 + float(q90))
        else:
            p10 = p90 = None
        out.append(Fcst(tgt, h, max(0.0, p50), p10, p90, _baseline(hist, tgt, period, cutoff)))
    return out


def backtest(periods: list[Period], period: str, measure: str = "energy_kwh", n_origins: Optional[int] = None,
             through: Optional[datetime] = None) -> dict:
    """Chronological rolling-origin evaluation: each origin only sees data available before it. No parameter is fitted on
    the evaluated targets (the model has no tuned parameters)."""
    n_origins = n_origins or (180 if period == "DAY" else 18)
    vals = [p for p in periods if through is None or p.available_at <= through]
    if not vals:
        return {"available": False, "reason": "No data."}
    last = vals[-1].end
    full = _hist(vals, last, measure)
    rows = []
    for h in HORIZONS[period]:
        for k in range(n_origins - 1, -1, -1):
            o = _origin_at(last, period, h + k)
            visible_hist = {d: v for d, v in full.items() if d < o.date()}
            f = forecast(vals, o, period, measure, [h], hist=visible_hist)
            if not f:
                continue
            tgt = f[0].target
            act = full.get(tgt)
            if act is None:
                continue
            rows.append({"origin": o.isoformat(), "target": tgt.isoformat(), "horizon": h, "actual": act, "p50": f[0].p50,
                         "p10": f[0].p10, "p90": f[0].p90, "baseline": f[0].baseline})
    metrics = []
    for h in HORIZONS[period]:
        r = [x for x in rows if x["horizon"] == h]
        if not r:
            continue
        a = np.array([x["actual"] for x in r])
        p = np.array([x["p50"] for x in r])
        b = np.array([x["baseline"] if x["baseline"] is not None else np.nan for x in r])
        mae = float(np.mean(np.abs(a - p)))
        mae_b = float(np.nanmean(np.abs(a - b))) if np.isfinite(b).any() else None
        wape = float(np.sum(np.abs(a - p)) / np.sum(np.abs(a))) if np.sum(np.abs(a)) > 0 else None
        cov = [x for x in r if x["p10"] is not None]
        coverage = float(np.mean([x["p10"] <= x["actual"] <= x["p90"] for x in cov])) if cov else None
        metrics.append({"horizon": h, "origins": len(r), "mae": mae, "mae_baseline": mae_b,
                        "skill_vs_baseline": (1 - mae / mae_b) if mae_b else None, "wape": wape,
                        "bias": float(np.mean(a - p)), "p10_p90_coverage": coverage, "interval_origins": len(cov)})
    return {"available": True, "model": MODEL, "baseline": BASELINE, "measure": measure, "period": period,
            "evaluation_window": {"from": rows[0]["target"] if rows else None, "to": rows[-1]["target"] if rows else None},
            "metrics": metrics, "rows": rows[-60:],
            "method": "Rolling-origin backtest; every origin uses only data available before it; the model has no fitted "
                      "parameters, so nothing was tuned on the evaluated targets. Interval coverage is reported, not assumed."}

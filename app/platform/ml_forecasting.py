"""Machine-learning challenger for the recorded daily series (Mall, Bus Station, Government Agency).

Model ``gbm-daily-v1``: one scikit-learn HistGradientBoostingRegressor (absolute-error loss) per horizon (+1, +7, +14 days),
direct strategy. Inputs for a target day, all from days BEFORE the forecast origin:
* the operational rule's own P50 (``seasonal-profile-v1``) and the same weekday last week — the model learns a correction;
* the last seven days and the same day 2 and 4 weeks before the origin;
* the recent level (7- and 28-day mean, 7-day spread);
* the target day's calendar (weekday, season, weekend).

Leakage rule: a model used at origin ``o`` is trained only on (origin, target) pairs whose target day is before ``o``.
Evaluation: the SAME rolling origins as the rule's backtest (``forecasting.backtest``), refitting every ``REFIT_DAYS`` days.
Selection: per horizon, the challenger is reported as more accurate only if its MAE is at least ``WIN_MARGIN`` below the
rule's MAE on the identical origins. The operational forecast elsewhere in EVision is not replaced; this module reports.
"""

from __future__ import annotations

import math
import threading
from datetime import date, datetime, timedelta
from typing import Any, Optional

import numpy as np

from app.platform import forecasting as F
from app.platform.providers import Period

MODEL = "gbm-daily-v1"
HORIZONS = (1, 7, 14)
MIN_HISTORY_DAYS = 35          # an origin needs five weeks of past days for its inputs
MIN_TRAIN_ROWS = 120
REFIT_DAYS = 28
N_EVAL_ORIGINS = 180           # the rule backtest's daily origins (forecasting.backtest)
WIN_MARGIN = 0.02
N_RESIDUALS, MIN_RESIDUALS = 120, 20
HGB_PARAMS = dict(loss="absolute_error", max_iter=150, learning_rate=0.1, max_depth=3, min_samples_leaf=20,
                  l2_regularization=1.0, early_stopping=False, random_state=0)

# No day-of-year or month inputs: two years of history cannot teach a yearly pattern, and with them the model
# extrapolated season effects into the evaluation months.
FEATURES = ["rule_p50", "same_weekday_last_week", "lag_1", "lag_2", "lag_3", "lag_4", "lag_5", "lag_6", "lag_7", "lag_14",
            "lag_28", "mean_7", "mean_28", "std_7", "dow", "dow_sin", "dow_cos", "is_weekend"]
GROUPS = [
    ("RULE", "What the current rule expects (same weekday in recent weeks)", ["rule_p50", "same_weekday_last_week"]),
    ("RECENT_DAYS", "The last seven days before the forecast", ["lag_1", "lag_2", "lag_3", "lag_4", "lag_5", "lag_6", "lag_7"]),
    ("OLDER_DAYS", "Two and four weeks before the forecast", ["lag_14", "lag_28"]),
    ("RECENT_LEVEL", "Recent level and variability (7- and 28-day)", ["mean_7", "mean_28", "std_7"]),
    ("CALENDAR", "Weekday of the target day", ["dow", "dow_sin", "dow_cos", "is_weekend"]),
]

_cache: dict[tuple, dict[str, Any]] = {}
_lock = threading.Lock()


def _features(hist: dict[date, float], cutoff: date, target: date) -> Optional[list[float]]:
    """Inputs for ``target`` using only days < ``cutoff``; None when the rule itself has no forecast."""
    rule = F._point(hist, target, "DAY", cutoff)
    if rule is None:
        return None
    nan = float("nan")

    def at(d: date) -> float:
        return hist.get(d, nan) if d < cutoff else nan

    last7 = [at(cutoff - timedelta(days=i)) for i in range(1, 8)]
    last28 = [at(cutoff - timedelta(days=i)) for i in range(1, 29)]
    base = F._baseline(hist, target, "DAY", cutoff)
    dow = target.weekday()
    with np.errstate(all="ignore"):
        return [rule, nan if base is None else base, *last7, at(cutoff - timedelta(days=14)), at(cutoff - timedelta(days=28)),
                float(np.nanmean(last7)), float(np.nanmean(last28)), float(np.nanstd(last7)),
                dow, math.sin(2 * math.pi * dow / 7), math.cos(2 * math.pi * dow / 7), int(dow >= 5)]


def _table(full: dict[date, float], first: date, last_origin: date, h: int):
    """Feature rows for every origin from ``first + MIN_HISTORY_DAYS`` to ``last_origin`` (targets may be unknown)."""
    origins, X, y = [], [], []
    o = first + timedelta(days=MIN_HISTORY_DAYS)
    while o <= last_origin:
        tgt = o + timedelta(days=h - 1)
        row = _features(full, o, tgt)
        if row is not None:
            origins.append(o)
            X.append(row)
            y.append(full.get(tgt, float("nan")))
        o += timedelta(days=1)
    return np.array(origins), np.array(X, dtype=float), np.array(y, dtype=float)


def _fit(X: np.ndarray, y: np.ndarray):
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(**HGB_PARAMS).fit(X, y)


def _trainable(origins: np.ndarray, y: np.ndarray, h: int, before: date) -> np.ndarray:
    """Rows whose TARGET day is known before ``before`` (target = origin + h − 1 < before)."""
    return (origins <= np.datetime64(before - timedelta(days=h))) & np.isfinite(y)


def _evaluate(full: dict[date, float], first: date, last: datetime, h: int, n_origins: int):
    """Rolling-origin predictions on the rule backtest's origins, refitting every REFIT_DAYS days."""
    eval_origins = [F._origin_at(last, "DAY", h + k).date() for k in range(n_origins - 1, -1, -1)]
    origins, X, y = _table(full, first, eval_origins[-1], h)
    origins64 = origins.astype("datetime64[D]")
    idx = {o: i for i, o in enumerate(origins)}
    # Assign each evaluated origin to the model refitted at the start of its REFIT_DAYS block, then predict per block.
    blocks: list[tuple[date, list[int]]] = []
    for o in eval_origins:
        i = idx.get(o)
        if i is None or not np.isfinite(y[i]):
            continue
        if not blocks or (o - blocks[-1][0]).days >= REFIT_DAYS:
            if int(_trainable(origins64, y, h, o).sum()) < MIN_TRAIN_ROWS:
                continue
            blocks.append((o, []))
        blocks[-1][1].append(i)
    rows = []
    for fitted_at, members in blocks:
        m = _trainable(origins64, y, h, fitted_at)
        pred = _fit(X[m], y[m]).predict(X[members])
        for i, p in zip(members, pred):
            # rule_p50 is the rule's own P50 for this origin (its first input), clipped like forecasting.forecast does.
            rows.append({"origin": origins[i], "target": origins[i] + timedelta(days=h - 1), "actual": float(y[i]),
                         "p50": max(0.0, float(p)), "rule_p50": max(0.0, float(X[i, 0]))})
    return rows


def _paired_metrics(rows: list[dict[str, Any]], h: int) -> dict[str, Any]:
    """ML and rule errors on the identical origins (the rule backtest's origins where the ML model could be trained)."""
    if not rows:
        return {"horizon": h, "origins": 0}
    a = np.array([r["actual"] for r in rows])
    ml = np.array([r["p50"] for r in rows])
    rb = np.array([r["rule_p50"] for r in rows])
    pairs = rows
    mae_ml, mae_rule = float(np.mean(np.abs(a - ml))), float(np.mean(np.abs(a - rb)))
    improvement = 1 - mae_ml / mae_rule if mae_rule > 0 else None
    wins = improvement is not None and improvement >= WIN_MARGIN
    total = float(np.sum(np.abs(a)))
    return {"horizon": h, "origins": len(pairs), "mae_ml": mae_ml, "mae_rule": mae_rule,
            "wape_ml": float(np.sum(np.abs(a - ml)) / total) if total else None,
            "wape_rule": float(np.sum(np.abs(a - rb)) / total) if total else None,
            "improvement_vs_rule": improvement, "ml_more_accurate": wins,
            "verdict": (f"ML is {improvement:.0%} more accurate than the rule on the same {len(pairs)} days." if wins else
                        f"ML is not at least {WIN_MARGIN:.0%} more accurate ({improvement:+.0%} vs the rule on the same "
                        f"{len(pairs)} days); the rule stays the better choice.")}


def _explain(model, x: np.ndarray, background: np.ndarray) -> dict[str, Any]:
    from app import explanations as xai
    idx = [[FEATURES.index(c) for c in cols] for _, _, cols in GROUPS]
    average, output, phi = xai.shapley_over_groups(model.predict, x, background, idx)
    groups = sorted(({"key": k, "label": label, "contribution": round(p, 4)} for (k, label, _), p in zip(GROUPS, phi)),
                    key=lambda g: -abs(g["contribution"]))
    return {"available": True, "average_p50": round(average, 4), "model_p50": round(output, 4), "groups": groups,
            "background_days": len(background),
            "method": f"Exact grouped Shapley values (interventional): all {1 << len(GROUPS)} combinations of the {len(GROUPS)} "
                      f"input groups, against the model's last {len(background)} training days.",
            "interpretation": "How much each kind of input moved this forecast away from the model's average forecast over "
                              "recent training days. The amounts add up exactly to the difference; they describe the "
                              "model's arithmetic, not cause and effect."}


def challenger(periods: list[Period], origin: datetime, measure: str, fingerprint: str) -> dict[str, Any]:
    """ML forecasts at ``origin``, their leak-free comparison with the rule, and a per-forecast explanation (cached)."""
    key = (fingerprint, origin.isoformat(), measure)
    with _lock:
        if key in _cache:
            return _cache[key]
    vis = [p for p in periods if p.available_at <= origin]
    if len(vis) < MIN_HISTORY_DAYS + MIN_TRAIN_ROWS + max(HORIZONS):
        return {"available": False, "model": MODEL, "reason": "Not enough recorded days to train and evaluate the ML model."}
    full = F._hist(vis, origin, measure)
    first, cutoff = min(full), origin.date()
    last = vis[-1].end
    horizons, forecasts = [], []
    for h in HORIZONS:
        rows = _evaluate(full, first, last, h, n_origins=N_EVAL_ORIGINS)
        metrics = _paired_metrics(rows, h)
        origins, X, y = _table(full, first, cutoff, h)
        m = _trainable(origins.astype("datetime64[D]"), y, h, cutoff)
        if int(m.sum()) < MIN_TRAIN_ROWS or not len(origins) or origins[-1] != cutoff:
            horizons.append(metrics)
            continue
        model = _fit(X[m], y[m])
        x = X[-1]
        p50 = max(0.0, float(model.predict(x[None, :])[0]))
        res = [r["actual"] - r["p50"] for r in rows if r["target"] < cutoff][-N_RESIDUALS:]
        p10 = p90 = None
        if len(res) >= MIN_RESIDUALS:
            q10, q90 = np.quantile(res, [0.1, 0.9])
            p10, p90 = max(0.0, p50 + float(q10)), max(0.0, p50 + float(q90))
        background = X[m][-180:]
        forecasts.append({"horizon": h, "target": (cutoff + timedelta(days=h - 1)).isoformat(), "p50": round(p50, 3),
                          "p10": None if p10 is None else round(p10, 3), "p90": None if p90 is None else round(p90, 3),
                          "rule_p50": round(float(x[0]), 3), "training_days": int(m.sum()),
                          "explanation": _explain(model, x, background)})
        horizons.append(metrics)
    out = {"available": bool(forecasts), "model": MODEL, "label": "MACHINE LEARNING · RECORDED DATA", "measure": measure,
           "forecast_origin": origin.isoformat(), "forecasts": forecasts, "comparison": horizons,
           "evaluated_origins": N_EVAL_ORIGINS, "win_margin": WIN_MARGIN,
           "method": "Gradient boosting (scikit-learn HistGradientBoosting, absolute-error loss), one model per horizon. "
                     f"Backtest on the rule's rolling origins with a refit every {REFIT_DAYS} days; each model only sees "
                     "days whose outcome was known before its origin.",
           "status_note": "Reported alongside the operational rule; EVision's other screens keep using the rule."}
    with _lock:
        _cache[key] = out
    return out

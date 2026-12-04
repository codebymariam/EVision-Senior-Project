"""KU Monthly Model Lab.

A transparent model-comparison engine for MONTHLY campus energy series.

Guarantees (each one is covered by tests in tests/test_ku_model_lab.py):

* ``run_model_lab`` receives ONLY the training history (months <= cutoff).  It
  never sees later months, so future/hold-out actuals cannot influence model
  selection, hybrid weights or intervals.
* Selection uses rolling-origin cross-validation inside the training window:
  for fold k the model is fitted on y[:o_k] and scored on y[o_k : o_k+h].
  The first WARMUP_FOLDS folds are used only to calibrate intervals and to
  choose hybrid weights out-of-sample; all candidates are ranked on the SAME
  scoring folds.
* Candidates that cannot be trained in EVERY validation fold are SKIPPED with
  an explicit reason (no silent training on too-short history).  Failures and
  convergence problems are recorded and make a model ineligible, but never
  crash the lab.
* The Hybrid Ensemble is evaluated strictly out-of-sample: for each scoring
  fold its components and inverse-MAE weights are chosen from PRIOR folds only.
  It is selected only if its validation MAE is strictly lower than the best
  single model.
* Intervals are empirical 80% intervals: P50 ± the 80th percentile of the
  absolute rolling-origin validation errors in the same horizon band.  Validation coverage is computed sequentially (errors
  from earlier folds only).  No interval is reported when fewer than
  MIN_ERRORS_FOR_INTERVAL errors exist.
* Explanations are model-appropriate decompositions that sum exactly to the
  P50.  SHAP is never claimed: no tree/ML model is trained (insufficient data).
"""
from __future__ import annotations

import hashlib
import json
import math
import uuid
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import numpy as np

from app.ku_monthly import add_months, month_index, month_label

LAB_VERSION = "ku-model-lab-1.0"
SEASON = 12
MIN_TRAIN_FOR_LAB = 30          # months of training history required to run the lab at all
FIRST_FOLD_MIN_TRAIN = 24       # earliest validation fold trains on >= 24 months
MAX_FOLDS = 12
WARMUP_FOLDS = 3
MAX_H = 12
INTERVAL_LEVEL = 0.80
MIN_ERRORS_FOR_INTERVAL = 5
HYBRID_MAX_COMPONENTS = 3
TREE_MIN_SAMPLES = 120          # tree/ML models need >= 10 years of monthly data
HORIZON_BANDS = [(1, 1), (2, 3), (4, 6), (7, 12)]
SELECTION_OBJECTIVE = "Lowest rolling-origin validation MAE (kWh) across horizons 1–12 on the scoring folds; ties broken by RMSE, then fewer parameters."
NAMESPACE = uuid.UUID("6f1c7d1e-5b0a-4c55-9d64-2b6c1f0e8a42")

try:  # statsmodels is optional at import time; models needing it are SKIPPED if missing
    import statsmodels  # noqa: F401
    HAVE_STATSMODELS = True
except Exception:  # pragma: no cover
    HAVE_STATSMODELS = False


# ============================================================================ fits
@dataclass
class FitOut:
    p50: np.ndarray
    params: dict[str, Any] = field(default_factory=dict)
    components: list[dict[str, float]] | None = None   # per horizon, sums to p50
    warnings: list[str] = field(default_factory=list)


def _month_of(start_idx: int, t: int) -> int:
    """Calendar month (0-11) of series position t."""
    return (start_idx + t) % 12


def _sm_warn_capture(fn: Callable[[], Any]) -> tuple[Any, list[str]]:
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        out = fn()
    msgs = []
    for x in w:
        cat = x.category.__name__
        if cat in {"ConvergenceWarning", "HessianInversionWarning"} or "converge" in str(x.message).lower() or "optimization failed" in str(x.message).lower():
            msgs.append(f"{cat}: {str(x.message)[:120]}")
    return out, msgs


def fit_naive(y, h, s):
    return FitOut(np.repeat(y[-1], h), {"last_observed": float(y[-1])},
                  [{"Last observed month": float(y[-1])} for _ in range(h)])


def fit_mean(y, h, s):
    m = float(np.mean(y))
    return FitOut(np.repeat(m, h), {"historical_mean": m, "n": len(y)}, [{"Historical mean": m} for _ in range(h)])


def fit_seasonal_naive(y, h, s):
    n = len(y)
    out = np.array([y[n - SEASON + (k % SEASON)] for k in range(h)], dtype=float)
    return FitOut(out, {"season_length": SEASON}, [{"Same calendar month, last observed year": float(v)} for v in out])


def fit_drift(y, h, s):
    n = len(y)
    slope = (y[-1] - y[0]) / (n - 1)
    out = y[-1] + slope * np.arange(1, h + 1)
    return FitOut(out, {"slope_kwh_per_month": float(slope)},
                  [{"Last observed month": float(y[-1]), "Average historical change × horizon": float(slope * (k + 1))} for k in range(h)])


def _ets(trend, damped, seasonal):
    def fit(y, h, s):
        from statsmodels.tsa.holtwinters import ExponentialSmoothing

        def go():
            mod = ExponentialSmoothing(
                y, trend=trend, damped_trend=damped, seasonal=seasonal,
                seasonal_periods=SEASON if seasonal else None, initialization_method="estimated",
            )
            return mod.fit(optimized=True)
        res, warns = _sm_warn_capture(go)
        fc = np.asarray(res.forecast(h), dtype=float)
        p = res.params
        lvl = float(res.level[-1])
        b = float(res.trend[-1]) if trend else 0.0
        phi = float(p.get("damping_trend", 1.0)) if damped else 1.0
        if phi is None or (isinstance(phi, float) and math.isnan(phi)):
            phi = 1.0
        season = np.asarray(res.season, dtype=float) if seasonal else None
        comps = []
        for k in range(1, h + 1):
            tr = b * (sum(phi ** i for i in range(1, k + 1)) if damped else k) if trend else 0.0
            c = {"Level": lvl}
            if trend:
                c["Trend" + (" (damped)" if damped else "")] = tr
            if seasonal == "add":
                c["Seasonal (calendar month)"] = float(season[len(season) - SEASON + ((k - 1) % SEASON)])
            elif seasonal == "mul":
                factor = float(season[len(season) - SEASON + ((k - 1) % SEASON)])
                c["Seasonal (calendar month)"] = (lvl + tr) * (factor - 1.0)
            rem = float(fc[k - 1] - sum(c.values()))
            if abs(rem) > 1e-6 * max(1.0, abs(fc[k - 1])):
                c["Unexplained remainder"] = rem
            comps.append(c)
        params = {"alpha": _f(p.get("smoothing_level")), "beta": _f(p.get("smoothing_trend")),
                  "gamma": _f(p.get("smoothing_seasonal")), "phi": _f(p.get("damping_trend")),
                  "final_level": lvl, "final_trend": b if trend else None, "sse": _f(getattr(res, "sse", None))}
        return FitOut(fc, params, comps, warns)
    return fit


def _f(v):
    try:
        v = float(v)
        return None if math.isnan(v) else v
    except (TypeError, ValueError):
        return None


def fit_theta(y, h, s):
    from statsmodels.tsa.forecasting.theta import ThetaModel

    deseason = len(y) >= 2 * SEASON

    def go():
        return ThetaModel(y, period=SEASON, deseasonalize=deseason, use_test=deseason).fit()
    res, warns = _sm_warn_capture(go)
    fc = np.asarray(res.forecast(h), dtype=float)
    comp = res.forecast_components(h)
    ses = np.asarray(comp["ses"], dtype=float)
    seas = np.asarray(comp["seasonal"], dtype=float)
    comps = []
    for k in range(h):
        deseas = fc[k] / seas[k] if seas[k] else fc[k]
        comps.append({"SES level": float(ses[k]), "Theta drift": float(deseas - ses[k]),
                      "Seasonal index adjustment": float(fc[k] - deseas)})
    params = {"b0_drift": _f(res.params.get("b0")), "alpha": _f(res.params.get("alpha")),
              "theta": 2.0, "deseasonalized": bool(np.any(np.abs(seas - 1.0) > 1e-12))}
    return FitOut(fc, params, comps, warns)


def _sarimax(order, sorder, trend):
    def fit(y, h, s):
        from statsmodels.tsa.statespace.sarimax import SARIMAX

        def go():
            mod = SARIMAX(y, order=order, seasonal_order=sorder, trend=trend,
                          enforce_stationarity=True, enforce_invertibility=True)
            return mod.fit(disp=False, maxiter=200)
        res, warns = _sm_warn_capture(go)
        conv = res.mle_retvals.get("converged", True) if isinstance(res.mle_retvals, dict) else True
        if not conv:
            warns.append("ConvergenceWarning: MLE optimizer did not report convergence")
        fc = np.asarray(res.forecast(h), dtype=float)
        n = len(y)
        seasonal_diff = sorder[1] > 0
        hist = list(map(float, y))
        comps = []
        for k in range(h):
            if seasonal_diff:
                t = n + k
                anchor = hist[t - SEASON] if t - SEASON < n else float(fc[t - SEASON - n])
                yoy = float(y[-1] - y[-1 - SEASON])
                c = {"Same month, previous year": anchor, "Year-over-year change at origin": yoy,
                     "AR/MA + seasonal correction": float(fc[k] - anchor - yoy)}
            else:
                c = {"Last observed month": float(y[-1]), "AR/MA correction": float(fc[k] - y[-1])}
            comps.append(c)
        params = {name: _f(v) for name, v in zip(res.model.param_names, res.params)}
        params["aic"] = _f(res.aic)
        return FitOut(fc, params, comps, warns)
    return fit


def _design_dummies(t: np.ndarray, start_idx: int) -> np.ndarray:
    X = np.zeros((len(t), 2 + 11))
    X[:, 0] = 1.0
    X[:, 1] = t
    for r, tt in enumerate(t):
        m = _month_of(start_idx, int(tt))
        if m < 11:
            X[r, 2 + m] = 1.0
        else:
            X[r, 2:] = -1.0      # effect coding: December = minus the sum of the others
    return X


def fit_reg_dummies(y, h, s):
    n = len(y)
    t = np.arange(n, dtype=float)
    X = _design_dummies(t, s)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    tf = np.arange(n, n + h, dtype=float)
    Xf = _design_dummies(tf, s)
    fc = Xf @ beta
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    comps = []
    for k in range(h):
        m = _month_of(s, n + k)
        season = float(Xf[k, 2:] @ beta[2:])
        comps.append({"Average level (intercept)": float(beta[0]), "Linear trend": float(beta[1] * tf[k]),
                      f"Month effect ({names[m]})": season})
    params = {"intercept": float(beta[0]), "trend_kwh_per_month": float(beta[1]),
              "month_effects": {names[m]: float(beta[2 + m]) if m < 11 else float(-np.sum(beta[2:])) for m in range(12)}}
    return FitOut(fc, params, comps)


def _design_fourier(t: np.ndarray, start_idx: int, K: int = 2) -> np.ndarray:
    cols = [np.ones(len(t)), t]
    ang = 2 * np.pi * np.array([_month_of(start_idx, int(x)) for x in t]) / SEASON
    for k in range(1, K + 1):
        cols += [np.sin(k * ang), np.cos(k * ang)]
    return np.column_stack(cols)


def fit_reg_fourier(y, h, s):
    n = len(y)
    t = np.arange(n, dtype=float)
    beta, *_ = np.linalg.lstsq(_design_fourier(t, s), y, rcond=None)
    tf = np.arange(n, n + h, dtype=float)
    Xf = _design_fourier(tf, s)
    fc = Xf @ beta
    comps = [{"Average level (intercept)": float(beta[0]), "Linear trend": float(beta[1] * tf[k]),
              "Seasonal (Fourier K=2)": float(Xf[k, 2:] @ beta[2:])} for k in range(h)]
    return FitOut(fc, {"intercept": float(beta[0]), "trend_kwh_per_month": float(beta[1]),
                       "fourier_coefficients": [float(b) for b in beta[2:]]}, comps)


def fit_ar_lags(y, h, s):
    lags = (1, SEASON)
    n = len(y)
    rows = range(SEASON, n)
    X = np.array([[1.0] + [y[t - L] for L in lags] for t in rows])
    Y = np.array([y[t] for t in rows])
    beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
    hist = list(map(float, y))
    fc, comps = [], []
    for k in range(h):
        t = n + k
        l1, l12 = hist[t - 1], hist[t - SEASON]
        v = beta[0] + beta[1] * l1 + beta[2] * l12
        comps.append({"Intercept": float(beta[0]),
                      "Lag-1 effect" + (" (uses earlier forecast)" if k >= 1 else ""): float(beta[1] * l1),
                      "Lag-12 effect": float(beta[2] * l12)})
        fc.append(v)
        hist.append(float(v))
    return FitOut(np.array(fc), {"intercept": float(beta[0]), "phi_lag1": float(beta[1]), "phi_lag12": float(beta[2])}, comps)


def fit_arima111(y, h, s):
    return _sarimax((1, 1, 1), (0, 0, 0, 0), "n")(y, h, s)


# ============================================================================ candidates
@dataclass(frozen=True)
class Candidate:
    key: str
    name: str
    family: str
    min_train: int
    n_params: int
    fn: Callable[[np.ndarray, int, int], FitOut]
    needs_statsmodels: bool = False
    positive_only: bool = False
    description: str = ""


FAMILY_XAI = {
    "BASELINE": "Rule-based baseline (exact formula)",
    "EXPONENTIAL_SMOOTHING": "State-space component decomposition (level / trend / seasonal)",
    "THETA": "Theta decomposition (SES level / drift / seasonal index)",
    "ARIMA": "Differencing-anchor decomposition with ARMA correction",
    "REGRESSION": "Exact linear-model contributions (coefficient × feature)",
    "AUTOREGRESSIVE": "Exact lag-coefficient contributions (recursive)",
    "ENSEMBLE": "Ensemble contribution (component forecast × validation weight)",
    "TRANSFER": "Transfer decomposition (local deseasonalised level × Main seasonal index)",
}


def candidate_pool() -> list[Candidate]:
    return [
        Candidate("naive", "Naive (persistence)", "BASELINE", 2, 0, fit_naive, description="Next months equal the last observed month."),
        Candidate("mean", "Historical mean", "BASELINE", 2, 1, fit_mean, description="Average of all training months."),
        Candidate("snaive", "Seasonal Naive", "BASELINE", 13, 0, fit_seasonal_naive, description="Same calendar month in the last observed year."),
        Candidate("drift", "Drift", "BASELINE", 3, 1, fit_drift, description="Last value plus the average historical monthly change."),
        Candidate("ses", "Simple Exponential Smoothing", "EXPONENTIAL_SMOOTHING", 8, 2, _ets(None, False, None), True),
        Candidate("holt", "Holt linear trend", "EXPONENTIAL_SMOOTHING", 10, 4, _ets("add", False, None), True),
        Candidate("holt_damped", "Damped Holt", "EXPONENTIAL_SMOOTHING", 12, 5, _ets("add", True, None), True),
        Candidate("ets_ana", "ETS(A,N,A) seasonal level", "EXPONENTIAL_SMOOTHING", 24, 14, _ets(None, False, "add"), True),
        Candidate("hw_add", "Holt-Winters additive", "EXPONENTIAL_SMOOTHING", 24, 16, _ets("add", False, "add"), True),
        Candidate("hw_add_damped", "Holt-Winters additive, damped", "EXPONENTIAL_SMOOTHING", 24, 17, _ets("add", True, "add"), True),
        Candidate("hw_mul", "Holt-Winters multiplicative", "EXPONENTIAL_SMOOTHING", 24, 16, _ets("add", False, "mul"), True, positive_only=True),
        Candidate("theta", "Theta method", "THETA", 24, 2, fit_theta, True),
        Candidate("arima_111", "ARIMA(1,1,1)", "ARIMA", 18, 3, fit_arima111, True),
        Candidate("sarima_airline", "SARIMA(0,1,1)(0,1,1)12", "ARIMA", 36, 3, _sarimax((0, 1, 1), (0, 1, 1, 12), "n"), True),
        Candidate("sarima_110_011", "SARIMA(1,1,0)(0,1,1)12", "ARIMA", 36, 3, _sarimax((1, 1, 0), (0, 1, 1, 12), "n"), True),
        Candidate("sarima_100_011c", "SARIMA(1,0,0)(0,1,1)12 + constant", "ARIMA", 36, 4, _sarimax((1, 0, 0), (0, 1, 1, 12), "c"), True),
        Candidate("reg_trend_month", "Regression: trend + month effects", "REGRESSION", 36, 13, fit_reg_dummies),
        Candidate("reg_trend_fourier", "Regression: trend + Fourier seasonality", "REGRESSION", 24, 6, fit_reg_fourier),
        Candidate("ar_lag_1_12", "Autoregressive lags (1, 12)", "AUTOREGRESSIVE", 36, 3, fit_ar_lags),
    ]


NOT_IN_POOL = [
    {"key": "gbm_lags", "name": "Gradient-boosted trees on lag features", "family": "TREE_ML",
     "reason": f"Skipped: tree/ML models require ≥{TREE_MIN_SAMPLES} monthly training samples; KU history is far shorter, so they would overfit. SHAP is therefore not computed."},
    {"key": "random_forest_lags", "name": "Random forest on lag features", "family": "TREE_ML",
     "reason": f"Skipped: same data-sufficiency rule (≥{TREE_MIN_SAMPLES} samples)."},
    {"key": "neural", "name": "LSTM / neural forecasters", "family": "NEURAL",
     "reason": "Not in the candidate pool: far too data-hungry for a few dozen monthly observations."},
]


# ============================================================================ helpers
def band_of(h: int) -> tuple[int, int]:
    for lo, hi in HORIZON_BANDS:
        if lo <= h <= hi:
            return (lo, hi)
    return HORIZON_BANDS[-1]


def _metrics(pairs: list[tuple[float, float]]) -> dict[str, Any]:
    if not pairs:
        return {"n_pairs": 0, "mae": None, "rmse": None, "smape": None, "bias": None, "max_abs_error": None}
    a = np.array([p[0] for p in pairs])
    f = np.array([p[1] for p in pairs])
    e = a - f
    denom = np.abs(a) + np.abs(f)
    sm = np.where(denom > 0, 2 * np.abs(e) / np.where(denom > 0, denom, 1), 0.0)
    return {"n_pairs": len(pairs), "mae": float(np.mean(np.abs(e))), "rmse": float(np.sqrt(np.mean(e ** 2))),
            "smape": float(np.mean(sm) * 100), "bias": float(np.mean(e)), "max_abs_error": float(np.max(np.abs(e)))}


def _interval(p50: float, errs: list[float]) -> dict[str, Any] | None:
    """Symmetric split-conformal style interval: P50 ± the 80th percentile of |validation error|."""
    if len(errs) < MIN_ERRORS_FOR_INTERVAL:
        return None
    q = float(np.quantile(np.abs(np.array(errs)), INTERVAL_LEVEL))
    lo, hi = p50 - q, p50 + q
    return {"lo": max(0.0, lo), "hi": hi, "n_errors": len(errs), "clipped_at_zero": lo < 0, "half_width": q}


def _round(x, nd=3):
    return None if x is None else round(float(x), nd)


# ============================================================================ the lab
def environment() -> dict[str, str]:
    """Numerical library versions; part of the config hash so a vintage computed in a
    different environment is never silently reused."""
    out = {}
    for mod in ("numpy", "pandas", "scipy", "statsmodels"):
        try:
            out[mod] = __import__(mod).__version__
        except Exception:  # pragma: no cover
            out[mod] = "missing"
    return out


def config_hash() -> str:
    cfg = {"env": environment(), "v": LAB_VERSION, "season": SEASON, "min_train": MIN_TRAIN_FOR_LAB, "first_fold": FIRST_FOLD_MIN_TRAIN,
           "folds": MAX_FOLDS, "warmup": WARMUP_FOLDS, "max_h": MAX_H, "level": INTERVAL_LEVEL,
           "min_err": MIN_ERRORS_FOR_INTERVAL, "hyb": HYBRID_MAX_COMPONENTS, "bands": HORIZON_BANDS,
           "pool": [c.key for c in candidate_pool()]}
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:12]


def training_data_hash(train_months: list[str], train_values: list[float]) -> str:
    return hashlib.sha256(json.dumps([list(train_months), [round(float(v), 6) for v in train_values]]).encode()).hexdigest()[:16]


def forecast_run_id(train_months: list[str], train_values: list[float], *, campus: str, scope: str, data_version: str) -> str:
    """Deterministic id: same campus/scope/training data/config -> same run (idempotent caching)."""
    cutoff = train_months[-1] if train_months else None
    return str(uuid.uuid5(NAMESPACE, f"{campus}|{scope}|{cutoff}|{training_data_hash(train_months, train_values)}|{data_version}|{config_hash()}"))


def run_model_lab(train_months: list[str], train_values: list[float], *, campus: str, scope: str,
                  data_version: str, vintage_kind: str = "FIXED_ORIGIN", created_at: str | None = None,
                  pool: list[Candidate] | None = None) -> dict[str, Any]:
    """Run the Model Lab on TRAINING data only and return a JSON-serialisable run."""
    if len(train_months) != len(train_values):
        raise ValueError("months/values length mismatch")
    for a, b in zip(train_months, train_months[1:]):
        if month_index(b) != month_index(a) + 1:
            raise ValueError(f"training months must be contiguous ({a} -> {b})")
    y = np.asarray(train_values, dtype=float)
    n = len(y)
    cutoff = train_months[-1] if train_months else None
    pool = pool or candidate_pool()
    created_at = created_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    data_hash = training_data_hash(train_months, train_values)
    run_id = forecast_run_id(train_months, train_values, campus=campus, scope=scope, data_version=data_version)
    base = {
        "forecast_run_id": run_id, "lab_version": LAB_VERSION, "config_hash": config_hash(), "environment": environment(),
        "campus": campus, "scope": scope, "forecast_vintage": cutoff, "cutoff": cutoff,
        "vintage_kind": vintage_kind, "training_start": train_months[0] if train_months else None,
        "training_end": cutoff, "n_training_months": n, "data_source_version": data_version,
        "training_data_sha": data_hash, "created_at": created_at, "selection_objective": SELECTION_OBJECTIVE,
        "interval_method": f"Empirical {int(INTERVAL_LEVEL * 100)}% interval: P50 ± the {int(INTERVAL_LEVEL * 100)}th percentile of absolute rolling-origin validation errors in the same horizon band {HORIZON_BANDS}; lower bound clipped at 0 kWh.",
        "shap": {"computed": False, "reason": "No tree/ML model is trained (insufficient monthly samples), so SHAP values do not exist."},
    }
    if n < MIN_TRAIN_FOR_LAB:
        base.update({"status": "UNAVAILABLE",
                     "reason": f"Only {n} training months; the Model Lab requires ≥{MIN_TRAIN_FOR_LAB} contiguous months "
                               f"({FIRST_FOLD_MIN_TRAIN} for the first validation fold + {MIN_TRAIN_FOR_LAB - FIRST_FOLD_MIN_TRAIN} validation origins).",
                     "leaderboard": [], "forecast": [], "selected": None})
        return base
    start_idx = month_index(train_months[0])
    V = min(MAX_FOLDS, n - FIRST_FOLD_MIN_TRAIN)
    origins = [n - V + k for k in range(V)]
    first_train = origins[0]
    validation = {"method": "Rolling-origin (expanding window) cross-validation on training data only",
                  "n_folds": V, "warmup_folds": WARMUP_FOLDS, "scoring_folds": V - WARMUP_FOLDS,
                  "origins": [train_months[o - 1] for o in origins], "max_horizon": MAX_H,
                  "first_fold_training_months": first_train,
                  "scoring_origins": [train_months[o - 1] for o in origins[WARMUP_FOLDS:]]}

    results: dict[str, dict[str, Any]] = {}
    fold_fc: dict[str, list[np.ndarray | None]] = {}
    for c in pool:
        r = {"key": c.key, "name": c.name, "family": c.family, "n_params": c.n_params,
             "min_train": c.min_train, "explanation_method": FAMILY_XAI[c.family], "description": c.description}
        if c.needs_statsmodels and not HAVE_STATSMODELS:
            r.update(status="SKIPPED", reason="statsmodels is not installed in this environment.")
        elif c.min_train > first_train:
            r.update(status="SKIPPED", reason=f"Insufficient history: needs ≥{c.min_train} training months in every validation fold; the earliest fold has {first_train}.")
        elif c.positive_only and float(np.min(y)) <= 0:
            r.update(status="SKIPPED", reason="Multiplicative seasonality requires strictly positive monthly energy.")
        else:
            fcs, fails, warn_folds = [], [], 0
            for k, o in enumerate(origins):
                h = min(MAX_H, n - o)
                try:
                    out = c.fn(y[:o], h, start_idx)
                    p = np.asarray(out.p50, dtype=float)
                    if p.shape != (h,) or not np.all(np.isfinite(p)):
                        raise ValueError("non-finite or mis-shaped forecast")
                    fcs.append(np.maximum(p, 0.0))
                    if out.warnings:
                        warn_folds += 1
                except Exception as exc:  # noqa: BLE001 - failures are recorded, never fatal
                    fcs.append(None)
                    fails.append({"origin": train_months[o - 1], "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
            fold_fc[c.key] = fcs
            r.update(status="EVALUATED", failures=fails, convergence_warning_folds=warn_folds)
            if fails:
                r.update(eligible=False, reason=f"Failed in {len(fails)}/{V} validation folds.")
            elif warn_folds > V / 2:
                r.update(eligible=False, reason=f"Optimizer convergence warnings in {warn_folds}/{V} folds (unstable).")
            else:
                r.update(eligible=True, reason=None)
        results[c.key] = r

    def pairs_for(fcs, folds):
        out = []
        for k in folds:
            f = fcs[k]
            if f is None:
                continue
            o = origins[k]
            for j in range(len(f)):
                out.append((float(y[o + j]), float(f[j]), k, j + 1))
        return out

    scoring = list(range(WARMUP_FOLDS, V))
    evaluated = [k for k, r in results.items() if r["status"] == "EVALUATED"]

    # --- hybrid: per scoring fold, components + weights from PRIOR folds only
    hybrid_fc: list[np.ndarray | None] = [None] * V
    hybrid_trace = []
    for k in scoring:
        prior = list(range(0, k))
        ranked = []
        for key in evaluated:
            if not results[key].get("eligible"):
                continue
            pr = pairs_for(fold_fc[key], prior)
            if not pr or any(fold_fc[key][i] is None for i in prior + [k]):
                continue
            ranked.append((_metrics([(a, f) for a, f, *_ in pr])["mae"], key))
        ranked.sort()
        chosen, fams = [], set()
        for mae, key in ranked:
            fam = results[key]["family"]
            if fam in fams:
                continue
            chosen.append((key, mae))
            fams.add(fam)
            if len(chosen) == HYBRID_MAX_COMPONENTS:
                break
        if len(chosen) >= 2:
            inv = np.array([1.0 / max(m, 1e-9) for _, m in chosen])
            w = inv / inv.sum()
            hybrid_fc[k] = sum(wi * fold_fc[key][k] for wi, (key, _) in zip(w, chosen))
            hybrid_trace.append({"origin": train_months[origins[k] - 1],
                                 "components": [{"key": key, "weight": float(wi), "prior_mae": float(m)} for wi, (key, m) in zip(w, chosen)]})
    fold_fc["hybrid"] = hybrid_fc
    results["hybrid"] = {"key": "hybrid", "name": "Hybrid Ensemble", "family": "ENSEMBLE", "n_params": None,
                         "min_train": FIRST_FOLD_MIN_TRAIN, "explanation_method": FAMILY_XAI["ENSEMBLE"],
                         "description": f"Inverse-MAE weighted average of up to {HYBRID_MAX_COMPONENTS} best validated models from different families; components and weights chosen from earlier folds only.",
                         "status": "EVALUATED", "failures": [], "convergence_warning_folds": 0,
                         "eligible": all(hybrid_fc[k] is not None for k in scoring) and bool(scoring),
                         "reason": None if all(hybrid_fc[k] is not None for k in scoring) else "Fewer than two eligible component models.",
                         "fold_trace": hybrid_trace}

    # --- metrics on the common scoring folds + sequential interval coverage
    for key, r in results.items():
        if r["status"] != "EVALUATED":
            continue
        fcs = fold_fc[key]
        sp = pairs_for(fcs, scoring)
        r["validation"] = {k: _round(v) if isinstance(v, float) else v for k, v in _metrics([(a, f) for a, f, *_ in sp]).items()}
        fold_maes = [_metrics([(a, f) for a, f, *_ in pairs_for(fcs, [k])])["mae"] for k in scoring if fcs[k] is not None]
        r["validation"]["fold_mae_cv"] = _round(float(np.std(fold_maes) / np.mean(fold_maes))) if fold_maes and np.mean(fold_maes) > 0 else None
        # sequential coverage: interval for fold k from errors of folds < k only
        cov_hits, widths = [], []
        for k in scoring:
            if fcs[k] is None:
                continue
            prior_pairs = pairs_for(fcs, list(range(0, k)))
            for j in range(len(fcs[k])):
                hb = band_of(j + 1)
                errs = [a - f for a, f, _, hh in prior_pairs if band_of(hh) == hb]
                iv = _interval(float(fcs[k][j]), errs)
                if iv is None:
                    continue
                act = float(y[origins[k] + j])
                cov_hits.append(iv["lo"] <= act <= iv["hi"])
                widths.append(iv["hi"] - iv["lo"])
        r["validation"]["interval_coverage"] = _round(float(np.mean(cov_hits))) if cov_hits else None
        r["validation"]["interval_mean_width"] = _round(float(np.mean(widths))) if widths else None
        r["validation"]["n_intervals"] = len(cov_hits)
        r["_all_errors"] = [(a - f, hh) for a, f, _, hh in pairs_for(fcs, list(range(V)))]

    # --- ranking (deterministic)
    eligible = [r for r in results.values() if r.get("eligible") and r.get("validation", {}).get("mae") is not None]
    eligible.sort(key=lambda r: (r["validation"]["mae"], r["validation"]["rmse"], r["n_params"] if r["n_params"] is not None else 99, r["key"]))
    singles = [r for r in eligible if r["key"] != "hybrid"]
    hybrid = results["hybrid"]
    best_single = singles[0] if singles else None
    hybrid_wins = bool(best_single and hybrid.get("eligible") and hybrid["validation"]["mae"] is not None
                       and hybrid["validation"]["mae"] < best_single["validation"]["mae"])
    selected = hybrid if hybrid_wins else best_single
    for i, r in enumerate(eligible, start=1):
        r["rank"] = i
    rest = [r for r in results.values() if r not in eligible]
    rest.sort(key=lambda r: (0 if r["status"] == "EVALUATED" else 1, r["key"]))
    for r in rest:
        r["rank"] = None
    for r in results.values():
        r["selected"] = selected is not None and r["key"] == selected["key"]

    if selected is None:
        base.update({"status": "NO_ELIGIBLE_MODEL", "reason": "Every candidate was skipped or failed validation.",
                     "validation_design": validation, "leaderboard": _leaderboard(eligible + rest), "forecast": [], "selected": None})
        return base

    # --- final fits on the full training window (all eligible models, for manual compare)
    H = MAX_H
    finals: dict[str, FitOut] = {}
    for c in pool:
        r = results[c.key]
        if not r.get("eligible"):
            continue
        try:
            out = c.fn(y, H, start_idx)
            if not np.all(np.isfinite(out.p50)):
                raise ValueError("non-finite final forecast")
            finals[c.key] = out
        except Exception as exc:  # noqa: BLE001
            r.update(eligible=False, final_fit_error=f"{type(exc).__name__}: {str(exc)[:160]}")
    # final hybrid: components/weights from ALL validation folds (training data only)
    comp_rank = sorted(((results[k]["validation"]["mae"], k) for k in finals if k in results and results[k].get("validation")), key=lambda x: (x[0], x[1]))
    h_chosen, fams = [], set()
    for mae, key in comp_rank:
        fam = results[key]["family"]
        if fam in fams:
            continue
        h_chosen.append((key, mae))
        fams.add(fam)
        if len(h_chosen) == HYBRID_MAX_COMPONENTS:
            break
    hybrid_weights = []
    if len(h_chosen) >= 2:
        inv = np.array([1.0 / max(m, 1e-9) for _, m in h_chosen])
        w = inv / inv.sum()
        hp = sum(wi * np.maximum(finals[k].p50, 0.0) for wi, (k, _) in zip(w, h_chosen))
        hcomps = [{results[k]["name"]: float(wi * max(finals[k].p50[j], 0.0)) for wi, (k, _) in zip(w, h_chosen)} for j in range(H)]
        finals["hybrid"] = FitOut(hp, {"weights": {k: float(wi) for wi, (k, _) in zip(w, h_chosen)}}, hcomps)
        hybrid_weights = [{"key": k, "name": results[k]["name"], "weight": float(wi), "validation_mae": float(m)} for wi, (k, m) in zip(w, h_chosen)]
    results["hybrid"]["final_weights"] = hybrid_weights

    def forecast_rows(key: str) -> list[dict[str, Any]]:
        out = finals[key]
        errs = results[key]["_all_errors"]
        rows = []
        for j in range(H):
            h = j + 1
            target = add_months(cutoff, h)
            p50 = max(0.0, float(out.p50[j]))
            iv = _interval(p50, [e for e, hh in errs if band_of(hh) == band_of(h)])
            rows.append({"target_month": target, "target_label": month_label(target), "horizon_months": h,
                         "p50_kwh": round(p50, 3), "interval_lo_kwh": _round(iv["lo"]) if iv else None,
                         "interval_hi_kwh": _round(iv["hi"]) if iv else None,
                         "interval_level": INTERVAL_LEVEL if iv else None,
                         "interval_n_errors": iv["n_errors"] if iv else 0,
                         "interval_clipped_at_zero": iv["clipped_at_zero"] if iv else False,
                         "interval_status": "AVAILABLE" if iv else f"UNAVAILABLE (<{MIN_ERRORS_FOR_INTERVAL} validation errors in band)"})
        return rows

    sel_key = selected["key"]
    if sel_key not in finals:  # selected model failed its final fit -> fall back to next eligible single
        alt = next((r for r in singles if r["key"] in finals), None)
        if alt is None:
            base.update({"status": "NO_ELIGIBLE_MODEL", "reason": "Selected model failed final fit and no alternative exists.",
                         "validation_design": validation, "leaderboard": _leaderboard(eligible + rest), "forecast": [], "selected": None})
            return base
        for r in results.values():
            r["selected"] = r["key"] == alt["key"]
        selected, sel_key = alt, alt["key"]
    sel_rows = forecast_rows(sel_key)
    sel_out = finals[sel_key]
    for j, row in enumerate(sel_rows):
        row["components"] = [{"name": k, "kwh": round(v, 3)} for k, v in (sel_out.components[j] if sel_out.components else {}).items()]
    alternatives = {k: forecast_rows(k) for k in finals if k != sel_key}
    leaderboard = _leaderboard(eligible + rest)
    reason = _selection_reason(selected, best_single, hybrid, hybrid_wins, singles, results, validation)
    base.update({
        "status": "OK",
        "validation_design": validation,
        "candidates_considered": len(pool) + 1,
        "candidates_evaluated": sum(1 for r in results.values() if r["status"] == "EVALUATED"),
        "candidates_skipped": [{"key": r["key"], "name": r["name"], "reason": r["reason"]} for r in results.values() if r["status"] == "SKIPPED"] + NOT_IN_POOL,
        "candidates_failed": [{"key": r["key"], "name": r["name"], "reason": r.get("reason") or r.get("final_fit_error")} for r in results.values() if r["status"] == "EVALUATED" and not r.get("eligible")],
        "leaderboard": leaderboard,
        "selected": {"key": sel_key, "name": selected["name"], "family": selected["family"],
                     "explanation_method": selected["explanation_method"], "params": _jsonable(sel_out.params),
                     "validation": selected["validation"], "why_selected": reason,
                     "hybrid_won_validation": hybrid_wins},
        "hybrid": {"evaluated": bool(results["hybrid"].get("eligible")), "won": hybrid_wins,
                   "validation": results["hybrid"].get("validation"), "final_weights": hybrid_weights,
                   "fold_trace": results["hybrid"].get("fold_trace", [])},
        "forecast": sel_rows,
        "selected_validation_errors": {f"{lo}-{hi}": [round(e, 3) for e, hh in results[sel_key]["_all_errors"] if band_of(hh) == (lo, hi)]
                                       for lo, hi in HORIZON_BANDS},
        "alternatives": alternatives,
        "model_params": {k: _jsonable(v.params) for k, v in finals.items()},
        "model_components": {k: [[{"name": n_, "kwh": round(x, 3)} for n_, x in (v.components[j] if v.components else {}).items()] for j in range(H)] for k, v in finals.items()},
    })
    return base


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.floating, float)):
        v = float(o)
        return None if math.isnan(v) or math.isinf(v) else round(v, 6)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o


def _leaderboard(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        d = {k: v for k, v in r.items() if not k.startswith("_") and k not in {"fold_trace"}}
        out.append(_jsonable(d))
    return out


def _pct(a: float, b: float) -> float:
    return (a - b) / b * 100 if b else float("nan")


def _selection_reason(selected, best_single, hybrid, hybrid_wins, singles, results, validation) -> dict[str, Any]:
    v = selected["validation"]
    bullets = [f"Lowest rolling-origin validation MAE: {v['mae']:,.0f} kWh over {v['n_pairs']} forecast–actual pairs "
               f"({validation['scoring_folds']} scoring origins, horizons 1–{validation['max_horizon']} months)."]
    others = [r for r in singles if r["key"] != selected["key"]]
    runner = others[0] if others else None
    if runner:
        bullets.append(f"Runner-up {runner['name']}: MAE {runner['validation']['mae']:,.0f} kWh "
                       f"({_pct(runner['validation']['mae'], v['mae']):+.1f}% vs selected).")
    base = results.get("snaive") if results.get("snaive", {}).get("validation") else results.get("naive")
    if base and base.get("validation") and base["validation"].get("mae") and base["key"] != selected["key"]:
        skill = 1 - v["mae"] / base["validation"]["mae"]
        bullets.append(f"{'Improves on' if skill > 0 else 'Does not improve on'} the {base['name']} baseline "
                       f"(MAE skill {skill:+.0%}).")
    if v.get("interval_coverage") is not None:
        bullets.append(f"Empirical 80% interval covered {v['interval_coverage']:.0%} of {v['n_intervals']} validation outcomes "
                       f"(intervals calibrated on earlier folds only).")
    if v.get("fold_mae_cv") is not None:
        bullets.append(f"Fold-to-fold MAE variation: {v['fold_mae_cv']:.2f} (coefficient of variation; lower = more stable).")
    hv = hybrid.get("validation") or {}
    if hybrid_wins:
        bullets.append(f"Hybrid Ensemble reduced validation MAE vs the best single model {best_single['name']} "
                       f"({hv['mae']:,.0f} vs {best_single['validation']['mae']:,.0f} kWh, {_pct(hv['mae'], best_single['validation']['mae']):+.1f}%).")
    elif hv.get("mae") is not None:
        bullets.append(f"Hybrid Ensemble validation MAE {hv['mae']:,.0f} kWh vs {v['mae']:,.0f} kWh: the hybrid did not improve validation performance, so it was not selected.")
    else:
        bullets.append("Hybrid Ensemble could not be evaluated (fewer than two eligible component models).")
    summary = (f"{selected['name']} was selected because it had the lowest rolling-origin validation MAE"
               + (" and beat every single model" if hybrid_wins else "")
               + (f"; it {'improves on' if base and base.get('validation') and v['mae'] < base['validation']['mae'] else 'does not beat'} the {base['name']} baseline" if base and base.get("validation") and base["key"] != selected["key"] else "")
               + ".")
    return {"summary": summary, "evidence": bullets, "objective": SELECTION_OBJECTIVE}


# ============================================================================ XAI
def explain_forecast(run: dict[str, Any], target_month: str, model_key: str | None = None) -> dict[str, Any]:
    """Model-appropriate explanation of the P50 for one target month."""
    if run.get("status") != "OK":
        return {"available": False, "reason": run.get("reason", "No forecast run.")}
    key = model_key or run["selected"]["key"]
    rows = run["forecast"] if key == run["selected"]["key"] else run["alternatives"].get(key)
    if rows is None:
        return {"available": False, "reason": f"Model {key} has no final forecast in this run."}
    row = next((r for r in rows if r["target_month"] == target_month), None)
    if row is None:
        return {"available": False, "reason": f"{target_month} is not within the 1–{MAX_H} month horizon of vintage {run['cutoff']}."}
    j = row["horizon_months"] - 1
    comps = run["model_components"].get(key, [[]] * MAX_H)[j]
    lb = {r["key"]: r for r in run["leaderboard"]}
    fam = lb[key]["family"] if key in lb else "ENSEMBLE"
    total = sum(c["kwh"] for c in comps)
    exp = {
        "available": True, "model_key": key, "model_name": lb.get(key, {}).get("name", "Hybrid Ensemble"),
        "family": fam, "explanation_method": FAMILY_XAI[fam], "shap": False,
        "shap_note": run["shap"]["reason"], "target_month": target_month, "horizon_months": row["horizon_months"],
        "p50_kwh": row["p50_kwh"], "interval_lo_kwh": row["interval_lo_kwh"], "interval_hi_kwh": row["interval_hi_kwh"],
        "components": comps, "components_sum_kwh": round(total, 3),
        "components_exact": abs(total - row["p50_kwh"]) < max(0.5, 1e-6 * abs(row["p50_kwh"])),
        "params": run["model_params"].get(key, {}), "notes": [],
    }
    if not exp["components_exact"]:
        exp["notes"].append("Components sum differs from P50 because the forecast was clipped at 0 kWh.")
    if fam == "ENSEMBLE":
        exp["weights"] = run["hybrid"]["final_weights"]
        exp["component_forecasts"] = [{"name": w["name"], "weight": w["weight"],
                                       "p50_kwh": next(r["p50_kwh"] for r in (run["forecast"] if w["key"] == run["selected"]["key"] else run["alternatives"][w["key"]]) if r["target_month"] == target_month)}
                                      for w in run["hybrid"]["final_weights"]]
    if fam == "ARIMA":
        exp["notes"].append("ARIMA/SARIMA are not additive component models: the anchor terms are exact identities of the differencing, and the remaining ARMA correction is computed as P50 minus the anchors.")
    if fam == "AUTOREGRESSIVE" and row["horizon_months"] > 1:
        exp["notes"].append("Beyond one month the lag-1 input is the model's own earlier forecast (recursive forecasting).")
    return exp


def _component_groups(comps: list[dict[str, Any]]) -> dict[str, float]:
    g: dict[str, float] = {}
    for c in comps:
        n = c["name"].lower()
        if "season" in n or "month effect" in n or "same month" in n or "same calendar" in n or "lag-12" in n:
            k = "seasonal"
        elif "trend" in n or "drift" in n or "change" in n:
            k = "trend"
        elif "level" in n or "last observed" in n or "mean" in n or "intercept" in n or "lag-1" in n:
            k = "level"
        else:
            k = "other"
        g[k] = g.get(k, 0.0) + c["kwh"]
    return g


def explain_change(prev: dict[str, Any], cur: dict[str, Any], target_month: str,
                   revealed: dict[str, float]) -> dict[str, Any]:
    """Why did the forecast for ``target_month`` change between two REAL vintages?"""
    if prev.get("status") != "OK" or cur.get("status") != "OK":
        return {"available": False, "reason": "Both vintages must have completed forecast runs."}
    pr = next((r for r in prev["forecast"] if r["target_month"] == target_month), None)
    cr = next((r for r in cur["forecast"] if r["target_month"] == target_month), None)
    if pr is None or cr is None:
        return {"available": False, "reason": f"{target_month} is not forecast by both vintages ({prev['cutoff']}, {cur['cutoff']})."}
    d = cr["p50_kwh"] - pr["p50_kwh"]
    out: dict[str, Any] = {
        "available": True, "target_month": target_month,
        "previous_vintage": prev["forecast_vintage"], "current_vintage": cur["forecast_vintage"],
        "previous_run_id": prev["forecast_run_id"], "current_run_id": cur["forecast_run_id"],
        "previous_p50_kwh": pr["p50_kwh"], "current_p50_kwh": cr["p50_kwh"], "change_kwh": round(d, 3),
        "change_pct": round(d / pr["p50_kwh"] * 100, 2) if pr["p50_kwh"] else None,
        "previous_model": prev["selected"]["name"], "current_model": cur["selected"]["name"],
        "model_changed": prev["selected"]["key"] != cur["selected"]["key"], "evidence": [],
    }
    # newly revealed months between the vintages, vs what the previous vintage expected
    new_months = [m for m in sorted(revealed) if month_index(prev["cutoff"]) < month_index(m) <= month_index(cur["cutoff"])]
    surprises = []
    for m in new_months:
        exp_row = next((r for r in prev["forecast"] if r["target_month"] == m), None)
        if exp_row:
            s = revealed[m] - exp_row["p50_kwh"]
            surprises.append({"month": m, "actual_kwh": revealed[m], "previous_forecast_kwh": exp_row["p50_kwh"], "surprise_kwh": round(s, 3),
                              "outside_interval": (exp_row["interval_lo_kwh"] is not None and not (exp_row["interval_lo_kwh"] <= revealed[m] <= exp_row["interval_hi_kwh"]))})
    out["newly_revealed"] = surprises
    for s in surprises:
        direction = "above" if s["surprise_kwh"] > 0 else "below"
        out["evidence"].append(f"{month_label(s['month'])} actual {s['actual_kwh']:,.0f} kWh was {abs(s['surprise_kwh']):,.0f} kWh {direction} the previous vintage's forecast"
                               + (" (outside its 80% interval)." if s["outside_interval"] else "."))
    prev_rank = {r["key"]: r.get("rank") for r in prev["leaderboard"]}
    cur_rank = {r["key"]: r.get("rank") for r in cur["leaderboard"]}
    if out["model_changed"]:
        out["evidence"].append(f"Selected model changed: {prev['selected']['name']} → {cur['selected']['name']} "
                               f"(re-run rolling validation now ranks {cur['selected']['name']} #1; it was #{prev_rank.get(cur['selected']['key']) or '—'}).")
    else:
        out["evidence"].append(f"{cur['selected']['name']} remained selected after re-validation.")
    if cur["selected"]["key"] == "hybrid" and prev["selected"]["key"] == "hybrid":
        pw = {w["key"]: w["weight"] for w in prev["hybrid"]["final_weights"]}
        cw = {w["key"]: w["weight"] for w in cur["hybrid"]["final_weights"]}
        changes = [f"{k}: {pw.get(k, 0):.0%} → {cw.get(k, 0):.0%}" for k in sorted(set(pw) | set(cw)) if abs(pw.get(k, 0) - cw.get(k, 0)) >= 0.01]
        if changes:
            out["evidence"].append("Ensemble weights changed (" + "; ".join(changes) + ").")
        out["weight_changes"] = {"previous": pw, "current": cw}
    comp_delta = None
    if not out["model_changed"]:
        gp, gc = _component_groups(pr.get("components", [])), _component_groups(cr.get("components", []))
        comp_delta = {k: round(gc.get(k, 0.0) - gp.get(k, 0.0), 3) for k in sorted(set(gp) | set(gc))}
        out["component_change_kwh"] = comp_delta
        if comp_delta:
            k = max(comp_delta, key=lambda x: abs(comp_delta[x]))
            if abs(comp_delta[k]) >= 0.5:
                out["evidence"].append(f"Largest component change: {k} {comp_delta[k]:+,.0f} kWh.")
    if pr["interval_lo_kwh"] is not None and cr["interval_lo_kwh"] is not None:
        wp, wc = pr["interval_hi_kwh"] - pr["interval_lo_kwh"], cr["interval_hi_kwh"] - cr["interval_lo_kwh"]
        out["interval_width_change_kwh"] = round(wc - wp, 3)
        out["evidence"].append(f"Uncertainty {'widened' if wc > wp else 'narrowed'}: 80% interval width {wp:,.0f} → {wc:,.0f} kWh.")
    # main reason
    if out["model_changed"]:
        main = f"Model changed: {prev['selected']['name']} → {cur['selected']['name']} after re-validation with the new month."
    elif surprises and abs(surprises[-1]["surprise_kwh"]) > 0:
        s = surprises[-1]
        main = (f"{month_label(s['month'])} demand was {'above' if s['surprise_kwh'] > 0 else 'below'} the previous expectation "
                f"by {abs(s['surprise_kwh']):,.0f} kWh; the re-fitted {cur['selected']['name']} updated its "
                + (max(comp_delta, key=lambda x: abs(comp_delta[x])) + " estimate." if comp_delta else "estimates."))
    else:
        main = "Forecast re-estimated on one additional month of history."
    out["main_reason"] = main
    out["explanation_method"] = "Comparison of two stored forecast vintages (no counterfactual simulation)."
    return out


# ============================================================================ replay views
def fixed_origin_view(months: list[str], values: list[float], run: dict[str, Any], revealed_count: int) -> dict[str, Any]:
    """History <= cutoff, the FROZEN forecast, and only the first ``revealed_count`` hold-out actuals."""
    cutoff = run["cutoff"]
    ci = month_index(cutoff)
    hist = [{"month": m, "kwh": v} for m, v in zip(months, values) if month_index(m) <= ci]
    future = [(m, v) for m, v in zip(months, values) if month_index(m) > ci]
    max_reveal = min(len(future), MAX_H)
    rc = max(0, min(revealed_count, max_reveal))
    revealed = [{"month": m, "kwh": v} for m, v in future[:rc]]
    pairs = []
    for r in revealed:
        f = next((x for x in run.get("forecast", []) if x["target_month"] == r["month"]), None)
        if f:
            e = r["kwh"] - f["p50_kwh"]
            pairs.append({"target_month": r["month"], "forecast_p50_kwh": f["p50_kwh"], "actual_kwh": r["kwh"],
                          "error_kwh": round(e, 3), "abs_error_kwh": round(abs(e), 3), "horizon_months": f["horizon_months"],
                          "inside_interval": (f["interval_lo_kwh"] <= r["kwh"] <= f["interval_hi_kwh"]) if f["interval_lo_kwh"] is not None else None})
    m = _metrics([(p["actual_kwh"], p["forecast_p50_kwh"]) for p in pairs])
    show = len(pairs) >= 6
    cov = [p["inside_interval"] for p in pairs if p["inside_interval"] is not None]
    return {"cutoff": cutoff, "revealed_count": rc, "max_reveal": max_reveal,
            "next_hidden_month": future[rc][0] if rc < max_reveal else None,
            "history": hist, "revealed_actuals": revealed, "forecast": run.get("forecast", []),
            "forecast_run_id": run["forecast_run_id"], "pairs": pairs,
            "metrics": {**{k: (_round(v) if isinstance(v, float) else v) for k, v in m.items()},
                        "interval_coverage": _round(float(np.mean(cov))) if cov and show else None,
                        "shown": show, "note": None if show else f"Aggregate metrics shown from 6 revealed months (currently {len(pairs)})."}}

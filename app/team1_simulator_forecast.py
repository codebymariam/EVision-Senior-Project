"""Incremental Team 1 simulator forecaster.

This is a small, restartable inference adapter based on the supplied SDP II
Task 5 direct-quantile feature contract. It intentionally does not rerun the
four-policy benchmark on dashboard refreshes. The fixed-clock batch run used
30 HGB iterations and depth 3; the online adapter keeps those smoke settings
visible in its model version until Team 1 provides a production artifact.
"""

from __future__ import annotations

import math
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor


HORIZONS = (1, 6, 24)
QUANTILES = (0.1, 0.5, 0.9)
HOUR = pd.Timedelta(hours=1)
CALIBRATION_DAYS = 14
CALIBRATION_ALPHA = 0.2
MINIMUM_TRAIN_ROWS = 168
MINIMUM_CALIBRATION_ROWS = 100
DEFAULT_RETRAIN_EVERY_HOURS = 24
PROFILE_TIMEZONE = "Asia/Dubai"
EMISSIONS_FACTOR_KG_PER_KWH = 0.243
EMISSIONS_FACTOR_YEAR = 2024
MODEL_NAME = "Team 1 SDP II direct quantile CQR"
MODEL_VERSION = "1.0.0-smoke-adapter"
CALIBRATION_METHOD = "Widening-only conformalized quantile regression; nominal 80%, coverage not guaranteed under drift"

LAGS = (1, 2, 3, 6, 12, 24, 36, 48, 72, 168)
ROLL_WINDOWS = (3, 6, 12, 24, 48, 168)
STD_WINDOWS = (6, 24, 48, 168)


class ForecastReadinessError(ValueError):
    """Raised when current data cannot support a fresh forecast."""


def _aware_timestamp(value, label: str) -> pd.Timestamp:
    try:
        stamp = pd.Timestamp(value)
    except Exception as exc:
        raise ValueError(f"{label} must be an ISO timestamp with an explicit UTC offset") from exc
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError(f"{label} must be an ISO timestamp with an explicit UTC offset")
    if any((stamp.minute, stamp.second, stamp.microsecond, stamp.nanosecond)):
        raise ValueError(f"{label} must be aligned to a completed-hour boundary")
    return stamp.tz_convert(PROFILE_TIMEZONE)


def prepare_hourly_series(records: Iterable[Mapping]):
    """Validate an offset-aware kWh-per-completed-hour feed without zero filling."""
    parsed = []
    seen = set()
    for row in records:
        stamp = _aware_timestamp(row.get("timestamp_hour"), "timestamp_hour")
        energy = float(row.get("energy_kwh"))
        if not math.isfinite(energy) or energy < 0:
            raise ValueError("energy_kwh must be finite and nonnegative")
        key = stamp.tz_convert("UTC").value
        if key in seen:
            raise ValueError(f"Duplicate completed-hour timestamp: {stamp.isoformat()}")
        seen.add(key)
        parsed.append((stamp, energy))
    if not parsed:
        raise ForecastReadinessError("No completed simulated hours are available")
    parsed.sort(key=lambda item: item[0].value)
    index = pd.DatetimeIndex([item[0] for item in parsed])
    if len(index) < 2:
        raise ForecastReadinessError("At least two completed hours are required")
    raw = pd.Series([item[1] for item in parsed], index=index, dtype=float, name="energy_kwh")
    if raw.index.has_duplicates:
        raise ValueError("Duplicate completed-hour timestamps are not accepted")
    full_index = pd.date_range(raw.index[0], raw.index[-1], freq="h")
    raw = raw.reindex(full_index)
    # Only past inputs can be filled, and only across short gaps. Missing targets
    # remain missing and are never silently turned into zero.
    filled = raw.ffill(limit=3)
    if pd.isna(raw.iloc[-1]):
        raise ForecastReadinessError("The newest completed hour is missing; refusing a stale forecast")
    return raw, filled


def feature_frame(history: np.ndarray, origins: pd.DatetimeIndex, horizon: int) -> pd.DataFrame:
    """Build the direct-horizon features used by the supplied Task 5 adapter."""
    history = np.asarray(history, dtype=float)
    if history.ndim != 2 or history.shape[1] < 168 or len(origins) != len(history):
        raise ValueError("Feature history must have one 168-hour row per forecast origin")
    out = {f"lag_{lag}": history[:, -lag] for lag in LAGS}
    for window in ROLL_WINDOWS:
        values = history[:, -window:]
        out[f"roll_mean_{window}"] = values.mean(axis=1)
        out[f"roll_min_{window}"] = values.min(axis=1)
        out[f"roll_max_{window}"] = values.max(axis=1)
    for window in STD_WINDOWS:
        out[f"roll_std_{window}"] = history[:, -window:].std(axis=1, ddof=1)
    out["diff_1"] = history[:, -1] - history[:, -2]
    out["diff_24"] = history[:, -1] - history[:, -24]
    target_start = origins + horizon * HOUR - HOUR
    out.update(
        hour=target_start.hour,
        dayofweek=target_start.dayofweek,
        month=target_start.month,
        dayofyear=target_start.dayofyear,
        is_weekend=(target_start.dayofweek >= 5).astype(int),
    )
    for name, values, period in (
        ("hour", target_start.hour, 24),
        ("dow", target_start.dayofweek, 7),
        ("doy", target_start.dayofyear, 365),
    ):
        out[f"{name}_sin"] = np.sin(2 * np.pi * values / period)
        out[f"{name}_cos"] = np.cos(2 * np.pi * values / period)
    return pd.DataFrame(out, index=origins)


def _history_windows(raw: pd.Series, filled: pd.Series):
    if len(raw) < 168:
        raise ForecastReadinessError("At least 168 completed hours are needed for weekly lag features")
    windows = np.lib.stride_tricks.sliding_window_view(filled.to_numpy(), 168).copy()
    origins = filled.index[167:]
    valid = np.isfinite(windows).all(axis=1) & raw.reindex(origins).notna().to_numpy()
    return origins[valid], windows[valid]


def _quantiles(models, features: pd.DataFrame) -> np.ndarray:
    values = np.column_stack([model.predict(features) for model in models])
    return np.sort(np.maximum(0.0, values), axis=1)


def _cqr_radius(actual: np.ndarray, predicted: np.ndarray) -> float:
    scores = np.maximum(predicted[:, 0] - actual, actual - predicted[:, 2])
    if not len(scores):
        raise ForecastReadinessError("No matured calibration outcomes are available")
    rank = math.ceil((len(scores) + 1) * (1.0 - CALIBRATION_ALPHA))
    if rank > len(scores):
        raise ForecastReadinessError("Too few matured outcomes to calibrate an 80% interval")
    return float(max(0.0, np.sort(scores)[rank - 1]))


class Team1QuantileForecaster:
    """Cached direct quantile forecaster for the Alia synthetic simulator feed."""

    def __init__(self):
        self.models = {}
        self.radii_kwh = {}
        self.training_origin = None
        self.fitted_at = None
        self.model_run_id = None
        self.training_counts = {}
        self.calibration_counts = {}
        self.last_fit_targets = {}
        self.last_calibration_targets = {}

    def fit(self, records: Iterable[Mapping], issued_at: datetime | None = None):
        raw, filled = prepare_hourly_series(records)
        origins, histories = _history_windows(raw, filled)
        latest = raw.index[-1]
        if not len(origins) or origins[-1] != latest:
            raise ForecastReadinessError("The newest completed hour lacks 168 contiguous input hours")
        calibration_start = latest - pd.Timedelta(days=CALIBRATION_DAYS)
        fitted_models = {}
        radii = {}
        training_counts = {}
        calibration_counts = {}
        last_fit_targets = {}
        last_calibration_targets = {}

        for horizon in HORIZONS:
            targets = origins + horizon * HOUR
            actual = raw.reindex(targets).to_numpy(dtype=float)
            finite = np.isfinite(actual)
            train_mask = (targets < calibration_start) & finite
            calibration_mask = (origins >= calibration_start) & (targets <= latest) & finite
            if int(train_mask.sum()) < MINIMUM_TRAIN_ROWS:
                raise ForecastReadinessError(
                    f"Only {int(train_mask.sum())} training rows are available for {horizon}h; "
                    f"need at least {MINIMUM_TRAIN_ROWS}"
                )
            if int(calibration_mask.sum()) < MINIMUM_CALIBRATION_ROWS:
                raise ForecastReadinessError(
                    f"Only {int(calibration_mask.sum())} matured calibration rows are available "
                    f"for {horizon}h; need at least {MINIMUM_CALIBRATION_ROWS}"
                )
            features = feature_frame(histories, origins, horizon)
            trained = []
            for quantile in QUANTILES:
                estimator = HistGradientBoostingRegressor(
                    loss="quantile",
                    quantile=quantile,
                    max_depth=3,
                    max_iter=30,
                    learning_rate=0.05,
                    early_stopping=False,
                    random_state=42,
                )
                estimator.fit(features.loc[train_mask], actual[train_mask])
                trained.append(estimator)
            calibration_prediction = _quantiles(trained, features.loc[calibration_mask])
            radius = _cqr_radius(actual[calibration_mask], calibration_prediction)
            fitted_models[horizon] = trained
            radii[horizon] = radius
            training_counts[horizon] = int(train_mask.sum())
            calibration_counts[horizon] = int(calibration_mask.sum())
            last_fit_targets[horizon] = (targets[train_mask].max()).isoformat()
            last_calibration_targets[horizon] = targets[calibration_mask].max().isoformat()

        self.models = fitted_models
        self.radii_kwh = radii
        self.training_origin = latest.isoformat()
        self.fitted_at = (issued_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        self.model_run_id = "team1-" + uuid.uuid4().hex[:16]
        self.training_counts = training_counts
        self.calibration_counts = calibration_counts
        self.last_fit_targets = last_fit_targets
        self.last_calibration_targets = last_calibration_targets
        return self

    def age_hours(self, current_origin) -> float:
        if not self.training_origin:
            return float("inf")
        current = _aware_timestamp(current_origin, "current origin").tz_convert("UTC")
        trained = _aware_timestamp(self.training_origin, "training origin").tz_convert("UTC")
        return (current - trained).total_seconds() / 3600.0

    def should_retrain(self, current_origin, every_hours: int = DEFAULT_RETRAIN_EVERY_HOURS) -> bool:
        if not self.models or not self.training_origin:
            return True
        age = self.age_hours(current_origin)
        return age < 0 or age >= every_hours

    def predict(self, records: Iterable[Mapping], issued_at: datetime | None = None) -> dict:
        raw, filled = prepare_hourly_series(records)
        origins, histories = _history_windows(raw, filled)
        latest = raw.index[-1]
        if not len(origins) or origins[-1] != latest:
            raise ForecastReadinessError("The latest interval is missing required history; refusing a stale forecast")
        if set(self.models) != set(HORIZONS):
            raise ForecastReadinessError("No complete calibrated model is loaded for all three horizons")
        issue = issued_at or datetime.now(timezone.utc)
        if issue.tzinfo is None:
            raise ValueError("issued_at must include a timezone offset")
        issue_text = issue.astimezone(timezone.utc).isoformat()
        forecasts = []
        for horizon in HORIZONS:
            features = feature_frame(histories[-1:], origins[-1:], horizon)
            predicted = _quantiles(self.models[horizon], features)[0]
            lower = max(0.0, float(predicted[0]) - self.radii_kwh[horizon])
            upper = float(predicted[2]) + self.radii_kwh[horizon]
            forecasts.append({
                "origin": latest.isoformat(),
                "issued_at": issue_text,
                "target_hour_end": (latest + horizon * HOUR).isoformat(),
                "horizon_hours": horizon,
                "p10_kwh": float(predicted[0]),
                "p50_kwh": float(predicted[1]),
                "p90_kwh": float(predicted[2]),
                "interval80_lower_kwh": lower,
                "interval80_upper_kwh": upper,
                "model_name": MODEL_NAME,
                "model_version": MODEL_VERSION,
                "model_run_id": self.model_run_id,
                "calibration_method": CALIBRATION_METHOD,
                "training_origin": self.training_origin,
                "fitted_at": self.fitted_at,
                "training_rows": self.training_counts[horizon],
                "calibration_rows": self.calibration_counts[horizon],
                "last_fit_target": self.last_fit_targets[horizon],
                "last_calibration_target": self.last_calibration_targets[horizon],
                "data_mode": "SIMULATED",
                "data_kind": "SIMULATED_LOGGER_SERVICE",
                "data_source": "Hourly simulator; UTC completed-hour adapter; Asia/Dubai profile setting",
                "emissions_factor_kg_per_kwh": EMISSIONS_FACTOR_KG_PER_KWH,
                "emissions_factor_year": EMISSIONS_FACTOR_YEAR,
            })
        return {
            "origin": latest.isoformat(),
            "issued_at": issue_text,
            "model_run_id": self.model_run_id,
            "model_name": MODEL_NAME,
            "model_version": MODEL_VERSION,
            "forecasts": forecasts,
        }

    def save(self, path: str | Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        joblib.dump(self, temporary)
        os.replace(temporary, path)

    @classmethod
    def load(cls, path: str | Path):
        model = joblib.load(path)
        if not isinstance(model, cls):
            raise ValueError("Cached model has an unexpected type")
        return model

"""Timestamp-exact online forecast evaluation for the separate Team 1 stream."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Iterable, Mapping


def emissions_kg(energy_kwh: float, factor_kg_per_kwh: float) -> float:
    """Calculate a clearly scoped energy-times-factor emissions estimate."""
    energy = float(energy_kwh)
    factor = float(factor_kg_per_kwh)
    if not math.isfinite(energy) or energy < 0:
        raise ValueError("energy_kwh must be finite and nonnegative")
    if not math.isfinite(factor) or factor < 0:
        raise ValueError("factor_kg_per_kwh must be finite and nonnegative")
    return energy * factor


def _utc(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Evaluation timestamps must include explicit UTC offsets")
    return value.astimezone(timezone.utc)


def evaluate_aligned_simulator_forecasts(
    forecasts: Iterable[Mapping],
    readings: Iterable[Mapping],
) -> dict:
    """Join only exact target instants with readings received after issuance."""
    actual_by_time = {}
    for reading in readings:
        stamp = _utc(reading.get("timestamp_hour"))
        if stamp is None:
            continue
        actual_by_time[stamp] = reading

    by_horizon = {1: [], 6: [], 24: []}
    for forecast in forecasts:
        horizon = int(forecast["horizon_hours"])
        if horizon not in by_horizon:
            continue
        target = _utc(forecast.get("target_hour_end"))
        issued = _utc(forecast.get("issued_at"))
        actual = actual_by_time.get(target)
        if actual is None or issued is None:
            continue
        available = _utc(actual.get("received_at"))
        if available is None or available < issued:
            continue
        y = float(actual["energy_kwh"])
        p50 = float(forecast["p50_kwh"])
        if not all(math.isfinite(value) for value in (y, p50)):
            continue
        by_horizon[horizon].append((forecast, actual, y, p50))

    result = {}
    for horizon, pairs in by_horizon.items():
        if not pairs:
            result[str(horizon)] = {
                "n_aligned_forecasts": 0,
                "mae_kwh": None,
                "rmse_kwh": None,
                "smape_percent": None,
                "current_error_kwh": None,
                "interval80_hit_rate": None,
            }
            continue
        errors = [actual - predicted for _, _, actual, predicted in pairs]
        smape = []
        interval_hits = []
        for forecast, _, actual, predicted in pairs:
            denominator = abs(actual) + abs(predicted)
            smape.append(200 * abs(actual - predicted) / denominator if denominator else 0.0)
            low = float(forecast["interval80_lower_kwh"])
            high = float(forecast["interval80_upper_kwh"])
            interval_hits.append(low <= actual <= high)
        current = max(pairs, key=lambda item: _utc(item[0]["issued_at"]))
        result[str(horizon)] = {
            "n_aligned_forecasts": len(pairs),
            "mae_kwh": sum(abs(value) for value in errors) / len(errors),
            "rmse_kwh": math.sqrt(sum(value * value for value in errors) / len(errors)),
            "smape_percent": sum(smape) / len(smape),
            "current_error_kwh": current[2] - current[3],
            "interval80_hit_rate": sum(interval_hits) / len(interval_hits),
        }
    return {
        "metrics_by_horizon": result,
        "alignment": "Exact UTC target_hour_end matched to completed timestamp_hour; actual must be received after forecast issuance; no interpolation.",
    }

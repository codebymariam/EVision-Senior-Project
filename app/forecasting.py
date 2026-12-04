"""Transparent, empirical fallback forecast and explanation for live readings."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from statistics import mean, median
from typing import Mapping, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


MODEL_NAME = "EVisionRollingBaseline"
MODEL_VERSION = "1.0.0"
MODEL_METHOD = "Rule-based baseline decomposition; not SHAP"


def _percentile(values: Sequence[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def infer_forecast(
    measurements: Sequence[Mapping],
    horizon_hours: int,
    now: datetime | None = None,
    timezone_name: str = "UTC",
) -> dict:
    """Estimate energy quantiles from accepted power readings and report factors.

    This deliberately modest fallback is not a trained ML model. It estimates
    average power from a historical baseline, recent shift, and (when enough
    same-hour samples exist) a time-of-day adjustment; energy is average kW × h.
    """
    if horizon_hours not in (1, 6, 24):
        raise ValueError("Supported live horizons are 1, 6, and 24 hours")
    points = []
    for item in measurements:
        power = float(item.get("power_kw") or 0.0)
        timestamp = item.get("timestamp")
        if not isinstance(timestamp, datetime):
            timestamp = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        if math.isfinite(power) and power >= 0:
            points.append((timestamp.astimezone(timezone.utc), power, item))
    if not points:
        raise ValueError("No accepted power measurements are available")
    points.sort(key=lambda item: item[0])
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    powers = [point[1] for point in points]
    recent = points[-min(3, len(points)):]
    prior_powers = [point[1] for point in points[:-len(recent)]] or powers
    baseline_kw = median(prior_powers)
    recent_kw = mean(point[1] for point in recent)
    recent_contribution_kw = 0.7 * (recent_kw - baseline_kw)

    try:
        site_timezone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ValueError(f"Unknown site timezone: {timezone_name}")
    target_time = now + timedelta(hours=horizon_hours)
    target_local_time = target_time.astimezone(site_timezone)
    matching_hour = [
        power for timestamp, power, _ in points
        if timestamp < now and timestamp.astimezone(site_timezone).hour == target_local_time.hour
    ]
    time_contribution_kw = (
        0.25 * (mean(matching_hour) - baseline_kw)
        if len(matching_hour) >= 3 else 0.0
    )
    expected_kw = max(0.0, baseline_kw + recent_contribution_kw + time_contribution_kw)

    residuals = [power - baseline_kw for power in powers]
    lower_spread = max(0.0, -_percentile(residuals, 0.10), expected_kw * 0.05)
    upper_spread = max(0.0, _percentile(residuals, 0.90), expected_kw * 0.05)
    p10_kw = max(0.0, expected_kw - lower_spread)
    p90_kw = expected_kw + upper_spread

    mode_rows = [str(point[2].get("data_mode") or "SIMULATED") for point in points]
    unique_modes = list(dict.fromkeys(mode_rows))
    if len(unique_modes) > 1:
        data_source_mode = "MIXED INPUTS"
        source_summary = ", ".join(unique_modes)
    else:
        data_source_mode = unique_modes[0]
        source_summary = unique_modes[0]
    forecast_mode = "KU INFERRED" if data_source_mode == "LIVE KU" else data_source_mode
    latest_id = points[-1][2].get("id")
    data_source = (
        f"Accepted measurements; input mode(s): {source_summary}; "
        f"{len(points)} observations; latest measurement ID {latest_id}"
    )

    features = []
    recent_contribution = recent_contribution_kw * horizon_hours
    features.append({
        "feature": "Recent charging demand",
        "value": round(recent_kw, 4),
        "contribution": round(recent_contribution, 4),
        "unit": "kWh over horizon",
        "direction": "UP" if recent_contribution > 1e-9 else "DOWN" if recent_contribution < -1e-9 else "NEUTRAL",
        "human_text": (
            f"Recent accepted average is {recent_kw:.2f} kW versus a "
            f"{baseline_kw:.2f} kW pre-window baseline."
        ),
    })
    if matching_hour:
        time_contribution = time_contribution_kw * horizon_hours
        features.append({
            "feature": "Time of day",
            "value": round(mean(matching_hour), 4),
            "contribution": round(time_contribution, 4),
            "unit": "kWh over horizon",
            "direction": "UP" if time_contribution > 1e-9 else "DOWN" if time_contribution < -1e-9 else "NEUTRAL",
            "human_text": (
                f"Historical readings for target local hour {target_local_time.hour:02d}:00 "
                f"average {mean(matching_hour):.2f} kW."
            ),
        })
    features.sort(key=lambda item: abs(item["contribution"]), reverse=True)
    largest = features[0] if features else None
    if largest and largest["direction"] != "NEUTRAL":
        direction = "increased" if largest["direction"] == "UP" else "decreased"
        explanation = (
            f"Forecast demand {direction} mainly because "
            f"{largest['feature'].lower()} is {largest['direction'].lower()} "
            "relative to the recent site baseline. Contributions use a "
            "transparent rule-based decomposition, not SHAP."
        )
    else:
        explanation = (
            "The estimate follows the accepted-reading baseline; no measured "
            "feature produced a material directional shift. This is a "
            "rule-based explanation, not SHAP."
        )

    return {
        "forecast_time": target_time,
        "horizon_hours": horizon_hours,
        "p10": round(p10_kw * horizon_hours, 4),
        "p50": round(expected_kw * horizon_hours, 4),
        "p90": round(p90_kw * horizon_hours, 4),
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "data_mode": forecast_mode,
        "data_source": data_source,
        "source_measurement_id": latest_id,
        "explanation_method": MODEL_METHOD,
        "explanations": features,
        "explanation_text": explanation,
    }

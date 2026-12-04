"""Small deterministic measurement safety checks used before persistence."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any


def validate_measurement(measurement: Any, max_power_kw: float = 50.0):
    """Return (accepted, reasons, trust score) for prototype rule checks.

    This is a bounded sanity filter, not the final security team's anomaly or
    device-authenticity detector. The API remains the authority that stores
    accepted versus quarantined measurements.
    """
    max_power_kw = float(max_power_kw)
    if not math.isfinite(max_power_kw) or max_power_kw <= 0:
        raise ValueError("Maximum power threshold must be finite and positive")
    reasons = []
    numeric_values = {
        "power_kw": measurement.power_kw,
        "energy_kwh": measurement.energy_kwh,
        "voltage_v": measurement.voltage_v,
        "current_a": measurement.current_a,
    }
    if any(not math.isfinite(value) for value in numeric_values.values()):
        reasons.append("NON_FINITE_MEASUREMENT")

    if measurement.power_kw < 0:
        reasons.append("NEGATIVE_POWER")
    if measurement.power_kw > float(max_power_kw):
        reasons.append("POWER_OUT_OF_RANGE")
    if measurement.energy_kwh < 0:
        reasons.append("NEGATIVE_ENERGY")
    if measurement.voltage_v < 180 or measurement.voltage_v > 260:
        reasons.append("VOLTAGE_OUT_OF_RANGE")
    if measurement.current_a < 0 or measurement.current_a > 100:
        reasons.append("CURRENT_OUT_OF_RANGE")

    timestamp = measurement.timestamp
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    if timestamp > datetime.now(timezone.utc) + timedelta(minutes=5):
        reasons.append("FUTURE_TIMESTAMP")

    if reasons:
        return False, reasons, 0.20
    return True, [], 0.95

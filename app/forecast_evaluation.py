"""Coverage checks for scoring observed energy against a forecast window."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Sequence


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def is_aligned_measurement_window(
    timestamps: Sequence[datetime], start: datetime, end: datetime
) -> bool:
    """Require sampled coverage near both ends and no large internal time gap."""
    start_utc, end_utc = _utc(start), _utc(end)
    duration = (end_utc - start_utc).total_seconds()
    if duration <= 0:
        return False
    samples = sorted({
        _utc(value) for value in timestamps
        if start_utc <= _utc(value) <= end_utc
    })
    if len(samples) < 3:
        return False
    gaps = [
        (right - left).total_seconds()
        for left, right in zip(samples, samples[1:])
        if right > left
    ]
    if not gaps:
        return False
    cadence = median(gaps)
    boundary_tolerance = max(2.0 * cadence, duration * 0.02)
    maximum_gap = max(3.0 * cadence, duration * 0.05)
    return (
        (samples[0] - start_utc).total_seconds() <= boundary_tolerance
        and (end_utc - samples[-1]).total_seconds() <= boundary_tolerance
        and max(gaps) <= maximum_gap
    )

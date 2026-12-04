"""Synthetic fixtures for the retired Mall lab.

A separate seed keeps lab readings distinct from the simulator's operational
readings. Days 1-35 train, 36-49 calibrate and day 50 onward provides replay.
No external measurements are used."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
LAB_SEED = 20261028
DAYS = 75
TRAIN_HOURS, CAL_HOURS = 35 * 24, 14 * 24
_cache: dict[str, dict[str, list[tuple[datetime, float]]]] = {}
_lock = threading.Lock()


def all_series() -> dict[str, list[tuple[datetime, float]]]:
    """{charger_id: [(hour_start_utc, kWh)]} for DAYS simulated days (no faults, no missing meters: a clean reference)."""
    with _lock:
        if "s" not in _cache:
            from app.mall.engine import EngineParams, MallEngine
            eng = MallEngine(EngineParams(seed=LAB_SEED, faults=False, missing_meters=False))
            out: dict[str, list[tuple[datetime, float]]] = {}
            for p in eng.run_hours(DAYS * 24):
                end = datetime.fromisoformat(p["hour_end"]).astimezone(UTC)
                for r in p["readings"]:
                    out.setdefault(r["charger_id"], []).append((end - timedelta(hours=1), float(r["energy_kwh"])))
            _cache["s"] = out
        return _cache["s"]


def split(charger_id: str):
    s = all_series()[charger_id]
    return s[:TRAIN_HOURS], s[TRAIN_HOURS:TRAIN_HOURS + CAL_HOURS], s[TRAIN_HOURS + CAL_HOURS:]

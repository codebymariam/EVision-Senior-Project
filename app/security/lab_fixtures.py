"""Security Test Lab fixtures — workspace-specific TEST inputs (v21.0). Fixtures are computed in memory; nothing is written to any
history database.

* Mall / Bus Station / Government Agency — REPLAY-DERIVED TEST COPY: for one real charging post of the workspace (the post
  with the most recorded sessions in the fixture window — a deterministic, data-only rule) the hourly energy is ESTIMATED by
  spreading each recorded session's energy evenly over its recorded duration. Window = the last 90 days of the source:
  days 1–35 train the lab forecaster / detector, days 36–49 are clean calibration, days 50–90 are replayed in the lab.
  Packet timestamps: the source records local time without a zone; the TEST packets express it as UTC by assuming China
  Standard Time (UTC+8) — stated on every step. The historical records themselves are never modified.
* KU — SYNTHETIC: a seeded generator of plausible campus charging for one virtual test logger whose energy limit is the most
  common listed rating of KU Main Campus chargers. Nothing is derived from KU's monthly meter records, and no KU logger
  exists — the packets are clearly synthetic test fixtures.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np

UTC = timezone.utc
HOUR = timedelta(hours=1)
SOURCE_UTC_OFFSET = timedelta(hours=8)
KU_SEED = 20261028
# Bumped whenever a fixture generator changes, so stored lab detector parameters are refitted (older rows stay, unused).
FIXTURE_VERSION = "fx2"
_cache: dict[str, Any] = {}
_lock = threading.Lock()


def session_fixture(workspace: str) -> dict[str, Any]:
    with _lock:
        if workspace in _cache:
            return _cache[workspace]
    from app.platform.providers import provider
    pv = provider(workspace)
    end = datetime.combine(pv.last.date(), datetime.min.time())
    start = end - timedelta(days=90)
    m = (pv.start >= np.datetime64(start)) & (pv.start < np.datetime64(end))
    counts = {p: int((pv.post[m] == p).sum()) for p in pv.post_ids}
    post = max(sorted(counts), key=lambda p: counts[p])
    hours = int((end - start).total_seconds() // 3600)
    series = np.zeros(hours)
    s0 = np.datetime64(start)
    pm = (pv.post == post) & (pv.end > s0) & (pv.start < np.datetime64(end))
    for st, en, kwh in zip(pv.start[pm], pv.end[pm], pv.energy[pm]):
        dur = float((en - st).astype(float))
        if dur <= 0:
            h = int((st - s0).astype(float) // 3600)
            if 0 <= h < hours:
                series[h] += kwh
            continue
        a, b = max(st, s0), min(en, np.datetime64(end))
        h = int((a - s0).astype(float) // 3600)
        while h < hours:
            hs = s0 + np.timedelta64(h * 3600, "s")
            he = hs + np.timedelta64(3600, "s")
            if hs >= b:
                break
            ov = float((min(he, b) - max(hs, a)).astype(float))
            if ov > 0:
                series[h] += kwh * ov / dur
            h += 1
    pts = [((start + timedelta(hours=i) - SOURCE_UTC_OFFSET).replace(tzinfo=UTC), round(float(v), 4)) for i, v in enumerate(series)]
    tr, ca, te = pts[:35 * 24], pts[35 * 24:49 * 24], pts[49 * 24:]
    fx = {"workspace": workspace, "post_id": post, "train": tr, "cal": ca, "test": te, "window": (start, end),
          "sessions_in_window": counts[post],
          "label": (f"REPLAY-DERIVED TEST COPY — hourly energy of charging post {post} ESTIMATED from its recorded sessions "
                    f"({start:%d %b %Y} – {end:%d %b %Y}, source local time; TEST packets assume UTC+8). The historical records are "
                    "never modified."),
          "time_basis": "Source local time (TEST packets assume UTC+8)"}
    with _lock:
        _cache[workspace] = fx
    return fx


def ku_fixture(rating_kw: float) -> dict[str, Any]:
    key = f"KU:{rating_kw}"
    with _lock:
        if key in _cache:
            return _cache[key]
    rng = np.random.default_rng(KU_SEED)
    start = datetime(2026, 1, 4, tzinfo=UTC)         # a Sunday; synthetic calendar, Gulf Standard Time = UTC+4
    hours = 90 * 24
    load = np.zeros(hours + 24)
    busy_until = 0.0                                  # one logger = one charger: sessions never overlap
    for h in range(hours):
        local = start + timedelta(hours=h + 4)
        wd = local.weekday()
        workday = wd not in (5, 6)                    # Saturday / Sunday weekend
        lam = (0.9 if 8 <= local.hour < 17 else 0.25 if 17 <= local.hour < 22 else 0.05) * (1.0 if workday else 0.35)
        for _ in range(rng.poisson(lam)):
            dur = float(rng.uniform(0.5, 4.0))
            power = rating_kw * float(rng.uniform(0.4, 0.85))
            t = h + float(rng.uniform(0, 1))
            if t < busy_until:                        # charger occupied: this arrival is not served
                continue
            a, b = t, t + dur
            busy_until = b
            k = int(a)
            while k < b and k < len(load):
                ov = min(k + 1, b) - max(k, a)
                load[k] += power * ov
                k += 1
    pts = [(start + timedelta(hours=i), round(float(v), 4)) for i, v in enumerate(load[:hours])]
    tr, ca, te = pts[:35 * 24], pts[35 * 24:49 * 24], pts[49 * 24:]
    fx = {"workspace": "KU", "post_id": None, "train": tr, "cal": ca, "test": te,
          "label": (f"SYNTHETIC TEST DATA — a seeded generator (seed {KU_SEED}) of campus-like charging for one virtual KU test logger "
                    f"rated {rating_kw:g} kW. Nothing is derived from KU's monthly meter records; no KU charging logger exists."),
          "time_basis": "Synthetic test clock (UTC)"}
    with _lock:
        _cache[key] = fx
    return fx


def split_for_device(device) -> tuple[list, list, str]:
    """Training and calibration data for a lab device's detector / forecaster (never the replayed test part)."""
    ds = device.source_dataset
    if ds == "KU_SYNTHETIC_TEST":
        fx = ku_fixture(float(device.max_energy_kwh))
    elif ds.endswith("_HIST_TESTCOPY"):
        fx = session_fixture(device.tenant)
    else:
        raise KeyError(ds)
    return fx["train"], fx["cal"], fx["label"]

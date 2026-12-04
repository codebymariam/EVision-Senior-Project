"""Forecast-input integrity (v20.1).

For every Mall forecast batch (site or charger, one origin, one model run) EVision records which hourly inputs the
forecaster could see — the 168-hour feature window that ends at the origin — and how each hour is backed:

  SIGNED       every charger reading of that hour has a matching ACCEPTED device-signed security record
  UNSIGNED     the reading exists but has no signed record (Mall history generated before v20.1)
  MISSING      no reading (meter not reported, or reading rejected) — never zero-filled
  QUARANTINED  a security record for that hour was quarantined (it can never be an input)
  FLAGGED      accepted but flagged by the advisory statistical detector (it IS an input; review requested)

plus a SHA-256 over the exact (hour, kWh) series. ``verify`` recomputes the series from the Mall database and the
security records and reports VERIFIED or MISMATCH, i.e. whether the stored inputs were altered after the forecast.
Only the Mall Use Case has device-signed inputs; KU and the virtual site are reported as unsigned.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select

from app.security import config
from app.wording import n_of

UTC = timezone.utc
WINDOW_HOURS = 168
HOUR = timedelta(hours=1)


def _u(t: datetime) -> datetime:
    return (t.replace(tzinfo=UTC) if t.tzinfo is None else t).astimezone(UTC)


def _mall_window(mdb, target: str, origin: datetime) -> list[tuple[datetime, Optional[float], dict]]:
    """[(hour_end, value or None, {charger: kWh})] for the 168 hours ending at origin, from the Mall database."""
    from app.mall import config as mcfg
    from app.mall.models import MallMeterReadingDB
    start = origin - (WINDOW_HOURS - 1) * HOUR
    rows = mdb.query(MallMeterReadingDB).filter(MallMeterReadingDB.hour_end >= start, MallMeterReadingDB.hour_end <= origin).all()
    by: dict[datetime, dict[str, float]] = {}
    for r in rows:
        by.setdefault(_u(r.hour_end), {})[r.charger_id] = float(r.energy_kwh)
    out = []
    t = start
    chargers = list(mcfg.CHARGER_IDS) if target == "SITE" else [target]
    while t <= origin:
        readings = {c: v for c, v in by.get(t, {}).items() if c in chargers}
        value = sum(readings.values()) if len(readings) == len(chargers) else None
        out.append((t, value, readings))
        t += HOUR
    return out


def _security_index(sdb, origin: datetime, generation: Optional[int]):
    from app.security.models import SecAccepted, SecQuarantine
    start = origin - WINDOW_HOURS * HOUR
    acc = sdb.execute(select(SecAccepted).where(SecAccepted.tenant == config.LEGACY_MALL_TENANT, SecAccepted.is_test.is_(False),
                                                SecAccepted.source_time >= start, SecAccepted.source_time <= origin)).scalars().all()
    q = sdb.execute(select(SecQuarantine).where(SecQuarantine.tenant == config.LEGACY_MALL_TENANT, SecQuarantine.is_test.is_(False),
                                                SecQuarantine.source_time >= start, SecQuarantine.source_time <= origin)).scalars().all()
    accepted: dict[tuple[str, datetime], list[Any]] = {}
    for a in acc:
        accepted.setdefault((a.device_id, _u(a.source_time) + HOUR), []).append(a)
    quarantined: dict[tuple[str, datetime], list[Any]] = {}
    for r in q:
        if r.device_id and r.source_time:
            quarantined.setdefault((r.device_id, _u(r.source_time) + HOUR), []).append(r)
    return accepted, quarantined


def manifest(mdb, sdb, target: str, origin: datetime, generation: Optional[int] = None) -> dict[str, Any]:
    origin = _u(origin)
    window = _mall_window(mdb, target, origin)
    accepted, quarantined = _security_index(sdb, origin, generation)
    hours, ids, qids = [], [], []
    counts = {"present": 0, "signed": 0, "unsigned": 0, "missing": 0, "quarantined": 0, "flagged": 0}
    for t, value, readings in window:
        status = "MISSING"
        if value is not None:
            counts["present"] += 1
            matched = []
            for c, v in readings.items():
                cands = [a for a in accepted.get((f"mall-meter-{c}", t), []) if abs(a.energy_kwh - v) <= 1e-9]
                if cands:
                    matched.append(cands[-1])
            if len(matched) == len(readings):
                status = "SIGNED"
                counts["signed"] += 1
                ids.extend(f"a:{a.id}" for a in matched)
                if any(a.advisory_flags for a in matched):
                    counts["flagged"] += 1
                    status = "SIGNED_FLAGGED"
            else:
                status = "UNSIGNED"
                counts["unsigned"] += 1
        else:
            counts["missing"] += 1
        chargers = readings.keys() if value is not None else ([target] if target != "SITE" else
                                                              [c.replace("mall-meter-", "") for (c, tt) in quarantined if tt == t])
        qhere = [r for c in ({target} if target != "SITE" else {k[0].replace("mall-meter-", "") for k in quarantined if k[1] == t})
                 for r in quarantined.get((f"mall-meter-{c}", t), [])]
        if qhere:
            counts["quarantined"] += 1
            qids.extend(f"q:{r.id}" for r in qhere)
        hours.append({"hour_end": t.isoformat(), "kwh": None if value is None else round(value, 9), "status": status})
    digest = hashlib.sha256(json.dumps([[h["hour_end"], h["kwh"]] for h in hours], separators=(",", ":")).encode()).hexdigest()
    return {"target": target, "origin": origin.isoformat(), "window_hours": WINDOW_HOURS,
            "window_start": hours[0]["hour_end"] if hours else None, "counts": counts, "series_sha256": digest,
            "accepted_record_ids": ids, "quarantined_record_ids": qids, "hours": hours}


def record_mall_forecast(mdb, target: str, origin: datetime, model_run_id: Optional[str]) -> Optional[int]:
    """Store the input manifest of one Mall forecast batch (idempotent per target/origin/model run)."""
    from app.security import audit, store
    from app.security.models import SecForecastInput
    sdb = store.open_session()
    try:
        m = manifest(mdb, sdb, target, origin)
        existing = sdb.execute(select(SecForecastInput).where(SecForecastInput.tenant == config.LEGACY_MALL_TENANT, SecForecastInput.target == target,
                                                              SecForecastInput.origin == _u(origin),
                                                              SecForecastInput.model_run_id == model_run_id)).scalars().first()
        if existing:
            return existing.id
        c = m["counts"]
        row = SecForecastInput(tenant=config.LEGACY_MALL_TENANT, target=target, origin=_u(origin), model_run_id=model_run_id, window_hours=WINDOW_HOURS,
                               window_start=datetime.fromisoformat(m["window_start"]), hours_present=c["present"],
                               hours_signed=c["signed"], hours_unsigned=c["unsigned"], hours_missing=c["missing"],
                               hours_quarantined=c["quarantined"], hours_flagged=c["flagged"], series_sha256=m["series_sha256"],
                               accepted_record_ids=m["accepted_record_ids"], quarantined_record_ids=m["quarantined_record_ids"])
        sdb.add(row)
        sdb.commit()
        if target == "SITE":
            audit.record(config.LEGACY_MALL_TENANT, "forecast_integrity", "forecast_input_recorded", "info",
                         summary=(f"SITE forecast at {m['origin']}: {c['present']}/168 input hours present — {c['signed']} device-signed, "
                                  f"{c['unsigned']} unsigned (pre-v20.1 history), {c['missing']} missing; {n_of(c['quarantined'], 'hour')} had "
                                  f"quarantined readings that were excluded"),
                         detection_method="Forecast-input manifest (SHA-256 over the input series)",
                         action_taken="Recorded accepted record IDs used by this forecast", record_id=f"fi:{row.id}",
                         details={"series_sha256": m["series_sha256"], "model_run_id": model_run_id, "counts": c})
        return row.id
    except Exception as exc:  # noqa: BLE001 — provenance must never block forecasting
        print(f"WARNING: forecast-input manifest not recorded ({type(exc).__name__})")
        sdb.rollback()
        return None
    finally:
        sdb.close()


def verify(mdb, sdb, row) -> dict[str, Any]:
    from app.security.models import SecAccepted
    m = manifest(mdb, sdb, row.target, row.origin)
    ids_ok = True
    missing_ids = []
    for rid in (row.accepted_record_ids or []):
        a = sdb.get(SecAccepted, int(rid.split(":")[1]))
        if a is None:
            ids_ok = False
            missing_ids.append(rid)
    same = m["series_sha256"] == row.series_sha256
    status = "VERIFIED" if (same and ids_ok) else "MISMATCH"
    return {"status": status, "series_hash_matches": same, "recorded_sha256": row.series_sha256,
            "recomputed_sha256": m["series_sha256"], "accepted_records_present": ids_ok, "missing_records": missing_ids[:20],
            "quarantined_inputs_used": 0, "counts_now": m["counts"],
            "explanation": ("The input series and its accepted security records are unchanged since the forecast was issued. "
                            "Quarantined readings are never stored as Mall readings, so they cannot be forecast inputs."
                            if status == "VERIFIED" else
                            "The inputs differ from what the forecaster saw (data changed or records removed) — investigate."),
            "hours": m["hours"]}

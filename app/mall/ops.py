"""Mall Use Case (Simulated): ingest (validation + immutable storage), settings, clock control, forecasts, checkpoints.

The simulated charging-management system posts completed hours to POST /api/v1/mall/ingest/hours. The same contract
could be fed by a real integration later; none is implemented. Accepted hourly meter readings are never overwritten.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.mall import config as cfg
from app.mall.models import (MallControlDB, MallEngineCheckpointDB, MallForecastDB, MallHourDB, MallMeterReadingDB,
                             MallQuarantineDB, MallServiceStateDB, MallSessionDB, MallSettingsDB, MallStatusEventDB,
                             MallUnservedDB)

HOUR = timedelta(hours=1)
FINAL_STATUSES = ("COMPLETED", "ENDED_BY_DRIVER", "INTERRUPTED")
SESSION_STATUSES = FINAL_STATUSES + ("ACTIVE",)
EPS = 1e-6
SPEEDS = (1, 2, 3, 5, 10, 30, 60, 300, 3600)
TEST_MARKERS = ("ACCEPTANCE_TEST", "pipeline-check")


class IngestError(ValueError):
    pass


def utc(v) -> Optional[datetime]:
    if v is None:
        return None
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
    if v.tzinfo is None:
        raise IngestError("Timestamps must include a UTC offset")
    return v.astimezone(timezone.utc)


def iso(v) -> Optional[str]:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc).isoformat()


def now() -> datetime:
    return datetime.now(timezone.utc)


# ============================================================================ settings
def settings_row(db: Session) -> MallSettingsDB:
    row = db.query(MallSettingsDB).order_by(MallSettingsDB.version.desc()).first()
    if row is None:
        row = MallSettingsDB(version=1, values=cfg.validate_settings({}), created_by="EVision default (EXAMPLE values)")
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def settings_dict(db: Session, row: Optional[MallSettingsDB] = None) -> dict[str, Any]:
    row = row or settings_row(db)
    v = cfg.validate_settings(row.values)
    return {"version": row.version, "values": v, "created_by": row.created_by, "created_at": iso(row.created_at),
            "labels": cfg.LABELS, "evidence": cfg.EXAMPLE_LABEL,
            "emission_label": (f"{v['emission_factor_kg_per_kwh']:.3f} kg CO₂e/kWh · {v['emission_factor_year']} · hypothetical assumption"),
            "notes": ["Customer price, purchase tariff, fees and costs are fictional examples for the simulated mall, not verified UAE tariffs.",
                      "Changing a price applies to sessions that finish after the change; earlier sessions keep the price they were billed at.",
                      "Demand charges and operating costs are applied only when you enter them."]}


def save_settings(db: Session, values: dict[str, Any], user: Optional[str]) -> dict[str, Any]:
    cur = settings_row(db)
    merged = {**cur.values, **(values or {})}
    try:
        v = cfg.validate_settings(merged)
    except cfg.SettingsError as exc:
        raise IngestError(str(exc)) from exc
    row = MallSettingsDB(version=cur.version + 1, values=v, created_by=user)
    db.add(row)
    db.commit()
    db.refresh(row)
    return settings_dict(db, row)


# ============================================================================ clock control
def control(db: Session) -> MallControlDB:
    row = db.get(MallControlDB, 1)
    if row is None:
        row = MallControlDB(id=1, status="PLAYING", seconds_per_hour=5.0, pending_steps=0, reset_generation=0)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def latest_hour(db: Session, include_bootstrap: bool = True) -> Optional[datetime]:
    q = db.query(func.max(MallHourDB.hour_end))
    if not include_bootstrap:
        q = q.filter(MallHourDB.is_bootstrap.is_(False))
    v = q.scalar()
    return utc(v.replace(tzinfo=v.tzinfo or timezone.utc)) if v else None


def bootstrap_end(db: Session) -> Optional[datetime]:
    v = db.query(func.max(MallHourDB.hour_end)).filter(MallHourDB.is_bootstrap.is_(True)).scalar()
    return utc(v.replace(tzinfo=v.tzinfo or timezone.utc)) if v else None


def control_dict(db: Session, row: Optional[MallControlDB] = None) -> dict[str, Any]:
    row = row or control(db)
    clock = latest_hour(db)
    first = db.query(func.min(MallHourDB.hour_end)).scalar()
    live = db.query(func.count(MallHourDB.hour_end)).filter(MallHourDB.is_bootstrap.is_(False)).scalar() or 0
    boot = db.query(func.count(MallHourDB.hour_end)).filter(MallHourDB.is_bootstrap.is_(True)).scalar() or 0
    return {"status": row.status, "seconds_per_hour": row.seconds_per_hour, "speeds": list(SPEEDS), "pending_steps": row.pending_steps,
            "reset_generation": row.reset_generation, "last_reset_at": iso(row.last_reset_at), "last_reset_removed": row.last_reset_removed,
            "simulated_clock": iso(clock), "history_start": iso(first) if first else None, "history_end": iso(bootstrap_end(db)),
            "history_hours": boot, "live_hours": live,
            "clock_note": "Simulated clock = end of the latest completed simulated hour; independent of wall-clock time.",
            "label": cfg.DATA_LABEL}


def set_control(db: Session, action: str, *, seconds_per_hour: Optional[float] = None, steps: int = 1, confirm: bool = False,
                user: Optional[str] = None) -> dict[str, Any]:
    row = control(db)
    if action == "play":
        row.status = "PLAYING"
    elif action == "pause":
        row.status, row.pending_steps = "PAUSED", 0
    elif action == "step":
        if not 1 <= int(steps) <= 24:
            raise IngestError("steps must be 1–24")
        row.status = "PAUSED"
        row.pending_steps = min(24, row.pending_steps + int(steps))
    elif action == "consume_step":
        row.pending_steps = max(0, row.pending_steps - 1)
    elif action == "speed":
        if seconds_per_hour is None or not 0.5 <= float(seconds_per_hour) <= 3600:
            raise IngestError("seconds_per_hour must be between 0.5 and 3600")
        row.seconds_per_hour = float(seconds_per_hour)
    elif action == "reset":
        if not confirm:
            raise IngestError("Reset removes every LIVE simulated hour, session and forecast after the simulated history (the history is kept). Send confirm=true.")
        end = bootstrap_end(db)
        if end is None:
            raise IngestError("No simulated history to rewind to.")
        removed = {
            "hours": db.query(MallHourDB).filter(MallHourDB.is_bootstrap.is_(False)).delete(synchronize_session=False),
            "readings": db.query(MallMeterReadingDB).filter(MallMeterReadingDB.is_bootstrap.is_(False)).delete(synchronize_session=False),
            "sessions": db.query(MallSessionDB).filter((MallSessionDB.is_bootstrap.is_(False)) | (MallSessionDB.status == "ACTIVE")
                                                         | (MallSessionDB.departure_at > end)).delete(synchronize_session=False),
            "unserved": db.query(MallUnservedDB).filter(MallUnservedDB.is_bootstrap.is_(False)).delete(synchronize_session=False),
            "status_events": db.query(MallStatusEventDB).filter(MallStatusEventDB.is_bootstrap.is_(False)).delete(synchronize_session=False),
            "forecasts": db.query(MallForecastDB).filter(MallForecastDB.origin > end).delete(synchronize_session=False),
            "quarantined": db.query(MallQuarantineDB).delete(synchronize_session=False),
        }
        cp = db.get(MallEngineCheckpointDB, "BOOTSTRAP_END")
        latest = db.get(MallEngineCheckpointDB, "LATEST")
        if cp is not None and latest is not None:
            latest.state, latest.hour_end, latest.params, latest.engine_version = cp.state, cp.hour_end, cp.params, cp.engine_version
        row.status, row.pending_steps = "PAUSED", 0
        row.reset_generation += 1
        row.last_reset_at = now()
        row.last_reset_removed = {**removed, "rewound_to": iso(end)}
    else:
        raise IngestError("action must be play | pause | step | speed | reset")
    row.updated_by = user
    db.commit()
    db.refresh(row)
    return control_dict(db, row)


# ============================================================================ ingest
def _quarantine(db: Session, kind: str, ref: str, reasons: list[str], payload: Any, is_test: bool) -> None:
    db.add(MallQuarantineDB(kind=kind, ref=ref, reasons=reasons, payload=payload, is_test=is_test))


def _validate_session(rec: dict[str, Any], hour_end: datetime) -> list[str]:
    reasons = []
    if rec.get("charger_id") not in cfg.BY_ID:
        return ["UNKNOWN_CHARGER"]
    if rec.get("status") not in SESSION_STATUSES:
        reasons.append("INVALID_STATUS")
    try:
        t = {k: utc(rec.get(k)) for k in ("arrival_at", "connected_at", "charge_start_at", "charge_end_at", "departure_at")}
    except (IngestError, ValueError):
        return ["INVALID_TIMESTAMP"]
    if t["arrival_at"] is None or t["connected_at"] is None:
        return ["MISSING_TIMESTAMP"]
    order = [t[k] for k in ("arrival_at", "connected_at", "charge_start_at", "charge_end_at", "departure_at") if t[k] is not None]
    if any(b < a for a, b in zip(order, order[1:])):
        reasons.append("TIMESTAMPS_OUT_OF_ORDER")
    if t["charge_end_at"] is not None and t["charge_end_at"] > hour_end + timedelta(seconds=1):
        reasons.append("CHARGE_END_AFTER_REPORTED_HOUR")
    e = rec.get("energy_kwh")
    if e is None or not math.isfinite(float(e)) or float(e) < 0:
        return reasons + ["INVALID_ENERGY"]
    e = float(e)
    rated = cfg.BY_ID[rec["charger_id"]].rated_kw
    if rec.get("max_feasible_kw") is not None and float(rec["max_feasible_kw"]) > rated + EPS:
        reasons.append("POWER_ABOVE_CHARGER_RATING")
    if t["charge_start_at"] is not None:
        end = t["charge_end_at"] or hour_end
        hours = max(0.0, (end - t["charge_start_at"]).total_seconds() / 3600.0)
        if e > rated * hours + 1e-4:
            reasons.append("ENERGY_EXCEEDS_RATING_X_CHARGING_TIME")
    elif e > EPS:
        reasons.append("ENERGY_WITHOUT_CHARGING_START")
    hourly = rec.get("hourly_kwh") or {}
    if abs(sum(float(x) for x in hourly.values()) - e) > 1e-4:
        reasons.append("HOURLY_PROFILE_DOES_NOT_SUM_TO_ENERGY")
    if rec.get("requested_kwh") is not None and e > float(rec["requested_kwh"]) + 1e-4:
        reasons.append("ENERGY_ABOVE_REQUESTED")
    if rec["status"] in FINAL_STATUSES and t["departure_at"] is None:
        reasons.append("FINAL_SESSION_WITHOUT_DEPARTURE")
    return reasons


_SESSION_FIELDS = ("charger_id", "connector_id", "charger_kind", "wanted_kind", "energy_kwh", "requested_kwh", "charging_minutes",
                   "connected_minutes", "idle_minutes", "queue_wait_minutes", "avg_power_kw", "peak_power_kw", "max_feasible_kw",
                   "vehicle_limit_kw", "status", "interruption_reason", "hourly_kwh", "customer_price_aed_per_kwh",
                   "purchase_tariff_aed_per_kwh", "session_fee_aed", "billed_aed", "purchase_cost_aed", "settings_version")


def _apply_session(row: MallSessionDB, rec: dict[str, Any]) -> None:
    for k in _SESSION_FIELDS:
        setattr(row, k, rec.get(k))
    for k in ("arrival_at", "connected_at", "charge_start_at", "charge_end_at", "departure_at"):
        setattr(row, k, utc(rec.get(k)))


def ingest_hour(db: Session, pkt: dict[str, Any], *, is_bootstrap: bool = False, verifier=None) -> dict[str, Any]:
    """Validate and store one completed hour. Returns status ACCEPTED | DUPLICATE | REJECTED with reasons and flags.

    v20.1: ``verifier(hour_end, readings, is_test) -> {charger_id: reason}`` (app.security.mall_link) checks each meter
    reading against the device-signed security records. A reading without a matching ACCEPTED record is quarantined
    (kind READING) and the hour is stored with that reading MISSING — never zero-filled, never used for forecasting.
    """
    is_test = any(m in str(pkt.get("source", "")) for m in TEST_MARKERS) or bool(pkt.get("test"))
    try:
        hour_end = utc(pkt.get("hour_end"))
    except (IngestError, ValueError):
        _quarantine(db, "HOUR", str(pkt.get("hour_end")), ["INVALID_TIMESTAMP"], {"hour_end": str(pkt.get("hour_end"))}, is_test)
        db.commit()
        return {"status": "REJECTED", "reasons": ["INVALID_TIMESTAMP"]}
    if hour_end is None or hour_end.minute or hour_end.second or hour_end.microsecond:
        _quarantine(db, "HOUR", str(pkt.get("hour_end")), ["NOT_A_COMPLETED_HOUR_BOUNDARY"], {"hour_end": str(pkt.get("hour_end"))}, is_test)
        db.commit()
        return {"status": "REJECTED", "reasons": ["NOT_A_COMPLETED_HOUR_BOUNDARY"]}
    readings = [r for r in (pkt.get("readings") or []) if not r.get("missing")]
    ids = [r.get("charger_id") for r in readings]
    reasons = []
    if len(ids) != len(set(ids)):
        reasons.append("DUPLICATE_CHARGER_IN_HOUR")
    total = 0.0
    for r in readings:
        if r.get("charger_id") not in cfg.BY_ID:
            reasons.append("UNKNOWN_CHARGER")
            continue
        e = r.get("energy_kwh")
        if e is None or not isinstance(e, (int, float)) or not math.isfinite(float(e)) or float(e) < 0:
            reasons.append(f"INVALID_ENERGY:{r['charger_id']}")
            continue
        if float(e) > cfg.BY_ID[r["charger_id"]].rated_kw * 1.0 + EPS:
            reasons.append(f"ENERGY_ABOVE_RATING_X_1H:{r['charger_id']}")
        if r.get("peak_kw") is not None and float(r["peak_kw"]) > cfg.BY_ID[r["charger_id"]].rated_kw + EPS:
            reasons.append(f"PEAK_ABOVE_RATING:{r['charger_id']}")
        total += float(e)
    limit = float(settings_dict(db)["values"]["site_limit_kw"])
    site_limit_reported = float((pkt.get("site") or {}).get("limit_kw") or limit)
    if total > max(limit, site_limit_reported) * 1.0 + 1e-4:
        reasons.append("SITE_ENERGY_ABOVE_LIMIT_X_1H")
    latest = latest_hour(db)
    existing = db.get(MallHourDB, hour_end)
    if existing is not None:
        stored = {r.charger_id: r.energy_kwh for r in db.query(MallMeterReadingDB).filter(MallMeterReadingDB.hour_end == hour_end)}
        extra = set(ids) - set(stored)
        if extra and all(db.query(MallQuarantineDB).filter(MallQuarantineDB.kind == "READING",
                                                           MallQuarantineDB.ref == f"{c}@{iso(hour_end)}").first() is not None for c in extra):
            ids_cmp = [i for i in ids if i not in extra]           # retry of an hour whose reading was security-excluded
        else:
            ids_cmp = ids
        same = set(stored) == set(ids_cmp) and all(abs(stored[r["charger_id"]] - float(r["energy_kwh"])) <= 1e-9
                                                   for r in readings if r["charger_id"] in ids_cmp)
        if same:
            return {"status": "DUPLICATE", "hour_end": iso(hour_end), "reasons": []}
        _quarantine(db, "HOUR", iso(hour_end), ["CONFLICTING_DUPLICATE_HOUR"], {"readings": readings}, is_test)
        db.commit()
        return {"status": "REJECTED", "hour_end": iso(hour_end), "reasons": ["CONFLICTING_DUPLICATE_HOUR"]}
    if latest is not None and hour_end <= latest:
        _quarantine(db, "HOUR", iso(hour_end), ["LATE_OR_REPLAYED_HOUR"], {"readings": readings}, is_test)
        db.commit()
        return {"status": "REJECTED", "hour_end": iso(hour_end), "reasons": ["LATE_OR_REPLAYED_HOUR"]}
    if reasons:
        _quarantine(db, "HOUR", iso(hour_end), reasons, {"readings": readings, "site": pkt.get("site")}, is_test)
        db.commit()
        return {"status": "REJECTED", "hour_end": iso(hour_end), "reasons": reasons}
    excluded: dict[str, str] = {}
    if verifier is not None and readings:
        excluded = dict(verifier(hour_end, readings, is_test) or {})
        for r in readings:
            if r["charger_id"] in excluded:
                _quarantine(db, "READING", f"{r['charger_id']}@{iso(hour_end)}", [excluded[r["charger_id"]]],
                            {"charger_id": r["charger_id"], "hour_end": iso(hour_end), "energy_kwh": r.get("energy_kwh")}, is_test)
        readings = [r for r in readings if r["charger_id"] not in excluded]
        ids = [r.get("charger_id") for r in readings]
    flags = []
    if excluded:
        flags.append("SECURITY_EXCLUDED:" + ",".join(sorted(excluded)))
    if latest is not None and hour_end - latest > HOUR:
        flags.append(f"MISSING_HOURS_BEFORE:{int((hour_end - latest) / HOUR) - 1}")
    missing = [c for c in cfg.CHARGER_IDS if c not in ids]
    if missing:
        flags.append("MISSING_METER_READINGS:" + ",".join(missing))
    site = pkt.get("site") or {}
    db.add(MallHourDB(hour_end=hour_end, is_bootstrap=is_bootstrap, peak_kw=site.get("peak_kw"), limit_kw=site.get("limit_kw"),
                      limit_binding_minutes=site.get("limit_binding_minutes"), curtailed_kwh=site.get("curtailed_kwh"),
                      max_charging_sessions=site.get("max_charging_sessions"), max_connected_sessions=site.get("max_connected_sessions"),
                      max_queue=site.get("max_queue"), arrivals=site.get("arrivals"), reported_chargers=len(ids), missing_chargers=missing,
                      engine_version=pkt.get("engine_version")))
    for r in readings:
        db.add(MallMeterReadingDB(charger_id=r["charger_id"], hour_end=hour_end, energy_kwh=float(r["energy_kwh"]),
                                  peak_kw=r.get("peak_kw"), is_bootstrap=is_bootstrap))
    # sessions: final records are immutable; ACTIVE snapshots are updated until the session ends
    s_acc = s_rej = 0
    for rec in list(pkt.get("sessions_ended") or []) + list(pkt.get("sessions_active") or []):
        bad = _validate_session(rec, hour_end)
        sid = str(rec.get("session_id") or "")
        if bad or not sid:
            _quarantine(db, "SESSION", sid, bad or ["MISSING_SESSION_ID"], rec, is_test)
            s_rej += 1
            continue
        row = db.get(MallSessionDB, sid)
        if row is None:
            row = MallSessionDB(session_id=sid, is_bootstrap=is_bootstrap)
            _apply_session(row, rec)
            if rec["status"] in FINAL_STATUSES:
                row.final_at = now()
            db.add(row)
        elif row.status in FINAL_STATUSES:
            if rec["status"] != row.status or abs((row.energy_kwh or 0) - float(rec["energy_kwh"])) > 1e-9:
                _quarantine(db, "SESSION", sid, ["CONFLICTING_FINAL_SESSION"], rec, is_test)
                s_rej += 1
                continue
        else:
            _apply_session(row, rec)
            if rec["status"] in FINAL_STATUSES:
                row.final_at = now()
        s_acc += 1
    for u in pkt.get("unserved") or []:
        if u.get("event_id") and db.get(MallUnservedDB, u["event_id"]) is None:
            db.add(MallUnservedDB(event_id=u["event_id"], arrival_at=utc(u["arrival_at"]), left_at=utc(u.get("left_at")),
                                  wanted_kind=u.get("wanted_kind"), requested_kwh=u.get("requested_kwh"),
                                  waited_minutes=u.get("waited_minutes"), reason=u.get("reason"), is_bootstrap=is_bootstrap))
    for w in pkt.get("status_windows") or []:
        if w.get("charger_id") not in cfg.BY_ID:
            continue
        st = utc(w["start"])
        if db.query(MallStatusEventDB).filter(MallStatusEventDB.charger_id == w["charger_id"], MallStatusEventDB.start_at == st,
                                              MallStatusEventDB.status == w["status"]).first() is None:
            db.add(MallStatusEventDB(charger_id=w["charger_id"], status=w["status"], start_at=st, end_at=utc(w.get("end")),
                                     reason=w.get("reason"), is_bootstrap=is_bootstrap))
    db.commit()
    return {"status": "ACCEPTED", "hour_end": iso(hour_end), "flags": flags, "sessions_stored": s_acc, "sessions_rejected": s_rej,
            "security_excluded": excluded}


def ingest_batch(db: Session, packets: list[dict[str, Any]], *, is_bootstrap: bool = False, verifier=None) -> dict[str, Any]:
    out = [ingest_hour(db, p, is_bootstrap=is_bootstrap, verifier=verifier) for p in sorted(packets, key=lambda p: str(p.get("hour_end")))]
    return {"results": out, "accepted": sum(1 for r in out if r["status"] == "ACCEPTED"),
            "duplicates": sum(1 for r in out if r["status"] == "DUPLICATE"),
            "rejected": sum(1 for r in out if r["status"] == "REJECTED"),
            "latest_hour": iso(latest_hour(db))}


# ============================================================================ forecasts / service state / checkpoints
def store_forecasts(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    target = payload.get("target")
    if target not in ("SITE",) + cfg.CHARGER_IDS:
        raise IngestError("target must be SITE or a charger id")
    origin = utc(payload["origin"])
    if db.get(MallHourDB, origin) is None:
        raise IngestError("Forecast origin must be an accepted completed hour")
    rows = payload.get("forecasts") or []
    if sorted(int(f["horizon_hours"]) for f in rows) != [1, 6, 24]:
        raise IngestError("A forecast batch must contain exactly horizons 1, 6 and 24")
    stored, dup = [], 0
    for f in rows:
        h = int(f["horizon_hours"])
        target_end = utc(f["target_hour_end"])
        if target_end != origin + h * HOUR:
            raise IngestError("target_hour_end must equal origin + horizon")
        vals = [float(f[k]) for k in ("p10_kwh", "p50_kwh", "p90_kwh", "interval80_lower_kwh", "interval80_upper_kwh")]
        if any(not math.isfinite(v) or v < 0 for v in vals):
            raise IngestError("Forecast values must be finite and non-negative")
        ex = db.query(MallForecastDB).filter(MallForecastDB.target == target, MallForecastDB.origin == origin,
                                             MallForecastDB.horizon_hours == h).first()
        if ex is not None:
            dup += 1
            stored.append(ex)
            continue
        row = MallForecastDB(target=target, origin=origin, issued_at=utc(payload.get("issued_at")) or now(), target_hour_end=target_end,
                             horizon_hours=h, p10_kwh=vals[0], p50_kwh=vals[1], p90_kwh=vals[2], interval80_lower_kwh=vals[3],
                             interval80_upper_kwh=vals[4], model_name=payload.get("model_name", "?"), model_version=payload.get("model_version", "?"),
                             model_run_id=payload.get("model_run_id", "?"), calibration_method=payload.get("calibration_method"),
                             training_origin=utc(payload.get("training_origin")), fitted_at=utc(payload.get("fitted_at")),
                             training_rows=f.get("training_rows"), calibration_rows=f.get("calibration_rows"))
        db.add(row)
        stored.append(row)
    db.commit()
    return {"status": "duplicate" if dup == 3 else "stored", "target": target, "origin": iso(origin),
            "forecasts": [{"horizon_hours": r.horizon_hours, "issued_at": iso(r.issued_at), "origin": iso(r.origin)} for r in stored]}


def service_state(db: Session) -> MallServiceStateDB:
    row = db.get(MallServiceStateDB, 1)
    if row is None:
        row = MallServiceStateDB(id=1, status="NOT_STARTED")
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def update_service_state(db: Session, body: dict[str, Any]) -> dict[str, Any]:
    row = service_state(db)
    if body.get("status") not in (None, "STARTING", "BOOTSTRAPPING", "RUNNING", "ERROR", "STOPPED"):
        raise IngestError("invalid service status")
    if body.get("status"):
        row.status = body["status"]
    row.last_error = (body.get("last_error") or None) if "last_error" in body else row.last_error
    if body.get("last_success_at"):
        row.last_success_at = utc(body["last_success_at"])
    if body.get("latest_hour"):
        row.latest_hour = utc(body["latest_hour"])
    if body.get("engine_version"):
        row.engine_version = body["engine_version"]
    if body.get("models") is not None:
        row.models = {**(row.models or {}), **body["models"]}
    db.commit()
    return service_state_dict(row)


def service_state_dict(row: MallServiceStateDB) -> dict[str, Any]:
    return {"status": row.status, "last_error": row.last_error, "last_success_at": iso(row.last_success_at),
            "latest_hour": iso(row.latest_hour), "engine_version": row.engine_version, "models": row.models or {}}


def save_checkpoint(db: Session, kind: str, hour_end: str, state: str, params: Optional[dict], engine_version: Optional[str]) -> dict[str, Any]:
    if kind not in ("LATEST", "BOOTSTRAP_END"):
        raise IngestError("kind must be LATEST or BOOTSTRAP_END")
    h = utc(hour_end)
    if db.get(MallHourDB, h) is None:
        raise IngestError("Checkpoint hour must be an accepted hour")
    row = db.get(MallEngineCheckpointDB, kind)
    if row is None:
        row = MallEngineCheckpointDB(kind=kind, hour_end=h, state=state)
        db.add(row)
    row.hour_end, row.state, row.params, row.engine_version = h, state, params, engine_version
    db.commit()
    return {"kind": kind, "hour_end": iso(h)}


def checkpoint(db: Session, kind: str) -> Optional[dict[str, Any]]:
    row = db.get(MallEngineCheckpointDB, kind)
    if row is None:
        return None
    return {"kind": row.kind, "hour_end": iso(row.hour_end), "state": row.state, "params": row.params, "engine_version": row.engine_version}

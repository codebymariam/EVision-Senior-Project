"""Operator settings and planning-scenario storage, kept apart from measured data.

* Virtual site (External Research tenant): tables in evision_othercompany.
* KU: a SEPARATE store (default var/planning/ku_planning.sqlite, override with EVISION_KU_PLANNING_DB).
  evision_ku is never written; original Facilities records are never touched.

Tables (same schema in both stores):
  operator_settings      versioned tariff / emissions factor / operating window / demand-charge convention
  outlook_scenarios      versioned EV Growth & Infrastructure Outlook scenarios
  outlook_records        audit of recorded evaluations (inputs + checksum + result)
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, Column, DateTime, Integer, String, create_engine, func
from sqlalchemy.orm import Session, declarative_base, sessionmaker

ROOT = Path(__file__).resolve().parents[1]
PlanningBase = declarative_base()

EF_DEFAULT = 0.243
EF_DEFAULT_YEAR = 2024
EF_DEFAULT_SOURCE = "EWEC 2024 grid reference supplied by Team 1 — dated estimate, not a verified current factor for this site"
DEMAND_BASES = ("HOURLY_AVERAGE_KW", "SUBHOURLY_15MIN", "SUBHOURLY_30MIN", "OTHER")


class OperatorSettingsDB(PlanningBase):
    __tablename__ = "operator_settings"
    id = Column(Integer, primary_key=True)
    context = Column(String(60), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    values = Column(JSON, nullable=False)
    created_by = Column(String(120))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class OutlookScenarioDB(PlanningBase):
    __tablename__ = "outlook_scenarios"
    id = Column(Integer, primary_key=True)
    scenario_id = Column(String(60), nullable=False, index=True)
    context = Column(String(60), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    name = Column(String(160), nullable=False)
    is_example = Column(Boolean, nullable=False, default=False)
    deleted = Column(Boolean, nullable=False, default=False)
    payload = Column(JSON, nullable=False)
    created_by = Column(String(120))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class OutlookRecordDB(PlanningBase):
    __tablename__ = "outlook_records"
    id = Column(Integer, primary_key=True)
    record_id = Column(String(60), nullable=False, unique=True)
    context = Column(String(60), nullable=False, index=True)
    scenario_id = Column(String(60), nullable=False)
    scenario_version = Column(Integer, nullable=False)
    input_checksum = Column(String(64), nullable=False)
    decision = Column(String(40), nullable=False)
    result = Column(JSON, nullable=False)
    created_by = Column(String(120))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


TABLES = [OperatorSettingsDB.__table__, OutlookScenarioDB.__table__, OutlookRecordDB.__table__]

_ready: set[str] = set()
_lock = Lock()
_ku_factory: dict[str, Any] = {}


def ensure_tables(engine) -> None:
    key = str(engine.url)
    with _lock:
        if key not in _ready:
            PlanningBase.metadata.create_all(engine, tables=TABLES)
            _ready.add(key)


def ku_store_url() -> str:
    url = os.environ.get("EVISION_KU_PLANNING_DB")
    if url:
        return url
    p = ROOT / "var" / "planning" / "ku_planning.sqlite"
    p.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{p}"


def ku_session() -> Session:
    from sqlalchemy.engine import make_url
    url = ku_store_url()
    if (make_url(url).database or "").split("/")[-1] == "evision_ku" or url == os.environ.get("KU_DATABASE_URL"):
        raise RuntimeError("Refusing to use evision_ku as the KU planning store (planning data must stay separate).")
    with _lock:
        if _ku_factory.get("url") != url:
            eng = create_engine(url, future=True, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
            _ku_factory.update(url=url, engine=eng, maker=sessionmaker(bind=eng, future=True))
            _ready.discard(str(eng.url))
    ensure_tables(_ku_factory["engine"])
    return _ku_factory["maker"]()


def checksum(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def _iso(v: Optional[datetime]) -> Optional[str]:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc).isoformat()


# ----------------------------------------------------------------------------- operator settings
class SettingsError(ValueError):
    pass


def default_settings() -> dict[str, Any]:
    return {
        "tariff_aed_per_kwh": None, "tariff_source": None,
        "emission_factor_kg_per_kwh": EF_DEFAULT, "emission_factor_year": EF_DEFAULT_YEAR,
        "emission_factor_source": EF_DEFAULT_SOURCE, "emission_factor_class": "DOCUMENTED_ESTIMATE",
        "operating_start_hour": 0, "operating_end_hour": 24,
        "demand_charge_aed_per_kw_month": None, "demand_charge_basis": None,
        "availability": None,
    }


def validate_settings(raw: dict[str, Any]) -> dict[str, Any]:
    s = {**default_settings(), **{k: v for k, v in (raw or {}).items() if k in default_settings()}}

    def num(k, lo, hi, allow_none=True, integer=False):
        v = s[k]
        if v is None or v == "":
            if not allow_none:
                raise SettingsError(f"{k} is required")
            s[k] = None
            return
        try:
            v = int(v) if integer else float(v)
        except (TypeError, ValueError):
            raise SettingsError(f"{k} must be a number")
        if v != v or v < lo or v > hi:
            raise SettingsError(f"{k} must be between {lo} and {hi}")
        s[k] = v

    num("tariff_aed_per_kwh", 0.0, 50.0)
    num("emission_factor_kg_per_kwh", 0.0, 2.0, allow_none=False)
    num("emission_factor_year", 1990, 2100, integer=True)
    num("operating_start_hour", 0, 23, allow_none=False, integer=True)
    num("operating_end_hour", 1, 24, allow_none=False, integer=True)
    num("demand_charge_aed_per_kw_month", 0.0, 10000.0)
    num("availability", 0.05, 1.0)
    if s["demand_charge_basis"] not in (None, "") and s["demand_charge_basis"] not in DEMAND_BASES:
        raise SettingsError(f"demand_charge_basis must be one of {', '.join(DEMAND_BASES)}")
    s["demand_charge_basis"] = s["demand_charge_basis"] or None
    if (s["demand_charge_aed_per_kw_month"] is None) != (s["demand_charge_basis"] is None):
        raise SettingsError("Enter both the demand-charge rate and how the utility measures peak demand, or neither.")
    if s["tariff_aed_per_kwh"] is not None and not (s.get("tariff_source") or "").strip():
        s["tariff_source"] = "Operator-entered"
    if (abs(s["emission_factor_kg_per_kwh"] - EF_DEFAULT) > 1e-12 or s["emission_factor_source"] != EF_DEFAULT_SOURCE) \
            and s["emission_factor_class"] == "DOCUMENTED_ESTIMATE" and abs(s["emission_factor_kg_per_kwh"] - EF_DEFAULT) > 1e-12:
        s["emission_factor_class"] = "OPERATOR_DECLARED"
    for k in ("tariff_source", "emission_factor_source"):
        if s[k] is not None:
            s[k] = str(s[k])[:240]
    if s["emission_factor_class"] not in ("DOCUMENTED_ESTIMATE", "OPERATOR_DECLARED", "VERIFIED"):
        s["emission_factor_class"] = "OPERATOR_DECLARED"
    return s


def get_settings(db: Session, context: str) -> dict[str, Any]:
    row = (db.query(OperatorSettingsDB).filter(OperatorSettingsDB.context == context)
           .order_by(OperatorSettingsDB.version.desc()).first())
    values = validate_settings(row.values if row else {})
    return {"context": context, "version": row.version if row else 0, "values": values,
            "updated_at": _iso(row.created_at) if row else None, "updated_by": row.created_by if row else None,
            "labels": settings_labels(values)}


def save_settings(db: Session, context: str, raw: dict[str, Any], user: Optional[str]) -> dict[str, Any]:
    values = validate_settings(raw)
    last = (db.query(OperatorSettingsDB).filter(OperatorSettingsDB.context == context)
            .order_by(OperatorSettingsDB.version.desc()).first())
    db.add(OperatorSettingsDB(context=context, version=(last.version + 1) if last else 1, values=values, created_by=user))
    db.commit()
    return get_settings(db, context)


def settings_labels(v: dict[str, Any]) -> dict[str, str]:
    return {
        "tariff": "Tariff not set" if v["tariff_aed_per_kwh"] is None else
                  f"{v['tariff_aed_per_kwh']:.4g} AED/kWh · {v.get('tariff_source') or 'operator-entered'}",
        "emissions": f"{v['emission_factor_kg_per_kwh']:.3f} kg CO₂e/kWh · {v['emission_factor_year'] or 'year not stated'} · "
                     + ("documented estimate (not verified for this site)" if v["emission_factor_class"] == "DOCUMENTED_ESTIMATE"
                        else "operator-declared" if v["emission_factor_class"] == "OPERATOR_DECLARED" else "verified"),
        "operating_window": "All day (24 h)" if (v["operating_start_hour"], v["operating_end_hour"]) in ((0, 24),)
                            else f"{v['operating_start_hour']:02d}:00–{v['operating_end_hour'] % 24:02d}:00 local",
        "demand_charge": "Not set" if v["demand_charge_aed_per_kw_month"] is None else
                         f"{v['demand_charge_aed_per_kw_month']:.4g} AED/kW/month · peak measured as {v['demand_charge_basis'].replace('_', ' ').lower()}",
    }


# ----------------------------------------------------------------------------- scenarios
def list_scenarios(db: Session, context: str) -> list[dict[str, Any]]:
    rows = (db.query(OutlookScenarioDB).filter(OutlookScenarioDB.context == context)
            .order_by(OutlookScenarioDB.scenario_id, OutlookScenarioDB.version.desc()).all())
    latest: dict[str, OutlookScenarioDB] = {}
    for r in rows:
        latest.setdefault(r.scenario_id, r)
    return [scenario_dict(r) for r in sorted(latest.values(), key=lambda r: r.created_at or datetime.min, reverse=True)
            if not r.deleted]


def get_scenario(db: Session, context: str, scenario_id: str) -> Optional[dict[str, Any]]:
    r = (db.query(OutlookScenarioDB).filter(OutlookScenarioDB.context == context, OutlookScenarioDB.scenario_id == scenario_id)
         .order_by(OutlookScenarioDB.version.desc()).first())
    return None if r is None or r.deleted else scenario_dict(r)


def save_scenario(db: Session, context: str, payload: dict[str, Any], user: Optional[str], scenario_id: Optional[str] = None) -> dict[str, Any]:
    sid = scenario_id or ("scn-" + uuid.uuid4().hex[:12])
    last = (db.query(OutlookScenarioDB).filter(OutlookScenarioDB.context == context, OutlookScenarioDB.scenario_id == sid)
            .order_by(OutlookScenarioDB.version.desc()).first())
    row = OutlookScenarioDB(scenario_id=sid, context=context, version=(last.version + 1) if last else 1, name=payload["name"],
                            is_example=bool(payload.get("is_example")), payload=payload, created_by=user)
    db.add(row)
    db.commit()
    db.refresh(row)
    return scenario_dict(row)


def delete_scenario(db: Session, context: str, scenario_id: str, user: Optional[str]) -> bool:
    cur = get_scenario(db, context, scenario_id)
    if cur is None:
        return False
    db.add(OutlookScenarioDB(scenario_id=scenario_id, context=context, version=cur["version"] + 1, name=cur["name"],
                             is_example=cur["is_example"], deleted=True, payload=cur["payload"], created_by=user))
    db.commit()
    return True


def scenario_dict(r: OutlookScenarioDB) -> dict[str, Any]:
    return {"scenario_id": r.scenario_id, "version": r.version, "name": r.name, "is_example": r.is_example,
            "payload": r.payload, "created_at": _iso(r.created_at), "created_by": r.created_by}


def record_evaluation(db: Session, context: str, scenario: dict[str, Any], result: dict[str, Any], user: Optional[str]) -> str:
    rid = "out-" + uuid.uuid4().hex[:16]
    db.add(OutlookRecordDB(record_id=rid, context=context, scenario_id=scenario["scenario_id"], scenario_version=scenario["version"],
                           input_checksum=result["input_checksum"], decision=result["decision"]["action"], result=result, created_by=user))
    db.commit()
    return rid


def list_records(db: Session, context: str, limit: int = 30) -> list[dict[str, Any]]:
    rows = db.query(OutlookRecordDB).filter(OutlookRecordDB.context == context).order_by(OutlookRecordDB.id.desc()).limit(limit).all()
    return [{"record_id": r.record_id, "scenario_id": r.scenario_id, "scenario_version": r.scenario_version,
             "input_checksum": r.input_checksum, "decision": r.decision, "created_at": _iso(r.created_at), "created_by": r.created_by}
            for r in rows]

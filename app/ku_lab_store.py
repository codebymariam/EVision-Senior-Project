"""Persistence for the KU Monthly Model Lab (additive tables in evision_ku).

Tables are created ONLY by ``create_ku_lab_tables`` (checkfirst / additive).
Nothing here drops, truncates or alters existing KU tables.

* ku_lab_import_runs / ku_lab_monthly_energy  — measured monthly evidence,
  never silently overwritten (same key + same checksum = skip, same key +
  different checksum = REJECT).
* ku_lab_forecast_runs   — every forecast vintage (Model Lab run), full provenance JSON.
* ku_lab_replay_state    — server-side replay clock per campus (hides future months).
* ku_lab_simulated_obs   — KU SIMULATED FUTURE observations, stored apart from measured data.
* ku_lab_whatif          — saved What-If scenarios.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import numpy as np
from sqlalchemy import Column, DateTime, Float, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Session, declarative_base

from app.ku_monthly import ImportRow, add_months, month_index

KULabBase = declarative_base()
KU_LAB_TABLES = ["ku_lab_import_runs", "ku_lab_monthly_energy", "ku_lab_forecast_runs",
                 "ku_lab_replay_state", "ku_lab_simulated_obs", "ku_lab_whatif"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


class KUImportRunDB(KULabBase):
    __tablename__ = "ku_lab_import_runs"
    import_run_id = Column(String(64), primary_key=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    source_files = Column(Text, nullable=False)
    rows_seen = Column(Integer, nullable=False, default=0)
    rows_inserted = Column(Integer, nullable=False, default=0)
    rows_skipped_identical = Column(Integer, nullable=False, default=0)
    rows_rejected = Column(Integer, nullable=False, default=0)
    status = Column(String(32), nullable=False)
    report = Column(Text, nullable=True)


class KUMonthlyEnergyDB(KULabBase):
    __tablename__ = "ku_lab_monthly_energy"
    __table_args__ = (UniqueConstraint("campus", "scope_type", "scope_id", "month", "source", name="uq_ku_lab_monthly_key"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    import_run_id = Column(String(64), nullable=False, index=True)
    month = Column(String(7), nullable=False, index=True)
    campus = Column(String(8), nullable=False, index=True)
    scope_type = Column(String(24), nullable=False)
    scope_id = Column(String(160), nullable=False)
    meter_id = Column(String(400), nullable=True)
    asset_id = Column(String(400), nullable=True)
    asset_link_evidence = Column(String(40), nullable=False, default="NONE")
    energy_kwh = Column(Float, nullable=True)
    source = Column(String(80), nullable=False)
    source_file = Column(String(400), nullable=False)
    source_ref = Column(String(200), nullable=True)
    quality_flag = Column(String(32), nullable=False)
    notes = Column(Text, nullable=True)
    row_sha256 = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class KUForecastRunDB(KULabBase):
    __tablename__ = "ku_lab_forecast_runs"
    forecast_run_id = Column(String(64), primary_key=True)
    campus = Column(String(8), nullable=False, index=True)
    scope = Column(String(40), nullable=False)
    forecast_vintage = Column(String(7), nullable=False, index=True)
    vintage_kind = Column(String(24), nullable=False)
    training_start = Column(String(7), nullable=True)
    training_end = Column(String(7), nullable=True)
    data_source_version = Column(String(40), nullable=False)
    config_hash = Column(String(24), nullable=False)
    status = Column(String(24), nullable=False)
    selected_model = Column(String(80), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    payload = Column(Text, nullable=False)


class KUReplayStateDB(KULabBase):
    __tablename__ = "ku_lab_replay_state"
    campus = Column(String(8), primary_key=True)
    mode = Column(String(24), nullable=False, default="HISTORICAL")      # HISTORICAL | REPLAY | SIMULATED_FUTURE
    forecast_mode = Column(String(24), nullable=False, default="FIXED_ORIGIN")  # FIXED_ORIGIN | ROLLING
    cutoff = Column(String(7), nullable=True)
    revealed_count = Column(Integer, nullable=False, default=0)
    sim_seed = Column(Integer, nullable=False, default=20260101)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class KUSimulatedObsDB(KULabBase):
    __tablename__ = "ku_lab_simulated_obs"
    __table_args__ = (UniqueConstraint("campus", "month", "sim_seed", "base_run_id", name="uq_ku_lab_sim"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    campus = Column(String(8), nullable=False)
    month = Column(String(7), nullable=False)
    sim_seed = Column(Integer, nullable=False)
    base_run_id = Column(String(64), nullable=False)
    simulated_kwh = Column(Float, nullable=False)
    method = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class KUWhatIfDB(KULabBase):
    __tablename__ = "ku_lab_whatif"
    scenario_id = Column(String(64), primary_key=True)
    campus = Column(String(8), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    payload = Column(Text, nullable=False)


def create_ku_lab_tables(engine) -> list[str]:
    """Additive: creates only the missing ku_lab_* tables. Returns the tables created."""
    from sqlalchemy import inspect

    before = set(inspect(engine).get_table_names())
    KULabBase.metadata.create_all(bind=engine, checkfirst=True)
    after = set(inspect(engine).get_table_names())
    return sorted(after - before)


def ku_lab_ready(engine) -> bool:
    from sqlalchemy import inspect

    names = set(inspect(engine).get_table_names())
    return all(t in names for t in KU_LAB_TABLES)


# ----------------------------------------------------------------------------- import
def import_rows(db: Session, rows: list[ImportRow], source_files: list[str], report: dict[str, Any] | None = None) -> dict[str, Any]:
    run_id = f"KUIMP-{utcnow().strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    inserted = skipped = 0
    rejected: list[dict[str, Any]] = []
    existing = {(r.campus, r.scope_type, r.scope_id, r.month, r.source): r.row_sha256
                for r in db.execute(select(KUMonthlyEnergyDB)).scalars()}
    for row in rows:
        k = row.key()
        sha = row.checksum()
        if k in existing:
            if existing[k] == sha:
                skipped += 1
            else:
                rejected.append({"key": list(k), "reason": "CONFLICT: a different value already exists for this key; existing evidence is not overwritten."})
            continue
        db.add(KUMonthlyEnergyDB(import_run_id=run_id, row_sha256=sha, **row.as_dict()))
        existing[k] = sha
        inserted += 1
    status = "COMPLETED" if not rejected else "COMPLETED_WITH_REJECTIONS"
    full = {**(report or {}), "rejected": rejected}
    db.add(KUImportRunDB(import_run_id=run_id, source_files=json.dumps(source_files), rows_seen=len(rows), rows_inserted=inserted,
                         rows_skipped_identical=skipped, rows_rejected=len(rejected), status=status, report=json.dumps(full, default=str)))
    db.commit()
    return {"import_run_id": run_id, "rows_seen": len(rows), "rows_inserted": inserted, "rows_skipped_identical": skipped,
            "rows_rejected": len(rejected), "rejected": rejected[:50], "status": status}


def monthly_rows(db: Session, campus: str | None = None) -> list[dict[str, Any]]:
    q = select(KUMonthlyEnergyDB)
    if campus:
        q = q.where(KUMonthlyEnergyDB.campus == campus)
    out = []
    for r in db.execute(q.order_by(KUMonthlyEnergyDB.month, KUMonthlyEnergyDB.scope_id)).scalars():
        out.append({c: getattr(r, c) for c in ("month", "campus", "scope_type", "scope_id", "meter_id", "asset_id",
                                               "asset_link_evidence", "energy_kwh", "source", "source_file", "source_ref",
                                               "quality_flag", "notes", "import_run_id")})
    return out


def import_runs(db: Session) -> list[dict[str, Any]]:
    rows = db.execute(select(KUImportRunDB).order_by(KUImportRunDB.created_at.desc())).scalars()
    return [{"import_run_id": r.import_run_id, "created_at": r.created_at.isoformat() if r.created_at else None,
             "source_files": json.loads(r.source_files), "rows_seen": r.rows_seen, "rows_inserted": r.rows_inserted,
             "rows_skipped_identical": r.rows_skipped_identical, "rows_rejected": r.rows_rejected, "status": r.status}
            for r in rows]


# ----------------------------------------------------------------------------- forecast runs
def save_run(db: Session, run: dict[str, Any]) -> None:
    if db.get(KUForecastRunDB, run["forecast_run_id"]) is not None:
        return  # deterministic id: identical inputs -> identical run; never overwrite a stored vintage
    db.add(KUForecastRunDB(
        forecast_run_id=run["forecast_run_id"], campus=run["campus"], scope=run["scope"],
        forecast_vintage=run["forecast_vintage"] or "", vintage_kind=run["vintage_kind"],
        training_start=run.get("training_start"), training_end=run.get("training_end"),
        data_source_version=run["data_source_version"], config_hash=run["config_hash"], status=run["status"],
        selected_model=(run.get("selected") or {}).get("key"), payload=json.dumps(run, default=str)))
    db.commit()


def load_run(db: Session, run_id: str) -> dict[str, Any] | None:
    r = db.get(KUForecastRunDB, run_id)
    return json.loads(r.payload) if r else None


def list_runs(db: Session, campus: str, config_hash: str | None = None, scope: str | None = None) -> list[dict[str, Any]]:
    """Stored vintages for a campus. With ``config_hash`` only runs from the current
    Model Lab configuration/environment are listed (older runs stay stored, untouched)."""
    q = select(KUForecastRunDB).where(KUForecastRunDB.campus == campus)
    if config_hash:
        q = q.where(KUForecastRunDB.config_hash == config_hash)
    if scope:
        q = q.where(KUForecastRunDB.scope == scope)
    rows = db.execute(q.order_by(KUForecastRunDB.forecast_vintage)).scalars()
    return [{"forecast_run_id": r.forecast_run_id, "forecast_vintage": r.forecast_vintage, "vintage_kind": r.vintage_kind,
             "training_start": r.training_start, "training_end": r.training_end, "status": r.status, "selected_model": r.selected_model,
             "data_source_version": r.data_source_version, "config_hash": r.config_hash, "scope": r.scope,
             "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]


# ----------------------------------------------------------------------------- replay state
def get_state(db: Session, campus: str) -> KUReplayStateDB:
    st = db.get(KUReplayStateDB, campus)
    if st is None:
        st = KUReplayStateDB(campus=campus, mode="HISTORICAL", forecast_mode="FIXED_ORIGIN", cutoff=None, revealed_count=0)
        db.add(st)
        db.commit()
    return st


def state_dict(st: KUReplayStateDB) -> dict[str, Any]:
    return {"campus": st.campus, "mode": st.mode, "forecast_mode": st.forecast_mode, "cutoff": st.cutoff,
            "revealed_count": st.revealed_count, "visible_through": add_months(st.cutoff, st.revealed_count) if st.cutoff else None,
            "sim_seed": st.sim_seed, "updated_at": st.updated_at.isoformat() if st.updated_at else None}


# ----------------------------------------------------------------------------- simulated future
def simulated_observations(db: Session, campus: str, base_run: dict[str, Any], seed: int, n: int) -> list[dict[str, Any]]:
    """Deterministic KU SIMULATED FUTURE months after the base run's cutoff (never mixed with measured)."""
    existing = {r.month: r for r in db.execute(select(KUSimulatedObsDB).where(
        KUSimulatedObsDB.campus == campus, KUSimulatedObsDB.sim_seed == seed,
        KUSimulatedObsDB.base_run_id == base_run["forecast_run_id"])).scalars()}
    rng = np.random.default_rng(seed)
    out = []
    from app.ku_model_lab import band_of
    for row in base_run["forecast"][:n]:
        m = row["target_month"]
        lo, hi = band_of(row["horizon_months"])
        errs = base_run.get("selected_validation_errors", {}).get(f"{lo}-{hi}", [])
        draw = float(rng.choice(np.asarray(errs))) if errs else 0.0
        val = max(0.0, row["p50_kwh"] + draw)
        if m not in existing:
            rec = KUSimulatedObsDB(campus=campus, month=m, sim_seed=seed, base_run_id=base_run["forecast_run_id"], simulated_kwh=round(val, 3),
                                   method="P50 of the base vintage + one resampled rolling-origin validation error (same horizon band); seeded")
            db.add(rec)
            existing[m] = rec
        out.append({"month": m, "kwh": existing[m].simulated_kwh, "source_label": "KU SIMULATED FUTURE", "series_label": "Simulated observed"})
    db.commit()
    return out


# ----------------------------------------------------------------------------- what-if
def save_scenario(db: Session, result: dict[str, Any]) -> None:
    if db.get(KUWhatIfDB, result["scenario_id"]) is None:
        db.add(KUWhatIfDB(scenario_id=result["scenario_id"], campus=result["campus"], name=result["name"], payload=json.dumps(result, default=str)))
        db.commit()


def list_scenarios(db: Session, campus: str) -> list[dict[str, Any]]:
    rows = db.execute(select(KUWhatIfDB).where(KUWhatIfDB.campus == campus).order_by(KUWhatIfDB.created_at)).scalars()
    return [json.loads(r.payload) for r in rows]


def visible_month_limit(state: dict[str, Any], last_measured: str | None) -> str | None:
    """Latest measured month the client may see under the replay clock."""
    if state["mode"] == "REPLAY" and state["cutoff"]:
        return state["visible_through"]
    if state["mode"] == "SIMULATED_FUTURE":
        return last_measured
    return last_measured


def months_between(a: str, b: str) -> int:
    return month_index(b) - month_index(a)

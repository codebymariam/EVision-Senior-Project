"""External Research API (tenant OTHERCOMPANY / database evision_othercompany only).

The server is the availability authority: ACN outcomes are released only when
replay_clock >= available_at, and forecasts only when issued_at <= clock.
KU logins receive HTTP 403 on every route in this module.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.research_logic import (
    HOUR,
    MIN_PAIRS_FOR_AGGREGATE_METRICS,
    REPLAY_SPEEDS,
    acn_iso,
    acn_record_view,
    apply_replay_control,
    as_utc,
    effective_replay_clock,
    emissions_total_single_horizon,
    forecast_metrics,
    join_forecasts_to_observations,
    urbanev_candidates,
    urbanev_gate_selection,
    utc_iso,
)
from app.research_models import (
    AcnForecastDB,
    AcnOutcomeDB,
    EvidencePassportDB,
    ReplayStateDB,
    ResearchDatasetDB,
    ResearchImportRunDB,
    ScenarioEventDB,
    SimulatorQuarantineDB,
    Team2DecisionRunDB,
    UrbanEvForecastDB,
)
from app.team1_import import NOT_INCLUDED
from app import team2_planning
from app.wording import n_of


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EVALUATION_ROOT = PROJECT_ROOT / "integrations" / "team1" / "historical" / "SDP_Team2" / "evaluation"
SIMULATOR_SOURCE_ID = "ALIA_LOGGER_SIMULATOR"
SIMULATOR_LABEL = "SIMULATED DATA — UPDATING LIVE"
TENANT_DISPLAY_NAME = "External Research"

router = APIRouter(prefix="/api/v1/research", tags=["External Research"])


def _tenant_db(authorization: Optional[str] = Header(default=None)):
    """Reuse app.main.get_db (token -> tenant session) without a circular import."""
    from app.main import get_db

    yield from get_db(authorization)


def tenant_session():
    return Depends(_tenant_db)


def require_research(db: Session) -> Session:
    if db.info.get("organization") != "OTHERCOMPANY":
        raise HTTPException(403, "External Research routes are only available to the External Research tenant (evision_othercompany).")
    return db


# ---------------------------------------------------------------- helpers

def _row_dict(row) -> dict:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


def _latest_import(db: Session) -> Optional[ResearchImportRunDB]:
    return db.query(ResearchImportRunDB).order_by(ResearchImportRunDB.id.desc()).first()


def _require_imported(db: Session, model, label: str):
    if db.query(model.id).first() is None:
        raise HTTPException(
            409,
            f"{label} has not been imported into External Research. Run scripts/import_team1_handoff.py.",
        )


def _acn_rows(db: Session, reconstruction: str) -> tuple[list[dict], dict[str, dict]]:
    forecasts = [
        _row_dict(row)
        for row in db.query(AcnForecastDB).filter(AcnForecastDB.reconstruction == reconstruction).all()
    ]
    if not forecasts:
        raise HTTPException(404, f"No ACN forecasts for reconstruction {reconstruction!r}")
    ids = [row["record_id"] for row in forecasts]
    outcomes = {
        row.record_id: _row_dict(row)
        for row in db.query(AcnOutcomeDB).filter(AcnOutcomeDB.record_id.in_(ids)).all()
    }
    return forecasts, outcomes


def _acn_bounds(forecasts: list[dict], outcomes: dict[str, dict]) -> tuple[datetime, datetime]:
    start = min(as_utc(row["issued_at"]) for row in forecasts)
    ends = [as_utc(row["available_at"]) for row in outcomes.values()] or [as_utc(row["target_end"]) for row in forecasts]
    return start, max(ends)


def _replay_state_row(db: Session, reconstruction: str, start: datetime) -> ReplayStateDB:
    key = f"ACN:{reconstruction}"
    row = db.query(ReplayStateDB).filter(ReplayStateDB.state_key == key).first()
    if row is None:
        row = ReplayStateDB(
            state_key=key,
            dataset_id="ACN",
            reconstruction=reconstruction,
            anchor_clock=start,
            anchor_wall=datetime.now(timezone.utc),
            is_playing=False,
            speed_hours_per_second=1.0,
            selected_horizon=1,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def _replay_state_dict(row: ReplayStateDB) -> dict:
    return {
        "anchor_clock": as_utc(row.anchor_clock),
        "anchor_wall": as_utc(row.anchor_wall),
        "is_playing": bool(row.is_playing),
        "speed_hours_per_second": float(row.speed_hours_per_second),
        "selected_horizon": int(row.selected_horizon or 1),
        "selected_record_id": row.selected_record_id,
        "latest_revealed_record_id": row.latest_revealed_record_id,
    }


def _current_clock(row: ReplayStateDB, start: datetime, end: datetime) -> tuple[datetime, bool]:
    return effective_replay_clock(
        row.anchor_clock, row.anchor_wall, bool(row.is_playing), float(row.speed_hours_per_second),
        start, end, datetime.now(timezone.utc),
    )


def _state_payload(row: ReplayStateDB, start: datetime, end: datetime, clock: datetime, finished: bool) -> dict:
    total_steps = int((end - start).total_seconds() // 3600)
    index = int((clock - start).total_seconds() // 3600)
    return {
        "dataset_id": "ACN",
        "reconstruction": row.reconstruction,
        "data_mode": "REPLAYED EXTERNAL",
        "replay_clock": acn_iso(clock),
        "replay_clock_utc": utc_iso(clock),
        "start": acn_iso(start),
        "end": acn_iso(end),
        "step_index": index,
        "total_steps": total_steps,
        "is_playing": bool(row.is_playing) and not finished,
        "finished": finished,
        "speed_hours_per_second": float(row.speed_hours_per_second),
        "allowed_speeds": list(REPLAY_SPEEDS),
        "selected_horizon": int(row.selected_horizon or 1),
        "selected_record_id": row.selected_record_id,
        "latest_revealed_record_id": row.latest_revealed_record_id,
        "timezone": "America/Los_Angeles",
        "server_enforced": "Forecasts are returned only when issued_at <= replay_clock; outcomes only when available_at <= replay_clock.",
    }


# ---------------------------------------------------------------- context

@router.get("/context")
def research_context(db: Session = tenant_session()):
    require_research(db)
    datasets = {row.dataset_id: row for row in db.query(ResearchDatasetDB).all()}
    run = _latest_import(db)
    acn_count = db.query(func.count(AcnForecastDB.id)).scalar() or 0
    urbanev_count = db.query(func.count(UrbanEvForecastDB.id)).scalar() or 0
    events_count = db.query(func.count(ScenarioEventDB.id)).scalar() or 0
    reconstructions = [
        {"reconstruction": rec, "site": site}
        for rec, site in db.query(AcnForecastDB.reconstruction, AcnForecastDB.site).distinct().order_by(AcnForecastDB.reconstruction).all()
    ]
    zones = [value for (value,) in db.query(UrbanEvForecastDB.zone).distinct().order_by(UrbanEvForecastDB.zone).all()]
    return {
        "tenant_id": "OTHERCOMPANY",
        "tenant_display_name": TENANT_DISPLAY_NAME,
        "database": "evision_othercompany",
        "datasets": [
            {
                "dataset_id": "ACN",
                "display_name": "ACN Historical Replay",
                "data_mode": "REPLAYED EXTERNAL",
                "available": acn_count > 0,
                "record_count": acn_count,
                "sites": reconstructions,
                "status": datasets.get("ACN").integration_status if datasets.get("ACN") else "NOT IMPORTED",
            },
            {
                "dataset_id": "URBANEV",
                "display_name": "UrbanEV Trust Study",
                "data_mode": "HISTORICAL SOURCE CLOCK (UNVERIFIED TZ)",
                "available": urbanev_count > 0,
                "record_count": urbanev_count,
                "scenario_event_count": events_count,
                "zones": zones,
                "status": datasets.get("URBANEV").integration_status if datasets.get("URBANEV") else "NOT IMPORTED",
            },
            {
                "dataset_id": "SIMULATOR",
                "display_name": "Simulator",
                "data_mode": "SIMULATED",
                "available": True,
                "sites": [{"reconstruction": SIMULATOR_SOURCE_ID, "site": "SIMULATED DEVICE"}],
                "status": "EVision continuous simulator service (synthetic)",
            },
        ],
        "not_included": [NOT_INCLUDED],
        "latest_import": None if run is None else {
            "import_run_id": run.import_run_id,
            "status": run.status,
            "finished_at": run.finished_at,
            "discrepancies": run.discrepancies,
            "package_checksums_match": (run.checksum_verification or {}).get("all_match"),
        },
    }


@router.get("/imports/latest")
def latest_import(db: Session = tenant_session()):
    require_research(db)
    run = _latest_import(db)
    if run is None:
        return None
    return _row_dict(run)


# ---------------------------------------------------------------- ACN replay

@router.get("/acn/reconstructions")
def acn_reconstructions(db: Session = tenant_session()):
    require_research(db)
    _require_imported(db, AcnForecastDB, "ACN")
    rows = (
        db.query(AcnForecastDB.reconstruction, AcnForecastDB.site, func.count(AcnForecastDB.id))
        .group_by(AcnForecastDB.reconstruction, AcnForecastDB.site)
        .order_by(AcnForecastDB.reconstruction)
        .all()
    )
    labels = {
        "ACN_constrained": "power-constrained session reconstruction",
        "ACN_uniform": "uniform session reconstruction",
    }
    return [
        {
            "reconstruction": rec,
            "site": site,
            "display_name": f"{site} · {labels.get(rec, rec)}",
            "records": count,
            "note": "Two reconstructions of the same underlying ACN sessions; not independent sites.",
        }
        for rec, site, count in rows
    ]


@router.get("/acn/replay/state")
def acn_replay_state(reconstruction: str = Query(...), db: Session = tenant_session()):
    require_research(db)
    _require_imported(db, AcnForecastDB, "ACN")
    forecasts, outcomes = _acn_rows(db, reconstruction)
    start, end = _acn_bounds(forecasts, outcomes)
    row = _replay_state_row(db, reconstruction, start)
    clock, finished = _current_clock(row, start, end)
    return _state_payload(row, start, end, clock, finished)


class ReplayControl(BaseModel):
    reconstruction: str
    action: Literal["play", "pause", "next", "previous", "reset", "seek", "speed", "track", "horizon"]
    value: Optional[str | float | int] = None


@router.post("/acn/replay/control")
def acn_replay_control(request: ReplayControl, db: Session = tenant_session()):
    require_research(db)
    _require_imported(db, AcnForecastDB, "ACN")
    forecasts, outcomes = _acn_rows(db, request.reconstruction)
    start, end = _acn_bounds(forecasts, outcomes)
    row = _replay_state_row(db, request.reconstruction, start)
    now = datetime.now(timezone.utc)
    if request.action == "track":
        ids = {item["record_id"] for item in forecasts}
        if request.value is not None and str(request.value) not in ids:
            raise HTTPException(404, "record_id not found in this reconstruction")
        clock, _ = _current_clock(row, start, end)
        if request.value is not None:
            record = next(item for item in forecasts if item["record_id"] == str(request.value))
            if as_utc(record["issued_at"]) > clock:
                raise HTTPException(409, "Cannot track a forecast that has not been issued at the current replay time")
        row.selected_record_id = None if request.value is None else str(request.value)
    elif request.action == "horizon":
        try:
            horizon = int(request.value)
        except (TypeError, ValueError):
            raise HTTPException(422, "horizon value must be 1, 6 or 24")
        if horizon not in (1, 6, 24):
            raise HTTPException(422, "horizon value must be 1, 6 or 24")
        row.selected_horizon = horizon
    else:
        try:
            new = apply_replay_control(_replay_state_dict(row), request.action, start, end, now, request.value)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        row.anchor_clock = new["anchor_clock"]
        row.anchor_wall = new["anchor_wall"]
        row.is_playing = new["is_playing"]
        row.speed_hours_per_second = new["speed_hours_per_second"]
    row.updated_at = now
    db.commit()
    db.refresh(row)
    clock, finished = _current_clock(row, start, end)
    return _state_payload(row, start, end, clock, finished)


def _latest_issued_view(forecasts: list[dict], outcomes: dict[str, dict], horizon: int, clock: datetime) -> Optional[dict]:
    candidates = [row for row in forecasts if row["horizon_hours"] == horizon and as_utc(row["issued_at"]) <= clock]
    if not candidates:
        return None
    latest = max(candidates, key=lambda row: as_utc(row["issued_at"]))
    return acn_record_view(latest, outcomes.get(latest["record_id"]), clock)


def _latest_released_view(forecasts: list[dict], outcomes: dict[str, dict], horizon: int, clock: datetime) -> Optional[dict]:
    released = [
        row for row in forecasts
        if row["horizon_hours"] == horizon
        and row["record_id"] in outcomes
        and as_utc(outcomes[row["record_id"]]["available_at"]) <= clock
    ]
    if not released:
        return None
    latest = max(released, key=lambda row: as_utc(row["target_end"]))
    return acn_record_view(latest, outcomes[latest["record_id"]], clock)


@router.get("/acn/replay/frame")
def acn_replay_frame(
    reconstruction: str = Query(...),
    horizon: Optional[int] = Query(default=None),
    db: Session = tenant_session(),
):
    require_research(db)
    _require_imported(db, AcnForecastDB, "ACN")
    forecasts, outcomes = _acn_rows(db, reconstruction)
    start, end = _acn_bounds(forecasts, outcomes)
    row = _replay_state_row(db, reconstruction, start)
    clock, finished = _current_clock(row, start, end)
    selected_horizon = horizon or int(row.selected_horizon or 1)
    if selected_horizon not in (1, 6, 24):
        raise HTTPException(422, "horizon must be 1, 6 or 24")

    # Latest known observation = most recent released target hour (unique per target).
    released_by_target = {}
    for item in forecasts:
        outcome = outcomes.get(item["record_id"])
        if outcome is None or as_utc(outcome["available_at"]) > clock:
            continue
        released_by_target.setdefault(as_utc(item["target_end"]), (item, outcome))
    latest_observation = None
    if released_by_target:
        target, (item, outcome) = max(released_by_target.items(), key=lambda pair: pair[0])
        latest_observation = {
            "hour_ending": acn_iso(target),
            "hour_starting": acn_iso(item["target_start"]),
            "energy_kwh": float(outcome["recorded_kwh"]),
            "kind": outcome["kind"],
            "label": "HELD-OUT / REPLAYED ACTUAL DATA (reconstructed reference, not meter truth)",
            "available_at": acn_iso(outcome["available_at"]),
        }
    latest_record_id = None
    if released_by_target:
        latest_record_id = max(released_by_target.items(), key=lambda pair: pair[0])[1][0]["record_id"]
        if row.latest_revealed_record_id != latest_record_id:
            row.latest_revealed_record_id = latest_record_id
            db.commit()

    horizons = {}
    for h in (1, 6, 24):
        horizons[str(h)] = {
            "current": _latest_issued_view(forecasts, outcomes, h, clock),
            "latest_released": _latest_released_view(forecasts, outcomes, h, clock),
        }
    tracked = None
    if row.selected_record_id:
        record = next((item for item in forecasts if item["record_id"] == row.selected_record_id), None)
        if record is not None:
            tracked = acn_record_view(record, outcomes.get(record["record_id"]), clock)
    return {
        "state": _state_payload(row, start, end, clock, finished),
        "selected_horizon": selected_horizon,
        "latest_known_observation": latest_observation,
        "horizons": horizons,
        "tracked_forecast": tracked,
        "decisions": {
            "trust_action": "UNAVAILABLE",
            "infrastructure_action": "UNAVAILABLE",
            "note": "ACN transfer/investment decisions were not evaluated. Null means UNAVAILABLE (not ABSTAIN). No UrbanEV gate is attached.",
        },
        "semantics": {
            "target_kind": "single_hour_energy",
            "h24": "Energy in the individual target hour ending 24 h after issue — NOT next-day total energy.",
            "interval": "Calibrated 80% interval (interval80_lower/upper), distinct from raw P10/P90.",
        },
    }


@router.get("/acn/series")
def acn_series(
    reconstruction: str = Query(...),
    horizon: int = Query(default=1),
    lookback_hours: int = Query(default=48, ge=6, le=400),
    db: Session = tenant_session(),
):
    require_research(db)
    _require_imported(db, AcnForecastDB, "ACN")
    if horizon not in (1, 6, 24):
        raise HTTPException(422, "horizon must be 1, 6 or 24")
    forecasts, outcomes = _acn_rows(db, reconstruction)
    start, end = _acn_bounds(forecasts, outcomes)
    row = _replay_state_row(db, reconstruction, start)
    clock, finished = _current_clock(row, start, end)
    window_start = clock - timedelta(hours=lookback_hours)

    visible = [
        item for item in forecasts
        if item["horizon_hours"] == horizon and as_utc(item["issued_at"]) <= clock
        and as_utc(item["target_end"]) > window_start
    ]
    # Observations keyed by exact target instant; only released outcomes.
    observations = {}
    for item in forecasts:
        outcome = outcomes.get(item["record_id"])
        if outcome is None or as_utc(outcome["available_at"]) > clock:
            continue
        target = as_utc(item["target_end"])
        if target <= window_start:
            continue
        observations.setdefault(target, {"value": float(outcome["recorded_kwh"]), "available_at": as_utc(outcome["available_at"])})
    # Matching uses record_id: the outcome for THIS forecast record.
    joined = []
    for item in sorted(visible, key=lambda r: as_utc(r["target_end"])):
        outcome = outcomes.get(item["record_id"])
        released = outcome is not None and as_utc(outcome["available_at"]) <= clock
        actual = float(outcome["recorded_kwh"]) if released else None
        joined.append({
            "record_id": item["record_id"],
            "target_end": acn_iso(item["target_end"]),
            "issued_at": acn_iso(item["issued_at"]),
            "horizon_hours": horizon,
            "p50_kwh": item["p50"],
            "interval80_lower_kwh": item["interval80_lower"],
            "interval80_upper_kwh": item["interval80_upper"],
            "actual_kwh": actual,
            "actual_status": "RELEASED" if released else "NOT_YET_AVAILABLE",
            "available_at": acn_iso(outcome["available_at"]) if outcome else None,
            "error_kwh": (actual - item["p50"]) if released else None,
            "absolute_error_kwh": abs(actual - item["p50"]) if released else None,
            "is_future_target": as_utc(item["target_end"]) > clock,
        })
    return {
        "dataset_id": "ACN",
        "reconstruction": reconstruction,
        "data_mode": "REPLAYED EXTERNAL",
        "observed_label": "Replayed actual",
        "forecast_label": "Forecast P50",
        "horizon_hours": horizon,
        "replay_clock": acn_iso(clock),
        "observed": [
            {"target_end": acn_iso(target), "actual_kwh": value["value"]}
            for target, value in sorted(observations.items())
        ],
        "forecast_points": joined,
        "join_rule": "Forecast and outcome joined by record_id (reconstruction + origin + horizon); outcome shown only if available_at <= replay_clock.",
    }


@router.get("/acn/evaluation")
def acn_evaluation(reconstruction: str = Query(...), horizon: int = Query(default=1), db: Session = tenant_session()):
    require_research(db)
    _require_imported(db, AcnForecastDB, "ACN")
    if horizon not in (1, 6, 24):
        raise HTTPException(422, "horizon must be 1, 6 or 24")
    forecasts, outcomes = _acn_rows(db, reconstruction)
    start, end = _acn_bounds(forecasts, outcomes)
    row = _replay_state_row(db, reconstruction, start)
    clock, _ = _current_clock(row, start, end)
    pairs = []
    issued_points = []
    factor = None
    for item in forecasts:
        if item["horizon_hours"] != horizon:
            continue
        if as_utc(item["issued_at"]) <= clock:
            issued_points.append({"horizon": horizon, "target": item["target_end"], "p50": item["p50"]})
            factor = factor or item.get("emissions_factor_kg_per_kwh")
        outcome = outcomes.get(item["record_id"])
        if outcome is None or as_utc(outcome["available_at"]) > clock:
            continue
        pairs.append((float(outcome["recorded_kwh"]), float(item["p50"]), float(item["interval80_lower"]), float(item["interval80_upper"])))
    # v19.2: the only factor available is the UAE grid reference (EWEC 2024) supplied with Team 1's files. ACN is in
    # California (USA), so the result is a HYPOTHETICAL "if this energy were drawn from the UAE grid" figure, never a
    # statement about ACN's real emissions.
    emissions = emissions_total_single_horizon(issued_points, factor or 0.243)
    emissions["label"] = ("HYPOTHETICAL · UAE grid factor (EWEC 2024) applied to ACN (California, USA) forecast energy — "
                          "not the local grid's factor; forecast P50, issued to date, one horizon")
    emissions["factor_applicability"] = "HYPOTHETICAL_FOREIGN_GRID"
    emissions["factor_source"] = "UAE (EWEC 2024) reference supplied by Team 1" + ("" if factor else " — fallback; no factor in the ACN files")
    return {
        "dataset_id": "ACN",
        "reconstruction": reconstruction,
        "horizon_hours": horizon,
        "replay_clock": acn_iso(clock),
        "evaluation_kind": "FORECAST EVALUATION (replay to date)",
        **forecast_metrics(pairs),
        "emissions_proxy_total": emissions,
    }


def _read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@router.get("/acn/offline-evaluation")
def acn_offline_evaluation(reconstruction: str = Query(...), db: Session = tenant_session()):
    require_research(db)
    name = {"ACN_uniform": "ACN_uniform", "ACN_constrained": "ACN_constrained"}.get(reconstruction)
    if name is None:
        raise HTTPException(404, "Unknown reconstruction")
    return {
        "label": "OFFLINE RESEARCH EVALUATION (retrospective audit; never an online input)",
        "metrics": _read_csv(EVALUATION_ROOT / f"{name}_metrics.csv"),
        "calibration_audit": _read_csv(EVALUATION_ROOT / f"{name}_calibration_audit.csv"),
        "source_files": [f"SDP_Team2/evaluation/{name}_metrics.csv", f"SDP_Team2/evaluation/{name}_calibration_audit.csv"],
    }


# ---------------------------------------------------------------- UrbanEV

def _urbanev_row(db: Session, zone: str, history_days: int, task: str, origin: str) -> UrbanEvForecastDB:
    row = (
        db.query(UrbanEvForecastDB)
        .filter(
            UrbanEvForecastDB.zone == zone,
            UrbanEvForecastDB.history_days == history_days,
            UrbanEvForecastDB.task == task,
            UrbanEvForecastDB.origin_source_clock == origin,
        )
        .first()
    )
    if row is None:
        raise HTTPException(404, "No UrbanEV forecast for this zone/history_days/task/origin")
    return row


def _task_semantics(task: str) -> dict:
    if task in {"h1", "h6", "h24"}:
        hours = int(task[1:])
        return {
            "target_kind": "single_hour_energy",
            "label": f"+{hours}h target hour",
            "meaning": f"Energy in the individual hour ending {hours} h after the forecast origin (source clock). Not a multi-hour total.",
        }
    window = "hours 1–24" if task == "peak24" else "hours 25–48"
    return {
        "target_kind": "max_hourly_energy_in_window",
        "label": f"{task} · maximum hourly energy, {window}",
        "meaning": f"Maximum single-hour energy over {window} after the origin. Not instantaneous kW, not daily kWh, not a feeder or charger limit.",
    }


def _urbanev_view(row: UrbanEvForecastDB) -> dict:
    data = _row_dict(row)
    return {
        "dataset_id": "URBANEV",
        "data_mode": "HISTORICAL SOURCE CLOCK (UNVERIFIED TZ)",
        "zone": row.zone,
        "history_days": row.history_days,
        "history_note": "Target history available to the model (plus the separate 14-day validation and 14-day calibration blocks); not a zero-shot cold start.",
        "task": row.task,
        "task_semantics": _task_semantics(row.task),
        "origin_source_clock": row.origin_source_clock,
        "target_end_source_clock": row.target_end_source_clock,
        "clock_note": "UrbanEV source clock; timezone UNVERIFIED — not UTC.",
        "unit": "kWh",
        "anomaly_flag": row.anomaly_flag,
        "validation_choice": row.validation_choice,
        "scale_kwh": row.scale_kwh,
        "candidates": urbanev_candidates(data),
        "gate": urbanev_gate_selection(data),
        "outcome": {
            "status": "NOT_IN_EXPORT",
            "note": "The delivered UrbanEV export contains no future outcome labels. No actual is shown or inferred.",
        },
        "provenance": {
            "passport_id": row.passport_id,
            "source_filename": row.source_filename,
            "source_line": row.source_line,
            "row_checksum": row.row_checksum,
            "import_run_id": row.import_run_id,
        },
    }


@router.get("/urbanev/options")
def urbanev_options(db: Session = tenant_session()):
    require_research(db)
    _require_imported(db, UrbanEvForecastDB, "UrbanEV")
    zones = [z for (z,) in db.query(UrbanEvForecastDB.zone).distinct().order_by(UrbanEvForecastDB.zone).all()]
    histories = [h for (h,) in db.query(UrbanEvForecastDB.history_days).distinct().order_by(UrbanEvForecastDB.history_days).all()]
    tasks = [t for (t,) in db.query(UrbanEvForecastDB.task).distinct().all()]
    order = ["h1", "h6", "h24", "peak24", "peak48"]
    tasks = sorted(tasks, key=lambda t: order.index(t) if t in order else 99)
    origins = [
        o for (o,) in db.query(UrbanEvForecastDB.origin_source_clock)
        .filter(UrbanEvForecastDB.zone == zones[0], UrbanEvForecastDB.history_days == histories[0], UrbanEvForecastDB.task == tasks[0])
        .order_by(UrbanEvForecastDB.origin_source_clock).all()
    ]
    return {
        "zones": zones,
        "history_days": histories,
        "history_days_note": "Only the history budgets actually delivered in the research data are listed (no Day 0/1/3/7/30/60 stages were exported).",
        "tasks": [{"task": t, **_task_semantics(t)} for t in tasks],
        "origins": origins,
        "clock_note": "UrbanEV source clock; timezone UNVERIFIED — not UTC.",
    }


@router.get("/urbanev/record")
def urbanev_record(
    zone: str, history_days: int, task: str, origin: str,
    db: Session = tenant_session(),
):
    require_research(db)
    _require_imported(db, UrbanEvForecastDB, "UrbanEV")
    return _urbanev_view(_urbanev_row(db, zone, history_days, task, origin))


@router.get("/urbanev/series")
def urbanev_series(
    zone: str, history_days: int, task: str,
    db: Session = tenant_session(),
):
    require_research(db)
    _require_imported(db, UrbanEvForecastDB, "UrbanEV")
    rows = (
        db.query(UrbanEvForecastDB)
        .filter(UrbanEvForecastDB.zone == zone, UrbanEvForecastDB.history_days == history_days, UrbanEvForecastDB.task == task)
        .order_by(UrbanEvForecastDB.origin_source_clock)
        .all()
    )
    if not rows:
        raise HTTPException(404, "No UrbanEV rows for this selection")
    points = []
    for row in rows:
        gate = urbanev_gate_selection(_row_dict(row))
        points.append({
            "origin_source_clock": row.origin_source_clock,
            "target_end_source_clock": row.target_end_source_clock,
            "local_p50_kwh": row.local_p50,
            "local_lower_kwh": row.local_fixed_lo,
            "local_upper_kwh": row.local_fixed_hi,
            "transfer_p50_kwh": row.transfer_p50,
            "transfer_lower_kwh": row.transfer_fixed_lo,
            "transfer_upper_kwh": row.transfer_fixed_hi,
            "gate_action": row.gate_action,
            "selected_source": gate["selected_source"],
            "selected_p50_kwh": gate["selected"]["p50_kwh"] if gate["selected"] else None,
            "anomaly_flag": row.anomaly_flag,
        })
    return {
        "zone": zone, "history_days": history_days, "task": task,
        "task_semantics": _task_semantics(task),
        "points": points,
        "outcome_note": "No outcome labels in this export; this chart compares forecast sources only.",
    }


@router.get("/urbanev/gate-summary")
def urbanev_gate_summary(zone: Optional[str] = None, history_days: Optional[int] = None, db: Session = tenant_session()):
    require_research(db)
    _require_imported(db, UrbanEvForecastDB, "UrbanEV")
    query = db.query(UrbanEvForecastDB.task, UrbanEvForecastDB.gate_action, func.count(UrbanEvForecastDB.id))
    if zone:
        query = query.filter(UrbanEvForecastDB.zone == zone)
    if history_days:
        query = query.filter(UrbanEvForecastDB.history_days == history_days)
    summary: dict = {}
    for task, action, count in query.group_by(UrbanEvForecastDB.task, UrbanEvForecastDB.gate_action).all():
        summary.setdefault(task, {"TRANSFER": 0, "LOCAL": 0, "ABSTAIN": 0})[action] = count
    return {
        "zone": zone, "history_days": history_days,
        "by_task": summary,
        "rule_note": "Trust gate: TRANSFER if its validation RMSE beats LOCAL and the best seasonal baseline by 2%; else LOCAL if it beats the baseline by 2%; anomaly flag or interval width > 2x training mean -> ABSTAIN. A rule, not a probability.",
        "limitation": "The evaluated gate performed worse than monitoring-only on average under the study's illustrative assumptions.",
    }


@router.get("/urbanev/offline-evaluation")
def urbanev_offline_evaluation(zone: str, history_days: int, task: str, db: Session = tenant_session()):
    require_research(db)
    rows = [
        row for row in _read_csv(EVALUATION_ROOT / "UrbanEV_forecast_metrics.csv")
        if row.get("zone") == zone and str(row.get("history_days")) == str(history_days) and row.get("task") == task
    ]
    return {
        "label": "OFFLINE RESEARCH EVALUATION (retrospective metrics; not online inputs, no per-hour outcomes)",
        "rows": rows,
        "source_file": "SDP_Team2/evaluation/UrbanEV_forecast_metrics.csv",
    }


# ---------------------------------------------------------------- Team 1 scenarios

@router.get("/scenarios/episodes")
def scenario_episodes(zone: str, history_days: int, db: Session = tenant_session()):
    require_research(db)
    _require_imported(db, ScenarioEventDB, "Monitor/Invest scenario events")
    rows = (
        db.query(ScenarioEventDB)
        .filter(ScenarioEventDB.zone == zone, ScenarioEventDB.history_days == history_days)
        .order_by(ScenarioEventDB.scenario_episode_id, ScenarioEventDB.source_clock_time)
        .all()
    )
    episodes: dict[str, dict] = {}
    for row in rows:
        item = episodes.setdefault(row.scenario_episode_id, {
            "scenario_episode_id": row.scenario_episode_id,
            "zone": row.zone,
            "history_days": row.history_days,
            "start_source_clock": row.source_clock_time,
            "forecast_task": row.forecast_task,
            "capacity_percentile": row.capacity_percentile,
            "capacity_proxy_kwh": row.capacity_proxy_kwh,
            "upgrade_fraction": row.upgrade_fraction,
            "installation_cost_normalized_units": row.installation_cost_normalized_units,
            "lead_days": row.lead_days,
            "forecast_risk": row.forecast_risk,
            "actions": {"MONITOR": 0, "INVEST": 0, "ALREADY_INVESTED": 0},
            "invest_day": None,
        })
        item["actions"][row.action] = item["actions"].get(row.action, 0) + 1
        if row.action == "INVEST" and item["invest_day"] is None:
            item["invest_day"] = row.source_clock_time
    return {
        "label": "HISTORICAL SCENARIO DEMONSTRATION — research experiment (hypothetical; not real purchases, not KU decisions, not EVision planner output)",
        "episodes": sorted(episodes.values(), key=lambda e: (e["start_source_clock"], int(e["scenario_episode_id"].split("_")[-1]) if e["scenario_episode_id"].split("_")[-1].isdigit() else 0)),
    }


@router.get("/scenarios/episodes/{episode_id}")
def scenario_episode(episode_id: str, db: Session = tenant_session()):
    require_research(db)
    events = (
        db.query(ScenarioEventDB)
        .filter(ScenarioEventDB.scenario_episode_id == episode_id)
        .order_by(ScenarioEventDB.source_clock_time)
        .all()
    )
    if not events:
        raise HTTPException(404, "Unknown scenario_episode_id")
    joined = []
    for event in events:
        forecast = (
            db.query(UrbanEvForecastDB)
            .filter(
                UrbanEvForecastDB.zone == event.zone,
                UrbanEvForecastDB.history_days == event.history_days,
                UrbanEvForecastDB.task == event.forecast_task,
                UrbanEvForecastDB.origin_source_clock == event.source_clock_time,
            )
            .first()
        )
        gate = urbanev_gate_selection(_row_dict(forecast)) if forecast else None
        joined.append({
            "source_clock_time": event.source_clock_time,
            "historical_action": event.action,
            "upgrade_active": event.upgrade_active,
            "instruction": event.instruction,
            "joined_forecast": None if forecast is None else {
                "task": forecast.task,
                "task_semantics": _task_semantics(forecast.task),
                "gate_action": forecast.gate_action,
                "selected_source": gate["selected_source"],
                "selected": gate["selected"],
                "local_p50_kwh": forecast.local_p50,
                "transfer_p50_kwh": forecast.transfer_p50,
            },
            "join_key": "zone + history_days + forecast_task + source_clock_time = origin",
        })
    first = events[0]
    return {
        "label": "HISTORICAL SCENARIO DEMONSTRATION",
        "source": "Research experiment (monitor_invest_events.csv)",
        "not": ["a real infrastructure purchase", "a KU investment decision", "EVision planner output"],
        "scenario_episode_id": episode_id,
        "zone": first.zone,
        "history_days": first.history_days,
        "parameters": {
            "capacity_percentile": first.capacity_percentile,
            "capacity_proxy_kwh": first.capacity_proxy_kwh,
            "capacity_note": "Hourly-energy proxy from target-training daily-peak percentiles; not a physical charger limit.",
            "upgrade_fraction": first.upgrade_fraction,
            "installation_cost_normalized_units": first.installation_cost_normalized_units,
            "cost_note": "Normalized illustrative units, not currency.",
            "lead_days": first.lead_days,
            "forecast_risk": first.forecast_risk,
            "forecast_task": first.forecast_task,
        },
        "events": joined,
    }


# ---------------------------------------------------------------- passport

@router.get("/passport")
def evidence_passport(db: Session = tenant_session()):
    require_research(db)
    row = db.query(EvidencePassportDB).order_by(EvidencePassportDB.id.desc()).first()
    if row is None:
        raise HTTPException(409, "Forecast Evidence Passport has not been imported. Run scripts/import_team1_handoff.py.")
    content = row.content or {}
    acn = content.get("ACN_PROXY_V1", {})
    urbanev = content.get("URBANEV_TRANSFER_V1", {})
    emissions = content.get("emissions_evidence", {})
    return {
        "title": "Forecast Evidence Passport",
        "version": {
            "passport_version": content.get("version"),
            "created": content.get("created"),
            "status": content.get("status"),
            "sha256": row.sha256,
            "import_run_id": row.import_run_id,
            "source_filename": row.source_filename,
        },
        "provenance": [
            {"stream": "ACN", "passport_id": "ACN_PROXY_V1", "model": acn.get("model"), "data": acn.get("data"),
             "timezone": acn.get("timezone"), "data_quality": acn.get("data_quality"), "decisions": acn.get("decisions")},
            {"stream": "UrbanEV", "passport_id": "URBANEV_TRANSFER_V1", "data_kind": urbanev.get("data_kind"),
             "source_file": urbanev.get("source_file"), "source_sha256": urbanev.get("sha256"),
             "source_zones": urbanev.get("source_zones"), "target_zones": urbanev.get("target_zones"),
             "selection": urbanev.get("selection"), "clock": urbanev.get("clock"), "cuts": urbanev.get("cuts"),
             "history_days": urbanev.get("history_days"), "target_availability": urbanev.get("target_availability"),
             "validation_selection": urbanev.get("validation_selection")},
        ],
        "assumptions": {
            "trust_rule": content.get("trust_rule"),
            "decision_evidence": content.get("decision_evidence"),
            "emissions_factor": emissions.get("factor"),
            "emissions_main_assumptions": emissions.get("main_assumptions"),
            "time_contract": content.get("time_contract"),
        },
        "calibration": {
            "uncertainty": content.get("uncertainty"),
            "urbanev_gate_margin": urbanev.get("gate_margin"),
            "max_interval_width_over_training_mean": urbanev.get("max_interval_width_over_training_mean"),
            "audit_files": "Retrospective calibration audits are under evaluation/ (OFFLINE RESEARCH EVALUATION).",
        },
        "limitations": {
            "urbanev_upstream": urbanev.get("upstream_limit"),
            "decision_units": urbanev.get("decision_units"),
            "emissions": emissions.get("limitations"),
            "gate": (content.get("trust_rule") or {}).get("limitation"),
            "decision_evidence": (content.get("decision_evidence") or {}).get("limits"),
        },
        "required_before_deployment": content.get("required_before_deployment"),
        "team1_reported_results": {
            "label": "Reported in the research data (not re-validated)",
            **(content.get("known_results") or {}),
        },
        "code_sha256": content.get("code_sha256"),
        "evaluation_files": content.get("evaluation_files"),
        "raw": content,
    }


# ---------------------------------------------------------------- simulator

@router.get("/simulator/series")
def simulator_series(
    horizon: int = Query(default=1),
    lookback_hours: int = Query(default=48, ge=6, le=720),
    db: Session = tenant_session(),
):
    from app.models import Team1SimulatorForecastDB, Team1SimulatorHourDB

    require_research(db)
    if horizon not in (1, 6, 24):
        raise HTTPException(422, "horizon must be 1, 6 or 24")
    site_id = "OTHERCOMPANY_MAIN"
    latest = (
        db.query(Team1SimulatorHourDB)
        .filter(Team1SimulatorHourDB.site_id == site_id, Team1SimulatorHourDB.source_id == SIMULATOR_SOURCE_ID)
        .order_by(Team1SimulatorHourDB.timestamp_hour.desc())
        .first()
    )
    if latest is None:
        return {
            "dataset_id": "SIMULATOR", "data_mode": "SIMULATED", "status": "NO_SIMULATED_HOURS",
            "observed": [], "forecast_points": [], "simulated_now": None,
            "observed_label": "Simulated observed", "forecast_label": "Forecast P50",
        }
    now = as_utc(latest.timestamp_hour)
    window_start = now - timedelta(hours=lookback_hours)
    hours = (
        db.query(Team1SimulatorHourDB)
        .filter(
            Team1SimulatorHourDB.site_id == site_id,
            Team1SimulatorHourDB.source_id == SIMULATOR_SOURCE_ID,
            Team1SimulatorHourDB.timestamp_hour > window_start,
        )
        .order_by(Team1SimulatorHourDB.timestamp_hour)
        .all()
    )
    observations = {
        as_utc(row.timestamp_hour): {"value": row.energy_kwh, "available_at": as_utc(row.received_at), "is_bootstrap": row.is_bootstrap}
        for row in hours
    }
    forecasts = (
        db.query(Team1SimulatorForecastDB)
        .filter(
            Team1SimulatorForecastDB.site_id == site_id,
            Team1SimulatorForecastDB.source_id == SIMULATOR_SOURCE_ID,
            Team1SimulatorForecastDB.horizon_hours == horizon,
            Team1SimulatorForecastDB.target_hour_end > window_start,
        )
        .order_by(Team1SimulatorForecastDB.target_hour_end)
        .all()
    )
    points = join_forecasts_to_observations(
        [
            {
                "target": as_utc(row.target_hour_end), "issued": as_utc(row.issued_at), "horizon": row.horizon_hours,
                "p50": row.p50_kwh, "lower": row.interval80_lower_kwh, "upper": row.interval80_upper_kwh,
                "forecast_id": row.id, "model_run_id": row.model_run_id,
            }
            for row in forecasts
        ],
        observations,
        horizon,
    )
    matched = [p for p in points if p["matched"]]
    return {
        "dataset_id": "SIMULATOR",
        "data_mode": "SIMULATED",
        "display_label": SIMULATOR_LABEL,
        "observed_label": "Simulated observed",
        "forecast_label": "Forecast P50",
        "horizon_hours": horizon,
        "simulated_now": utc_iso(now),
        "display_timezone": "Asia/Dubai (simulation profile setting)",
        "observed": [
            {"timestamp_hour": utc_iso(stamp), "energy_kwh": value["value"], "is_bootstrap": value["is_bootstrap"]}
            for stamp, value in sorted(observations.items())
        ],
        "forecast_points": [
            {
                **{key: point[key] for key in ("horizon", "p50", "lower", "upper", "observed", "matched", "error", "absolute_error")},
                "target_hour_end": utc_iso(point["target"]),
                "issued_at": utc_iso(point["issued"]),
                "forecast_id": point.get("forecast_id"),
                "model_run_id": point.get("model_run_id"),
                "is_future_target": point["target"] > now,
            }
            for point in points
        ],
        "evaluation": forecast_metrics([(p["observed"], p["p50"], p["lower"], p["upper"]) for p in matched]),
        "join_rule": "Exact target_hour_end == completed timestamp_hour at one horizon; the observation must arrive after the forecast was issued. No nearest-time or positional matching.",
    }


@router.get("/simulator/quarantine")
def simulator_quarantine(limit: int = Query(default=100, ge=1, le=1000), db: Session = tenant_session()):
    require_research(db)
    rows = db.query(SimulatorQuarantineDB).order_by(SimulatorQuarantineDB.id.desc()).limit(limit).all()
    return [
        {
            "id": row.id, "source_id": row.source_id, "timestamp": row.timestamp_text,
            "energy_kwh": row.energy_kwh if (row.energy_kwh is None or math.isfinite(row.energy_kwh)) else None,
            "reasons": row.reasons, "alert_id": row.alert_id, "received_at": row.received_at,
            "validation_result": "QUARANTINED", "data_mode": "SIMULATED",
        }
        for row in rows
    ]


# ---------------------------------------------------------------- planning

class UrbanEvPlanningRef(BaseModel):
    zone: str
    history_days: int
    task: Literal["h1", "h6", "h24", "peak24", "peak48"]
    origin: str


class SimulatorPlanningRef(BaseModel):
    horizon_hours: Literal[1, 6, 24] = 1
    forecast_id: Optional[int] = None


class CustomProfile(BaseModel):
    display_name: str = Field(default="Custom research scenario", max_length=120)
    current_chargers: int = Field(ge=0, le=500)
    charger_rated_kw: float = Field(gt=0, le=1000, allow_inf_nan=False)
    availability_factor: float = Field(gt=0, le=1, allow_inf_nan=False)
    max_additional_chargers: int = Field(ge=0, le=200)
    feeder_limit_kw: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)


class PlanningRunRequest(BaseModel):
    dataset_id: Literal["URBANEV", "SIMULATOR", "ACN"]
    urbanev: Optional[UrbanEvPlanningRef] = None
    simulator: Optional[SimulatorPlanningRef] = None
    infrastructure_profile_id: Optional[str] = None
    custom_profile: Optional[CustomProfile] = None
    cost_basis: Literal["NORMALIZED"]
    capital_cost_per_added_charger: float = Field(ge=0, allow_inf_nan=False)
    unserved_penalty_per_kwh: float = Field(ge=0, allow_inf_nan=False)
    shortfall_event_penalty: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    cvar_alpha: float = Field(default=0.90, gt=0, lt=1, allow_inf_nan=False)
    risk_weight: float = Field(default=0.25, ge=0, allow_inf_nan=False)
    scenario_basis: Literal["calibrated_interval", "raw_quantiles"] = "calibrated_interval"
    scenario_weights: Literal["legacy_0.2_0.6_0.2", "swanson_0.3_0.4_0.3"] = "legacy_0.2_0.6_0.2"
    monitor_width_ratio_threshold: float = Field(default=0.60, gt=0, allow_inf_nan=False)
    optimizer_method: Literal["deterministic", "stochastic", "cvar"] = "cvar"
    planning_scenario_id: Optional[str] = Field(default=None, max_length=120)


def _resolve_profile(request: PlanningRunRequest) -> dict:
    if request.custom_profile is not None:
        custom = request.custom_profile
        return {
            "profile_id": "CUSTOM_SCENARIO",
            "tenant": "OTHERCOMPANY",
            "display_name": custom.display_name,
            "infrastructure_evidence_type": "SCENARIO",
            "evidence_scope": "User-entered research assumption for this run.",
            "current_chargers": custom.current_chargers,
            "charger_rated_kw": custom.charger_rated_kw,
            "availability_factor": custom.availability_factor,
            "max_additional_chargers": custom.max_additional_chargers,
            "feeder_limit_kw": custom.feeder_limit_kw,
            "fields": {
                "charger_inventory": {"status": "SCENARIO"},
                "rated_power": {"status": "SCENARIO"},
                "availability_factor": {"status": "SENSITIVITY"},
                "feeder_or_transformer_limit": {"status": "SCENARIO" if custom.feeder_limit_kw else "UNKNOWN"},
            },
        }
    if not request.infrastructure_profile_id:
        raise HTTPException(422, "Provide infrastructure_profile_id or custom_profile (explicit capacity assumptions are required).")
    profile = team2_planning.profile_by_id(request.infrastructure_profile_id)
    if profile is None or profile.get("tenant") != "OTHERCOMPANY":
        raise HTTPException(404, "Unknown External Research infrastructure profile")
    return profile


@router.get("/planning/profiles")
def planning_profiles(db: Session = tenant_session()):
    require_research(db)
    return {
        "profiles": [p for p in team2_planning.load_profiles() if p.get("tenant") == "OTHERCOMPANY"],
        "scenario_weight_sets": team2_planning.SCENARIO_WEIGHT_SETS,
        "scenario_bases": team2_planning.SCENARIO_BASES,
        "methods": list(team2_planning.METHODS),
        "note": "All External Research infrastructure is SCENARIO evidence. Costs must be NORMALIZED sensitivity units.",
    }


def _decision_row_to_dict(row: Team2DecisionRunDB) -> dict:
    data = _row_dict(row)
    data.pop("id", None)
    data["decision_layer"] = "INFRASTRUCTURE DECISION"
    data["trust_layer"] = "FORECAST TRUST ACTION"
    return data


@router.post("/planning/runs")
def create_planning_run(request: PlanningRunRequest, db: Session = tenant_session()):
    from app.models import Team1SimulatorForecastDB, Team1SimulatorHourDB

    require_research(db)
    if request.dataset_id == "ACN":
        raise HTTPException(
            422,
            "ACN transfer/investment decisions are UNAVAILABLE in the research data; planning is offered for UrbanEV and the Simulator only.",
        )
    profile = _resolve_profile(request)
    costs = {
        "cost_basis": request.cost_basis,
        "capital_cost_per_added_charger": request.capital_cost_per_added_charger,
        "unserved_penalty_per_kwh": request.unserved_penalty_per_kwh,
        "shortfall_event_penalty": request.shortfall_event_penalty,
    }
    risk = {
        "cvar_alpha": request.cvar_alpha,
        "risk_weight": request.risk_weight,
        "scenario_basis": request.scenario_basis,
        "scenario_weights": request.scenario_weights,
        "monitor_width_ratio_threshold": request.monitor_width_ratio_threshold,
    }
    extra_warnings: list[str] = []
    if request.dataset_id == "URBANEV":
        if request.urbanev is None:
            raise HTTPException(422, "urbanev reference (zone, history_days, task, origin) is required")
        ref = request.urbanev
        row = _urbanev_row(db, ref.zone, ref.history_days, ref.task, ref.origin)
        view = _urbanev_view(row)
        gate = view["gate"]
        values = None
        if gate["selected"]:
            prefix = gate["selected_source"].lower()
            values = {
                "p50_kwh": gate["selected"]["p50_kwh"],
                "interval_lower_kwh": gate["selected"]["interval_lower_kwh"],
                "interval_upper_kwh": gate["selected"]["interval_upper_kwh"],
                "p10_kwh": getattr(row, f"{prefix}_p10"),
                "p90_kwh": getattr(row, f"{prefix}_p90"),
                "interval_kind": "Fixed planning interval",
                "unit": "kWh",
            }
        kwargs = dict(
            dataset_id="URBANEV", stream_type="TRUST_STUDY", data_mode=view["data_mode"],
            site_or_zone=row.zone, history_days=row.history_days, task_or_horizon=row.task,
            target_kind=view["task_semantics"]["target_kind"],
            forecast_reference={
                "zone": row.zone, "history_days": row.history_days, "task": row.task,
                "origin_source_clock": row.origin_source_clock, "row_checksum": row.row_checksum,
                "import_run_id": row.import_run_id, "source_filename": row.source_filename, "source_line": row.source_line,
            },
            trust_action=gate["trust_action"], selected_forecast_source=gate["selected_source"],
            forecast_values=values,
        )
    else:
        ref = request.simulator or SimulatorPlanningRef()
        query = db.query(Team1SimulatorForecastDB).filter(
            Team1SimulatorForecastDB.site_id == "OTHERCOMPANY_MAIN",
            Team1SimulatorForecastDB.source_id == SIMULATOR_SOURCE_ID,
            Team1SimulatorForecastDB.horizon_hours == ref.horizon_hours,
        )
        if ref.forecast_id is not None:
            forecast = query.filter(Team1SimulatorForecastDB.id == ref.forecast_id).first()
        else:
            forecast = query.order_by(Team1SimulatorForecastDB.origin.desc()).first()
        if forecast is None:
            raise HTTPException(404, "No simulator forecast is available for planning")
        latest_hour = (
            db.query(Team1SimulatorHourDB)
            .filter(Team1SimulatorHourDB.site_id == "OTHERCOMPANY_MAIN", Team1SimulatorHourDB.source_id == SIMULATOR_SOURCE_ID)
            .order_by(Team1SimulatorHourDB.timestamp_hour.desc()).first()
        )
        if latest_hour is not None and as_utc(latest_hour.timestamp_hour) != as_utc(forecast.origin):
            extra_warnings.append(
                f"STALE FORECAST: issued for origin {forecast.origin_iso}; latest simulated observation is {latest_hour.timestamp_iso}."
            )
        kwargs = dict(
            dataset_id="SIMULATOR", stream_type="SIMULATED_STREAM", data_mode="SIMULATED",
            site_or_zone=SIMULATOR_SOURCE_ID, history_days=None, task_or_horizon=f"h{ref.horizon_hours}",
            target_kind="single_hour_energy",
            forecast_reference={
                "forecast_id": forecast.id, "origin": forecast.origin_iso, "issued_at": forecast.issued_at_iso,
                "target_hour_end": forecast.target_hour_end_iso, "model_run_id": forecast.model_run_id,
                "model_version": forecast.model_version,
            },
            trust_action="NOT_EVALUATED", selected_forecast_source="TEAM1_SIMULATOR_MODEL",
            forecast_values={
                "p50_kwh": forecast.p50_kwh,
                "interval_lower_kwh": forecast.interval80_lower_kwh,
                "interval_upper_kwh": forecast.interval80_upper_kwh,
                "p10_kwh": forecast.p10_kwh, "p90_kwh": forecast.p90_kwh,
                "interval_kind": "Calibrated 80% interval (CQR)", "unit": "kWh",
            },
        )
    try:
        record = team2_planning.plan(
            **kwargs, profile=profile, costs=costs, risk=risk,
            primary_method=request.optimizer_method, planning_scenario_id=request.planning_scenario_id,
        )
    except team2_planning.PlanningInputError as exc:
        raise HTTPException(422, str(exc))
    record["warnings"].extend(extra_warnings)
    row = Team2DecisionRunDB(**{
        **{key: value for key, value in record.items() if key != "created_at"},
        "created_at": datetime.fromisoformat(record["created_at"]),
    })
    db.add(row)
    db.commit()
    db.refresh(row)
    return _decision_row_to_dict(row)


@router.get("/planning/runs")
def list_planning_runs(dataset_id: Optional[str] = None, limit: int = Query(default=50, ge=1, le=1000), db: Session = tenant_session()):
    require_research(db)
    query = db.query(Team2DecisionRunDB)
    if dataset_id:
        query = query.filter(Team2DecisionRunDB.dataset_id == dataset_id.upper())
    return [_decision_row_to_dict(row) for row in query.order_by(Team2DecisionRunDB.id.desc()).limit(limit).all()]


def _run_or_404(db: Session, run_id: str) -> Team2DecisionRunDB:
    row = db.query(Team2DecisionRunDB).filter(Team2DecisionRunDB.decision_run_id == run_id).first()
    if row is None:
        raise HTTPException(404, "Unknown decision_run_id")
    return row


@router.get("/planning/runs/{run_id}")
def get_planning_run(run_id: str, db: Session = tenant_session()):
    require_research(db)
    return _decision_row_to_dict(_run_or_404(db, run_id))


def _realized_for(db: Session, row: Team2DecisionRunDB) -> dict:
    from app.models import Team1SimulatorHourDB

    if row.dataset_id != "SIMULATOR":
        return {"status": "OUTCOME_NOT_AVAILABLE", "reason": "UrbanEV export contains no outcome labels; realized planning loss cannot be computed online."}
    target = (row.forecast_reference or {}).get("target_hour_end")
    if not target:
        return {"status": "NOT_EVALUABLE", "reason": "Run has no target hour reference."}
    stamp = as_utc(datetime.fromisoformat(target))
    observation = (
        db.query(Team1SimulatorHourDB)
        .filter(Team1SimulatorHourDB.site_id == "OTHERCOMPANY_MAIN", Team1SimulatorHourDB.source_id == SIMULATOR_SOURCE_ID,
                Team1SimulatorHourDB.timestamp_hour == stamp)
        .first()
    )
    if observation is None:
        return {"status": "OUTCOME_NOT_YET_OBSERVED", "target_hour_end": target}
    record = _decision_row_to_dict(row)
    result = team2_planning.realized_outcome(record, float(observation.energy_kwh))
    result["label"] = "SIMULATED software-test planning outcome — not evidence of real-world planning performance"
    result["target_hour_end"] = target
    return result


@router.get("/planning/runs/{run_id}/realized")
def planning_run_realized(run_id: str, db: Session = tenant_session()):
    require_research(db)
    return _realized_for(db, _run_or_404(db, run_id))


# ---------------------------------------------------------------- export

EXPORT_COLUMNS = [
    "decision_run_id", "planning_scenario_id", "created_at", "dataset_id", "data_mode", "site_or_zone", "history_days",
    "task_or_horizon", "target_kind", "forecast_reference", "trust_action", "selected_forecast_source",
    "local_p50_kwh", "transfer_p50_kwh", "p10_kwh", "p50_kwh", "p90_kwh", "interval_lower_kwh", "interval_upper_kwh",
    "infrastructure_profile_id", "infrastructure_evidence_type", "candidate_count", "cost_assumptions",
    "capacity_assumptions", "optimizer_method", "cvar_alpha", "risk_weight", "scenario_weights", "scenario_basis",
    "infrastructure_action", "action_rule_id", "status", "objective_value", "expected_shortfall_kwh", "tail_metric",
    "deterministic_added", "stochastic_added", "cvar_added", "warnings", "realized_status", "realized_loss", "regret",
    "input_checksum", "app_version",
]


def _export_rows(db: Session, dataset_id: Optional[str]) -> list[dict]:
    query = db.query(Team2DecisionRunDB)
    if dataset_id:
        query = query.filter(Team2DecisionRunDB.dataset_id == dataset_id.upper())
    rows = []
    for run in query.order_by(Team2DecisionRunDB.id.asc()).all():
        values = run.forecast_values_used or {}
        local_p50 = transfer_p50 = None
        if run.dataset_id == "URBANEV":
            ref = run.forecast_reference or {}
            forecast = (
                db.query(UrbanEvForecastDB)
                .filter(UrbanEvForecastDB.zone == ref.get("zone"), UrbanEvForecastDB.history_days == ref.get("history_days"),
                        UrbanEvForecastDB.task == ref.get("task"), UrbanEvForecastDB.origin_source_clock == ref.get("origin_source_clock"))
                .first()
            )
            if forecast is not None:
                local_p50, transfer_p50 = forecast.local_p50, forecast.transfer_p50
        realized = _realized_for(db, run)
        results = run.method_results or {}
        rows.append({
            "decision_run_id": run.decision_run_id,
            "planning_scenario_id": run.planning_scenario_id,
            "created_at": utc_iso(run.created_at),
            "dataset_id": run.dataset_id,
            "data_mode": run.data_mode,
            "site_or_zone": run.site_or_zone,
            "history_days": run.history_days,
            "task_or_horizon": run.task_or_horizon,
            "target_kind": run.target_kind,
            "forecast_reference": json.dumps(run.forecast_reference, sort_keys=True),
            "trust_action": run.trust_action,
            "selected_forecast_source": run.selected_forecast_source,
            "local_p50_kwh": local_p50,
            "transfer_p50_kwh": transfer_p50,
            "p10_kwh": values.get("p10_kwh"),
            "p50_kwh": values.get("p50_kwh"),
            "p90_kwh": values.get("p90_kwh"),
            "interval_lower_kwh": values.get("interval_lower_kwh"),
            "interval_upper_kwh": values.get("interval_upper_kwh"),
            "infrastructure_profile_id": run.infrastructure_profile_id,
            "infrastructure_evidence_type": run.infrastructure_evidence_type,
            "candidate_count": len(run.candidate_actions or []),
            "cost_assumptions": json.dumps(run.cost_assumptions, sort_keys=True),
            "capacity_assumptions": json.dumps(run.capacity_assumptions, sort_keys=True),
            "optimizer_method": run.optimizer_method,
            "cvar_alpha": (run.risk_parameters or {}).get("cvar_alpha"),
            "risk_weight": (run.risk_parameters or {}).get("risk_weight"),
            "scenario_weights": (run.risk_parameters or {}).get("scenario_weights"),
            "scenario_basis": (run.risk_parameters or {}).get("scenario_basis"),
            "infrastructure_action": run.infrastructure_action,
            "action_rule_id": run.action_rule_id,
            "status": run.status,
            "objective_value": run.objective_value,
            "expected_shortfall_kwh": run.expected_shortfall_kwh,
            "tail_metric": run.tail_metric,
            "deterministic_added": (results.get("deterministic") or {}).get("selected_added_chargers"),
            "stochastic_added": (results.get("stochastic") or {}).get("selected_added_chargers"),
            "cvar_added": (results.get("cvar") or {}).get("selected_added_chargers"),
            "warnings": " | ".join(run.warnings or []),
            "realized_status": realized.get("status"),
            "realized_loss": realized.get("realized_loss"),
            "regret": realized.get("regret"),
            "input_checksum": run.input_checksum,
            "app_version": run.app_version,
        })
    return rows


@router.get("/export/decision-runs.csv")
def export_decision_runs_csv(dataset_id: Optional[str] = None, db: Session = tenant_session()):
    require_research(db)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS)
    writer.writeheader()
    for row in _export_rows(db, dataset_id):
        writer.writerow(row)
    return Response(content=buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=evision_team2_decision_runs.csv"})


@router.get("/export/bundle")
def export_bundle(dataset_id: Optional[str] = None, db: Session = tenant_session()):
    require_research(db)
    runs = db.query(Team2DecisionRunDB)
    if dataset_id:
        runs = runs.filter(Team2DecisionRunDB.dataset_id == dataset_id.upper())
    full_runs = [_decision_row_to_dict(row) for row in runs.order_by(Team2DecisionRunDB.id.asc()).all()]
    imports = [_row_dict(row) for row in db.query(ResearchImportRunDB).order_by(ResearchImportRunDB.id.asc()).all()]
    passport = db.query(EvidencePassportDB).order_by(EvidencePassportDB.id.desc()).first()
    payload = {
        "bundle_kind": "EVision research-run export",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tenant": TENANT_DISPLAY_NAME,
        "database": "evision_othercompany",
        "dataset_filter": dataset_id,
        "import_runs": imports,
        "evidence_passport_sha256": passport.sha256 if passport else None,
        "decision_runs": full_runs,
        "flat_rows": _export_rows(db, dataset_id),
        "analysis_hooks": {
            "planning_regret": "Simulator runs include realized loss and regret once the target hour is observed; UrbanEV runs need offline outcomes (not in the export).",
            "local_vs_transfer": "UrbanEV rows include LOCAL and TRANSFER P50 for counterfactual planning comparisons.",
            "methods": "Every run stores deterministic, stochastic and CVaR selections under identical candidate sets.",
        },
        "disclaimer": "Research export. Infrastructure is SCENARIO evidence; costs are NORMALIZED. Not a KU investment decision.",
    }
    body = json.dumps(payload, default=str, sort_keys=True)
    payload["bundle_sha256"] = hashlib.sha256(body.encode()).hexdigest()
    return payload


# ---------------------------------------------------------------- system alerts

@router.get("/alerts/system")
def system_alerts(db: Session = tenant_session()):
    """Derived data-quality / forecasting / system alerts (deduplicated keys)."""
    from app.models import Team1SimulatorForecastDB, Team1SimulatorHourDB, Team1SimulatorStateDB

    require_research(db)
    alerts: dict[str, dict] = {}

    def add(key, category, severity, title, detail, dataset, timestamp=None, status="OPEN"):
        alerts.setdefault(key, {
            "key": key, "category": category, "severity": severity, "title": title, "detail": detail,
            "dataset": dataset, "timestamp": timestamp, "status": status,
        })

    run = _latest_import(db)
    if run is None:
        add("import:none", "System", "HIGH", "Research data not imported",
            "Run scripts/import_team1_handoff.py to load ACN, UrbanEV, scenarios and the passport.", "ALL")
    else:
        if run.status not in {"COMPLETED"}:
            add(f"import:{run.import_run_id}:status", "Data quality", "HIGH", f"Import {run.status}",
                "Some research-data rows were rejected or the import failed; see the import report.", "ALL", utc_iso(run.finished_at))
        for item in run.discrepancies or []:
            add(f"import:{run.import_run_id}:count:{item['stream']}", "Data quality", "MEDIUM",
                f"Count discrepancy: {item['stream']}",
                f"Documented {item['documented']}, file has {item['actual_rows_in_file']}.", "ALL", utc_iso(run.finished_at))
        if (run.checksum_verification or {}).get("all_match") is False:
            add(f"import:{run.import_run_id}:checksum", "Security", "HIGH", "Research data file checksum mismatch",
                "A handoff file does not match data_sha256.json.", "ALL", utc_iso(run.finished_at))

    site_id = "OTHERCOMPANY_MAIN"
    latest = (
        db.query(Team1SimulatorHourDB)
        .filter(Team1SimulatorHourDB.site_id == site_id, Team1SimulatorHourDB.source_id == SIMULATOR_SOURCE_ID)
        .order_by(Team1SimulatorHourDB.timestamp_hour.desc()).first()
    )
    state = (
        db.query(Team1SimulatorStateDB)
        .filter(Team1SimulatorStateDB.site_id == site_id, Team1SimulatorStateDB.source_id == SIMULATOR_SOURCE_ID)
        .first()
    )
    if latest is None:
        add("sim:no-data", "Data quality", "MEDIUM", "No simulated hours received",
            "Start simulator/team1_simulator_service.py --organization OTHERCOMPANY.", "SIMULATOR")
    else:
        if state is not None and state.service_status == "ERROR":
            add(f"sim:error:{state.last_error and hashlib.sha1(state.last_error.encode()).hexdigest()[:10]}", "Forecasting", "HIGH",
                "Simulator forecast service failure", state.last_error or "The service reported an error.", "SIMULATOR",
                utc_iso(state.updated_at))
        last_success = as_utc(state.last_successful_update_at) if state and state.last_successful_update_at else None
        tick = int(state.tick_seconds) if state else 60
        stale_after = max(300, tick * 3)
        age = (datetime.now(timezone.utc) - last_success).total_seconds() if last_success else None
        if age is None or age > stale_after:
            add("sim:stale", "Forecasting", "MEDIUM", "Simulator service stale",
                f"No successful forecast update within {stale_after} s (last success: {utc_iso(last_success) or 'never'}).",
                "SIMULATOR", utc_iso(last_success))
        newest_forecast = (
            db.query(Team1SimulatorForecastDB)
            .filter(Team1SimulatorForecastDB.site_id == site_id, Team1SimulatorForecastDB.source_id == SIMULATOR_SOURCE_ID)
            .order_by(Team1SimulatorForecastDB.origin.desc()).first()
        )
        if newest_forecast is None or as_utc(newest_forecast.origin) != as_utc(latest.timestamp_hour):
            add(f"sim:no-fresh-forecast:{latest.timestamp_iso}", "Forecasting", "MEDIUM", "Latest simulated hour has no forecast",
                f"Newest forecast origin: {newest_forecast.origin_iso if newest_forecast else 'none'}; latest hour: {latest.timestamp_iso}. The older forecast is not shown as fresh.",
                "SIMULATOR", latest.timestamp_iso)
    quarantined = db.query(func.count(SimulatorQuarantineDB.id)).scalar() or 0
    if quarantined:
        newest = db.query(SimulatorQuarantineDB).order_by(SimulatorQuarantineDB.id.desc()).first()
        add("sim:quarantine", "Data quality", "HIGH", f"{n_of(quarantined, 'simulated reading')} quarantined",
            f"Latest reasons: {', '.join(newest.reasons or [])}. Quarantined readings never feed forecasts.", "SIMULATOR",
            utc_iso(newest.received_at))
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "alerts": sorted(alerts.values(), key=lambda a: (order.get(a["severity"], 9), a["category"])),
        "categories": ["Critical", "Data quality", "Security", "Forecasting", "Planning", "System"],
    }

"""Idempotent importer for the Team 1 -> Team 2 handoff into External Research.

Design rules (see TEAM1_INTEGRATION_GUIDE.md):
* Raw files are read with the standard library so source strings, offsets and
  naive source clocks are preserved exactly.
* Every row gets a SHA-256 checksum of its canonical raw content.
* Same key + same checksum  -> skipped (idempotent re-run).
* Same key + different checksum -> rejected and reported (never overwritten).
* Invalid rows are rejected with a reason; they are never "fixed" silently.
* Documented counts are compared with actual counts; differences are reported,
  never padded or trimmed.

The caller decides which engine to use. The CLI wrapper
(scripts/import_team1_handoff.py) refuses any PostgreSQL database other than
``evision_othercompany``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy.orm import Session

from app.research_models import (
    AcnForecastDB,
    AcnOutcomeDB,
    EvidencePassportDB,
    ResearchBase,
    ResearchDatasetDB,
    ResearchImportRunDB,
    ScenarioEventDB,
    UrbanEvForecastDB,
)


IMPORTER_VERSION = "team2-import-1.0.0"

# Counts stated in Team2_Integration_Handoff.pdf (30 September 2026), page 2.
DOCUMENTED_COUNTS = {
    "acn_forecasts": 2016,
    "acn_outcomes": 2016,
    "urbanev_forecasts": 40320,
    "monitor_invest_events": 24192,
    "scenario_episodes": 3456,
}

ACN_HORIZONS = {1, 6, 24}
URBANEV_TASKS = {"h1", "h6", "h24", "peak24", "peak48"}
GATE_ACTIONS = {"TRANSFER", "LOCAL", "ABSTAIN"}
SCENARIO_ACTIONS = {"MONITOR", "INVEST", "ALREADY_INVESTED"}

DATASETS = [
    {
        "dataset_id": "ACN",
        "display_name": "ACN Historical Replay",
        "stream_type": "HISTORICAL_REPLAY",
        "data_mode": "REPLAYED EXTERNAL",
        "description": (
            "Two ACN session reconstructions (uniform, constrained) of Caltech_2; "
            "1h/6h/24h single-target-hour forecasts with calibrated 80% bounds. "
            "Outcomes are reconstructed reference readings, released only at available_at. "
            "Transfer/investment decisions were not evaluated on ACN (UNAVAILABLE, not ABSTAIN)."
        ),
    },
    {
        "dataset_id": "URBANEV",
        "display_name": "UrbanEV Trust Study",
        "stream_type": "TRUST_STUDY",
        "data_mode": "HISTORICAL SOURCE CLOCK (UNVERIFIED TZ)",
        "description": (
            "LOCAL vs TRANSFER forecasts with the trust-gate action for six target zones and "
            "14/28-day target histories. No future outcome labels in this export."
        ),
    },
    {
        "dataset_id": "SIMULATOR",
        "display_name": "Simulator",
        "stream_type": "SIMULATED_STREAM",
        "data_mode": "SIMULATED",
        "description": (
            "The hourly simulator via the EVision continuous service. "
            "Synthetic software-test data; never measured KU data."
        ),
    },
]

NOT_INCLUDED = {
    "dataset_id": "NORWAY",
    "display_name": "Norway",
    "integration_status": "NOT INCLUDED IN THE CURRENT RESEARCH DATA",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def row_checksum(raw: dict) -> str:
    canonical = json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _aware(text: str, field: str) -> datetime:
    if not isinstance(text, str) or not text:
        raise ValueError(f"{field} missing")
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} has no explicit UTC offset")
    return value.astimezone(timezone.utc)


def _naive_source_clock(text: str, field: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{field} missing")
    value = datetime.fromisoformat(text.strip())
    if value.tzinfo is not None:
        raise ValueError(f"{field} unexpectedly carries an offset; UrbanEV source clock must stay naive")
    return text.strip()


def _finite(value, field: str, nonnegative: bool = True) -> float:
    if value is None or value == "":
        raise ValueError(f"{field} missing")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field} not finite")
    if nonnegative and number < 0:
        raise ValueError(f"{field} negative")
    return number


def _optional_float(value):
    if value is None or value == "":
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _bool(value) -> bool | None:
    if value is None or value == "":
        return None
    text = str(value).strip().lower()
    if text in {"true", "1"}:
        return True
    if text in {"false", "0"}:
        return False
    raise ValueError(f"not a boolean: {value!r}")


class _Stream:
    def __init__(self, name: str):
        self.name = name
        self.read = 0
        self.inserted = 0
        self.skipped_identical = 0
        self.rejected = 0
        self.rejections: list[dict] = []

    def reject(self, line: int, key, reason: str):
        self.rejected += 1
        if len(self.rejections) < 50:
            self.rejections.append({"line": line, "key": str(key), "reason": reason})

    def as_dict(self):
        return {
            "read": self.read,
            "inserted": self.inserted,
            "skipped_identical": self.skipped_identical,
            "rejected": self.rejected,
            "rejection_samples": self.rejections,
        }


def _upsert_idempotent(db: Session, model, key_filter: dict, checksum: str, build: Callable, stream: _Stream, line: int):
    existing = db.query(model).filter_by(**key_filter).first()
    if existing is not None:
        if existing.row_checksum == checksum:
            stream.skipped_identical += 1
        else:
            stream.reject(line, key_filter, "CONFLICT: same key already stored with different content; not overwritten")
        return
    db.add(build())
    stream.inserted += 1


def locate_package(project_root: Path) -> dict:
    historical = Path(project_root) / "integrations" / "team1" / "historical" / "SDP_Team2"
    return {
        "historical_root": historical,
        "acn_forecasts": historical / "data" / "acn_forecasts.jsonl",
        "acn_outcomes": historical / "data" / "acn_outcomes.jsonl",
        "urbanev_forecasts": historical / "data" / "urbanev_forecasts.csv",
        "monitor_invest_events": historical / "data" / "monitor_invest_events.csv",
        "passport": historical / "Forecast_Evidence_Passport.json",
        "checksums": historical / "data_sha256.json",
    }


def verify_package_checksums(paths: dict) -> dict:
    result = {"manifest": str(paths["checksums"]), "files": {}, "all_match": None}
    if not paths["checksums"].is_file():
        result["all_match"] = False
        result["error"] = "data_sha256.json missing"
        return result
    manifest = json.loads(paths["checksums"].read_text(encoding="utf-8"))
    matches = []
    for relative, expected in manifest.items():
        file_path = paths["historical_root"] / relative
        if not file_path.is_file():
            result["files"][relative] = {"expected": expected, "actual": None, "match": False}
            matches.append(False)
            continue
        actual = sha256_file(file_path)
        result["files"][relative] = {"expected": expected, "actual": actual, "match": actual == expected}
        matches.append(actual == expected)
    result["all_match"] = all(matches) if matches else False
    return result


def import_acn(db: Session, paths: dict, run_id: str) -> tuple[_Stream, _Stream, list[str]]:
    forecasts = _Stream("acn_forecasts")
    outcomes = _Stream("acn_outcomes")
    warnings: list[str] = []
    seen_records: set[str] = set()
    forecast_meta: dict[str, datetime] = {}
    filename = "SDP_Team2/data/acn_forecasts.jsonl"
    with paths["acn_forecasts"].open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            forecasts.read += 1
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                forecasts.reject(line_no, None, f"CORRUPT_JSON: {exc}")
                continue
            record_id = raw.get("record_id")
            try:
                if not record_id:
                    raise ValueError("record_id missing")
                if record_id in seen_records:
                    raise ValueError("DUPLICATE record_id within file")
                horizon = int(raw.get("horizon_hours"))
                if horizon not in ACN_HORIZONS:
                    raise ValueError(f"unsupported horizon {horizon}")
                if raw.get("target_kind") != "single_hour_energy":
                    raise ValueError(f"target_kind must be single_hour_energy, got {raw.get('target_kind')!r}")
                if raw.get("energy_unit") != "kWh":
                    raise ValueError("energy_unit must be kWh")
                issued = _aware(raw.get("issued_at"), "issued_at")
                start = _aware(raw.get("target_start"), "target_start")
                end = _aware(raw.get("target_end"), "target_end")
                if (end - start).total_seconds() != 3600:
                    raise ValueError("target interval is not exactly one hour")
                if start < issued:
                    raise ValueError("target_start precedes issued_at")
                if (end - issued).total_seconds() != horizon * 3600:
                    raise ValueError("target_end is not issued_at + horizon")
                p10 = _finite(raw.get("p10"), "p10")
                p50 = _finite(raw.get("p50"), "p50")
                p90 = _finite(raw.get("p90"), "p90")
                lower = _finite(raw.get("interval80_lower"), "interval80_lower")
                upper = _finite(raw.get("interval80_upper"), "interval80_upper")
                if not (p10 <= p50 <= p90):
                    raise ValueError("quantiles out of order")
                if lower > upper:
                    raise ValueError("calibrated interval reversed")
                if raw.get("transfer_action") is not None or raw.get("monitor_invest_action") is not None:
                    warnings.append(f"{record_id}: ACN row carries a decision; Team 1 stated ACN decisions are null")
                emissions = raw.get("emissions_proxy") or {}
            except (TypeError, ValueError) as exc:
                forecasts.reject(line_no, record_id, str(exc))
                continue
            seen_records.add(record_id)
            forecast_meta[record_id] = end
            checksum = row_checksum(raw)

            def build(raw=raw, issued=issued, start=start, end=end, p10=p10, p50=p50, p90=p90,
                      lower=lower, upper=upper, horizon=horizon, emissions=emissions, line_no=line_no, checksum=checksum):
                return AcnForecastDB(
                    record_id=raw["record_id"],
                    passport_id=raw.get("passport_id") or "",
                    reconstruction=raw.get("dataset") or "",
                    site=raw.get("site") or "",
                    source_mode=raw.get("mode") or "",
                    issued_at=issued,
                    issued_at_text=raw["issued_at"],
                    target_start=start,
                    target_start_text=raw["target_start"],
                    target_end=end,
                    target_end_text=raw["target_end"],
                    source_timezone=raw.get("timezone") or "",
                    horizon_hours=horizon,
                    target_kind=raw["target_kind"],
                    energy_unit=raw["energy_unit"],
                    p10=p10, p50=p50, p90=p90,
                    interval80_lower=lower, interval80_upper=upper,
                    transfer_action=raw.get("transfer_action"),
                    monitor_invest_action=raw.get("monitor_invest_action"),
                    decision_status=raw.get("decision_status"),
                    emissions_p50_kg=_optional_float(emissions.get("p50_kgCO2")),
                    emissions_lower80_kg=_optional_float(emissions.get("lower80_kgCO2")),
                    emissions_upper80_kg=_optional_float(emissions.get("upper80_kgCO2")),
                    emissions_factor_kg_per_kwh=_optional_float(emissions.get("factor_kgCO2_kWh")),
                    emissions_factor_year=int(emissions["factor_year"]) if emissions.get("factor_year") else None,
                    emissions_factor_scope=emissions.get("factor_scope"),
                    source_filename=filename,
                    source_line=line_no,
                    row_checksum=checksum,
                    import_run_id=run_id,
                )

            _upsert_idempotent(db, AcnForecastDB, {"record_id": record_id}, checksum, build, forecasts, line_no)
    db.flush()

    filename = "SDP_Team2/data/acn_outcomes.jsonl"
    seen_outcomes: set[str] = set()
    with paths["acn_outcomes"].open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            outcomes.read += 1
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                outcomes.reject(line_no, None, f"CORRUPT_JSON: {exc}")
                continue
            record_id = raw.get("record_id")
            try:
                if not record_id:
                    raise ValueError("record_id missing")
                if record_id in seen_outcomes:
                    raise ValueError("DUPLICATE outcome record_id within file")
                if record_id not in forecast_meta and db.query(AcnForecastDB.id).filter_by(record_id=record_id).first() is None:
                    raise ValueError("outcome has no matching forecast record_id")
                available = _aware(raw.get("available_at"), "available_at")
                target_end = forecast_meta.get(record_id)
                if target_end is not None and available < target_end:
                    raise ValueError("available_at precedes the forecast target_end")
                recorded = _finite(raw.get("recorded_kwh"), "recorded_kwh")
            except (TypeError, ValueError) as exc:
                outcomes.reject(line_no, record_id, str(exc))
                continue
            seen_outcomes.add(record_id)
            checksum = row_checksum(raw)

            def build(raw=raw, available=available, recorded=recorded, line_no=line_no, checksum=checksum):
                return AcnOutcomeDB(
                    record_id=raw["record_id"],
                    available_at=available,
                    available_at_text=raw["available_at"],
                    recorded_kwh=recorded,
                    kind=raw.get("kind") or "",
                    source_filename=filename,
                    source_line=line_no,
                    row_checksum=checksum,
                    import_run_id=run_id,
                )

            _upsert_idempotent(db, AcnOutcomeDB, {"record_id": record_id}, checksum, build, outcomes, line_no)
    db.flush()
    return forecasts, outcomes, warnings


_URBANEV_FLOAT_FIELDS = {
    "scale_kwh": "scale_kwh",
    "Seasonal24": "seasonal24",
    "Seasonal168": "seasonal168",
    "LOCAL_unblended_d3": "local_unblended_d3",
    "TRANSFER_unblended_d3": "transfer_unblended_d3",
}
for _prefix in ("LOCAL", "TRANSFER"):
    for _suffix in ("p10", "p50", "p90", "fixed_lo", "fixed_hi", "rolling168_lo", "rolling168_hi", "rolling336_lo", "rolling336_hi"):
        _URBANEV_FLOAT_FIELDS[f"{_prefix}_{_suffix}"] = f"{_prefix.lower()}_{_suffix}"

URBANEV_REQUIRED_COLUMNS = [
    "passport_id", "mode", "zone", "history_days", "task", "origin", "target_end", "flag",
    "validation_choice", "gate_action", *_URBANEV_FLOAT_FIELDS.keys(),
]


def import_urbanev(db: Session, paths: dict, run_id: str) -> tuple[_Stream, set]:
    stream_stats = _Stream("urbanev_forecasts")
    keys: set = set()
    filename = "SDP_Team2/data/urbanev_forecasts.csv"
    existing = {
        (row.zone, row.history_days, row.task, row.origin_source_clock): row.row_checksum
        for row in db.query(
            UrbanEvForecastDB.zone, UrbanEvForecastDB.history_days, UrbanEvForecastDB.task,
            UrbanEvForecastDB.origin_source_clock, UrbanEvForecastDB.row_checksum,
        ).all()
    }
    pending = []
    with paths["urbanev_forecasts"].open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [column for column in URBANEV_REQUIRED_COLUMNS if column not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"UrbanEV export is missing required columns: {missing}")
        for line_no, raw in enumerate(reader, start=2):
            stream_stats.read += 1
            try:
                zone = raw["zone"].strip()
                history = int(raw["history_days"])
                task = raw["task"].strip()
                if task not in URBANEV_TASKS:
                    raise ValueError(f"unknown task {task!r}")
                origin = _naive_source_clock(raw["origin"], "origin")
                target_end = _naive_source_clock(raw["target_end"], "target_end")
                gate = raw["gate_action"].strip().upper()
                if gate not in GATE_ACTIONS:
                    raise ValueError(f"unknown gate_action {gate!r}")
                key = (zone, history, task, origin)
                if key in keys:
                    raise ValueError("DUPLICATE forecast key (zone, history_days, task, origin) within file")
                values = {}
                for source_name, column in _URBANEV_FLOAT_FIELDS.items():
                    values[column] = _optional_float(raw.get(source_name))
                for prefix in ("local", "transfer"):
                    p10, p50, p90 = values[f"{prefix}_p10"], values[f"{prefix}_p50"], values[f"{prefix}_p90"]
                    if None in (p10, p50, p90) or not (p10 <= p50 <= p90):
                        raise ValueError(f"{prefix.upper()} quantiles missing or out of order")
                    lo, hi = values[f"{prefix}_fixed_lo"], values[f"{prefix}_fixed_hi"]
                    if lo is None or hi is None or lo > hi:
                        raise ValueError(f"{prefix.upper()} fixed interval missing or reversed")
                flag = _bool(raw.get("flag"))
            except (KeyError, TypeError, ValueError) as exc:
                stream_stats.reject(line_no, (raw.get("zone"), raw.get("history_days"), raw.get("task"), raw.get("origin")), str(exc))
                continue
            keys.add(key)
            checksum = row_checksum(raw)
            if key in existing:
                if existing[key] == checksum:
                    stream_stats.skipped_identical += 1
                else:
                    stream_stats.reject(line_no, key, "CONFLICT: same key already stored with different content; not overwritten")
                continue
            pending.append(UrbanEvForecastDB(
                passport_id=raw["passport_id"],
                source_mode=raw["mode"],
                zone=zone,
                history_days=history,
                task=task,
                origin_source_clock=origin,
                target_end_source_clock=target_end,
                anomaly_flag=flag,
                validation_choice=raw.get("validation_choice") or None,
                gate_action=gate,
                source_filename=filename,
                source_line=line_no,
                row_checksum=checksum,
                import_run_id=run_id,
                **values,
            ))
            stream_stats.inserted += 1
            if len(pending) >= 2000:
                db.bulk_save_objects(pending)
                pending = []
    if pending:
        db.bulk_save_objects(pending)
    db.flush()
    return stream_stats, keys


def import_scenarios(db: Session, paths: dict, run_id: str, urbanev_keys: set) -> tuple[_Stream, int, int]:
    stats = _Stream("monitor_invest_events")
    filename = "SDP_Team2/data/monitor_invest_events.csv"
    if not urbanev_keys:
        urbanev_keys = {
            (row.zone, row.history_days, row.task, row.origin_source_clock)
            for row in db.query(
                UrbanEvForecastDB.zone, UrbanEvForecastDB.history_days,
                UrbanEvForecastDB.task, UrbanEvForecastDB.origin_source_clock,
            ).all()
        }
    existing = {
        (row.scenario_episode_id, row.source_clock_time): row.row_checksum
        for row in db.query(
            ScenarioEventDB.scenario_episode_id, ScenarioEventDB.source_clock_time, ScenarioEventDB.row_checksum
        ).all()
    }
    episodes: set = set()
    unjoined = 0
    seen: set = set()
    pending = []
    with paths["monitor_invest_events"].open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for line_no, raw in enumerate(reader, start=2):
            stats.read += 1
            try:
                episode = raw["scenario_episode_id"].strip()
                if not episode:
                    raise ValueError("scenario_episode_id missing")
                clock = _naive_source_clock(raw["source_clock_time"], "source_clock_time")
                action = raw["action"].strip().upper()
                if action not in SCENARIO_ACTIONS:
                    raise ValueError(f"unknown action {action!r}")
                zone = raw["zone"].strip()
                history = int(raw["history_days"])
                task = raw["forecast_task"].strip()
                key = (episode, clock)
                if key in seen:
                    raise ValueError("DUPLICATE (scenario_episode_id, source_clock_time)")
                if (zone, history, task, clock) not in urbanev_keys:
                    unjoined += 1
                    raise ValueError("does not join to an UrbanEV forecast on zone+history_days+forecast_task+source_clock_time")
            except (KeyError, TypeError, ValueError) as exc:
                stats.reject(line_no, (raw.get("scenario_episode_id"), raw.get("source_clock_time")), str(exc))
                continue
            seen.add(key)
            episodes.add(episode)
            checksum = row_checksum(raw)
            if key in existing:
                if existing[key] == checksum:
                    stats.skipped_identical += 1
                else:
                    stats.reject(line_no, key, "CONFLICT: same key already stored with different content; not overwritten")
                continue
            pending.append(ScenarioEventDB(
                scenario_episode_id=episode,
                passport_id=raw.get("passport_id") or "",
                zone=zone,
                history_days=history,
                source_clock_time=clock,
                source_timezone=raw.get("timezone") or None,
                source_mode=raw.get("mode") or "",
                action=action,
                capacity_percentile=int(raw["capacity_percentile"]) if raw.get("capacity_percentile") else None,
                capacity_proxy_kwh=_optional_float(raw.get("capacity_proxy_kwh")),
                upgrade_fraction=_optional_float(raw.get("upgrade_fraction")),
                installation_cost_normalized_units=_optional_float(raw.get("installation_cost_normalized_units")),
                lead_days=int(raw["lead_days"]) if raw.get("lead_days") else None,
                forecast_risk=raw.get("forecast_risk") or None,
                upgrade_active=_bool(raw.get("upgrade_active")),
                forecast_task=task,
                instruction=raw.get("instruction") or None,
                source_filename=filename,
                source_line=line_no,
                row_checksum=checksum,
                import_run_id=run_id,
            ))
            stats.inserted += 1
            if len(pending) >= 2000:
                db.bulk_save_objects(pending)
                pending = []
    if pending:
        db.bulk_save_objects(pending)
    db.flush()
    return stats, len(episodes), unjoined


def import_passport(db: Session, paths: dict, run_id: str) -> dict:
    path = paths["passport"]
    digest = sha256_file(path)
    content = json.loads(path.read_text(encoding="utf-8"))
    existing = db.query(EvidencePassportDB).filter_by(sha256=digest).first()
    if existing is not None:
        return {"status": "skipped_identical", "sha256": digest}
    db.add(EvidencePassportDB(
        version=str(content.get("version")),
        created_label=str(content.get("created")),
        status=str(content.get("status")),
        sha256=digest,
        content=content,
        source_filename="SDP_Team2/Forecast_Evidence_Passport.json",
        import_run_id=run_id,
    ))
    return {"status": "inserted", "sha256": digest}


def ensure_dataset_registry(db: Session, run_id: str, counts: dict):
    for item in DATASETS:
        row = db.query(ResearchDatasetDB).filter_by(dataset_id=item["dataset_id"]).first()
        if item["dataset_id"] == "SIMULATOR":
            status = "CONNECTED VIA EVISION SIMULATOR SERVICE (synthetic)"
        else:
            status = "IMPORTED"
        if row is None:
            db.add(ResearchDatasetDB(integration_status=status, import_run_id=run_id, **item))
        else:
            row.integration_status = status
            row.import_run_id = run_id


def run_import(engine, project_root: Path, log: Callable[[str], None] = print) -> dict:
    """Create research tables if needed and import the Team 1 package once."""
    ResearchBase.metadata.create_all(bind=engine)
    paths = locate_package(Path(project_root))
    for key in ("acn_forecasts", "acn_outcomes", "urbanev_forecasts", "monitor_invest_events", "passport"):
        if not paths[key].is_file():
            raise FileNotFoundError(f"Team 1 handoff file missing: {paths[key]}")
    run_id = "import-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    started = datetime.now(timezone.utc)
    checksums = verify_package_checksums(paths)
    file_checksums = {key: sha256_file(paths[key]) for key in ("acn_forecasts", "acn_outcomes", "urbanev_forecasts", "monitor_invest_events", "passport")}
    db = Session(bind=engine)
    run_row = ResearchImportRunDB(
        import_run_id=run_id,
        started_at=started,
        status="RUNNING",
        package_root=str(paths["historical_root"]),
        importer_version=IMPORTER_VERSION,
        file_checksums=file_checksums,
        checksum_verification=checksums,
        counts={},
        documented_counts=DOCUMENTED_COUNTS,
        discrepancies=[],
        errors=[],
    )
    db.add(run_row)
    db.commit()
    log(f"Import run {run_id} started; package checksums match manifest: {checksums.get('all_match')}")
    try:
        acn_forecasts, acn_outcomes, acn_warnings = import_acn(db, paths, run_id)
        log(f"ACN forecasts: {acn_forecasts.as_dict()['read']} read, {acn_forecasts.inserted} inserted, "
            f"{acn_forecasts.skipped_identical} skipped, {acn_forecasts.rejected} rejected")
        log(f"ACN outcomes: {acn_outcomes.read} read, {acn_outcomes.inserted} inserted, "
            f"{acn_outcomes.skipped_identical} skipped, {acn_outcomes.rejected} rejected")
        urbanev, urbanev_keys = import_urbanev(db, paths, run_id)
        log(f"UrbanEV forecasts: {urbanev.read} read, {urbanev.inserted} inserted, "
            f"{urbanev.skipped_identical} skipped, {urbanev.rejected} rejected")
        scenarios, episode_count, unjoined = import_scenarios(db, paths, run_id, urbanev_keys)
        log(f"Monitor/Invest events: {scenarios.read} read, {scenarios.inserted} inserted, "
            f"{scenarios.skipped_identical} skipped, {scenarios.rejected} rejected; {episode_count} episodes")
        passport = import_passport(db, paths, run_id)
        log(f"Evidence passport: {passport['status']}")
        counts = {
            "acn_forecasts": acn_forecasts.as_dict(),
            "acn_outcomes": acn_outcomes.as_dict(),
            "urbanev_forecasts": urbanev.as_dict(),
            "monitor_invest_events": scenarios.as_dict(),
            "scenario_episodes_in_file": episode_count,
            "scenario_events_without_forecast_join": unjoined,
            "passport": passport,
            "acn_warnings": acn_warnings[:50],
        }
        actual = {
            "acn_forecasts": acn_forecasts.read,
            "acn_outcomes": acn_outcomes.read,
            "urbanev_forecasts": urbanev.read,
            "monitor_invest_events": scenarios.read,
            "scenario_episodes": episode_count,
        }
        discrepancies = [
            {"stream": key, "documented": DOCUMENTED_COUNTS[key], "actual_rows_in_file": actual[key]}
            for key in DOCUMENTED_COUNTS
            if DOCUMENTED_COUNTS[key] != actual[key]
        ]
        ensure_dataset_registry(db, run_id, counts)
        rejected_total = acn_forecasts.rejected + acn_outcomes.rejected + urbanev.rejected + scenarios.rejected
        run_row.counts = counts
        run_row.discrepancies = discrepancies
        run_row.status = "COMPLETED" if rejected_total == 0 else "COMPLETED_WITH_REJECTIONS"
        run_row.finished_at = datetime.now(timezone.utc)
        db.commit()
        for item in discrepancies:
            log(f"COUNT DISCREPANCY {item['stream']}: documented {item['documented']}, file has {item['actual_rows_in_file']}")
        if not discrepancies:
            log("All documented handoff counts match the files.")
        return {
            "import_run_id": run_id,
            "status": run_row.status,
            "counts": counts,
            "actual_counts": actual,
            "documented_counts": DOCUMENTED_COUNTS,
            "discrepancies": discrepancies,
            "checksum_verification": checksums,
            "not_included": NOT_INCLUDED,
        }
    except Exception as exc:
        db.rollback()
        failed = db.query(ResearchImportRunDB).filter_by(import_run_id=run_id).first()
        if failed is not None:
            failed.status = "FAILED"
            failed.errors = [f"{type(exc).__name__}: {exc}"]
            failed.finished_at = datetime.now(timezone.utc)
            db.commit()
        raise
    finally:
        db.close()

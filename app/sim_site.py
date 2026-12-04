"""Virtual EV Charging Site — Alia Simulator (External Research, evision_othercompany only).

Pipeline: SIMULATED hourly reading → validation (existing /team1/simulator/hours) → Team 1 forecast adapter
(+1/+6/+24 h, P10/P50/P90, CQR 80% interval) → adapted trust rule → Team 2 CVaR optimizer → recommendation.

This module adds: a persisted simulation clock (play / pause / step / speed / reset), one continuous timeline,
the next-24-hour forecast path, forecast-vs-actual metrics with seasonal baselines, the adapted trust rule,
a versioned site configuration, the optimizer and its audit records, alerts and provenance.
Every reading here is SIMULATED; nothing is presented as a physical measurement or as KU data.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from app import site_optimizer as opt
from app.models import Team1SimulatorForecastDB, Team1SimulatorHourDB, Team1SimulatorStateDB
from app.research_models import SimSiteConfigDB, SimSiteControlDB, SimSiteDecisionDB, SimulatorQuarantineDB
from app.wording import n_of

SITE_ID = "OTHERCOMPANY_MAIN"
SOURCE_ID = "ALIA_LOGGER_SIMULATOR"
HOUR = timedelta(hours=1)
HORIZONS = (1, 6, 24)
SPEEDS = (1, 2, 5, 10, 30, 60, 300, 3600)          # real seconds per simulated hour
DEFAULT_SECONDS_PER_HOUR = 2.0
TRUST_WINDOW = 336                                 # matured forecasts per horizon (14 simulated days), Team 1 window
TRUST_MIN_PAIRS = 48
TRUST_MARGIN = 0.02                                # Team 1 validation margin
WIDTH_RULE = 2.0                                   # interval width > 2 × training mean → ABSTAIN (Team 1 rule)
HIGH_UNCERTAINTY_RATIO = 1.0                       # alert threshold (declared): 80% width ≥ P50
LABEL = "SIMULATED DATA — VIRTUAL CHARGING SITE"
TRUST_LABEL = "ADAPTED TEAM 1 GATE RULE · LOCAL vs seasonal baselines · NOT validated by Team 1 on simulator data"
MODEL_LABEL = "Team 1 method · Team 2 adapter (smoke-test settings)"
# Quarantine rows written by acceptance tests (fault injector, pipeline checks) are isolated from normal runs:
# they stay visible as test records but never raise operational alerts or trust anomaly flags.
ACCEPTANCE_MARKERS = ("simulator_fault_injector", "ACCEPTANCE_TEST", "pipeline-check")


# ----------------------------------------------------------------------------- helpers
def _utc(v) -> Optional[datetime]:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc)


def _iso(v) -> Optional[str]:
    v = _utc(v)
    return v.isoformat() if v else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def readings(db: Session) -> list[Team1SimulatorHourDB]:
    return (db.query(Team1SimulatorHourDB)
            .filter(Team1SimulatorHourDB.site_id == SITE_ID, Team1SimulatorHourDB.source_id == SOURCE_ID)
            .order_by(Team1SimulatorHourDB.timestamp_hour).all())


def forecasts(db: Session, since: Optional[datetime] = None) -> list[Team1SimulatorForecastDB]:
    q = db.query(Team1SimulatorForecastDB).filter(Team1SimulatorForecastDB.site_id == SITE_ID,
                                                  Team1SimulatorForecastDB.source_id == SOURCE_ID)
    if since is not None:
        q = q.filter(Team1SimulatorForecastDB.target_hour_end >= since)
    return q.order_by(Team1SimulatorForecastDB.origin).all()


def pairing_forecasts(db: Session) -> list:
    """Every forecast, but only the columns ``matured_pairs`` reads. Plain rows load several times faster than ORM
    objects, which matters once the simulator has issued ~100 000 forecasts."""
    F = Team1SimulatorForecastDB
    return (db.query(F.horizon_hours, F.target_hour_end, F.issued_at, F.origin, F.p50_kwh,
                     F.interval80_lower_kwh, F.interval80_upper_kwh)
            .filter(F.site_id == SITE_ID, F.source_id == SOURCE_ID)
            .order_by(F.origin).all())


def _state(db: Session) -> Optional[Team1SimulatorStateDB]:
    return (db.query(Team1SimulatorStateDB)
            .filter(Team1SimulatorStateDB.site_id == SITE_ID, Team1SimulatorStateDB.source_id == SOURCE_ID).first())


def _fc(row: Team1SimulatorForecastDB) -> dict[str, Any]:
    return {"forecast_id": row.id, "origin": _iso(row.origin), "issued_at": _iso(row.issued_at),
            "target_hour_end": _iso(row.target_hour_end), "horizon_hours": row.horizon_hours,
            "p10_kwh": row.p10_kwh, "p50_kwh": row.p50_kwh, "p90_kwh": row.p90_kwh,
            "interval80_lower_kwh": row.interval80_lower_kwh, "interval80_upper_kwh": row.interval80_upper_kwh,
            "model_name": row.model_name, "model_version": row.model_version, "model_run_id": row.model_run_id,
            "model_label": MODEL_LABEL, "calibration_method": row.calibration_method,
            "training_origin": _iso(row.training_origin)}


# ----------------------------------------------------------------------------- clock
def control(db: Session) -> SimSiteControlDB:
    row = (db.query(SimSiteControlDB)
           .filter(SimSiteControlDB.site_id == SITE_ID, SimSiteControlDB.source_id == SOURCE_ID).first())
    if row is None:
        # Several screens request this on sign-in. Initialize atomically so
        # concurrent requests never race on the unique site/source pair.
        dialect=db.get_bind().dialect.name
        if dialect in ("postgresql", "sqlite"):
            if dialect == "postgresql":
                from sqlalchemy.dialects.postgresql import insert
            else:
                from sqlalchemy.dialects.sqlite import insert
            db.execute(insert(SimSiteControlDB).values(site_id=SITE_ID,source_id=SOURCE_ID,status="PLAYING",
                       seconds_per_hour=DEFAULT_SECONDS_PER_HOUR,pending_steps=0,reset_generation=0)
                       .on_conflict_do_nothing(index_elements=["site_id","source_id"]))
            db.commit()
            row=db.query(SimSiteControlDB).filter_by(site_id=SITE_ID,source_id=SOURCE_ID).one()
        else:
            from sqlalchemy.exc import IntegrityError
            try:
                with db.begin_nested():
                    row=SimSiteControlDB(site_id=SITE_ID,source_id=SOURCE_ID,status="PLAYING",
                                         seconds_per_hour=DEFAULT_SECONDS_PER_HOUR,pending_steps=0,reset_generation=0)
                    db.add(row)
                    db.flush()
            except IntegrityError:
                row=db.query(SimSiteControlDB).filter_by(site_id=SITE_ID,source_id=SOURCE_ID).one()
            db.commit()
    return row


def control_dict(db: Session, row: Optional[SimSiteControlDB] = None) -> dict[str, Any]:
    row = row or control(db)
    rs = readings(db)
    live = [r for r in rs if not r.is_bootstrap]
    boot = [r for r in rs if r.is_bootstrap]
    return {
        "status": row.status, "seconds_per_hour": row.seconds_per_hour, "speeds": list(SPEEDS),
        "pending_steps": row.pending_steps, "reset_generation": row.reset_generation,
        "last_reset_at": _iso(row.last_reset_at), "last_reset_removed": row.last_reset_removed,
        "simulated_clock": _iso(rs[-1].timestamp_hour) if rs else None,
        "history_start": _iso(boot[0].timestamp_hour) if boot else (_iso(rs[0].timestamp_hour) if rs else None),
        "live_start": _iso(live[0].timestamp_hour) if live else None,
        "history_end": _iso(boot[-1].timestamp_hour) if boot else None,
        "history_hours": len(boot), "live_hours": len(live),
        "clock_note": "Simulated clock = end of the latest completed simulated hour. It is independent of wall-clock time.",
    }


def set_control(db: Session, action: str, *, seconds_per_hour: Optional[float] = None, steps: int = 1,
                confirm: bool = False, user: Optional[str] = None) -> dict[str, Any]:
    row = control(db)
    if action == "play":
        row.status = "PLAYING"
    elif action == "pause":
        row.status = "PAUSED"
        row.pending_steps = 0
    elif action == "step":
        if not 1 <= steps <= 24:
            raise HTTPException(400, "steps must be 1–24")
        row.status = "PAUSED"
        row.pending_steps = min(24, row.pending_steps + steps)
    elif action == "consume_step":           # used by the simulator worker after emitting a stepped hour
        row.pending_steps = max(0, row.pending_steps - 1)
    elif action == "speed":
        if seconds_per_hour is None or not (0.5 <= float(seconds_per_hour) <= 3600):
            raise HTTPException(400, "seconds_per_hour must be between 0.5 and 3600")
        row.seconds_per_hour = float(seconds_per_hour)
    elif action == "reset":
        if not confirm:
            raise HTTPException(400, "Reset removes every LIVE simulated hour and its forecasts (the synthetic history is kept). Send confirm=true.")
        boot = [r for r in readings(db) if r.is_bootstrap]
        if not boot:
            raise HTTPException(409, "No synthetic history to rewind to.")
        end = boot[-1].timestamp_hour
        n_h = (db.query(Team1SimulatorHourDB)
               .filter(Team1SimulatorHourDB.site_id == SITE_ID, Team1SimulatorHourDB.source_id == SOURCE_ID,
                       Team1SimulatorHourDB.is_bootstrap.is_(False)).delete(synchronize_session=False))
        n_f = (db.query(Team1SimulatorForecastDB)
               .filter(Team1SimulatorForecastDB.site_id == SITE_ID, Team1SimulatorForecastDB.source_id == SOURCE_ID,
                       Team1SimulatorForecastDB.origin > end).delete(synchronize_session=False))
        n_q = (db.query(SimulatorQuarantineDB)
               .filter(SimulatorQuarantineDB.site_id == SITE_ID, SimulatorQuarantineDB.source_id == SOURCE_ID)
               .delete(synchronize_session=False))
        row.status, row.pending_steps = "PAUSED", 0
        row.reset_generation += 1
        row.last_reset_at = _now()
        row.last_reset_removed = {"live_hours": n_h, "forecasts": n_f, "quarantined": n_q, "rewound_to": _iso(end)}
    else:
        raise HTTPException(400, "action must be play | pause | step | speed | reset")
    row.updated_by = user
    db.commit()
    db.refresh(row)
    return control_dict(db, row)


# ----------------------------------------------------------------------------- forecasts
def latest_batch(db: Session, clock: datetime) -> list[dict[str, Any]]:
    """The forecast batch issued at the latest origin ≤ the simulated clock (one forecast per horizon)."""
    rows = (db.query(Team1SimulatorForecastDB)
            .filter(Team1SimulatorForecastDB.site_id == SITE_ID, Team1SimulatorForecastDB.source_id == SOURCE_ID,
                    Team1SimulatorForecastDB.origin <= clock)
            .order_by(Team1SimulatorForecastDB.origin.desc(), Team1SimulatorForecastDB.horizon_hours).limit(3).all())
    if not rows:
        return []
    o = rows[0].origin
    return [_fc(r) for r in sorted(rows, key=lambda r: r.horizon_hours) if r.origin == o]


def matured_pairs(rs: list, fc_rows: list) -> dict[int, list[dict[str, Any]]]:
    """Forecast ↔ actual pairs whose actual was received after the forecast was issued, with seasonal baselines
    computed only from readings that existed at the forecast origin."""
    y = {_utc(r.timestamp_hour): r for r in rs}
    out: dict[int, list[dict[str, Any]]] = {h: [] for h in HORIZONS}
    for f in fc_rows:
        if f.horizon_hours not in out:
            continue
        t = _utc(f.target_hour_end)
        a = y.get(t)
        if a is None or a.received_at is None or _utc(a.received_at) < _utc(f.issued_at):
            continue
        s24, s168 = y.get(t - 24 * HOUR), y.get(t - 168 * HOUR)
        origin = _utc(f.origin)
        out[f.horizon_hours].append({
            "target_hour_end": _iso(t), "origin": _iso(origin), "actual_kwh": a.energy_kwh, "p50_kwh": f.p50_kwh,
            "lower": f.interval80_lower_kwh, "upper": f.interval80_upper_kwh,
            "seasonal24_kwh": s24.energy_kwh if s24 is not None and _utc(s24.timestamp_hour) <= origin else None,
            "seasonal168_kwh": s168.energy_kwh if s168 is not None and _utc(s168.timestamp_hour) <= origin else None,
        })
    for h in out:
        out[h].sort(key=lambda p: p["target_hour_end"])
    return out


def _stats(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    if not pairs:
        return {"n": 0, "mae_kwh": None, "rmse_kwh": None, "bias_kwh": None, "coverage80": None, "mean_width_kwh": None,
                "seasonal24_mae_kwh": None, "seasonal168_mae_kwh": None}
    e = [p["actual_kwh"] - p["p50_kwh"] for p in pairs]

    def mae(key):
        v = [abs(p["actual_kwh"] - p[key]) for p in pairs if p[key] is not None]
        return round(sum(v) / len(v), 4) if v else None

    return {"n": len(pairs), "mae_kwh": round(sum(abs(x) for x in e) / len(e), 4),
            "rmse_kwh": round(math.sqrt(sum(x * x for x in e) / len(e)), 4),
            "bias_kwh": round(sum(e) / len(e), 4),
            "coverage80": round(sum(1 for p in pairs if p["lower"] <= p["actual_kwh"] <= p["upper"]) / len(pairs), 4),
            "mean_width_kwh": round(sum(p["upper"] - p["lower"] for p in pairs) / len(pairs), 4),
            "seasonal24_mae_kwh": mae("seasonal24_kwh"), "seasonal168_mae_kwh": mae("seasonal168_kwh")}


def performance(db: Session, pairs: Optional[dict[int, list[dict[str, Any]]]] = None) -> dict[str, Any]:
    pairs = pairs if pairs is not None else matured_pairs(readings(db), pairing_forecasts(db))
    st = _state(db)
    return {
        "label": LABEL, "target": "Energy in ONE target hour (kWh). +24 h is the 24th hour ahead, not next-day total.",
        "horizons": {str(h): {"all": _stats(p), "last_14_days": _stats(p[-TRUST_WINDOW:]),
                              "recent_pairs": p[-72:]} for h, p in pairs.items()},
        "model": {"name": st.model_name if st else None, "version": st.model_version if st else None, "label": MODEL_LABEL,
                  "run_id": st.model_run_id if st else None, "last_trained_at": _iso(st.last_trained_at) if st else None},
        "baselines_note": "Seasonal24 = same hour yesterday; Seasonal168 = same hour last week. Reference baselines only, computed from readings available at each forecast origin.",
        "metrics_note": "Pairs only count when the actual hour was received after the forecast was issued (no look-ahead).",
    }


# ----------------------------------------------------------------------------- trust (adapted Team 1 rule)
def is_acceptance_record(q) -> bool:
    text = f"{q.raw_payload!s} {q.timestamp_text or ''}"
    return any(m in text for m in ACCEPTANCE_MARKERS)


def trust_rule(pairs: dict[int, list[dict[str, Any]]], batch: list[dict[str, Any]], training_mean: Optional[float],
               anomaly: bool) -> dict[str, Any]:
    """Pure adapted Team 1 gate rule (unit-tested). Per horizon, in precedence order:
    NOT_EVALUATED (< TRUST_MIN_PAIRS matured pairs or no baseline) → ABSTAIN (anomaly flag) → ABSTAIN (latest 80 % width >
    WIDTH_RULE × training mean) → LOCAL (model MAE ≤ (1 − margin) × best seasonal-baseline MAE on the SAME pairs) → ABSTAIN.
    Overall = ABSTAIN if any horizon ABSTAINs, else NOT_EVALUATED if any is not evaluated, else LOCAL."""
    per = {}
    for h in HORIZONS:
        window = pairs.get(h, [])[-TRUST_WINDOW:]
        f = next((b for b in batch if b["horizon_hours"] == h), None)
        width = (f["interval80_upper_kwh"] - f["interval80_lower_kwh"]) if f else None
        comparisons = []
        for key in ("seasonal24_kwh", "seasonal168_kwh"):
            shared = [p for p in window if p[key] is not None]
            if shared:
                comparisons.append((sum(abs(p["actual_kwh"] - p["p50_kwh"]) for p in shared) / len(shared),
                                    sum(abs(p["actual_kwh"] - p[key]) for p in shared) / len(shared), key, len(shared)))
        model_mae = (sum(abs(p["actual_kwh"] - p["p50_kwh"]) for p in window) / len(window)) if window else None
        best = min(comparisons, key=lambda c: c[1]) if comparisons else None
        if len(window) < TRUST_MIN_PAIRS or best is None:
            action, why = "NOT_EVALUATED", f"Only {len(window)} matured forecasts at +{h} h (rule needs ≥{TRUST_MIN_PAIRS}); keep the simulator running."
        elif anomaly:
            action, why = "ABSTAIN", "A validation / anomaly flag was raised in the last 24 simulated hours."
        elif width is not None and training_mean and width > WIDTH_RULE * training_mean:
            action, why = "ABSTAIN", f"80% interval width {width:.2f} kWh exceeds {WIDTH_RULE:g} × training mean ({training_mean:.2f} kWh)."
        elif best[0] <= (1 - TRUST_MARGIN) * best[1]:
            action, why = "LOCAL", f"Team 1 model MAE {best[0]:.3f} kWh beats the best seasonal baseline ({best[2].split('_')[0]}, {best[1]:.3f}) by ≥{TRUST_MARGIN:.0%} on the same {best[3]} hours."
        else:
            action, why = "ABSTAIN", f"Team 1 model MAE {best[0]:.3f} kWh does not beat the best seasonal baseline ({best[2].split('_')[0]}, {best[1]:.3f}) by {TRUST_MARGIN:.0%} on the same {best[3]} hours."
        per[str(h)] = {"action": action, "reason": why, "n_pairs": len(window),
                       "model_mae_kwh": round(best[0], 4) if best else (round(model_mae, 4) if model_mae is not None else None),
                       "best_baseline_mae_kwh": round(best[1], 4) if best else None, "latest_width_kwh": width}
    acts = [v["action"] for v in per.values()]
    overall = "ABSTAIN" if "ABSTAIN" in acts else ("NOT_EVALUATED" if "NOT_EVALUATED" in acts else "LOCAL")
    reason = next((f"+{h} h: {v['reason']}" for h, v in per.items() if v["action"] == overall), per["1"]["reason"])
    return {"overall": overall, "overall_reason": reason, "horizons": per}


def trust(db: Session, rs: Optional[list] = None, fc_rows: Optional[list] = None,
          pairs: Optional[dict[int, list[dict[str, Any]]]] = None) -> dict[str, Any]:
    rs = rs if rs is not None else readings(db)
    if pairs is None:
        pairs = matured_pairs(rs, fc_rows if fc_rows is not None else pairing_forecasts(db))
    clock = _utc(rs[-1].timestamp_hour) if rs else None
    batch = latest_batch(db, clock) if clock else []
    # Team 1 rule uses the TARGET TRAINING MEAN: readings up to the latest model's training origin.
    t_origin = DateParserISO(batch[0].get("training_origin")) if batch else None
    train_rows = [r for r in rs if t_origin is None or _utc(r.timestamp_hour) <= t_origin]
    train_mean = (sum(r.energy_kwh for r in train_rows) / len(train_rows)) if train_rows else None
    quarantine = db.query(SimulatorQuarantineDB).filter(SimulatorQuarantineDB.site_id == SITE_ID).all()
    operational = [q for q in quarantine if not is_acceptance_record(q)]
    anomaly = clock is not None and any((q.timestamp_text or "") >= _iso(clock - 24 * HOUR)[:19] for q in operational)
    res = trust_rule(pairs, batch, train_mean, anomaly)
    return {"label": TRUST_LABEL, **res,
            "transfer": {"action": "NOT_AVAILABLE",
                         "reason": "No TRANSFER source-site model was supplied for the simulator; UrbanEV gate decisions are never reused here."},
            "rules": [f"LOCAL if the Team 1 model beats the best seasonal baseline (Seasonal24 / Seasonal168) by ≥{TRUST_MARGIN:.0%} MAE on the same matured hours (last {TRUST_WINDOW}).",
                      f"ABSTAIN if not, if the latest 80% interval is wider than {WIDTH_RULE:g} × the target training mean, or if a validation/anomaly flag occurred in the last 24 simulated hours (acceptance-test injections excluded).",
                      f"NOT_EVALUATED until ≥{TRUST_MIN_PAIRS} matured forecasts exist per horizon.",
                      "Trust ABSTAIN is a forecast-confidence result; the site action it leads to is MONITOR (review), per Team 1's handoff.",
                      "This is a rule, not a probability of correctness. Team 1 reports that the evaluated gate did worse than monitoring-only on average (UrbanEV)."],
            "training_mean_kwh": round(train_mean, 4) if train_mean else None,
            "acceptance_test_records_excluded": len(quarantine) - len(operational)}


def DateParserISO(text: Optional[str]) -> Optional[datetime]:
    return _utc(datetime.fromisoformat(text)) if text else None


# ----------------------------------------------------------------------------- configuration
def config_row(db: Session) -> SimSiteConfigDB:
    row = (db.query(SimSiteConfigDB).filter(SimSiteConfigDB.site_id == SITE_ID)
           .order_by(SimSiteConfigDB.id.desc()).first())
    if row is None:
        row = SimSiteConfigDB(config_id="cfg-default-" + opt.checksum(opt.DEFAULT_CONFIG)[:12], site_id=SITE_ID,
                              values=opt.validate_config({}), created_by="EVision default (ILLUSTRATIVE)")
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def config_dict(row: SimSiteConfigDB) -> dict[str, Any]:
    values = opt.validate_config(row.values)       # older saved versions gain the new fields with declared defaults
    return {"config_id": row.config_id, "values": values, "created_by": row.created_by, "created_at": _iso(row.created_at),
            "fields": [{"key": k, "unit": u, "description": d} for k, (u, d) in opt.FIELD_INFO.items()],
            "evidence": "ILLUSTRATIVE ASSUMPTION — virtual site; values are user-declared, not verified infrastructure.",
            "per_charger_kw": opt.per_charger_kw(values),
            "hourly_capacity_kwh": round(opt.hourly_capacity_kwh(values, values["chargers"]), 3),
            "capacity_notes": opt.capacity_notes(values)}


def save_config(db: Session, values: dict[str, Any], user: Optional[str]) -> dict[str, Any]:
    try:
        cfg = opt.validate_config(values)
    except opt.SiteConfigError as exc:
        raise HTTPException(422, str(exc))
    row = SimSiteConfigDB(config_id="cfg-" + uuid.uuid4().hex[:16], site_id=SITE_ID, values=cfg, created_by=user)
    db.add(row)
    db.commit()
    db.refresh(row)
    return config_dict(row)


def _cfg(db: Session, overrides: Optional[dict[str, Any]] = None) -> tuple[SimSiteConfigDB, dict[str, Any]]:
    crow = config_row(db)
    try:
        return crow, opt.validate_config({**crow.values, **(overrides or {})})
    except opt.SiteConfigError as exc:
        raise HTTPException(422, str(exc))


def _record(db: Session, kind: str, res: dict[str, Any], crow: SimSiteConfigDB, clock: datetime, trust_action: str,
            user: Optional[str]) -> str:
    rid = ("simrun-" if kind == "AWARENESS" else "simdemo-") + uuid.uuid4().hex
    db.add(SimSiteDecisionDB(decision_run_id=rid, scenario_id=res["scenario_id"], site_id=SITE_ID, config_id=crow.config_id,
                             simulated_clock_iso=_iso(clock), reset_generation=control(db).reset_generation,
                             action=res.get("action") or "RESEARCH_DEMO", trust_action=trust_action,
                             input_checksum=res["input_checksum"], record=res, created_by=user))
    db.commit()
    return rid


# ----------------------------------------------------------------------------- target-hour awareness (operational)
def recommendation(db: Session, *, record: bool = False, user: Optional[str] = None) -> dict[str, Any]:
    rs = readings(db)
    if not rs:
        raise HTTPException(409, "No simulated readings yet. Start EVision.command (it starts the simulator).")
    clock = _utc(rs[-1].timestamp_hour)
    tr = trust(db, rs)
    batch = [b for b in latest_batch(db, clock) if b["origin"] == _iso(clock)]   # only the batch issued AT the clock
    crow, cfg = _cfg(db)
    st = _state(db)
    res = opt.target_hour_awareness(cfg, batch, trust_action=tr["overall"], trust_reason=tr["overall_reason"],
                                    service_error=st is not None and st.service_status == "ERROR")
    res["simulated_clock"] = _iso(clock)
    res["config_id"] = crow.config_id
    res["model_label"] = MODEL_LABEL
    res["trust"] = {"overall": tr["overall"], "reason": tr["overall_reason"], "label": tr["label"]}
    res["forecast_ids"] = [b["forecast_id"] for b in batch]
    res["input_checksum"] = opt.checksum({"cfg": cfg, "batch": [(b["forecast_id"], b["p50_kwh"]) for b in batch],
                                          "trust": tr["overall"], "clock": _iso(clock)})
    res["scenario_id"] = f"SIM-AWARE-{crow.config_id[-8:]}-{res['input_checksum'][:10]}"
    if record:
        res["decision_run_id"] = _record(db, "AWARENESS", res, crow, clock, tr["overall"], user)
    return res


def research_demo(db: Session, horizon: int, overrides: Optional[dict[str, Any]] = None, *, record: bool = False,
                  user: Optional[str] = None) -> dict[str, Any]:
    if horizon not in HORIZONS:
        raise HTTPException(400, "horizon must be 1, 6 or 24")
    rs = readings(db)
    if not rs:
        raise HTTPException(409, "No simulated readings yet.")
    clock = _utc(rs[-1].timestamp_hour)
    tr = trust(db, rs)
    batch = [b for b in latest_batch(db, clock) if b["origin"] == _iso(clock)]
    f = next((b for b in batch if b["horizon_hours"] == horizon), None)
    crow, cfg = _cfg(db, overrides)
    res = opt.research_demo(cfg, f, trust_action=tr["overall"], trust_reason=tr["overall_reason"])
    res["simulated_clock"] = _iso(clock)
    res["config_id"] = crow.config_id
    res["is_what_if"] = bool(overrides)
    res["horizon_hours"] = horizon
    res["input_checksum"] = opt.checksum({"cfg": cfg, "f": f and (f["forecast_id"], f["p50_kwh"]), "clock": _iso(clock)})
    res["scenario_id"] = f"SIM-DEMO-h{horizon}-{crow.config_id[-8:]}-{res['input_checksum'][:10]}"
    if record:
        res["decision_run_id"] = _record(db, "DEMO", res, crow, clock, tr["overall"], user)
    return res


def decisions(db: Session, limit: int = 50) -> list[dict[str, Any]]:
    rows = (db.query(SimSiteDecisionDB).filter(SimSiteDecisionDB.site_id == SITE_ID)
            .order_by(SimSiteDecisionDB.id.desc()).limit(limit).all())
    gen = control(db).reset_generation
    out = []
    for r in rows:
        rec = r.record or {}
        mode = rec.get("mode") or "LEGACY_V18_4_STITCHED_DAY"
        out.append({"decision_run_id": r.decision_run_id, "scenario_id": r.scenario_id, "created_at": _iso(r.created_at),
                    "simulated_clock": r.simulated_clock_iso, "action": r.action, "trust_action": r.trust_action,
                    "config_id": r.config_id, "input_checksum": r.input_checksum, "created_by": r.created_by,
                    "superseded_by_reset": r.reset_generation != gen, "reason": rec.get("reason"), "mode": mode,
                    "operational": mode == "TARGET_HOUR_AWARENESS",
                    "added_chargers": (rec.get("hypothetical_choice") or {}).get("added_chargers"),
                    "note": ("Recorded by v18.4 with the withdrawn stitched-day method; kept for audit only."
                             if mode == "LEGACY_V18_4_STITCHED_DAY" else None)})
    return out


# ----------------------------------------------------------------------------- same-target forecast revisions

def revisions_for_latest_batch(batch: list[dict[str, Any]], history: list[Team1SimulatorForecastDB],
                               clock: datetime) -> list[dict[str, Any]]:
    """Show how a forecast for ONE target hour changes as fresh simulated readings arrive.

    The simulator creates independent +1, +6 and +24 h forecasts after every new completed
    hour. A previous +6 / +24 forecast may target the same hour as today's updated +1.
    These are comparable *vintages* but not equal-horizon accuracy scores. The original
    forecast records remain immutable, and future origins are never exposed in replay.
    """
    cutoff = _utc(clock)
    result = []
    for latest in batch:
        target = _utc(datetime.fromisoformat(latest["target_hour_end"]))
        origin = _utc(datetime.fromisoformat(latest["origin"]))
        if origin != cutoff or target <= cutoff:
            continue
        earlier = [f for f in history
                   if _utc(f.target_hour_end) == target and _utc(f.origin) < origin
                   and _utc(f.origin) <= cutoff and f.horizon_hours in HORIZONS]
        earlier.sort(key=lambda f: (_utc(f.origin), f.id))
        result.append({
            "target_hour_end": latest["target_hour_end"], "latest": latest,
            "earlier": [_fc(f) for f in earlier[-8:]],
            "note": "Same target hour, different issue times and possibly different forecast horizons. "
                    "This shows forecast revisions, not which forecast was more accurate.",
        })
    return result


# ----------------------------------------------------------------------------- timeline, alerts, overview
def _missing_hours(window: list, start: datetime, clock: datetime) -> list[str]:
    have = {_utc(r.timestamp_hour) for r in window}
    out, t = [], start
    while t <= clock:
        if t not in have:
            out.append(_iso(t))
        t += HOUR
    return out


def forecast_history(db: Session, window: str = "24h", horizon: int = 1, target: Optional[str] = None) -> dict[str, Any]:
    """v19.2 Live / Insights graph data: observed hours (gaps explicit), forecasts, revisions, accuracy over time."""
    from app import forecast_history as fh
    rs = readings(db)
    if not rs:
        return {"label": LABEL, "available": False, "reason": "No simulated readings yet. Start EVision.command (it starts the simulator)."}
    try:
        hours = fh.window_hours(window)
        if horizon not in HORIZONS:
            raise ValueError("horizon must be 1, 6 or 24")
        clock = _utc(rs[-1].timestamp_hour)
        start = clock - (hours - 1) * HOUR
        fc_rows = forecasts(db, since=start - 24 * HOUR)
        out = fh.build_history([r for r in rs if _utc(r.timestamp_hour) >= start - 24 * HOUR], fc_rows, clock, window, horizon,
                               state=_state(db), control=control(db), target=target)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    out["available"] = True
    out["window"]["fully_covered"] = _utc(rs[0].timestamp_hour) <= out_start(out)
    out["window"]["available_windows"] = [k for k, h in fh.WINDOWS.items() if _utc(rs[0].timestamp_hour) <= clock - (h - 1) * HOUR]
    return out


def out_start(out: dict[str, Any]) -> datetime:
    return _utc(datetime.fromisoformat(out["window"]["start"]))


def timeline(db: Session, hours: int = 168) -> dict[str, Any]:
    rs = readings(db)
    if not rs:
        return {"label": LABEL, "points": [], "live_start": None, "target_hours": [], "pairs_h1": [], "forecast_revisions": []}
    clock = _utc(rs[-1].timestamp_hour)
    # v19.2: the window is measured in CLOCK hours (a missing hour does not pull in older readings)
    start = clock - (hours - 1) * HOUR
    window = [r for r in rs if _utc(r.timestamp_hour) >= start]
    fc_rows = forecasts(db, since=start)
    pairs = matured_pairs(window, [f for f in fc_rows if f.horizon_hours == 1])
    fresh_batch = [b for b in latest_batch(db, clock) if b["origin"] == _iso(clock)]
    live = next((r for r in rs if not r.is_bootstrap), None)
    return {"label": LABEL, "simulated_clock": _iso(clock),
            "points": [{"t": _iso(r.timestamp_hour), "kwh": r.energy_kwh,
                        "kind": "SIMULATED_HISTORY" if r.is_bootstrap else "SIMULATED_LIVE"} for r in window],
            "live_start": _iso(live.timestamp_hour) if live else None,
            "target_hours": fresh_batch,
            "forecast_revisions": revisions_for_latest_batch(fresh_batch, fc_rows, clock),
            "missing_hours": _missing_hours(window, start, clock),
            "target_hours_note": "Separate target hours (+1, +6, +24 h) from the forecast issued at the current clock — not a continuous 24-hour forecast.",
            "pairs_h1": pairs[1][-hours:]}


def alerts(db: Session) -> list[dict[str, Any]]:
    out = []
    rs = readings(db)
    st = _state(db)
    ctl = control(db)

    def add(sev, cat, title, detail):
        out.append({"severity": sev, "category": cat, "title": title, "detail": detail})

    if not rs:
        add("CRITICAL", "FEED", "No simulated readings", "Start EVision.command; it starts the simulator service.")
        return out
    clock = _utc(rs[-1].timestamp_hour)
    live = [r for r in rs if not r.is_bootstrap]
    gaps = [(a, b) for a, b in zip(live, live[1:]) if _utc(b.timestamp_hour) - _utc(a.timestamp_hour) > HOUR]
    for a, b in gaps[-5:]:
        n = int((_utc(b.timestamp_hour) - _utc(a.timestamp_hour)) / HOUR) - 1
        add("WARNING", "DATA", f"{n_of(n, 'missing simulated hour')}", f"Between {_iso(a.timestamp_hour)} and {_iso(b.timestamp_hour)}; kept missing, never zero-filled.")
    quarantine = (db.query(SimulatorQuarantineDB).filter(SimulatorQuarantineDB.site_id == SITE_ID)
                  .order_by(SimulatorQuarantineDB.id.desc()).limit(200).all())
    tests = [q for q in quarantine if is_acceptance_record(q)]
    for q in [q for q in quarantine if not is_acceptance_record(q)][:10]:
        add("WARNING", "DATA", "Invalid / duplicate observation quarantined", f"{q.timestamp_text}: {', '.join(map(str, q.reasons or []))}")
    if tests:
        add("INFO", "TEST", f"{n_of(len(tests), 'acceptance-test injection')} isolated",
            "Faults injected by acceptance tests were quarantined as designed; they are excluded from operational alerts and the trust rule.")
    if st is not None:
        if st.service_status == "ERROR":
            add("CRITICAL", "FORECAST", "Forecast failure", st.last_error or "The forecast service reported an error.")
        age = (_now() - _utc(st.last_successful_update_at)).total_seconds() if st.last_successful_update_at else None
        stale_after = max(300.0, 3 * ctl.seconds_per_hour)
        if ctl.status == "PLAYING" and (age is None or age > stale_after):
            add("WARNING", "FEED", "Stale feed", f"No successful update for {int(age or 0)} s (stale after {int(stale_after)} s while playing).")
    else:
        add("WARNING", "FEED", "Simulator service has not reported", "No service state yet.")
    for f in latest_batch(db, clock):
        if f["p50_kwh"] > 0 and (f["interval80_upper_kwh"] - f["interval80_lower_kwh"]) / f["p50_kwh"] >= HIGH_UNCERTAINTY_RATIO:
            add("INFO", "UNCERTAINTY", f"High uncertainty at +{f['horizon_hours']} h",
                f"80% interval {f['interval80_lower_kwh']:.2f}–{f['interval80_upper_kwh']:.2f} kWh around P50 {f['p50_kwh']:.2f} (width ≥ P50; declared alert threshold).")
    try:
        rec = recommendation(db)
        flagged = [r for r in rec["target_hours"] if r["risk"] != "WITHIN_CAPACITY"]
        if flagged:
            add("WARNING", "CAPACITY", "Potential capacity risk (target hours)",
                "; ".join(f"+{r['horizon_hours']} h: {r['risk'].replace('_', ' ').lower()}" for r in flagged)
                + f" — assumed capacity {rec['capacity']['hourly_capacity_kwh']:.2f} kWh/h.")
        if rec["rule"] == "TRUST_ABSTAIN_REVIEW":
            add("INFO", "PLANNING", "Review needed: trust ABSTAIN → action MONITOR", rec["trust"]["reason"])
        elif rec["action"] == "ABSTAIN":
            add("INFO", "PLANNING", "Planner abstained", rec["reason"])
    except HTTPException:
        pass
    order = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}
    return sorted(out, key=lambda a: order[a["severity"]])


def provenance(db: Session) -> dict[str, Any]:
    st = _state(db)
    return {
        "site": "Virtual EV Charging Site — Alia Simulator",
        "data_label": LABEL,
        "generator": {
            "name": "Alia live_logger_simulator.py (unchanged)",
            "formula": "energy = 9.5 kWh × hour-of-day factor × (0.55 on weekends) + noise (±12.5 % of base) + bounded drift; never negative",
            "derivation": ("Alia's comments state the daily and weekly shape follows the team's ACN, Norway and UrbanEV analysis. "
                           "The 24 hourly factors are typed into the code; no fitting code or calibration evidence was supplied (Team 1 integration notes)."),
            "history": "≈2,400 hours generated by the same generator (Team 1 integration run), loaded once as the site's synthetic history.",
            "determinism": "Readings are seeded by the hour and the persisted drift, so restarts and resets reproduce the same values.",
        },
        "forecasting": {
            "model": MODEL_LABEL,
            "version": st.model_version if st else "1.0.0-smoke-adapter",
            "what_it_is": ("Team 2 incremental adapter implementing Team 1's Task 5 smoke-test recipe (stored model name: "
                           f"'{st.model_name if st else 'Team 1 SDP II direct quantile CQR'}'): direct quantile gradient boosting "
                           "(30 iterations, depth 3) with widening-only CQR, 14-day calibration. Seed outputs match Team 1's latest_forecasts.csv (test atol 1e-8)."),
            "not_yet": "Not Team 1's final production model. Team 1's rules + Isolation Forest flagging is not ported. Inference every hour; retrain every 24 simulated hours.",
        },
        "trust": TRUST_LABEL,
        "optimizer": (f"Team 2 planning ({opt.VERSION}): operational output = target-hour capacity awareness (MONITOR / ABSTAIN, never INVEST); "
                      "the CVaR optimizer runs only as a non-operational one-hour research demonstration. Full-day/annual recommendations are withheld."),
        "separation": "Virtual site (SIMULATED) · External historical research (ACN / UrbanEV) · KU real monthly data are kept separate.",
    }


def overview(db: Session) -> dict[str, Any]:
    rs = readings(db)
    st = _state(db)
    ctl = control_dict(db)
    if not rs:
        return {"label": LABEL, "available": False, "control": ctl,
                "reason": "No simulated readings yet. Start EVision.command (it starts the simulator service)."}
    clock = _utc(rs[-1].timestamp_hour)
    batch = latest_batch(db, clock)
    try:
        rec = recommendation(db)
    except HTTPException as exc:
        rec = {"action": "ABSTAIN", "reason": exc.detail}
    crow = config_row(db)
    al = alerts(db)
    return {
        "label": LABEL, "available": True, "site_name": "Virtual EV Charging Site — Alia Simulator",
        "control": ctl, "simulated_clock": _iso(clock), "model_label": MODEL_LABEL,
        "latest": {"t": _iso(rs[-1].timestamp_hour), "kwh": rs[-1].energy_kwh,
                   "kind": "SIMULATED_HISTORY" if rs[-1].is_bootstrap else "SIMULATED_LIVE", "received_at": _iso(rs[-1].received_at)},
        "forecasts": batch,
        "service": {"status": st.service_status if st else "NOT_STARTED", "last_error": st.last_error if st else None,
                    "last_successful_update_at": _iso(st.last_successful_update_at) if st else None,
                    "model_name": MODEL_LABEL, "model_version": st.model_version if st else None,
                    "last_trained_at": _iso(st.last_trained_at) if st else None},
        "trust": {k: v for k, v in trust(db, rs).items() if k in ("overall", "overall_reason", "label", "horizons", "transfer")},
        "config": config_dict(crow),
        "awareness": rec,
        "alert_counts": {s: sum(1 for a in al if a["severity"] == s) for s in ("CRITICAL", "WARNING", "INFO")},
    }


# ----------------------------------------------------------------------------- API
def build_router(get_db) -> APIRouter:
    r = APIRouter(prefix="/api/v1/site", tags=["Virtual charging site"])

    def db_dep(authorization: Optional[str] = Header(default=None)):
        yield from get_db(authorization)

    def guard(db: Session) -> Session:
        if db.info.get("organization") != "OTHERCOMPANY":
            raise HTTPException(403, "The virtual charging site belongs to the External Research workspace (evision_othercompany).")
        return db

    @r.get("/overview")
    def _overview(db: Session = Depends(db_dep)):
        return overview(guard(db))

    @r.get("/control")
    def _control(db: Session = Depends(db_dep)):
        return control_dict(guard(db))

    @r.post("/control")
    def _set_control(body: dict = Body(...), db: Session = Depends(db_dep)):
        guard(db)
        return set_control(db, str(body.get("action", "")), seconds_per_hour=body.get("seconds_per_hour"),
                           steps=int(body.get("steps", 1) or 1), confirm=bool(body.get("confirm")), user=db.info.get("email"))

    @r.get("/timeline")
    def _timeline(hours: int = Query(168, ge=24, le=2400), db: Session = Depends(db_dep)):
        return timeline(guard(db), hours)

    @r.get("/forecast-history")
    def _forecast_history(window: str = Query("24h"), horizon: int = Query(1), target: Optional[str] = Query(None),
                          db: Session = Depends(db_dep)):
        """Observed hours (missing hours explicit), saved forecasts, same-target revisions and accuracy over time."""
        return forecast_history(guard(db), window, horizon, target)

    @r.get("/performance")
    def _performance(db: Session = Depends(db_dep)):
        return performance(guard(db))

    @r.get("/trust")
    def _trust(db: Session = Depends(db_dep)):
        return trust(guard(db))

    @r.get("/config")
    def _config(db: Session = Depends(db_dep)):
        return config_dict(config_row(guard(db)))

    @r.put("/config")
    @r.post("/config")
    def _save_config(body: dict = Body(...), db: Session = Depends(db_dep)):
        guard(db)
        return save_config(db, body.get("values", body), db.info.get("email"))

    @r.get("/recommendation")
    def _recommendation(db: Session = Depends(db_dep)):
        """Operational output: target-hour capacity awareness (MONITOR / ABSTAIN, never INVEST)."""
        return recommendation(guard(db))

    @r.post("/awareness/record")
    def _record_awareness(db: Session = Depends(db_dep)):
        guard(db)
        return recommendation(db, record=True, user=db.info.get("email"))

    @r.post("/research-demo")
    def _research_demo(body: dict = Body(default={}), db: Session = Depends(db_dep)):
        """NON-OPERATIONAL research demonstration of the CVaR optimizer for ONE target hour."""
        guard(db)
        return research_demo(db, int(body.get("horizon", 1)), body.get("overrides") or None,
                             record=bool(body.get("record")), user=db.info.get("email"))

    @r.get("/decisions")
    def _decisions(limit: int = Query(50, ge=1, le=500), db: Session = Depends(db_dep)):
        return decisions(guard(db), limit)

    @r.get("/alerts")
    def _alerts(db: Session = Depends(db_dep)):
        return alerts(guard(db))

    @r.get("/provenance")
    def _provenance(db: Session = Depends(db_dep)):
        return provenance(guard(db))

    return r

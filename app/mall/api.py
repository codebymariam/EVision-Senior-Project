"""Mall Use Case (Simulated) API — /api/v1/mall/*. Only MALL-tenant tokens are accepted; every response is SIMULATED."""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from app import ev_outlook as eo
from app import explanations as xai
from app import forecast_history as fh
from app import ops_analytics as oa
from app import planning_store as ps
from app.mall import analytics as an
from app.mall import config as cfg
from app.mall import expansion as ex
from app.mall import ops, store
from app.mall.engine import ENGINE_VERSION, EngineParams

CONTEXT = "MALL:SITE"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = PROJECT_ROOT / "var" / "mall" / "models"
XAI_DIR = PROJECT_ROOT / "var" / "mall" / "explanations"
HOUR = timedelta(hours=1)


def _need(ds):
    if ds is None:
        raise HTTPException(409, "No simulated mall data yet. Start EVision.command — it starts the Mall simulator, which loads ~105 days of simulated history.")
    return ds


def _targets() -> tuple[str, ...]:
    return ("SITE",) + cfg.CHARGER_IDS


def svc(db: Session) -> dict[str, Any]:
    return ops.service_state_dict(ops.service_state(db))


# ----------------------------------------------------------------------------- outlook context (EV growth scenarios)
def outlook_context(db: Session) -> dict[str, Any]:
    ds = an.load(db)
    s = ops.settings_dict(db)["values"]
    settings = {"operating_start_hour": 0, "operating_end_hour": 24, "tariff_aed_per_kwh": s["purchase_tariff_aed_per_kwh"],
                "emission_factor_kg_per_kwh": s["emission_factor_kg_per_kwh"], "demand_charge_aed_per_kw_month": s["demand_charge_aed_per_kw_month"],
                "demand_charge_basis": None}
    mb: dict[str, Any] = {"status": "UNAVAILABLE", "annual_kwh": None, "coverage_days": 0, "note": "No simulated data yet."}
    prof = None
    start_year = datetime.now(timezone.utc).year
    if ds is not None:
        hours = [oa.Hour(t, ds.site_kwh(t), "SIMULATED") for t in sorted(ds.hours) if ds.site_kwh(t) is not None]
        days = oa.daily_totals(hours, complete_only=True)
        if days:
            mean_day = statistics.fmean(d["kwh"] for d in days)
            mb = {"status": "PROVISIONAL" if len(days) < 365 else "MEASURED", "annual_kwh": round(mean_day * 365, 1), "coverage_days": len(days),
                  "note": f"Annualised from {len(days)} complete SIMULATED days (mean day × 365); less than a year, so seasonality is not observed."}
        hod = oa.hour_of_day_profile(hours)
        tot = sum(p["mean_kwh"] or 0 for p in hod)
        if tot > 0 and all(p["mean_kwh"] is not None for p in hod):
            vals = sorted(d["kwh"] for d in days)
            prof = {"shares": [round(p["mean_kwh"] / tot, 6) for p in hod], "source": "Derived from simulated mall readings (hour-of-day mean)",
                    "design_day_factor_suggested": round(max(1.0, oa._q(vals, 0.95) / statistics.fmean(vals)), 3) if len(vals) >= 14 else None,
                    "design_day_basis": "95th-percentile day ÷ average day (complete simulated days)"}
        start_year = an.local(ds.clock).year
    return {"context": CONTEXT, "label": cfg.DATA_LABEL, "data_kind": "SIMULATED", "default_start_year": start_year, "measured_baseline": mb,
            "derived_profile": prof, "settings": settings,
            "settings_labels": {"emissions": ops.settings_dict(db)["emission_label"],
                                "tariff": f"{s['purchase_tariff_aed_per_kwh']} AED/kWh purchase tariff (example)",
                                "operating_window": "00:00–24:00 (simulated mall chargers are available around the clock)",
                                "demand_charge": ("Not configured" if s["demand_charge_aed_per_kw_month"] is None
                                                  else f"{s['demand_charge_aed_per_kw_month']} AED per kW of monthly peak (example)")},
            "emission_label": ops.settings_dict(db)["emission_label"],
            "capacity_defaults": {"existing_kw": cfg.NAMEPLATE_KW, "existing_chargers": len(cfg.CHARGERS), "availability": 1.0, "added_charger_kw": 22.0,
                                  "electrical_limit_kw": s["site_limit_kw"], "base_load_kw": 0.0, "max_additional_chargers": 6,
                                  "source": "Mall simulation assumptions (4 × 22 kW AC + 2 × 60 kW DC, shared 150 kW limit)"}}


def outlook_summary(db: Session) -> Optional[dict[str, Any]]:
    from app.operations_api import _summ
    items = [x for x in ps.list_scenarios(db, CONTEXT) if not x["is_example"]]
    return _summ(items, lambda: outlook_context(db))


def expansion_result(db: Session, ds) -> dict[str, Any]:
    return ex.evaluate(ds.settings, ds.clock, len(ds.hours))


# ----------------------------------------------------------------------------- performance / explanations
def performance(db: Session, ds, target: str) -> dict[str, Any]:
    from app import sim_site as ss
    rows = an.reading_rows(ds, target)
    pairs = ss.matured_pairs(rows, an.forecast_rows(db, target))
    return {"target": target, "horizons": {str(h): {"all": ss._stats(p), "last_14_days": ss._stats(p[-336:])} for h, p in pairs.items()},
            "_pairs": pairs, "_rows": rows}


def trust(db: Session, ds, target: str, perf: dict[str, Any], batch: list[dict[str, Any]]) -> dict[str, Any]:
    from app import sim_site as ss
    t_origin = batch[0].get("training_origin") if batch else None
    rows = perf["_rows"]
    train = [r.energy_kwh for r in rows if t_origin is None or r.timestamp_hour <= datetime.fromisoformat(t_origin)]
    mean = statistics.fmean(train) if train else None
    res = ss.trust_rule(perf["_pairs"], batch, mean, anomaly=False)
    return {"label": "ADAPTED TEAM 1 GATE RULE · model vs seasonal baselines · SIMULATED mall data", **res}


def explain_forecast(db: Session, target: str, horizon: int) -> dict[str, Any]:
    ds = _need(an.load(db))
    if target not in _targets():
        raise HTTPException(422, "target must be SITE or MALL-01 … MALL-06")
    if horizon not in (1, 6, 24):
        raise HTTPException(422, "horizon must be 1, 6 or 24")
    lf = an.latest_forecasts(db, ds, target)
    f = next((x for x in lf.get("forecasts", []) if x["horizon_hours"] == horizon), None)
    if f is None or not lf.get("matches_latest_hour"):
        return {"available": False, "reason": "No forecast has been issued for the newest reading of this target yet "
                                              "(missing meter reading, update in progress, or service error — see Alerts)."}
    fc = {**f, "model_label": f["model_label"]}
    perf = performance(db, ds, target)
    batch = [{**x} for x in lf["forecasts"]]
    tr = trust(db, ds, target, perf, batch)
    readings = perf["_rows"]
    all_fc = an.forecast_rows(db, target, datetime.fromisoformat(f["target_hour_end"]) - HOUR)
    hist = fh.build_history(readings[-240:], all_fc, ds.clock, "24h", horizon, state=_state_ns(db), control=_control_ns(db))
    recs = [{"timestamp_hour": r.timestamp_hour.isoformat(), "energy_kwh": r.energy_kwh} for r in readings]
    imp = xai.model_importance(recs, f["model_run_id"], horizon, cache_dir=XAI_DIR / target, model_path=MODEL_DIR / f"{target}.joblib")
    out = xai.site_forecast_explanation(forecast=fc, readings=readings[-240:], forecasts=all_fc, clock=ds.clock,
                                        perf={"horizons": {k: v for k, v in perf["horizons"].items()}}, trust=tr, freshness=hist["freshness"],
                                        importance=imp, history_start=readings[0].timestamp_hour.isoformat() if readings else None)
    out["label"] = cfg.DATA_LABEL
    out["context"] = "MALL"
    out["target"] = target
    out["data"]["dataset"] = (f"Mall Use Case (Simulated) — {'all six chargers (site total)' if target == 'SITE' else target} · hourly energy derived "
                              "from simulated charging sessions")
    out["data"]["input_window"]["missing_rule"] = ("A site hour counts only when all six chargers reported. For model inputs only, gaps of up to 3 hours "
                                                   "are carried forward; longer gaps block the forecast. Missing readings are never stored or shown as values.")
    out["derived"] = f.get("derived")
    out["available"] = True
    return out


def _state_ns(db: Session):
    s = ops.service_state(db)
    return SimpleNamespace(service_status=s.status, last_error=s.last_error, last_successful_update_at=s.last_success_at,
                           model_run_id=None, last_trained_at=None)


def _control_ns(db: Session):
    c = ops.control(db)
    return SimpleNamespace(status=c.status, seconds_per_hour=c.seconds_per_hour)


def short_term_decision(db: Session, ds) -> dict[str, Any]:
    lf = an.latest_forecasts(db, ds, "SITE")
    limit = float(ds.settings["site_limit_kw"])
    rows = []
    # While the forecaster is still working on the newest reading, the previous batch (one hour older) is used for the
    # target hours that are still in the future, and the decision says so. Anything older than that → no forecast.
    usable = bool(lf.get("available")) and (bool(lf.get("matches_latest_hour")) or (
        lf.get("origin") is not None and datetime.fromisoformat(lf["origin"]).astimezone(timezone.utc) >= ds.clock - timedelta(hours=1)))
    lagging = usable and not lf.get("matches_latest_hour")
    for f in lf.get("forecasts", []) if usable else []:
        if datetime.fromisoformat(f["target_hour_end"]).astimezone(timezone.utc) <= ds.clock:
            continue
        lo, mid, hi = f["interval80_lower_kwh"], f["p50_kwh"], f["interval80_upper_kwh"]
        risk = ("CAPACITY_SHORT_AT_LOWER_BOUND" if lo > limit else "CAPACITY_SHORT_AT_P50" if mid > limit else
                "UPPER_BOUND_EXCEEDS_CAPACITY" if hi > limit else "WITHIN_CAPACITY")
        rows.append({**f, "capacity_kwh": limit, "risk": risk})
    flagged = [r for r in rows if r["risk"] != "WITHIN_CAPACITY"]
    aw = {"action": "MONITOR" if rows else "ABSTAIN", "rule": ("TARGET_HOUR_RISK_FLAGGED" if flagged else "TARGET_HOURS_WITHIN_CAPACITY") if rows else "NO_FORECAST",
          "trust_action": None, "trust_reason": "Short-term status uses the site +1/+6/+24 h forecasts only.",
          "trust_to_action": "Forecast target hours → MONITOR (never an investment decision)",
          "reason": ("No current site forecast (see Alerts)." if not rows else
                     ("Capacity risk at " + ", ".join(f"+{r['horizon_hours']} h" for r in flagged) + "." if flagged else
                      "All forecast target hours are within the shared site limit.")),
          "assumptions": ["Each forecast is the energy of ONE target hour (kWh = average kW over that hour).",
                          f"Capacity = the shared site limit of {limit:.0f} kW × 1 h (illustrative simulation assumption)."],
          "capacity": {"hourly_capacity_kwh": limit, "usable_kw": limit, "electrical_limit_applied": True,
                       "notes": [f"Nameplate {cfg.NAMEPLATE_KW:.0f} kW exceeds the {limit:.0f} kW limit; sessions are scaled down when the limit binds."]},
          "target_hours": rows}
    if lagging:
        aw["assumptions"].append("The forecast update for the newest simulated hour is still running; the previous batch "
                                 "(issued one hour earlier) is used for its target hours that are still ahead.")
    return xai.awareness_decision_explanation(aw)


def explain_decision(db: Session) -> dict[str, Any]:
    ds = _need(an.load(db))
    from app.operations_api import _explain_first
    items = [x for x in ps.list_scenarios(db, CONTEXT) if not x["is_example"]]
    return {"context": "MALL", "label": cfg.DATA_LABEL, "short_term": short_term_decision(db, ds), "short_term_note": None,
            "outlook": _explain_first(items, lambda: outlook_context(db)),
            "expansion": ex.decision_explanation(expansion_result(db, ds))}


def reconciliation(ds) -> dict[str, Any]:
    """Session energy vs metered energy, per charger (missing meter readings explained by the session profiles)."""
    out = []
    for c in cfg.CHARGER_IDS:
        ses = [s for s in ds.sessions if s.charger_id == c]
        session_kwh = sum(s.energy_kwh for s in ses)
        metered = sum(ds.readings[c].values())
        by_hour: dict[datetime, float] = {}
        for s in ses:
            for k, v in (s.hourly_kwh or {}).items():
                t = datetime.fromisoformat(k).astimezone(timezone.utc)
                by_hour[t] = by_hour.get(t, 0.0) + v
        in_missing = sum(v for t, v in by_hour.items() if ds.readings[c].get(t) is None)
        mismatch = max([abs(by_hour.get(t, 0.0) - v) for t, v in ds.readings[c].items()] or [0.0])
        out.append({"charger_id": c, "session_kwh": round(session_kwh, 4), "metered_kwh": round(metered, 4),
                    "session_kwh_in_hours_without_reading": round(in_missing, 4),
                    "difference_kwh": round(session_kwh - metered - in_missing, 6), "max_hourly_mismatch_kwh": round(mismatch, 9)})
    tot = {k: round(sum(r[k] for r in out), 4) for k in ("session_kwh", "metered_kwh", "session_kwh_in_hours_without_reading")}
    site_hours_complete = sum(1 for t in ds.hours if ds.site_kwh(t) is not None)
    return {"label": cfg.DATA_LABEL, "chargers": out, "totals": tot,
            "site_total_equals_sum_of_chargers": "Site hourly energy is defined as the sum of the six charger readings, only when all six reported.",
            "complete_site_hours": site_hours_complete, "hours": len(ds.hours),
            "rule": "Σ session energy = Σ metered readings + session energy in hours whose meter reading is missing (the missing readings are never filled)."}


def provenance() -> dict[str, Any]:
    p = EngineParams()
    return {"workspace": cfg.WORKSPACE_NAME, "label": cfg.DATA_LABEL, "engine_version": ENGINE_VERSION, "engine": p.to_dict(),
            "history": {"start": cfg.HISTORY_START.isoformat(), "days": cfg.HISTORY_DAYS},
            "method": ["Session-level simulation in 5-minute steps: arrivals (time-varying Poisson with weekday, shopping-hour and slow growth patterns) → "
                       "charger choice (AC / DC, FIFO queue with patience, lost demand) → power allocation under charger ratings, vehicle limits, a DC taper "
                       "and the shared site limit (proportional scaling) → energy only while charging (idle time afterwards).",
                       "Hourly meter readings are the exact sum of the 5-minute energies; a reading can be missing (it is reported as missing).",
                       "Faults (OFFLINE) and planned maintenance (UNAVAILABLE) are simulated from seeded schedules; sessions on a failing charger are interrupted.",
                       "All random draws are seeded by time index, so the history is reproducible and does not depend on how the run is split."],
            "integration": ("Each simulated charger meter signs its hourly reading (HMAC-SHA256, EVGuard packet schema 1.0) and "
                            "sends it to the security gateway (POST /api/v1/security/device/measurements); the simulator then posts the "
                            "completed hour through POST /api/v1/mall/ingest/hours, which stores a reading only if its signed packet was "
                            "ACCEPTED (v20.1). No real charger, meter or payment system is connected."),
            "forecasting": "Team 1 direct quantile gradient-boosting method with conformal calibration (EVision adapter), one model per target (site + each charger); re-forecast every simulated hour, retrain every 24 simulated hours.",
            "not_real": ["No real mall, operator, customer or vehicle", "No real tariff, quote or engineering design", "No real hardware integration"]}


# ----------------------------------------------------------------------------- router
def build_router(decode_token: Callable[[str], dict]) -> APIRouter:
    r = APIRouter(prefix="/api/v1/mall", tags=["Mall Use Case (Simulated)"])

    def mall_db(authorization: Optional[str] = Header(default=None)):
        from app.security import config as sec_config
        if not sec_config.legacy_mall_enabled():
            # v21.0: the Mall workspace uses the historical Shopping Mall dataset (/api/v1/platform/*). The fictional simulator
            # is an isolated legacy test utility, available only when started explicitly (EVision.command --legacy-mall-sim).
            raise HTTPException(410, "The fictional Mall simulator is retired from the Mall workspace (legacy utility, disabled). "
                                     "The Mall workspace now uses the historical Shopping Mall dataset.")
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Login required")
        ident = decode_token(authorization.removeprefix("Bearer ").strip())
        if ident["organization"] != cfg.ORG:
            raise HTTPException(403, "The Mall Use Case belongs to its own simulated workspace (evision_mall).")
        db = store.open_session()
        db.info["organization"] = cfg.ORG
        db.info["email"] = ident["email"]
        try:
            yield db
        finally:
            db.close()

    def user_of(db=Depends(mall_db)):
        return db.info.get("email")

    def bad(exc: Exception):
        raise HTTPException(422, str(exc))

    @r.get("/overview")
    def _overview(db=Depends(mall_db)):
        ds = an.load(db)
        if ds is None:
            return {"label": cfg.DATA_LABEL, "workspace": cfg.WORKSPACE_NAME, "available": False, "control": ops.control_dict(db), "service": svc(db),
                    "reason": "No simulated mall data yet. Start EVision.command — it starts the Mall simulator (≈105 days of history are generated on first start)."}
        exp = ex._CACHE and next(iter(ex._CACHE.values()))
        return an.overview(ds, db, svc(db), ops.control_dict(db), outlook_summary(db), exp or None)

    @r.get("/chargers")
    def _chargers(db=Depends(mall_db)):
        ds = _need(an.load(db))
        return {"label": cfg.DATA_LABEL, "clock": ds.clock.isoformat(), "site_limit_kw": ds.settings["site_limit_kw"],
                "nameplate_kw": cfg.NAMEPLATE_KW, "chargers": an.chargers_view(ds)}

    @r.get("/chargers/{charger_id}")
    def _charger(charger_id: str, db=Depends(mall_db)):
        ds = _need(an.load(db))
        if charger_id not in cfg.BY_ID:
            raise HTTPException(404, "Unknown charger")
        return an.charger_detail(ds, db, charger_id)

    @r.get("/sessions")
    def _sessions(limit: int = Query(50, ge=1, le=500), charger: Optional[str] = None, status: Optional[str] = None, db=Depends(mall_db)):
        ds = _need(an.load(db))
        return {"label": cfg.DATA_LABEL, "sessions": an.sessions_list(ds, limit, charger, status)}

    @r.get("/sessions/analytics")
    def _sessions_analytics(days: int = Query(30, ge=1, le=120), db=Depends(mall_db)):
        return an.session_analytics(_need(an.load(db)), days)

    @r.get("/finance")
    def _finance(period: str = Query("day"), db=Depends(mall_db)):
        try:
            return an.finance(_need(an.load(db)), period)
        except ValueError as exc:
            bad(exc)

    @r.get("/capacity")
    def _capacity(days: int = Query(7, ge=1, le=60), db=Depends(mall_db)):
        return an.capacity(_need(an.load(db)), days)

    @r.get("/demand")
    def _demand(db=Depends(mall_db)):
        return an.demand_trends(_need(an.load(db)))

    @r.get("/co2")
    def _co2(db=Depends(mall_db)):
        return an.co2(_need(an.load(db)), db, outlook_summary(db))

    @r.get("/forecasts/latest")
    def _forecasts(db=Depends(mall_db)):
        ds = _need(an.load(db))
        return {"label": cfg.DATA_LABEL, "clock": ds.clock.isoformat(), "targets": [an.latest_forecasts(db, ds, t) for t in _targets()],
                "note": "Per-charger forecasts and the site forecast are separate models; per-charger values are not added up to the site value."}

    @r.get("/forecast-history")
    def _history(target: str = Query("SITE"), window: str = Query("24h"), horizon: int = Query(1), db=Depends(mall_db)):
        ds = _need(an.load(db))
        if target not in _targets():
            raise HTTPException(422, "target must be SITE or a charger id")
        try:
            hours = fh.window_hours(window)
            start = ds.clock - (hours - 1) * HOUR
            rows = [x for x in an.reading_rows(ds, target) if x.timestamp_hour >= start - 24 * HOUR]
            out = fh.build_history(rows, an.forecast_rows(db, target, start - 24 * HOUR), ds.clock, window, horizon,
                                   state=_state_ns(db), control=_control_ns(db))
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        # hours with no packet at all, and hours whose site total is incomplete, are both MISSING (never 0)
        out["label"] = cfg.DATA_LABEL
        out["target"] = target
        out["available"] = True
        out["window"]["fully_covered"] = ds.first_hour <= start
        out["window"]["available_windows"] = [k for k, h in fh.WINDOWS.items() if ds.first_hour <= ds.clock - (h - 1) * HOUR]
        out["model"]["retrain_every_hours"] = 24
        return out

    @r.get("/explain/forecast")
    def _xf(target: str = Query("SITE"), horizon: int = Query(1), db=Depends(mall_db)):
        return explain_forecast(db, target, horizon)

    @r.get("/explain/decision")
    def _xd(db=Depends(mall_db)):
        return explain_decision(db)

    @r.get("/expansion")
    def _expansion(db=Depends(mall_db)):
        ds = _need(an.load(db))
        return expansion_result(db, ds)

    @r.get("/alerts")
    def _alerts(db=Depends(mall_db)):
        ds = _need(an.load(db))
        exp = next(iter(ex._CACHE.values())) if ex._CACHE else None
        items = an.alerts(ds, db, svc(db), ops.control_dict(db), exp)
        return {"label": cfg.DATA_LABEL, "alerts": items,
                "counts": {c: sum(1 for a in items if a["category"] == c and a["status"] == "ACTIVE") for c in ("OPERATIONAL", "SECURITY", "DATA_QUALITY", "PLANNING")},
                "categories": {"OPERATIONAL": "Chargers, congestion, demand and forecasts", "SECURITY": "Physically implausible or conflicting data (possible tampering)",
                               "DATA_QUALITY": "Missing, invalid or stale data", "PLANNING": "Capacity and expansion"},
                "statuses": {"ACTIVE": "Needs attention now", "RESOLVED": "Happened recently, no longer active", "TEST": "Injected by an acceptance test"}}

    @r.get("/reconciliation")
    def _recon(db=Depends(mall_db)):
        return reconciliation(_need(an.load(db)))

    @r.get("/provenance")
    def _prov(db=Depends(mall_db)):
        return provenance()

    @r.get("/settings")
    def _settings(db=Depends(mall_db)):
        return ops.settings_dict(db)

    @r.put("/settings")
    def _put_settings(body: dict = Body(...), db=Depends(mall_db)):
        try:
            return ops.save_settings(db, body.get("values") or body, db.info.get("email"))
        except ops.IngestError as exc:
            bad(exc)

    @r.get("/control")
    def _control(db=Depends(mall_db)):
        return ops.control_dict(db)

    @r.post("/control")
    def _set_control(body: dict = Body(...), db=Depends(mall_db)):
        try:
            return ops.set_control(db, str(body.get("action", "")), seconds_per_hour=body.get("seconds_per_hour"),
                                   steps=int(body.get("steps", 1) or 1), confirm=bool(body.get("confirm")), user=db.info.get("email"))
        except ops.IngestError as exc:
            bad(exc)

    # ---- data-source contract (used by the Mall simulator; a real integration could post the same)
    @r.post("/ingest/hours")
    def _ingest(body: dict = Body(...), db=Depends(mall_db)):
        packets = body.get("packets")
        if not isinstance(packets, list) or not packets or len(packets) > 200:
            raise HTTPException(422, "packets must be a list of 1–200 completed hours")
        verifier = None
        from app.security import config as sec_cfg
        if sec_cfg.mall_enforce():
            # v20.1: a meter reading is stored only with a matching ACCEPTED device-signed security record
            from app.security.mall_link import make_verifier
            verifier = make_verifier(db)
        return ops.ingest_batch(db, packets, is_bootstrap=bool(body.get("bootstrap")), verifier=verifier)

    @r.post("/forecasts/batch")
    def _fc_batch(body: dict = Body(...), db=Depends(mall_db)):
        try:
            out = ops.store_forecasts(db, body)
        except (ops.IngestError, KeyError, ValueError) as exc:
            bad(exc)
        # v20.1: record which accepted (device-signed / unsigned / missing) hours this forecast could see
        from app.security import provenance
        fi = provenance.record_mall_forecast(db, body["target"], ops.utc(body["origin"]), body.get("model_run_id"))
        out["forecast_input_id"] = fi
        return out

    @r.get("/service-state")
    def _svc(db=Depends(mall_db)):
        return svc(db)

    @r.put("/service-state")
    def _put_svc(body: dict = Body(...), db=Depends(mall_db)):
        try:
            return ops.update_service_state(db, body)
        except ops.IngestError as exc:
            bad(exc)

    @r.get("/ingest/checkpoint")
    def _cp(kind: str = Query("LATEST"), db=Depends(mall_db)):
        return {"checkpoint": ops.checkpoint(db, kind)}

    @r.put("/ingest/checkpoint")
    def _put_cp(body: dict = Body(...), db=Depends(mall_db)):
        try:
            return ops.save_checkpoint(db, body.get("kind", "LATEST"), body["hour_end"], body["state"], body.get("params"), body.get("engine_version"))
        except (ops.IngestError, KeyError) as exc:
            bad(exc)

    @r.get("/series")
    def _series(target: str = Query("SITE"), db=Depends(mall_db)):
        ds = _need(an.load(db))
        if target not in _targets():
            raise HTTPException(422, "target must be SITE or a charger id")
        return {"target": target, "records": an.site_series(ds) if target == "SITE" else an.charger_series(ds, target),
                "settings": {k: ds.settings[k] for k in ("customer_price_aed_per_kwh", "purchase_tariff_aed_per_kwh", "session_fee_aed")},
                "settings_version": ds.settings_version}

    # ---- EV growth scenarios (shared outlook engine)
    from app.operations_api import _outlook_routes

    def ctx_dep(db=Depends(mall_db)):
        ps.ensure_tables(db.get_bind())
        return outlook_context(db)

    def session_dep(db=Depends(mall_db)):
        return db

    _outlook_routes(r, "/outlook", ctx_dep, session_dep, user_of)
    return r

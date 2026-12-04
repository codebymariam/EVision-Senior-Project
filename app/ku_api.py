"""/api/v1/ku/* — KU workspace (monthly semantics). KU tenant only.

Mounted from app/main.py with ``app.include_router(build_ku_router(get_db))``.
External Research (OTHERCOMPANY) sessions receive 403 on every route.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse

from app import ku_service as svc
from app.distribution import PUBLIC_DEMO


def build_ku_router(get_db: Callable[..., Any]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/ku", tags=["ku-monthly"])

    def ku_db(db=Depends(get_db)):
        org = db.info.get("organization")
        if org != "KU":
            raise HTTPException(403, "The KU monthly workspace is only available to the Khalifa University tenant.")
        if PUBLIC_DEMO:
            raise HTTPException(503, "Campus data is excluded from this public distribution. Use a demo workspace.")
        from app.database import engines
        from app.ku_lab_store import create_ku_lab_tables, ku_lab_ready

        if not ku_lab_ready(engines["KU"]):
            create_ku_lab_tables(engines["KU"])  # additive only; never touches existing KU tables
        return db

    def call(fn, *a, **k):
        try:
            return fn(*a, **k)
        except svc.KUError as exc:
            raise HTTPException(exc.status, exc.detail) from exc

    @router.get("/context")
    def context(db=Depends(ku_db)):
        return call(svc.context, db)

    @router.get("/inventory")
    def inventory(campus: str = "MAIN", db=Depends(ku_db)):
        c = call(svc._campus, campus)
        inv = svc.inventory()["campuses"][c]
        return {"read_only": True, "semantics": svc.inventory()["semantics"], **inv,
                "charger_types": svc.charger_types(inv)}

    @router.get("/monthly")
    def monthly(campus: str = "MAIN", db=Depends(ku_db)):
        view = call(svc.forecast_view, db, campus)
        return {k: view[k] for k in ("campus", "campus_name", "mode", "source_label", "scope_label", "history", "observed_after",
                                     "observed_after_label", "excluded_months", "month_flags", "available", "reason")}

    @router.get("/imports")
    def imports(db=Depends(ku_db)):
        from app.ku_lab_store import import_runs
        return {"import_runs": import_runs(db)}

    @router.post("/imports")
    def post_import(csv_text: str = Body(..., media_type="text/csv"), db=Depends(ku_db)):
        from app.ku_lab_store import import_rows
        from app.ku_monthly import read_canonical_csv
        res = read_canonical_csv(csv_text)
        if not res.ok:
            raise HTTPException(422, {"errors": res.errors[:50], "n_errors": len(res.errors)})
        return import_rows(db, res.rows, sorted({r.source_file for r in res.rows}))

    @router.get("/forecast")
    def forecast(campus: str = "MAIN", scope: str = "CAMPUS", db=Depends(ku_db)):
        return call(svc.forecast_view, db, campus, scope)

    @router.get("/model-lab")
    def model_lab(campus: str = "MAIN", vintage: Optional[str] = None, scope: str = "CAMPUS", db=Depends(ku_db)):
        return call(svc.model_lab, db, campus, vintage, scope)

    @router.get("/forecast/compare")
    def compare(campus: str = "MAIN", models: str = "", vintage: Optional[str] = None, scope: str = "CAMPUS", db=Depends(ku_db)):
        return call(svc.compare, db, campus, [m.strip() for m in models.split(",") if m.strip()], vintage, scope)

    @router.get("/explain")
    def explain(target_month: str, campus: str = "MAIN", model: Optional[str] = None, vintage: Optional[str] = None,
                scope: str = "CAMPUS", db=Depends(ku_db)):
        return call(svc.explain, db, campus, target_month, model, vintage, scope)

    @router.get("/vintages")
    def vintages(campus: str = "MAIN", scope: str = "CAMPUS", db=Depends(ku_db)):
        return call(svc.vintages, db, campus, scope)

    @router.get("/vintage-trace")
    def vintage_trace(target_month: str, campus: str = "MAIN", scope: str = "CAMPUS", db=Depends(ku_db)):
        return call(svc.vintage_trace, db, campus, target_month, scope)

    @router.get("/forecast-change")
    def forecast_change(target_month: str, campus: str = "MAIN", from_vintage: Optional[str] = None,
                        to_vintage: Optional[str] = None, scope: str = "CAMPUS", db=Depends(ku_db)):
        return call(svc.forecast_change, db, campus, target_month, from_vintage, to_vintage, scope)

    @router.get("/replay/state")
    def replay_state(campus: str = "MAIN", db=Depends(ku_db)):
        from app.ku_lab_store import get_state, state_dict
        c = call(svc._campus, campus)
        return {"state": state_dict(get_state(db, c)), "replay_cutoffs": svc.replay_cutoffs(db, c),
                "default_cutoff": svc.default_replay_cutoff(db, c)}

    @router.post("/replay/control")
    def replay_control(body: dict = Body(...), db=Depends(ku_db)):
        return call(svc.replay_control, db, body.get("campus", "MAIN"), body.get("action", ""), body.get("cutoff"),
                    body.get("mode"), body.get("forecast_mode"))

    @router.get("/whatif/options")
    def whatif_options(campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.whatif_options, db, campus)

    @router.post("/whatif")
    def whatif(body: dict = Body(...), db=Depends(ku_db)):
        return call(svc.whatif, db, body.get("campus", "MAIN"), body)

    @router.get("/whatif/scenarios")
    def scenarios(campus: str = "MAIN", db=Depends(ku_db)):
        return {"scenarios": call(svc.scenarios, db, campus)}

    @router.get("/whatif/compare")
    def compare_scenarios(ids: str, campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.compare_scenarios, db, campus, [i for i in ids.split(",") if i])

    @router.get("/decision")
    def decision(campus: str = "MAIN", target_month: Optional[str] = None, db=Depends(ku_db)):
        return call(svc.decision, db, campus, target_month)

    # ---------------------------------------------------------------- v18.3 evidence layer
    @router.get("/evidence-ladder")
    def evidence_ladder(db=Depends(ku_db)):
        return svc.evidence_ladder()

    @router.get("/scopes")
    def scopes(campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.scopes, db, campus)

    @router.get("/coverage")
    def coverage(campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.coverage, db, campus)

    @router.get("/twin")
    def twin(campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.twin, db, campus)

    @router.get("/asset")
    def asset(asset_id: str, campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.asset_detail, db, campus, asset_id)

    @router.get("/infrastructure")
    def infrastructure(campus: str = "MAIN", db=Depends(ku_db)):
        """v20.0: physical assets, meters (technical view), verified meter ↔ asset links (Main), SAN list reconciliation."""
        from app.ku_infrastructure import infrastructure_view
        return call(infrastructure_view, db, campus)

    @router.get("/hierarchy")
    def hierarchy(campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.hierarchy, db, campus)

    @router.get("/recommendation")
    def recommendation(campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.recommendation, db, campus)

    @router.post("/scenario/concurrency")
    def scenario_concurrency(body: dict = Body(...), db=Depends(ku_db)):
        return call(svc.scenario_concurrency, db, body.get("campus", "MAIN"), body)

    @router.post("/scenario/occupancy")
    def scenario_occupancy(body: dict = Body(...), db=Depends(ku_db)):
        return call(svc.scenario_occupancy, db, body.get("campus", "MAIN"), body)

    @router.post("/scenario/electrical")
    def scenario_electrical(body: dict = Body(...), db=Depends(ku_db)):
        return call(svc.scenario_electrical, db, body.get("campus", "MAIN"), body)

    @router.post("/scenario/cost-batch")
    def scenario_cost_batch(body: dict = Body(...), db=Depends(ku_db)):
        return call(svc.cost_batch, db, body.get("campus", "MAIN"), body)

    @router.get("/alerts")
    def ku_alerts(db=Depends(ku_db)):
        return call(svc.alerts, db)

    @router.get("/export/model-selection", response_class=PlainTextResponse)
    def export_model_selection(campus: str = "MAIN", db=Depends(ku_db)):
        return PlainTextResponse(call(svc.export_model_selection, db, campus), media_type="text/csv")

    @router.get("/export/whatif", response_class=PlainTextResponse)
    def export_whatif(campus: str = "MAIN", db=Depends(ku_db)):
        return PlainTextResponse(call(svc.export_whatif, db, campus), media_type="text/csv")

    @router.get("/export/forecast-run")
    def export_forecast_run(run_id: str = Query(...), campus: str = "MAIN", db=Depends(ku_db)):
        return call(svc.export_forecast_run, db, campus, run_id)

    return router

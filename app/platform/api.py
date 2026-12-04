"""Unified platform API — /api/v1/platform/* — identical for all five workspaces.

The workspace is ALWAYS derived from the signed-in session token on the server (``identity``); no endpoint accepts a
workspace from the client, and every record lookup is filtered by it. Errors never reveal another workspace's data.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query

from app.platform import config_store as C
from app.platform import operations as OPS
from app.platform import recommendations as REC
from app.platform import replay as R
from app.platform import services as S
from app.platform import simulation as SIM
from app.platform import tariffs as T
from app.platform.workspaces import ORDER, WORKSPACES, public_card


def build_router(decode_token: Callable[[str], dict]) -> APIRouter:
    r = APIRouter(prefix="/api/v1/platform", tags=["EVision platform (all workspaces)"])

    def identity(authorization: Optional[str] = Header(default=None)) -> dict[str, str]:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Login required")
        ident = decode_token(authorization.removeprefix("Bearer ").strip())
        ws = ident["organization"]
        if ws not in WORKSPACES:
            raise HTTPException(403, "Unknown workspace")
        return {"workspace": ws, "email": ident.get("email", "")}

    def guard(fn, *a, **k):
        try:
            return fn(*a, **k)
        except T.TariffError as exc:
            raise HTTPException(422, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except KeyError:
            raise                       # a programming error, not "not found": let it surface as HTTP 500 with a traceback
        except LookupError as exc:
            raise HTTPException(404, str(exc))

    def mode_q(mode: str = Query("historical")) -> str:
        if mode not in S.MODES:
            raise HTTPException(422, f"mode must be one of {', '.join(S.MODES)}")
        return mode

    # -------------------------------------------------------------- public (login screen)
    @r.get("/workspaces/public")
    def workspaces_public():
        """The five login cards (no data, no secrets)."""
        return {"workspaces": [public_card(c) for c in ORDER]}

    # -------------------------------------------------------------- workspace
    @r.get("/workspace")
    def workspace(who=Depends(identity)):
        ws = who["workspace"]
        w = WORKSPACES[ws]
        return {"workspace": ws, "card": public_card(ws), "kind": w["kind"], "currency": w["currency"],
                "modes": list(S.MODES), "modules": ["home", "activity", "insights", "forecasting", "infrastructure", "decisions",
                                                    "tariffs", "finance", "sustainability", "security", "security_lab", "alerts",
                                                    "settings"],
                "data_source": S.data_source(ws)}

    @r.get("/data-source")
    def data_source(who=Depends(identity)):
        return S.data_source(who["workspace"])

    @r.get("/home")
    def home(mode: str = Depends(mode_q), record_visit: bool = True, who=Depends(identity)):
        return guard(S.home, who["workspace"], mode, who["email"], record_visit)

    @r.get("/insights")
    def insights(mode: str = Depends(mode_q), window_days: int = Query(365, ge=30, le=730), who=Depends(identity)):
        if mode == "operations":
            return guard(OPS.insights, who["workspace"])
        return guard(S.insights, who["workspace"], "replay" if mode == "replay" else "historical", window_days)

    @r.get("/forecast")
    def forecast(mode: str = Depends(mode_q), measure: str = Query("energy_kwh"),
                 charger_id: Optional[str] = Query(None, max_length=128), who=Depends(identity)):
        if measure not in ("energy_kwh", "sessions"):
            raise HTTPException(422, "measure must be energy_kwh or sessions")
        if mode == "operations":
            return guard(OPS.forecast, who["workspace"], charger_id)
        return guard(S.forecast_view, who["workspace"], "replay" if mode == "replay" else "historical", measure, charger_id)

    @r.get("/forecast/time-machine")
    def time_machine(cutoff: Optional[str] = None, reveal: bool = False, source: str = "recorded", who=Depends(identity)):
        from app.platform import time_machine_service as TM
        return guard(TM.view, who["workspace"], cutoff, reveal, source)

    @r.get("/forecast/worker")
    def forecast_worker_status(who=Depends(identity)):
        from app.platform.forecast_worker import status
        return guard(status, who["workspace"])

    @r.get("/forecast/evidence")
    def forecast_evidence(source: str = "recorded", who=Depends(identity)):
        from app.platform import time_machine_service as TM, forecast_evidence as E
        _, _, scope = guard(TM.series, who["workspace"], source)
        return {"scope":scope, "rows":guard(E.list_evidence,who["workspace"],scope)}

    @r.post("/forecast/evidence")
    def add_forecast_evidence(body: dict[str, Any] = Body(...), who=Depends(identity)):
        from app.platform import time_machine_service as TM, forecast_evidence as E
        _, _, scope = guard(TM.series, who["workspace"], str(body.get("source") or "recorded"))
        return guard(E.record,who["workspace"],scope,body,who["email"])

    @r.get("/forecast/journal")
    def forecast_journal(who=Depends(identity)):
        from app.platform import time_machine_service as TM
        return guard(TM.journal, who["workspace"])

    @r.post("/forecast/journal")
    def save_forecast_journal(body: dict[str, Any] = Body(default={}), who=Depends(identity)):
        from app.platform import time_machine_service as TM
        return guard(TM.journal, who["workspace"], True, str(body.get("source") or "recorded"), body.get("cutoff"))

    @r.get("/forecast/revisions")
    def forecast_revisions(measure: str = Query("energy_kwh"), limit: int = Query(60, ge=1, le=200),
                           who=Depends(identity)):
        return guard(S.forecast_revision_history, who["workspace"], measure, limit)

    @r.get("/infrastructure")
    def infrastructure(mode: str = Depends(mode_q), who=Depends(identity)):
        if mode == "operations":
            return guard(OPS.infrastructure, who["workspace"])
        return guard(S.infrastructure, who["workspace"], "replay" if mode == "replay" else "historical")

    @r.get("/infrastructure/chargers/{charger_id}")
    def charger_detail(charger_id: str, mode: str = Depends(mode_q), who=Depends(identity)):
        return guard(S.charger_detail, who["workspace"], charger_id,
                     "replay" if mode == "replay" else "historical")

    @r.get("/infrastructure/scenarios")
    def infrastructure_scenarios(limit: int = Query(12, ge=1, le=30), who=Depends(identity)):
        return guard(S.infrastructure_scenario_history, who["workspace"], limit)

    @r.post("/infrastructure/scenario")
    def infra_scenario(body: dict = Body(...), who=Depends(identity)):
        return guard(S.infrastructure_scenario, who["workspace"], body, who["email"])

    @r.get("/decisions")
    def decisions(mode: str = Depends(mode_q), who=Depends(identity)):
        if mode == "operations":
            return guard(OPS.decision, who["workspace"])
        return guard(S.decision, who["workspace"], mode if mode != "security_test" else "historical")

    # -------------------------------------------------------------- v21.5 decision support (two connected levels)
    @r.get("/recommendations")
    def recommendations(module: Optional[str] = Query(None, max_length=30), who=Depends(identity)):
        """Contextual recommendations for one module (or ``home`` = the top three). Same ids and evidence as /decisions/hub."""
        return guard(REC.recommendations, who["workspace"], module)

    @r.post("/recommendations/{rec_id}/status")
    def recommendation_status(rec_id: str, body: dict = Body(...), who=Depends(identity)):
        return guard(REC.set_status, who["workspace"], rec_id, str(body.get("status") or ""), body.get("note"), who["email"])

    @r.get("/decisions/hub")
    def decisions_hub(who=Depends(identity)):
        """The Decisions module: every recommendation, charger view, trade-offs, investment decision, risks and history."""
        return guard(REC.hub, who["workspace"])

    @r.get("/alerts")
    def alerts(mode: str = Depends(mode_q), who=Depends(identity)):
        return guard(S.alerts, who["workspace"], mode if mode in ("replay", "operations") else "historical")

    @r.get("/finance")
    def finance(mode: str = Depends(mode_q), tariff_id: Optional[int] = None, window_days: int = Query(365, ge=30, le=730),
                period: str = Query("day"), who=Depends(identity)):
        if mode == "operations":
            return guard(OPS.finance, who["workspace"], period)
        return guard(S.finance, who["workspace"], "replay" if mode == "replay" else "historical", tariff_id, window_days)

    @r.get("/finance/electricity-cost")
    def electricity_cost(who=Depends(identity)):
        """Finance › Electricity cost: the purchasing-cost configuration, prefilled (separate from customer prices)."""
        return guard(C.cost_editor, who["workspace"])

    @r.get("/sustainability")
    def sustainability(mode: str = Depends(mode_q), who=Depends(identity)):
        if mode == "operations":
            return guard(OPS.sustainability, who["workspace"])
        return guard(S.sustainability, who["workspace"], "replay" if mode == "replay" else "historical")

    # -------------------------------------------------------------- virtual operations (v21.1)
    @r.get("/operations")
    def operations(who=Depends(identity)):
        """The virtual site now: chargers, active sessions, today's totals, recent completed sessions. Starts / resumes automatically."""
        return guard(OPS.state, who["workspace"])

    @r.get("/operations/timeline")
    def operations_timeline(hours: int = Query(24, ge=1, le=168), who=Depends(identity)):
        return guard(OPS.timeline, who["workspace"], hours)

    @r.get("/operations/chargers/{charger_id}")
    def operations_charger(charger_id: str, who=Depends(identity)):
        return guard(OPS.charger_detail, who["workspace"], charger_id)

    @r.post("/operations/control")
    def operations_control(body: dict = Body(...), who=Depends(identity)):
        return guard(OPS.control, who["workspace"], str(body.get("action") or ""), body.get("seconds_per_hour"))

    @r.get("/operations/sessions")
    def operations_sessions(limit: int = Query(50, ge=1, le=500), who=Depends(identity)):
        st = guard(OPS.state, who["workspace"], True, limit)
        return {"workspace": who["workspace"], "label": OPS.VIRTUAL, "clock": st["clock"], "sessions": st["recent_completed"],
                "active": [c["session"] for c in st["chargers"] if c["session"]]}

    @r.get("/operations/verify")
    def operations_verify(who=Depends(identity)):
        return guard(OPS.verify, who["workspace"])

    # -------------------------------------------------------------- tariffs
    @r.get("/tariffs")
    def tariffs(who=Depends(identity)):
        return C.list_tariffs(who["workspace"])

    @r.post("/tariffs")
    def tariff_create(body: dict = Body(...), who=Depends(identity)):
        return guard(C.create_tariff, who["workspace"], body, who["email"])

    @r.post("/tariffs/preview")
    def tariff_preview(body: dict = Body(...), who=Depends(identity)):
        return guard(S.tariff_preview, who["workspace"], body)

    @r.post("/tariffs/compare")
    def tariff_compare(body: dict = Body(...), who=Depends(identity)):
        ids = [int(x) for x in (body.get("tariff_ids") or [])][:6]
        for i in ids:
            guard(C.get_tariff, who["workspace"], i)
        return guard(S.tariff_compare, who["workspace"], ids, int(body.get("window_days") or 365))

    @r.post("/tariffs/compare-reference")
    def tariff_compare_reference(body: dict = Body(...), who=Depends(identity)):
        return guard(S.tariff_compare_reference, who["workspace"], body)

    @r.get("/tariffs/{tariff_id}")
    def tariff_get(tariff_id: int, who=Depends(identity)):
        return guard(C.get_tariff, who["workspace"], tariff_id)

    @r.post("/tariffs/{tariff_id}/activate")
    def tariff_activate(tariff_id: int, who=Depends(identity)):
        return guard(C.activate_tariff, who["workspace"], tariff_id, who["email"])

    # -------------------------------------------------------------- settings
    @r.get("/settings")
    def settings(who=Depends(identity)):
        return C.get_settings(who["workspace"])

    @r.put("/settings")
    def settings_put(body: dict = Body(...), who=Depends(identity)):
        out = guard(C.put_settings, who["workspace"], body, who["email"])
        if "ku_campus" in body:
            from app.platform import providers
            providers.clear_cache()
        return out

    # -------------------------------------------------------------- replay
    @r.get("/replay")
    def replay(who=Depends(identity)):
        return guard(R.view, who["workspace"])

    @r.post("/replay/start")
    def replay_start(body: dict = Body(default={}), who=Depends(identity)):
        t = datetime.fromisoformat(body["start"]) if body.get("start") else None
        return guard(R.start, who["workspace"], t, who["email"])

    @r.post("/replay/step")
    def replay_step(body: dict = Body(default={}), who=Depends(identity)):
        if body.get("periods"):
            return guard(R.step_period, who["workspace"], int(body["periods"]))
        minutes = int(body.get("minutes") or 60)
        if not 1 <= minutes <= 60 * 24 * 31:
            raise HTTPException(422, "minutes must be 1 – 44,640")
        return guard(R.step, who["workspace"], minutes)

    @r.post("/replay/stop")
    def replay_stop(who=Depends(identity)):
        return R.stop(who["workspace"])

    # -------------------------------------------------------------- simulation
    @r.get("/simulation/runs")
    def sim_runs(who=Depends(identity)):
        return {"workspace": who["workspace"], "runs": SIM.list_runs(who["workspace"]), "label": "SIMULATED"}

    @r.post("/simulation/run")
    def sim_run(body: dict = Body(default={}), who=Depends(identity)):
        tariff = guard(C.get_tariff, who["workspace"], int(body["tariff_id"])) if body.get("tariff_id") else None
        return guard(SIM.run, who["workspace"], body, who["email"], tariff)

    @r.get("/simulation/runs/{run_id}")
    def sim_get(run_id: int, who=Depends(identity)):
        return guard(SIM.get, who["workspace"], run_id)

    return r

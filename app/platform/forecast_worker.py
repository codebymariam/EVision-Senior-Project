"""Backend-owned issuance and persistent scoring, independent of an open app.

A database lease prevents concurrent workers processing the same tick. Forecast
snapshots stay immutable; scores are stored separately and can be refreshed.
"""
from datetime import datetime, timedelta, timezone
import os
import threading
import logging
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from app.platform import store
from app.platform.models import PlatForecastJournal, PlatForecastScore, PlatForecastWorkerState

log = logging.getLogger(__name__)


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def schema():
    for table in (PlatForecastJournal.__table__,PlatForecastScore.__table__,PlatForecastWorkerState.__table__):
        table.create(store.engine("PLATFORM"),checkfirst=True)


def lease(at):
    with store.platform() as db:
        key="forecast-worker-lease"
        won=db.execute(update(PlatForecastWorkerState).where(PlatForecastWorkerState.key==key,
                       PlatForecastWorkerState.lease_until<=at).values(lease_until=at+timedelta(minutes=10))).rowcount
        if won:
            return True
        if db.get(PlatForecastWorkerState,key) is not None:
            return False
        try:
            with db.begin_nested():
                db.add(PlatForecastWorkerState(key=key,lease_until=at+timedelta(minutes=10),payload={}))
                db.flush()
            return True
        except IntegrityError:
            return False


def save_status(key, payload):
    with store.platform() as db:
        row=db.get(PlatForecastWorkerState,key)
        if row is None:
            db.add(PlatForecastWorkerState(key=key,payload=payload))
        else:
            row.payload=payload


def score_workspace(ws):
    from app.platform import time_machine_service as TM
    at=now()
    with store.platform() as db:
        saved=db.execute(select(PlatForecastJournal).where(PlatForecastJournal.workspace==ws)).scalars().all()
        # Load each source/campus once, then require the identical circuit mapping.
        sources={}
        count=0
        for item in saved:
            p=item.payload
            parts=item.scope.split(":")
            campus=parts[1] if len(parts)>1 and parts[1] in ("MAIN","SAN") else None
            key=(p["source"],campus)
            if key not in sources:
                try:
                    if campus:
                        periods,_,scope=TM.series(ws,p["source"],campus_override=campus)
                    else:
                        periods,_,scope=TM.series(ws,p["source"])
                    sources[key]=(scope,{r.start.isoformat():r for r in periods if r.available_at<=at and r.end<=at})
                except Exception:
                    sources[key]=(None,{})
            scope,lookup=sources[key]
            if scope!=item.scope:
                continue
            for point in p["points"]:
                actual=lookup.get(point["target"])
                if actual is None:
                    continue
                for model,value in point["predictions"].items():
                    row=db.execute(select(PlatForecastScore).where(PlatForecastScore.workspace==ws,
                                  PlatForecastScore.journal_id==item.id,PlatForecastScore.target==point["target"],
                                  PlatForecastScore.model==model)).scalar_one_or_none()
                    if row is None:
                        row=PlatForecastScore(workspace=ws,journal_id=item.id,target=point["target"],model=model)
                        db.add(row)
                    bounds=point["ranges"].get(model)
                    row.actual=actual.energy_kwh
                    row.absolute_error=abs(actual.energy_kwh-value)
                    row.covered=(bounds[0]<=actual.energy_kwh<=bounds[1]) if bounds else None
                    row.actual_available_at=actual.available_at
                    row.scored_at=at
                    count+=1
        return count


def tick():
    from app.platform import time_machine_service as TM
    from app.platform.workspaces import ORDER
    schema()
    at=now()
    if not lease(at):
        return {"state":"another_worker_active"}
    result={}
    try:
        for ws in ORDER:
            streams=[("recorded",None)] if ws!="KU" else [("recorded","MAIN"),("recorded","SAN"),("smappee","MAIN"),("smappee","SAN")]
            if ws=="OTHERCOMPANY":
                streams.append(("hourly",None))
            status={"checked_at":at.isoformat(),"streams":{}}
            for source,campus in streams:
                key=source+(":"+campus if campus else "")
                try:
                    payload=TM.view(ws,source=source,campus_override=campus)
                    if payload.get("available"):
                        TM.persist_snapshot(ws,payload,historical=False)
                        status["streams"][key]="forecast_issued"
                    else:
                        status["streams"][key]="waiting_for_history"
                except Exception as exc:
                    # Safe error type only; never store connection URLs, credentials or raw provider errors.
                    status["streams"][key]="unavailable:"+type(exc).__name__
            try:
                status["scored_targets"]=score_workspace(ws)
                status["state"]="running" if any(v=="forecast_issued" for v in status["streams"].values()) else "waiting_for_data"
            except Exception as exc:
                status.update(state="scoring_unavailable",error=type(exc).__name__)
            save_status(ws,status)
            result[ws]=status
    finally:
        with store.platform() as db:
            row=db.get(PlatForecastWorkerState,"forecast-worker-lease")
            if row:
                row.lease_until=now()
    return result


class ForecastWorker:
    def __init__(self, interval=None):
        self.interval=max(15,int(interval or os.getenv("EVISION_FORECAST_INTERVAL_SECONDS","60")))
        self.stop_event=threading.Event()
        self.thread=None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        def loop():
            while not self.stop_event.is_set():
                try:
                    tick()
                except Exception as exc:
                    log.warning("Forecast worker unavailable (%s); retrying after interval",type(exc).__name__)
                self.stop_event.wait(self.interval)
        self.thread=threading.Thread(target=loop,name="evision-forecast-journal",daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)


worker=ForecastWorker()


def status(ws):
    schema()
    with store.platform() as db:
        row=db.get(PlatForecastWorkerState,ws)
        value=dict(row.payload) if row else {"state":"not_checked_yet"}
    value["enabled"]=os.getenv("EVISION_FORECAST_BACKGROUND","1")=="1"
    value["interval_seconds"]=worker.interval
    value["requires"]="Backend process running; client app may be closed."
    return value

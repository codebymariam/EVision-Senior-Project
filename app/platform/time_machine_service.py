"""Authenticated workspace adapters and immutable journal for Forecast Time Machine."""
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.platform import time_machine as TM, services as S, store
from app.platform.models import PlatForecastJournal
from app.platform.providers import Period


def series(ws, source="recorded", campus_override=None):
    if source not in ("recorded", "hourly", "smappee"):
        raise ValueError("Unknown forecast source")
    from app.platform import config_store as C
    campus = (C.get_settings(ws)["values"].get("ku_campus") or "MAIN") if ws == "KU" else ""
    if ws == "KU" and campus_override in ("MAIN", "SAN"):
        campus = campus_override
    scope = f"{source}:{campus}"
    if source == "smappee":
        if ws != "KU":
            raise ValueError("Smappee belongs to the KU workspace")
        from app.smappee import LoggerService, hourly, HOUR
        svc = LoggerService()
        site, mapping, ready = svc.configuration(campus)
        if not ready:
            return [], "HOUR", scope
        rows = svc.store.rows(campus, mapping, 0)
        if not rows:
            return [], "HOUR", scope + ":" + mapping
        end = int(datetime.now(timezone.utc).timestamp()*1000)//HOUR*HOUR
        start = min(r["timestamp_ms"] for r in rows)//HOUR*HOUR
        # First receipt is persisted per sample; legacy samples become known at migration time.
        seen = svc.store.receipt_times(campus, mapping)
        per = []
        for r in hourly(rows, site["circuits"], start, end):
            if not r["complete"]:
                continue
            t = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")).replace(tzinfo=None)
            ms = int(t.replace(tzinfo=timezone.utc).timestamp()*1000)
            received = max(seen.get((ts,c["id"]), end/1000) for ts in range(ms,ms+HOUR,300000) for c in site["circuits"])
            available = max(t+timedelta(hours=1), datetime.fromtimestamp(received, timezone.utc).replace(tzinfo=None))
            per.append(Period(t,t+timedelta(hours=1),r["energy_kwh"],None,available))
        return per, "HOUR", scope + ":" + mapping
    from app.platform.providers import provider
    pv = provider(ws, campus) if ws == "KU" else S.pv_for(ws)
    if source == "hourly":
        if not hasattr(pv, "hourly"):
            raise ValueError("This workspace has no usable measured hourly series. Use recorded periods.")
        return [Period(t,t+timedelta(hours=1),v,None,t+timedelta(hours=1)) for t,v in pv.hourly], "HOUR", scope
    # An archive ending mid-day cannot establish that day's total. Match the
    # complete-period cutoff used by the main Forecasting and Home modules.
    return [p for p in pv.periods() if p.end <= pv.last], pv.period, scope


def view(ws, cutoff=None, reveal=False, source="recorded", campus_override=None):
    per, unit, scope = series(ws, source, campus_override=campus_override) if campus_override else series(ws, source)
    per = sorted(per, key=lambda p:p.start)
    if not per:
        return {"available": False, "reason": "No usable readings yet. Commission the logger and collect complete hours.", "period": unit, "scope": scope}
    default_origin = (datetime.now(timezone.utc).replace(tzinfo=None, minute=0, second=0, microsecond=0)
                      if source == "smappee" else TM.step(max(p.end for p in per),unit,0))
    origin = datetime.fromisoformat(cutoff) if cutoff else default_origin
    result = TM.run(per,origin,unit,reveal)
    decision_replay(ws, per, result, source)
    from app.platform.forecast_evidence import enrich
    enrich(ws,scope,result)
    return {**result, "available": bool(result["points"]), "reason": "Insufficient history at this cutoff." if not result["points"] else None,
            "workspace":ws,"scope":scope,"source":source,"first_cutoff":TM.step(per[0].start,unit,1).isoformat(),
            "last_cutoff":default_origin.isoformat()}


def journal(ws, save=False, source="recorded", cutoff=None):
    table = PlatForecastJournal.__table__
    table.create(store.engine("PLATFORM"), checkfirst=True)
    if save:
        payload = view(ws,cutoff,False,source)
        if not payload.get("available"):
            raise ValueError(payload.get("reason") or "No forecast available")
        persist_snapshot(ws,payload,historical=bool(cutoff))
    with store.platform() as db:
        saved = db.execute(select(PlatForecastJournal).where(PlatForecastJournal.workspace==ws).order_by(PlatForecastJournal.id.desc()).limit(100)).scalars().all()
        from app.platform.models import PlatForecastScore
        PlatForecastScore.__table__.create(store.engine("PLATFORM"),checkfirst=True)
        scores = {(r.journal_id,r.target,r.model):r for r in db.execute(select(PlatForecastScore).where(PlatForecastScore.workspace==ws)).scalars()}
        rows = []
        sources = {}
        for row in saved:
            payload = row.payload
            saved_campus = row.scope.split(":")[1] if ":" in row.scope else ""
            key = (payload["source"],saved_campus)
            if key not in sources:
                try:
                    per, _, scope = (series(ws,payload["source"],campus_override=saved_campus)
                                     if ws == "KU" and saved_campus in ("MAIN","SAN") else series(ws,payload["source"]))
                    at = datetime.now(timezone.utc).replace(tzinfo=None)
                    sources[key] = (scope,{p.start.isoformat():p for p in per if p.available_at <= at and p.end <= at})
                except Exception:
                    # Persisted scores remain readable during a source/database outage.
                    sources[key] = (None,{})
            scope,lookup = sources[key]
            for point in payload["points"]:
                actual_period = lookup.get(point["target"]) if scope == row.scope else None
                for model,value in point["predictions"].items():
                    score = scores.get((row.id,point["target"],model))
                    actual = actual_period.energy_kwh if actual_period else score.actual if score else None
                    rows.append({"id":f"{row.id}:{point['horizon']}:{model}","issued_at":row.issued_at.isoformat(),"origin":payload["origin"],
                                 "scope":row.scope,"model":model,"target":point["target"],"expected":value,
                                 "range":point["ranges"].get(model),"actual":actual,"error":abs(actual-value) if actual is not None else None,
                                 "status":"Scored" if actual is not None else "Source unavailable" if scope is None else "Pending actual",
                                 "kind":payload.get("kind", "Saved snapshot"),"scored_at":score.scored_at.isoformat() if score else None})
        from app.platform.forecast_worker import status
        return {"rows":rows,"worker":status(ws),"note":journal_note(ws)}


def journal_note(ws):
    note = ("The backend issues and scores forecasts even when the client is closed. Saved predictions stay immutable; "
            "background scores are persisted.")
    if ws == "KU":  # the Smappee logger exists only in the KU workspace
        note += " Smappee remains scoped to the saved campus and circuit mapping."
    return note


def decision_replay(ws, per, result, source):
    """Replay the platform's occupancy + growth rule using completed sessions only."""
    import numpy as np
    origin = datetime.fromisoformat(result["origin"])
    decision = result["decision"]
    if ws == "OTHERCOMPANY":
        decision.update(action="ABSTAIN", reason="Research evidence cannot justify investment at an operating site.")
        return
    if source != "recorded" or ws == "KU":
        return
    pv = S.pv_for(ws)
    if pv.kind != "SESSIONS":
        return
    t = np.datetime64(origin, "s")
    start = t-np.timedelta64(90,"D")
    before = start-np.timedelta64(90,"D")
    known = pv.end <= t
    recent = known & (pv.end > start)
    previous = known & (pv.end > before) & (pv.end <= start)
    e1,e0 = float(pv.energy[recent].sum()), float(pv.energy[previous].sum())
    trend = e1/e0-1 if e0 > 0 else None
    ids = set(pv.post[known].tolist())
    occupancy = []
    for post in ids:
        mask = recent & (pv.post == post)
        seconds = ((pv.end[mask]-np.maximum(pv.start[mask],start))/np.timedelta64(1,"s")).clip(min=0).sum()
        occupancy.append(min(1.,float(seconds)/(90*86400)))
    mean = float(np.mean(occupancy)) if occupancy else 0.
    peak = max(occupancy,default=0.)
    first = result["points"][0] if result["points"] else None
    name = result["selected_model"]
    bounds = first["ranges"].get(name) if first else None
    enough = len(TM.history(per,origin)) >= 180 and bool(bounds)
    growing = trend is not None and trend >= .10 and bounds is not None and bounds[0] > e1/90
    action = "ABSTAIN" if not enough else "INVEST" if mean >= .60 and peak >= .85 and growing else "MONITOR"
    decision.update(action=action, occupancy_mean=mean, occupancy_max=peak, trend=trend,
                    reason="Replayed platform rule: INVEST means prepare an expansion study when mean occupancy ≥60%, busiest post ≥85%, 90-day growth ≥10%, and selected forecast P10 exceeds the recent daily mean. 180 observed days and a calibrated interval are required; otherwise ABSTAIN. Verify electrical capacity and costs before committing capital.",
                    recent_mean=e1/90, assumption="Next target demand exceeds the previous 90-day daily mean.",
                    assumption_held=(first["actual"]>e1/90) if first and first["actual"] is not None else None)


def persist_snapshot(ws,payload,historical=False):
    from sqlalchemy import select
    import hashlib
    from app.platform.forecast_worker import schema
    schema()
    payload=dict(payload)
    payload["kind"]="Saved historical replay" if historical else "Current forecast snapshot"
    payload["snapshot_key"]=hashlib.sha256((payload["fingerprint"]+"|"+payload["origin"]+"|"+payload["version"]+"|"+payload["kind"]).encode()).hexdigest()
    from app.platform.models import PlatForecastIssueKey
    from sqlalchemy.exc import IntegrityError
    PlatForecastIssueKey.__table__.create(store.engine("PLATFORM"),checkfirst=True)
    key=hashlib.sha256((ws+"|"+payload["scope"]+"|"+payload["snapshot_key"]).encode()).hexdigest()
    with store.platform() as db:
        if db.get(PlatForecastIssueKey,key) is not None:
            return
        try:
            with db.begin_nested():
                row=PlatForecastJournal(workspace=ws,scope=payload["scope"],payload=payload)
                db.add(row)
                db.flush()
                db.add(PlatForecastIssueKey(key=key,journal_id=row.id))
                db.flush()
        except IntegrityError:
            # Another client/worker issued the identical snapshot concurrently.
            if db.get(PlatForecastIssueKey,key) is None:
                raise

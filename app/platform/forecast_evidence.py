"""Workspace-scoped, auditable context for forecast misses and decision readiness."""
from datetime import datetime, timezone
from sqlalchemy import select
from app.platform import store
from app.platform.models import PlatForecastEvidence, HistWeather

KINDS=("EVENT","OUTAGE","WEATHER","CAPACITY","FINANCE")


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def schema():
    PlatForecastEvidence.__table__.create(store.engine("PLATFORM"),checkfirst=True)


def record(ws, scope, body, by):
    schema()
    kind=str(body.get("kind") or "EVENT").upper()
    title=str(body.get("title") or "").strip()
    detail=str(body.get("details") or "").strip()
    ref=str(body.get("source_ref") or "").strip()
    if kind not in KINDS or not title or len(title)>200 or not detail or len(detail)>5000 or not ref or len(ref)>500:
        raise ValueError("Provide a kind, title, details and source reference within the field limits.")
    try:
        start=datetime.fromisoformat(body["starts_at"])
        end=datetime.fromisoformat(body["ends_at"])
        known=datetime.fromisoformat(body["known_at"])
    except (KeyError,TypeError,ValueError):
        raise ValueError("Provide valid start, end and source-available timestamps.") from None
    if any(t.tzinfo is not None for t in (start,end,known)) or end<=start or known>now():
        raise ValueError("Use source-local timestamps without timezone offsets, an end after start, and a source-available time no later than now.")
    with store.platform() as db:
        row=PlatForecastEvidence(workspace=ws,scope=scope,kind=kind,title=title,details=detail,source_ref=ref,
                                 starts_at=start,ends_at=end,known_at=known,verified=body.get("verified") is True,
                                 created_by=by,created_at=now())
        db.add(row)
        db.flush()
        return {"id":row.id,"saved":True}


def list_evidence(ws,scope,at=None):
    schema()
    with store.platform() as db:
        query=select(PlatForecastEvidence).where(PlatForecastEvidence.workspace==ws,PlatForecastEvidence.scope==scope)
        if at:
            query=query.where(PlatForecastEvidence.known_at<=at)
        rows=db.execute(query.order_by(PlatForecastEvidence.starts_at.desc()).limit(100)).scalars().all()
        return [{"id":r.id,"kind":r.kind,"title":r.title,"details":r.details,"source_ref":r.source_ref,
                 "starts_at":r.starts_at.isoformat(),"ends_at":r.ends_at.isoformat(),"known_at":r.known_at.isoformat(),
                 "verified":r.verified,"created_at":r.created_at.isoformat()} for r in rows]


def enrich(ws,scope,result):
    origin=datetime.fromisoformat(result["origin"])
    known=list_evidence(ws,scope,origin)
    verified=[e for e in known if e["verified"]]
    # Report missing investment evidence; a document attachment alone is never a financial calculation.
    required=[("CAPACITY","Verified electrical capacity / peak or queue study"),("FINANCE","Verified expansion costs and financial assessment")]
    result["decision"]["evidence_known_at_cutoff"]=verified
    result["decision"]["missing_evidence"]=[label for kind,label in required if not any(e["kind"]==kind for e in verified)]
    miss=result.get("worst_miss")
    if not result.get("revealed") or not miss:
        return result
    from app.platform.time_machine import step
    target=datetime.fromisoformat(miss["target"])
    end=step(target,result["period"],1)
    context=[{**e,"known_at_cutoff":datetime.fromisoformat(e["known_at"])<=origin}
             for e in list_evidence(ws,scope) if e["verified"] and datetime.fromisoformat(e["starts_at"])<end and datetime.fromisoformat(e["ends_at"])>target]
    if ws in ("MALL","BUS_STATION","GOV_AGENCY") and result["period"]=="DAY":
        with store.history(ws) as db:
            weather=db.execute(select(HistWeather).where(HistWeather.date==target.date())).scalars().all()
            for w in weather:
                context.append({"kind":"WEATHER","title":f"Recorded weather · {w.district}",
                                "details":f"Temperature {w.temperature_c} °C; precipitation {w.precipitation_mm} mm; humidity {w.humidity_pct}%.",
                                "source_ref":f"Weather_Data.csv, district {w.district}, line {w.source_line}, SHA256 {w.source_row_sha256}",
                                "known_at_cutoff":False,"verified":True,
                                "availability_note":"Archive has no publication time; shown after reveal only and not used as a forecast input."})
    miss["context"]=context
    miss["evidence"]=("Recorded context is shown with source references and whether it was known at the forecast cutoff. These observations can support investigation; they do not prove the cause of the error."
                      if context else "No verified contextual evidence overlaps this target. Add a sourced event or outage record to investigate; the cause remains unknown.")
    return result

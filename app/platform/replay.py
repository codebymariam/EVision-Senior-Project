"""HISTORICAL REPLAY — NOT LIVE. Chronological replay of recorded evidence with a persistent virtual clock.

Rules (tested):
* The replay clock lives in evision_platform (plat_replay) — it survives restarts and never touches history tables.
* A session is visible from its recorded START; its energy is revealed only at its recorded END; its payment only at its
  recorded PAYMENT time. Period totals (day / month) are revealed when the period has ended.
* At every checkpoint (each day boundary for daily workspaces, each month boundary for KU) EVision issues forecasts using
  only data available at that instant (forecasting.visible), stores them with their origin (context REPLAY), and fills in the
  actual value once the target period has ended inside the replay — labelled HISTORICAL ACTUAL.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np
from sqlalchemy import select

from app.platform import forecasting as F
from app.platform import store
from app.platform.models import PlatForecast, PlatReplay
from app.platform.providers import add_months, provider
from app.platform.workspaces import HISTORICAL_REPLAY

MAX_CHECKPOINTS_PER_STEP = 62


def _iso(t: Optional[datetime]) -> Optional[str]:
    return t.isoformat() if t else None


def _boundary(t: datetime, period: str) -> datetime:
    if period == "DAY":
        return datetime.combine(t.date(), datetime.min.time())
    return datetime(t.year, t.month, 1)


def _next_boundary(t: datetime, period: str) -> datetime:
    if period == "DAY":
        return datetime.combine(t.date() + timedelta(days=1), datetime.min.time())
    return datetime.combine(add_months(t.date().replace(day=1), 1), datetime.min.time())


def active(workspace: str) -> Optional[PlatReplay]:
    with store.platform() as s:
        r = s.execute(select(PlatReplay).where(PlatReplay.workspace == workspace, PlatReplay.status == "ACTIVE")
                      .order_by(PlatReplay.id.desc())).scalars().first()
        if r is not None:
            s.expunge(r)
        return r


def bounds(workspace: str) -> tuple[datetime, datetime, str]:
    pv = provider(workspace)
    per = pv.periods()
    return per[0].start, per[-1].end, pv.period


def start(workspace: str, start_at: Optional[datetime], by: str) -> dict[str, Any]:
    first, last, period = bounds(workspace)
    # default: leave 8 weeks (DAY) / 15 months (MONTH) of earlier history so the first forecast has context
    default = first + timedelta(days=56) if period == "DAY" else datetime.combine(add_months(first.date(), 15), datetime.min.time())
    t0 = _boundary(start_at or default, period)
    if not (first <= t0 < last):
        raise ValueError(f"Replay start must be between {first:%d %b %Y} and {last:%d %b %Y}")
    with store.platform() as s:
        for r in s.execute(select(PlatReplay).where(PlatReplay.workspace == workspace, PlatReplay.status == "ACTIVE")).scalars():
            r.status = "RESET"
        r = PlatReplay(workspace=workspace, status="ACTIVE", start_at=t0, end_at=last, clock=t0, last_checkpoint=None, created_by=by)
        s.add(r)
        s.flush()
        rid = r.id
    _checkpoint(workspace, rid, t0, period)
    _set_checkpoint(rid, t0)
    from app.platform import changes
    changes.log(workspace, "REPLAY_STARTED", f"Historical replay started at {t0:%d %b %Y} (replay clock).", {"replay_id": rid})
    return view(workspace)


def _set_checkpoint(rid: int, t: datetime) -> None:
    with store.platform() as s:
        s.get(PlatReplay, rid).last_checkpoint = t


def _checkpoint(workspace: str, rid: int, origin: datetime, period: str) -> None:
    pv = provider(workspace)
    per = pv.periods()
    measures = ["energy_kwh"] + (["sessions"] if pv.kind == "SESSIONS" else [])
    rows = []
    for measure in measures:
        fp, n, through = F.fingerprint(per, origin, measure)
        for f in F.forecast(per, origin, period, measure):
            rows.append(dict(workspace=workspace, context="REPLAY", run_ref=str(rid), origin=origin, target=f.target, period=period,
                             horizon=f.horizon, measure=measure, model=F.MODEL, p10=f.p10, p50=f.p50, p90=f.p90,
                             input_through=through, input_count=n, input_sha256=fp))
    with store.platform() as s:
        existing = {(r.origin, r.target, r.horizon, r.measure) for r in s.execute(
            select(PlatForecast).where(PlatForecast.workspace == workspace, PlatForecast.context == "REPLAY",
                                       PlatForecast.run_ref == str(rid), PlatForecast.origin == origin)).scalars()}
        for r in rows:
            if (r["origin"], r["target"], r["horizon"], r["measure"]) not in existing:
                s.add(PlatForecast(**r))


def _reveal(workspace: str, rid: int, clock: datetime, period: str) -> int:
    pv = provider(workspace)
    by_start = {p.start.date(): p for p in pv.periods()}
    n = 0
    with store.platform() as s:
        for f in s.execute(select(PlatForecast).where(PlatForecast.workspace == workspace, PlatForecast.context == "REPLAY",
                                                      PlatForecast.run_ref == str(rid), PlatForecast.actual.is_(None))).scalars():
            p = by_start.get(f.target)
            if p is None or p.available_at > clock:
                continue
            f.actual = float(p.sessions if f.measure == "sessions" else p.energy_kwh)
            f.actual_kind = "HISTORICAL ACTUAL"
            f.actual_known_at = p.available_at
            n += 1
    return n


def step(workspace: str, minutes: int) -> dict[str, Any]:
    r = active(workspace)
    if r is None:
        raise LookupError("No active replay — start one first.")
    _, _, period = bounds(workspace)
    if period == "MONTH":
        minutes = max(minutes, 1)
    new_clock = min(r.clock + timedelta(minutes=minutes), r.end_at)
    # checkpoints at every boundary crossed (bounded per call so a long jump stays responsive)
    b = _next_boundary(r.last_checkpoint or r.clock, period)
    done = 0
    last_cp = r.last_checkpoint
    while b <= new_clock and done < MAX_CHECKPOINTS_PER_STEP:
        _checkpoint(workspace, r.id, b, period)
        last_cp = b
        b = _next_boundary(b, period)
        done += 1
    if b <= new_clock:                 # too many checkpoints in one call: stop the clock at the last processed checkpoint
        new_clock = last_cp
    with store.platform() as s:
        row = s.get(PlatReplay, r.id)
        row.clock = new_clock
        row.last_checkpoint = last_cp
        if new_clock >= row.end_at:
            row.status = "ENDED"
    _reveal(workspace, r.id, new_clock, period)
    return view(workspace, replay_id=r.id)


def step_period(workspace: str, n: int = 1) -> dict[str, Any]:
    """Advance by n whole periods (days or months)."""
    r = active(workspace)
    if r is None:
        raise LookupError("No active replay — start one first.")
    _, _, period = bounds(workspace)
    t = r.clock
    for _ in range(max(1, n)):
        t = _next_boundary(t, period)
    return step(workspace, int((t - r.clock).total_seconds() // 60))


def stop(workspace: str) -> dict[str, Any]:
    with store.platform() as s:
        for r in s.execute(select(PlatReplay).where(PlatReplay.workspace == workspace, PlatReplay.status == "ACTIVE")).scalars():
            r.status = "RESET"
    return {"workspace": workspace, "active": False}


def view(workspace: str, replay_id: Optional[int] = None) -> dict[str, Any]:
    with store.platform() as s:
        q = select(PlatReplay).where(PlatReplay.workspace == workspace)
        q = q.where(PlatReplay.id == replay_id) if replay_id else q.where(PlatReplay.status.in_(("ACTIVE", "ENDED")))
        r = s.execute(q.order_by(PlatReplay.id.desc())).scalars().first()
        if r is not None:
            s.expunge(r)
    first, last, period = bounds(workspace)
    base = {"workspace": workspace, "label": HISTORICAL_REPLAY + " — NOT LIVE", "period": period,
            "source_period": {"from": _iso(first), "to": _iso(last)}}
    if r is None:
        return {**base, "active": False, "note": "No replay running. Start one to replay recorded activity chronologically."}
    clock = r.clock
    pv = provider(workspace)
    out = {**base, "active": r.status == "ACTIVE", "status": r.status, "replay_id": r.id, "clock": _iso(clock),
           "start": _iso(r.start_at), "end": _iso(r.end_at),
           "progress": (clock - r.start_at).total_seconds() / max(1.0, (r.end_at - r.start_at).total_seconds()),
           "time_basis": "Source local time (as recorded)" if pv.kind == "SESSIONS" else
                         ("Month boundaries (KU monthly meter data)" if period == "MONTH" else "UTC (research file)")}
    # period series visible at the clock (last 42 days / 18 months)
    vis = [p for p in pv.periods() if p.available_at <= clock]
    tail = vis[-42:] if period == "DAY" else vis[-18:]
    out["series"] = [{"period_start": _iso(p.start), "energy_kwh": round(p.energy_kwh, 3), "sessions": p.sessions,
                      "label": "HISTORICAL ACTUAL (revealed)"} for p in tail]
    with store.platform() as s:
        fc = s.execute(select(PlatForecast).where(PlatForecast.workspace == workspace, PlatForecast.context == "REPLAY",
                                                  PlatForecast.run_ref == str(r.id), PlatForecast.measure == "energy_kwh")
                       .order_by(PlatForecast.origin.desc())).scalars().all()
        latest_origin = fc[0].origin if fc else None
        out["latest_forecast"] = [{"origin": _iso(f.origin), "target": f.target.isoformat(), "horizon": f.horizon,
                                   "p10": f.p10, "p50": f.p50, "p90": f.p90, "label": "FORECAST"}
                                  for f in fc if f.origin == latest_origin]
        known = [f for f in fc if f.actual is not None]
        out["evaluation"] = {
            "label": "Forecast vs HISTORICAL ACTUAL — only targets that have ended in the replay",
            "pairs": len(known),
            "by_horizon": [{"horizon": h, "pairs": len(k), "mae": float(np.mean([abs(f.actual - f.p50) for f in k])),
                            "coverage": (float(np.mean([f.p10 <= f.actual <= f.p90 for f in k if f.p10 is not None]))
                                         if any(f.p10 is not None for f in k) else None)}
                           for h in F.HORIZONS[period] for k in [[f for f in known if f.horizon == h]] if k],
            "recent": [{"origin": _iso(f.origin), "target": f.target.isoformat(), "horizon": f.horizon, "p50": f.p50,
                        "actual": f.actual, "error": f.actual - f.p50, "revealed_at": _iso(f.actual_known_at)}
                       for f in sorted(known, key=lambda f: (f.target, f.horizon), reverse=True)[:12]],
        }
    if pv.kind == "SESSIONS":
        out["activity"] = session_activity(pv, r.start_at, clock)
    return out


def session_activity(pv, replay_start: datetime, clock: datetime) -> dict[str, Any]:
    """What the replay clock shows for session data — no value is shown before it was recorded."""
    c = np.datetime64(clock)
    s0 = np.datetime64(replay_start)
    started = pv.start <= c
    ended = pv.end <= c
    act = started & ~ended
    posts = []
    for p in pv.post_ids:
        m = act & (pv.post == p)
        idx = np.where(m)[0]
        if len(idx):
            i = idx[-1]
            posts.append({"post_id": p, "status": "CONNECTED (recorded session in progress)",
                          "session_started_at": str(pv.start[i].astype(datetime)), "energy_kwh": None,
                          "energy_note": "revealed when the recorded session ends"})
        else:
            posts.append({"post_id": p, "status": "IDLE (no recorded session at this time)"})
    since = (pv.start >= s0) & started
    done_since = since & ended
    paid = since & (pv.paid <= c)
    recent_idx = np.where(started & (pv.start >= c - np.timedelta64(6, "h")))[0][-20:]
    recent = []
    for i in reversed(recent_idx):
        e = bool(ended[i])
        recent.append({"post_id": int(pv.post[i]), "start": str(pv.start[i].astype(datetime)),
                       "end": str(pv.end[i].astype(datetime)) if e else None,
                       "energy_kwh": round(float(pv.energy[i]), 3) if e else None,
                       "payment_cny": round(float(pv.payment[i]), 2) if pv.paid[i] <= c else None,
                       "state": "ENDED" if e else "IN PROGRESS"})
    return {"posts": posts, "connected_now": int(act.sum()),
            "since_replay_start": {"sessions_started": int(since.sum()), "sessions_ended": int(done_since.sum()),
                                   "energy_revealed_kwh": round(float(pv.energy[done_since].sum()), 3),
                                   "payments_revealed_cny": round(float(pv.payment[paid].sum()), 2)},
            "recent_sessions": recent,
            "rule": "Sessions appear at their recorded start; energy is shown only after the recorded end; payment only after the "
                    "recorded payment time."}

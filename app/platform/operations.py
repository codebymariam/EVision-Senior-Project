"""VIRTUAL OPERATIONS (v21.1) — a continuously running virtual charging site for every workspace, driven by that workspace's
own evidence. It is the default view of the app: no Start button, no date to choose.

What it is
* A backend-managed virtual clock per workspace (``plat_ops_state``) that advances with real time while EVision is in use
  (default: one virtual hour every 30 real seconds; adjustable). Sessions arrive, start on a charger, deliver energy, are
  charged with the workspace's active tariff and finish — stored as VIRTUAL records in ``plat_ops_sessions``.
* Every screen reads this one backend state (Home, Activity, Insights, Forecasting, Infrastructure, Decisions, Finance,
  Sustainability, Alerts), so a session starting on a charger shows up everywhere — no client-side animation.

What drives it (``Profile``)
* Mall / Bus Station / Government Agency — the workspace's REAL charging posts (21–28, 53–60, 61–68). Arrivals per post and
  hour of the week = recorded session starts in the last 365 recorded days; each virtual session copies the energy, duration and
  end cause of a recorded session of the same post in the same 4-hour block (bootstrap). Without an active tariff, a session is
  priced as its source session was recorded (``RECORDED_PRICING``).
* Khalifa University — virtual assets = authorized metered assets (campus inputs are excluded from the public distribution).
  KU has only monthly meter totals, so hourly behaviour is an explicit assumption: a campus day profile (working hours) scaled
  so the expected daily energy equals the mean of the last three metered months. Power 0.40–0.85 × listed kW, 0.5–4 h.
  KU's real monthly meter records are never touched and never mixed with these values. Customer charging FREE by default.
* External Research — eight virtual 22 kW chargers (the research planning profile ``RESEARCH_SCENARIO_8x22KW``); arrivals
  follow the ACN Caltech hour-of-week energy profile (Pacific time), scaled to the ACN mean daily energy.

Rules
* Deterministic: the arrivals of virtual hour H are drawn from ``default_rng([seed, generation, H])``; processing is
  chronological, so the result does not depend on how often clients poll. ``(workspace, generation, session_key)`` is unique —
  concurrent clients cannot create duplicate sessions, and there is no background job to duplicate.
* Resume: state is persisted; after a restart or a pause in use, the clock catches up at most ``MAX_CATCHUP_SECONDS`` of
  real time (idle time is not fast-forwarded through).
* Tariffs: a session is priced with the tariff ACTIVE when it started; activating a new tariff affects later sessions only.
  Multi-period charges use the documented ESTIMATE (tariffs.session_charge). For China history-backed workspaces,
  reference electricity expense uses the imported TOU schedule by default (NOT verified procurement expenditure);
  an operator cost assumption overrides it. Historical records and recorded payments are only read.
* Forecasts: at every virtual hour boundary, +1 h / +6 h / +24 h hourly energy forecasts (model ``hour-of-week-profile-v1``:
  hour-of-week P10/P50/P90 of this generator × the recent level ratio of the last 24 virtual hours, clipped 0.7–1.4); the actual
  is filled in when the target hour has passed. These are virtual-operation forecasts, never real-world validation.
* Nothing here is live physical telemetry, a historical record or a security event.
"""

from __future__ import annotations

import hashlib
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import and_, func, or_, select

from app.platform import config_store as C
from app.platform import store
from app.platform import tariffs as T
from app.platform.models import PlatOpsForecast, PlatOpsSession, PlatOpsState
from app.platform.workspaces import FORECAST, WORKSPACES
from app.wording import n_of

UTC = timezone.utc
EPOCH = datetime(2000, 1, 3)              # a Monday — hour index H = hours since EPOCH (workspace local time)
MODEL = "virtual-ops-v1"
FORECAST_MODEL = "hour-of-week-profile-v1"
HORIZONS = (1, 6, 24)
DEFAULT_SECONDS_PER_HOUR = 30.0
SPEEDS = [5.0, 15.0, 30.0, 60.0, 300.0, 3600.0]
MAX_CATCHUP_SECONDS = 600.0                # real seconds simulated at most per advance (idle time is not fast-forwarded)
MAX_FORECAST_ORIGINS = 48
VIRTUAL = "VIRTUAL OPERATIONS"
INDICATOR = "Virtual Operations · Based on historical data"
TZ = {"KU": "Asia/Dubai", "OTHERCOMPANY": "America/Los_Angeles", "MALL": "Asia/Shanghai", "BUS_STATION": "Asia/Shanghai",
      "GOV_AGENCY": "Asia/Shanghai"}
NOT_TELEMETRY = "Virtual operations driven by recorded patterns — not live charger telemetry, not historical records."


def hour_index(t: datetime) -> int:
    return int((t - EPOCH).total_seconds() // 3600)


def hour_start(h: int) -> datetime:
    return EPOCH + timedelta(hours=h)


def _seed(ws: str) -> int:
    return int(hashlib.sha256(f"evision-virtual-ops:{ws}".encode()).hexdigest()[:7], 16)   # fits a 32-bit INTEGER column


def _aware(t: Optional[datetime]) -> Optional[datetime]:
    if t is None:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _r(v, nd=2):
    # "+ 0.0" turns a rounded -0.0 into 0.0, so a break-even net is never reported as "-0".
    return None if v is None else round(float(v), nd) + 0.0


# ============================================================================ profiles (what drives each workspace)
@dataclass
class Arrival:
    key: str
    arrival: datetime
    preferred: str
    energy: float
    duration_h: float
    abnormal: bool = False
    end_cause: Optional[str] = None
    source_ref: Optional[str] = None
    rec_payment: Optional[float] = None
    rec_service: Optional[float] = None


@dataclass
class Profile:
    workspace: str
    kind: str                                  # SESSION_PATTERNS | KU_VIRTUAL | RESEARCH_VIRTUAL
    chargers: list[dict[str, Any]]
    rate: np.ndarray                           # chargers × 168 expected arrivals per hour
    basis: str
    assumptions: list[str]
    draw: Any = None                           # (rng, charger index, hour of day) -> dict
    quantiles: Optional[np.ndarray] = None     # 168 × 3 (P10, P50, P90) of virtual hourly energy
    charger_quantiles: Optional[dict[str, np.ndarray]] = None  # estimated per-charger reference from the same seeded run
    historical_abnormal_share: Optional[float] = None

    @property
    def charger_ids(self) -> list[str]:
        return [c["id"] for c in self.chargers]

    def arrivals(self, seed: int, gen: int, h: int) -> list[Arrival]:
        t0 = hour_start(h)
        how = t0.weekday() * 24 + t0.hour
        rng = np.random.default_rng([seed, gen, h])
        out = []
        for ci, c in enumerate(self.chargers):
            n = int(rng.poisson(self.rate[ci][how]))
            for _ in range(n):
                arr = t0 + timedelta(seconds=float(rng.uniform(0, 3600)))
                d = self.draw(rng, ci, t0.hour)
                out.append(Arrival(key=f"{h}-{len(out)}", arrival=arr.replace(microsecond=0), preferred=c["id"], **d))
        return out


def _session_profile(ws: str) -> Profile:
    from app.platform.providers import provider
    pv = provider(ws)
    end = datetime.combine(pv.last.date(), datetime.min.time())
    start = end - timedelta(days=365)
    m = (pv.start >= np.datetime64(start)) & (pv.start < np.datetime64(end))
    idx = np.where(m)[0]
    starts = pv.start[idx].astype("datetime64[s]").astype(datetime)
    how = np.array([s.weekday() * 24 + s.hour for s in starts])
    block = np.array([s.hour // 4 for s in starts])
    posts = pv.post[idx]
    dur = np.maximum((pv.end[idx] - pv.start[idx]).astype(float) / 3600.0, 1 / 60)
    weeks = 365 / 7.0
    ids = list(pv.post_ids)
    rate = np.array([np.bincount(how[posts == p], minlength=168) / weeks for p in ids])
    pools = {(ci, b): np.where((posts == p) & (block == b))[0] for ci, p in enumerate(ids) for b in range(6)}
    allp = {ci: np.where(posts == p)[0] for ci, p in enumerate(ids)}

    def draw(rng, ci, hod):
        pool = pools[(ci, hod // 4)]
        if len(pool) == 0:
            pool = allp[ci]
        j = pool[int(rng.integers(len(pool)))]
        g = idx[j]
        return {"energy": float(pv.energy[g]), "duration_h": float(dur[j]), "abnormal": bool(pv.abnormal[g]),
                "end_cause": (str(pv.end_cause[g]) if pv.end_cause[g] not in (None, "") else None),
                "source_ref": f"source line {int(pv.source_line[g])}", "rec_payment": float(pv.payment[g]),
                "rec_service": float(pv.service[g])}

    w = WORKSPACES[ws]
    chargers = [{"id": str(p), "label": f"Post {p}", "rating_kw": None,
                 "rating_note": "Rated power not in the source data (unknown)."} for p in ids]
    return Profile(ws, "SESSION_PATTERNS", chargers, rate,
                   basis=f"{w['display_name']}'s own recorded sessions ({start:%d %b %Y} – {end:%d %b %Y}, {len(idx):,} sessions)",
                   assumptions=[
                       f"Charging posts {ids[0]}–{ids[-1]} are the workspace's real post identifiers.",
                       f"Arrivals per post and hour of the week = recorded session starts in the last 365 recorded days "
                       f"({start:%b %Y} – {end:%b %Y}).",
                       "Each virtual session copies the energy, duration and end cause of a recorded session of the same post in the "
                       "same 4-hour block of the day.",
                       "Energy is delivered evenly over the session (an estimate — the source has session totals only).",
                       "Without an active tariff a session is charged as its source session was recorded (recorded pricing); with "
                       "an active tariff the tariff in force at the session start applies.",
                       "An arrival that finds its post busy uses any free post; if none is free it is counted as not served.",
                       "Charger ratings and site capacity are not in the data and are not assumed.",
                   ], draw=draw,
                   historical_abnormal_share=float(pv.abnormal[idx].mean()) if len(idx) else None)


def _synthetic_draw(chargers, max_hours=4.0):
    def draw(rng, ci, hod):
        kw = float(chargers[ci]["rating_kw"] or 22.0)
        d = float(rng.uniform(0.5, max_hours))
        p = kw * float(rng.uniform(0.40, 0.85))
        return {"energy": round(p * d, 3), "duration_h": d}
    return draw


def _ku_profile() -> Profile:
    from app import ku_service as svc
    from app.platform.providers import provider
    inv = svc.inventory()["campuses"]["MAIN"]["assets"]
    metered = [a for a in inv if a.get("metered")]
    chargers = [{"id": a["asset_id"], "label": f"{a['asset_id']} · {a.get('location') or ''}".strip(" ·"), "rating_kw": a.get("listed_kw"),
                 "rating_note": "Listed kW from the verified KU inventory (a nameplate value, not measured power)."} for a in metered]
    per = provider("KU").periods()[-3:]
    daily = sum(p.energy_kwh for p in per) / sum((p.end - p.start).days for p in per)
    base = np.zeros(168)
    for how in range(168):
        wd, h = divmod(how, 24)
        lvl = 0.9 if 8 <= h < 17 else 0.25 if 17 <= h < 22 else 0.05
        base[how] = lvl * (1.0 if wd < 5 else 0.35)            # UAE weekend Saturday–Sunday
    e_arrival = float(np.mean([c["rating_kw"] for c in chargers])) * 0.625 * 2.25
    k = 7 * daily / (base.sum() * e_arrival)
    rate = np.array([base * k / len(chargers) for _ in chargers])
    return Profile("KU", "KU_VIRTUAL", chargers, rate,
                   basis=f"KU Main Campus metered chargers; daily energy calibrated to the last three metered months "
                         f"({per[0].start:%b %Y} – {per[-1].start:%b %Y}, mean {daily:,.0f} kWh/day)",
                   assumptions=[
                       f"Virtual assets: the {len(chargers)} METERED KU Main Campus chargers (ids and listed kW from the verified "
                       "inventory). Their real monthly meter records are not changed and not mixed with virtual values.",
                       "KU records monthly totals only, so the hour-by-hour pattern is an assumption: working hours 08–17 busiest, "
                       "evening lighter, night and weekend (Sat–Sun) low.",
                       f"Arrival rates are scaled so the expected daily energy equals {daily:,.0f} kWh (mean of the last three "
                       "metered months).",
                       "Session power 40–85 % of the listed kW, duration 0.5–4 h (assumptions; no KU session records exist).",
                       "Customer charging follows the active KU tariff (FREE by default).",
                   ], draw=_synthetic_draw(chargers))


def _research_profile() -> Profile:
    from app.platform.providers import provider
    pv = provider("OTHERCOMPANY")
    tz = ZoneInfo(TZ["OTHERCOMPANY"])
    tot = np.zeros(168)
    cnt = np.zeros(168)
    for t, v in pv.hourly:
        lt = t.replace(tzinfo=UTC).astimezone(tz)
        how = lt.weekday() * 24 + lt.hour
        tot[how] += v
        cnt[how] += 1
    prof = np.divide(tot, cnt, out=np.zeros(168), where=cnt > 0)
    daily = float(np.mean([p.energy_kwh for p in pv.periods()]))
    chargers = [{"id": f"R-{i:02d}", "label": f"Virtual charger R-{i:02d}", "rating_kw": 22.0,
                 "rating_note": "22 kW — the research planning profile RESEARCH_SCENARIO_8x22KW (a configuration, not a site)."}
                for i in range(1, 9)]
    e_arrival = 22.0 * 0.625 * 2.25
    k = 7 * daily / (prof.sum() * e_arrival) if prof.sum() > 0 else 0
    rate = np.array([prof * k / len(chargers) for _ in chargers])
    return Profile("OTHERCOMPANY", "RESEARCH_VIRTUAL", chargers, rate,
                   basis=f"ACN Caltech hourly research aggregate (hour-of-week profile, mean {daily:,.0f} kWh/day)",
                   assumptions=[
                       "Eight virtual 22 kW chargers (R-01 … R-08) — the research planning profile RESEARCH_SCENARIO_8x22KW; not a real site.",
                       "Arrival intensity follows the ACN Caltech hour-of-week energy profile (Pacific time).",
                       f"Arrival rates are scaled so the expected daily energy equals the ACN mean ({daily:,.0f} kWh/day).",
                       "Session power 40–85 % of 22 kW, duration 0.5–4 h (assumptions).",
                       "Free customer charging by default (USD 0/kWh); use Tariff Management to test other prices.",
                   ], draw=_synthetic_draw(chargers))


_profiles: dict[str, Profile] = {}
_plock = threading.Lock()


def profile(ws: str) -> Profile:
    with _plock:
        if ws not in _profiles:
            kind = WORKSPACES[ws]["kind"]
            p = _session_profile(ws) if kind == "SESSIONS" else _ku_profile() if kind == "MONTHLY_METER" else _research_profile()
            p.quantiles = _profile_quantiles(p)
            _profiles[ws] = p
        return _profiles[ws]


def clear_profiles() -> None:
    with _plock:
        _profiles.clear()


# ============================================================================ the pure session engine (shared with the forecaster)
def run_window(prof: Profile, seed: int, gen: int, t0: datetime, t1: datetime, actives: dict[str, dict]) -> tuple[list, list, list]:
    """Process (t0, t1]: arrivals start on their post (or any free charger) or are not served; sessions whose end ≤ t complete.
    ``actives`` (charger id → session dict) is updated in place. → (started, not_served, completed)."""
    started, not_served, completed = [], [], []
    arrivals = []
    for h in range(hour_index(t0), hour_index(t1) + 1):
        arrivals.extend(a for a in prof.arrivals(seed, gen, h) if t0 < a.arrival <= t1)
    arrivals.sort(key=lambda a: (a.arrival, a.key))

    def complete_until(t):
        for cid, ses in sorted(actives.items(), key=lambda kv: (kv[1]["end_at"], kv[0])):
            if ses["end_at"] <= t:
                completed.append(ses)
                del actives[cid]

    order = prof.charger_ids
    for a in arrivals:
        complete_until(a.arrival)
        chosen = a.preferred if a.preferred not in actives else next((c for c in order if c not in actives), None)
        ses = {"session_key": a.key, "preferred_charger": a.preferred, "arrival_at": a.arrival, "energy_kwh": a.energy,
               "ended_abnormally": a.abnormal, "end_cause": a.end_cause, "source_ref": a.source_ref,
               "recorded_payment": a.rec_payment, "recorded_service": a.rec_service}
        if chosen is None:
            ses.update(charger_id=None, start_at=None, end_at=None, status="NOT_SERVED")
            not_served.append(ses)
            continue
        ses.update(charger_id=chosen, start_at=a.arrival, end_at=a.arrival + timedelta(hours=a.duration_h), status="ACTIVE")
        actives[chosen] = ses
        started.append(ses)
    complete_until(t1)
    return started, not_served, completed


def _spread(sessions, a: datetime, hours: int) -> np.ndarray:
    """Hourly energy in [a, a + hours) — each session's energy delivered evenly over its duration."""
    out = np.zeros(hours)
    b = a + timedelta(hours=hours)
    for s in sessions:
        st, en, e = s["start_at"], s["end_at"], s["energy_kwh"] or 0.0
        if st is None or en <= a or st >= b:
            continue
        dur = (en - st).total_seconds()
        if dur <= 0:
            h = int((st - a).total_seconds() // 3600)
            if 0 <= h < hours:
                out[h] += e
            continue
        x = max(st, a)
        while x < min(en, b):
            h = int((x - a).total_seconds() // 3600)
            nxt = min(en, b, a + timedelta(hours=h + 1))
            out[h] += e * (nxt - x).total_seconds() / dur
            x = nxt
    return out


def _profile_quantiles(prof: Profile, weeks: int = 26) -> np.ndarray:
    """P10 / P50 / P90 of hourly energy per hour of the week, from this generator itself (fixed seed, independent of the
    operating seed) — the forecaster's reference distribution."""
    t0 = EPOCH + timedelta(weeks=1)                 # a Monday 00:00
    t1 = t0 + timedelta(weeks=weeks)
    actives: dict[str, dict] = {}
    started, _ns, _c = run_window(prof, 991, 0, t0 - timedelta(seconds=1), t1, actives)
    hourly = _spread(started, t0, weeks * 168).reshape(weeks, 168)
    # Use the SAME seeded generator/reference period for post-level predictions.
    # Quantiles are marginal and are NOT additive across chargers.
    prof.charger_quantiles = {}
    for cid in prof.charger_ids:
        ch_hourly = _spread([r for r in started if r["charger_id"] == cid], t0, weeks * 168).reshape(weeks, 168)
        prof.charger_quantiles[cid] = np.percentile(ch_hourly, [10, 50, 90], axis=0).T
    return np.percentile(hourly, [10, 50, 90], axis=0).T


# ============================================================================ state and advancing (persistent, lock-protected)
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)


def _wall() -> datetime:
    """Real time (replaceable in tests)."""
    return datetime.now(UTC)


PREROLL_HOURS = 6                          # a new site starts with the last 6 virtual hours already run (sessions in progress)


def local_now(ws: str) -> datetime:
    """The virtual clock starts at the local time of the computer running EVision (so the site opens at the time of day the
    user is in); the recorded hour-of-week patterns are applied to that virtual local time."""
    return _wall().astimezone().replace(tzinfo=None, second=0, microsecond=0)


def _new_state(ws: str) -> PlatOpsState:
    t = local_now(ws) - timedelta(hours=PREROLL_HOURS)
    return PlatOpsState(workspace=ws, generation=1, seed=_seed(ws), status="RUNNING", seconds_per_hour=DEFAULT_SECONDS_PER_HOUR,
                        clock=t, started_clock=t, last_wall=_wall(), last_day_logged=t.date(), profile_version=MODEL)


def _row_dict(r: PlatOpsSession) -> dict:
    return {c.name: getattr(r, c.name) for c in PlatOpsSession.__table__.columns}


def advance(ws: str, _depth: int = 0) -> dict[str, Any]:
    """Bring the workspace's virtual site up to date with real time. Safe to call from any number of clients.

    v21.5: a tariff SCHEDULED for a later virtual date takes effect exactly at 00:00 of that date — the window is split there,
    the earlier part is priced with the previous tariff, the schedule is promoted, and the rest is processed with the new one."""
    prof = profile(ws)
    created = False
    logs: list[tuple[str, str]] = []
    # read tariff and cost settings BEFORE the state transaction (no nested writes while the state row is locked)
    tariff = C.active_tariff(ws)
    cost = C.cost_model(ws)
    sched = C.next_scheduled(ws)
    sched_at = (datetime.combine(date.fromisoformat(sched["effective_from"]), datetime.min.time())
                if sched and sched.get("effective_from") else None)
    promote_at: Optional[datetime] = None
    with _locks[ws]:
        with store.platform() as s:
            st = s.execute(select(PlatOpsState).where(PlatOpsState.workspace == ws).with_for_update()).scalar_one_or_none()
            if st is None:
                st = _new_state(ws)
                s.add(st)
                s.flush()
                created = True
            if created or st.clock == st.started_clock:
                pre_end = st.started_clock + timedelta(hours=PREROLL_HOURS)    # pre-roll: run the first hours at once
                logs += _process(s, ws, st, prof, st.clock, pre_end, tariff, cost)
                st.clock = pre_end
            now = _wall()
            prev_wall = st.last_wall
            elapsed = (now - _aware(st.last_wall)).total_seconds()
            st.last_wall = now
            if sched_at is not None and sched_at <= st.clock:
                promote_at = st.clock                                       # already due: promote first, then catch up
                st.last_wall = prev_wall
            elif st.status == "RUNNING" and elapsed > 0:
                elapsed = min(elapsed, MAX_CATCHUP_SECONDS)
                t0 = st.clock
                t1 = t0 + timedelta(seconds=elapsed * 3600.0 / st.seconds_per_hour)
                t1 = t1.replace(microsecond=0)
                if sched_at is not None and t0 < sched_at <= t1:
                    # stop at the effective time; the remaining real time is processed after the promotion
                    remaining_real = (t1 - sched_at).total_seconds() * st.seconds_per_hour / 3600.0
                    st.last_wall = now - timedelta(seconds=remaining_real)
                    t1 = sched_at
                    promote_at = sched_at
                if t1 > t0:
                    logs += _process(s, ws, st, prof, t0, t1, tariff, cost)
                    st.clock = t1
            out = {"clock": st.clock, "generation": st.generation, "status": st.status, "seconds_per_hour": st.seconds_per_hour,
                   "started_clock": st.started_clock, "seed": st.seed}
    from app.platform import changes             # logged after the state transaction has committed
    if created:
        changes.log(ws, "VIRTUAL_OPERATIONS_STARTED", f"Virtual operations started at virtual time {out['clock']:%d %b %Y %H:%M} "
                                                      f"({prof.basis}).")
    for kind, text in logs:
        changes.log(ws, kind, text)
    if promote_at is not None and _depth < 3:
        C.promote_scheduled(ws, promote_at.date())
        return advance(ws, _depth + 1)
    return out


def _process(s, ws: str, st: PlatOpsState, prof: Profile, t0: datetime, t1: datetime, tariff: Optional[dict],
             cost: Optional[dict]) -> list[tuple[str, str]]:
    gen = st.generation
    rows = s.execute(select(PlatOpsSession).where(PlatOpsSession.workspace == ws, PlatOpsSession.generation == gen,
                                                  PlatOpsSession.status == "ACTIVE")).scalars().all()
    by_key = {r.session_key: r for r in rows}
    actives = {r.charger_id: _row_dict(r) for r in rows}
    started, not_served, completed = run_window(prof, st.seed, gen, t0, t1, actives)
    tcache: dict[int, dict] = {}
    if tariff:
        tcache[tariff["id"]] = tariff
    new_by_key = {}
    for ses in started + not_served:
        r = PlatOpsSession(workspace=ws, generation=gen, session_key=ses["session_key"], charger_id=ses["charger_id"],
                           preferred_charger=ses["preferred_charger"], arrival_at=ses["arrival_at"], start_at=ses["start_at"],
                           end_at=ses["end_at"], energy_kwh=ses["energy_kwh"], status=ses["status"],
                           ended_abnormally=bool(ses["ended_abnormally"]), end_cause=ses["end_cause"], source_ref=ses["source_ref"],
                           recorded_payment=ses["recorded_payment"], recorded_service=ses["recorded_service"],
                           tariff_id=tariff["id"] if (tariff and ses["status"] == "ACTIVE") else None)
        s.add(r)
        new_by_key[ses["session_key"]] = r
    for ses in completed:
        r = by_key.get(ses["session_key"]) or new_by_key.get(ses["session_key"])
        r.status = "COMPLETED"
        r.completed_at = r.end_at
        _charge(ws, r, tcache, cost)
    s.flush()
    _forecasts(s, ws, st, prof, t0, t1)
    return _day_log(s, ws, st, t1)


def _cost_of(cost: Optional[dict], start: datetime, end: datetime, energy: float) -> Optional[float]:
    """Electricity purchasing cost of one session under the configured cost model (None when not configured)."""
    if not cost or cost.get("tariff") is None:
        return None
    if cost.get("flat") is not None:
        return energy * float(cost["flat"])
    return T.session_charge(cost["tariff"], start, end, energy)[0]


def _charge(ws: str, r: PlatOpsSession, tcache: dict, cost: Optional[dict]) -> None:
    e = r.energy_kwh or 0.0
    if r.tariff_id is not None:
        t = tcache.get(r.tariff_id)
        if t is None:
            t = tcache[r.tariff_id] = C.get_tariff(ws, r.tariff_id)
        fee = float(t["definition"].get("service_fee_per_kwh") or 0)
        total, exact = T.session_charge(t, r.start_at, r.end_at, e)
        r.charge_basis = "FREE" if t["mode"] == "FREE" else ("TARIFF_EXACT" if exact else "TARIFF_ESTIMATE")
        r.service_charge = round(e * fee, 4)
        r.total_charge = round(total, 4)
        r.energy_charge = round(total - e * fee, 4)
    elif r.recorded_payment is not None:
        r.charge_basis = "RECORDED_PRICING"
        r.total_charge = round(r.recorded_payment, 4)
        r.service_charge = round(r.recorded_service or 0.0, 4)
        r.energy_charge = round(r.total_charge - r.service_charge, 4)
    else:
        r.charge_basis = "NO_TARIFF"
    ec = _cost_of(cost, r.start_at, r.end_at, e) if r.start_at else None
    r.electricity_cost = round(ec, 4) if ec is not None else None


def _hourly_actual(s, ws: str, gen: int, a: datetime, hours: int, clock: Optional[datetime] = None,
                   charger_id: Optional[str] = None) -> np.ndarray:
    b = a + timedelta(hours=hours)
    rows = s.execute(select(PlatOpsSession.start_at, PlatOpsSession.end_at, PlatOpsSession.energy_kwh).where(
        PlatOpsSession.workspace == ws, PlatOpsSession.generation == gen, PlatOpsSession.start_at.is_not(None),
        PlatOpsSession.start_at < b, PlatOpsSession.end_at > a,
        *( [PlatOpsSession.charger_id == charger_id] if charger_id is not None else [] ))).all()
    ses = []
    for st_, en, e in rows:
        if clock is not None and en > clock:            # an active session: only what was delivered by the clock
            frac = max(0.0, min(1.0, (clock - st_).total_seconds() / max((en - st_).total_seconds(), 1)))
            ses.append({"start_at": st_, "end_at": clock, "energy_kwh": (e or 0) * frac})
        else:
            ses.append({"start_at": st_, "end_at": en, "energy_kwh": e})
    return _spread(ses, a, hours)


def _forecasts(s, ws: str, st: PlatOpsState, prof: Profile, t0: datetime, t1: datetime) -> None:
    gen = st.generation
    first_b = hour_start(hour_index(t0) + 1)
    bounds = []
    b = first_b
    while b <= t1:
        bounds.append(b)
        b += timedelta(hours=1)
    bounds = bounds[-MAX_FORECAST_ORIGINS:]
    q = prof.quantiles
    for b in bounds:
        ratio = 1.0
        hrs = int(min(24, (b - st.started_clock).total_seconds() // 3600))
        if hrs >= 6:
            act = _hourly_actual(s, ws, gen, b - timedelta(hours=hrs), hrs).sum()
            ref = sum(q[(hour_start(hour_index(b) - k)).weekday() * 24 + hour_start(hour_index(b) - k).hour][1] for k in range(1, hrs + 1))
            if ref > 0:
                ratio = float(np.clip(act / ref, 0.7, 1.4))
        for hz in HORIZONS:
            tgt = b + timedelta(hours=hz - 1)
            how = tgt.weekday() * 24 + tgt.hour
            exists = s.execute(select(PlatOpsForecast.id).where(PlatOpsForecast.workspace == ws, PlatOpsForecast.generation == gen,
                                                                PlatOpsForecast.origin == b, PlatOpsForecast.horizon == hz)).first()
            if exists:
                continue
            s.add(PlatOpsForecast(workspace=ws, generation=gen, origin=b, target=tgt, horizon=hz, p10=_r(q[how][0] * ratio, 3),
                                  p50=_r(q[how][1] * ratio, 3), p90=_r(q[how][2] * ratio, 3), level_ratio=_r(ratio, 4),
                                  model=FORECAST_MODEL))
    s.flush()
    # actuals of targets that have fully passed
    pend = s.execute(select(PlatOpsForecast).where(PlatOpsForecast.workspace == ws, PlatOpsForecast.generation == gen,
                                                   PlatOpsForecast.actual.is_(None),
                                                   PlatOpsForecast.target <= t1 - timedelta(hours=1))).scalars().all()
    if pend:
        a = min(p.target for p in pend)
        n = hour_index(t1) - hour_index(a)
        if n > 0:
            arr = _hourly_actual(s, ws, gen, a, n)
            for p in pend:
                i = hour_index(p.target) - hour_index(a)
                if 0 <= i < n:
                    p.actual = _r(arr[i], 3)


def _day_log(s, ws: str, st: PlatOpsState, t1: datetime) -> list[tuple[str, str]]:
    out = []
    last = st.last_day_logged or st.started_clock.date()
    days = []
    d = last
    while d < t1.date():
        days.append(d)
        d += timedelta(days=1)
    for d in days[-3:]:
        a, b = datetime.combine(d, datetime.min.time()), datetime.combine(d + timedelta(days=1), datetime.min.time())
        n, e, rev = s.execute(select(func.count(PlatOpsSession.id), func.coalesce(func.sum(PlatOpsSession.energy_kwh), 0),
                                     func.coalesce(func.sum(PlatOpsSession.total_charge), 0)).where(
            PlatOpsSession.workspace == ws, PlatOpsSession.generation == st.generation, PlatOpsSession.status == "COMPLETED",
            PlatOpsSession.completed_at >= a, PlatOpsSession.completed_at < b)).one()
        cur = WORKSPACES[ws]["currency"]
        # Money as the app shows it ("¥1,234.50"), not "CNY 1,234".
        out.append(("VIRTUAL_DAY", f"Virtual day {d:%a %d %b}: {n_of(n, 'session')} completed, {float(e):,.0f} kWh, "
                                       f"{T.currency_symbol(cur)}{float(rev):,.2f} charged."))
    if days:
        st.last_day_logged = t1.date()
    return out


# ============================================================================ control
def control(ws: str, action: str, seconds_per_hour: Optional[float] = None) -> dict[str, Any]:
    advance(ws)
    from app.platform import changes
    with _locks[ws]:
        with store.platform() as s:
            st = s.execute(select(PlatOpsState).where(PlatOpsState.workspace == ws).with_for_update()).scalar_one()
            if action == "pause":
                st.status = "PAUSED"
            elif action == "resume":
                st.status = "RUNNING"
                st.last_wall = _wall()
            elif action == "speed":
                v = float(seconds_per_hour or 0)
                if not 1 <= v <= 3600:
                    raise ValueError("seconds_per_hour must be 1–3600 (3600 = real time)")
                st.seconds_per_hour = v
            elif action == "reset":
                st.generation += 1
                t = local_now(ws) - timedelta(hours=PREROLL_HOURS)
                st.clock, st.started_clock, st.last_day_logged = t, t, t.date()
                st.status = "RUNNING"
                st.last_wall = _wall()
            else:
                raise ValueError("action must be pause | resume | speed | reset")
            gen = st.generation
    if action == "reset":
        changes.log(ws, "VIRTUAL_OPERATIONS_RESET", f"Virtual operations restarted (generation {gen}); earlier virtual records are kept.")
    return state(ws)


# ============================================================================ views (every screen reads these)
def _st(ws: str) -> dict[str, Any]:
    with store.platform() as s:
        st = s.get(PlatOpsState, ws)
        return {"clock": st.clock, "generation": st.generation, "status": st.status, "seconds_per_hour": st.seconds_per_hour,
                "started_clock": st.started_clock, "seed": st.seed}


def _sessions(ws: str, gen: int, where=None, order=None, limit: Optional[int] = None) -> list[dict]:
    with store.platform() as s:
        q = select(PlatOpsSession).where(PlatOpsSession.workspace == ws, PlatOpsSession.generation == gen)
        if where is not None:
            q = q.where(where)
        if order is not None:
            q = q.order_by(order)
        if limit:
            q = q.limit(limit)
        return [_row_dict(r) for r in s.execute(q).scalars().all()]


def _progress(ses: dict, clock: datetime) -> float:
    dur = max((ses["end_at"] - ses["start_at"]).total_seconds(), 1.0)
    return max(0.0, min(1.0, (clock - ses["start_at"]).total_seconds() / dur))


def _accrued(ws: str, ses: dict, clock: datetime, tcache: dict) -> Optional[float]:
    frac = _progress(ses, clock)
    e = ses["energy_kwh"] or 0.0
    if ses["tariff_id"] is not None:
        t = tcache.get(ses["tariff_id"]) or tcache.setdefault(ses["tariff_id"], C.get_tariff(ws, ses["tariff_id"]))
        if frac <= 0:
            return 0.0
        # A session's energy is spread evenly over start -> end, so by now e x frac has been delivered, evenly over
        # start -> now, and it is priced at the rates of those hours. (It was the whole session's charge x frac: a post
        # that started in the 0.3784 band and runs on into the 0.9014 band accrued at the 0.80 average from minute one.)
        # At the end this equals the completed session's charge.
        so_far, _ = T.session_charge(t, ses["start_at"], min(clock, ses["end_at"]), e * frac)
        return round(so_far, 2)
    if ses["recorded_payment"] is not None:
        return round(ses["recorded_payment"] * frac, 2)
    return None


def session_public(ws: str, ses: dict, clock: datetime, tcache: dict) -> dict[str, Any]:
    active = ses["status"] == "ACTIVE"
    frac = _progress(ses, clock) if active else 1.0
    out = {"session_id": f"VS-{ses['id']:06d}", "charger_id": ses["charger_id"], "status": ses["status"],
           "arrival_at": ses["arrival_at"].isoformat(), "start_at": ses["start_at"].isoformat() if ses["start_at"] else None,
           "expected_end_at": ses["end_at"].isoformat() if ses["end_at"] else None,
           "completed_at": ses["completed_at"].isoformat() if ses.get("completed_at") else None,
           "elapsed_minutes": _r(((min(clock, ses["end_at"]) - ses["start_at"]).total_seconds() / 60) if ses["start_at"] else None, 1),
           "duration_minutes": _r(((ses["end_at"] - ses["start_at"]).total_seconds() / 60) if ses["start_at"] else None, 1),
           "progress": _r(frac, 3), "energy_kwh": _r((ses["energy_kwh"] or 0) * frac, 2),
           "charge": (_accrued(ws, ses, clock, tcache) if active else _r(ses["total_charge"])),
           "service_charge": None if active else _r(ses["service_charge"]), "electricity_cost": None if active else _r(ses["electricity_cost"]),
           "charge_basis": ses["charge_basis"] if not active else ("ACCRUING" if ses["tariff_id"] or ses["recorded_payment"] is not None else "NO_TARIFF"),
           "ended_abnormally": bool(ses["ended_abnormally"]) if not active else False,
           "end_cause": ses["end_cause"] if not active else None, "source_ref": ses["source_ref"]}
    return out


def _completed_between(ws: str, gen: int, a: datetime, b: datetime) -> list[dict]:
    return _sessions(ws, gen, and_(PlatOpsSession.status == "COMPLETED", PlatOpsSession.completed_at > a, PlatOpsSession.completed_at <= b))


def _occupancy(ws: str, gen: int, prof: Profile, a: datetime, b: datetime) -> dict[str, float]:
    rows = _sessions(ws, gen, and_(PlatOpsSession.start_at.is_not(None), PlatOpsSession.start_at < b, PlatOpsSession.end_at > a))
    span = max((b - a).total_seconds(), 1.0)
    out = {c: 0.0 for c in prof.charger_ids}
    for r in rows:
        out[r["charger_id"]] = out.get(r["charger_id"], 0.0) + (min(r["end_at"], b) - max(r["start_at"], a)).total_seconds() / span
    return {k: round(min(v, 1.0), 4) for k, v in out.items()}


def meta(ws: str) -> dict[str, Any]:
    prof = profile(ws)
    t = C.active_tariff(ws)
    cm = C.cost_model(ws)
    if t:
        pricing = f"Active tariff v{t['version']} · {t['description']}"
        if C._is_reference(ws, t):
            pricing += " — adopted scenario from the imported schedule, not a verified customer tariff"
    elif prof.kind == "SESSION_PATTERNS":
        pricing = "No tariff active — sessions are charged as their source sessions were recorded (recorded pricing)."
    else:
        pricing = "No customer tariff configured."
    return {"label": VIRTUAL, "indicator": INDICATOR, "not_telemetry": NOT_TELEMETRY, "model": MODEL, "basis": prof.basis,
            "assumptions": prof.assumptions + [
                "Virtual clock: starts at the local time of the computer running EVision (with the previous 6 virtual hours "
                "already run) and advances one virtual hour every {sph} real seconds while EVision is in use.",
                "Forecasts: hour-of-week P10/P50/P90 of this virtual site × the recent level of the last 24 virtual hours.",
                "Virtual records are stored separately from historical records and Security Test Lab data."],
            "pricing": pricing, "currency": WORKSPACES[ws]["currency"], "currency_symbol": T.currency_symbol(WORKSPACES[ws]["currency"]),
            "electricity_cost_per_kwh": cm["flat"], "electricity_cost_configured": cm["tariff"] is not None,
            "electricity_cost_basis": cm["basis"], "electricity_cost_mode": cm["mode"],
            "electricity_cost_disclosure": ({"label": cm["basis"], "periods": cm["periods"], "note": cm["note"], "source": cm["source"]}
                                            if cm["tariff"] is not None else None),
            "chargers": prof.chargers, "speeds": SPEEDS}


def state(ws: str, do_advance: bool = True, recent: int = 12) -> dict[str, Any]:
    st = advance(ws) if do_advance else _st(ws)
    clock, gen = st["clock"], st["generation"]
    prof = profile(ws)
    tcache: dict = {}
    active = {r["charger_id"]: r for r in _sessions(ws, gen, PlatOpsSession.status == "ACTIVE")}
    last_done = {}
    for r in _sessions(ws, gen, PlatOpsSession.status == "COMPLETED", PlatOpsSession.completed_at.desc(), 200):
        last_done.setdefault(r["charger_id"], r)
    chargers = []
    for c in prof.chargers:
        a = active.get(c["id"])
        ld = last_done.get(c["id"])
        chargers.append({"charger_id": c["id"], "label": c["label"], "rating_kw": c["rating_kw"],
                         "status": "CHARGING" if a else "AVAILABLE",
                         "session": session_public(ws, a, clock, tcache) if a else None,
                         "last_session_ended_abnormally": bool(ld and ld["ended_abnormally"]),
                         "last_end_cause": ld["end_cause"] if ld else None,
                         "available_since": ld["completed_at"].isoformat() if (ld and not a and ld["completed_at"]) else None})
    day0 = datetime.combine(clock.date(), datetime.min.time())
    done_today = _completed_between(ws, gen, day0, clock)
    ns_today = len(_sessions(ws, gen, and_(PlatOpsSession.status == "NOT_SERVED", PlatOpsSession.arrival_at > day0)))
    with store.platform() as s:
        hours_today = max(1, hour_index(clock) - hour_index(day0) + 1)
        energy_today = float(_hourly_actual(s, ws, gen, day0, hours_today, clock).sum())
    accrued = sum((x["session"]["charge"] or 0) for x in chargers if x["session"])
    revenue_done = sum((r["total_charge"] or 0) for r in done_today)
    recent_rows = _sessions(ws, gen, PlatOpsSession.status == "COMPLETED", PlatOpsSession.completed_at.desc(), recent)
    m = meta(ws)
    m["assumptions"] = [x.replace("{sph}", f"{st['seconds_per_hour']:g}") for x in m["assumptions"]]
    return {"workspace": ws, **m, "status": st["status"], "seconds_per_hour": st["seconds_per_hour"],
            "clock": clock.isoformat(), "started_clock": st["started_clock"].isoformat(), "generation": gen,
            "counts": {"chargers": len(chargers), "charging": len(active), "available": len(chargers) - len(active)},
            "today": {"date": clock.date().isoformat(), "sessions_completed": len(done_today), "not_served": ns_today,
                      "energy_kwh": _r(energy_today, 1), "revenue_completed": _r(revenue_done),
                      "revenue_accruing": _r(accrued), "currency": WORKSPACES[ws]["currency"]},
            "chargers": chargers,
            "recent_completed": [session_public(ws, r, clock, tcache) for r in recent_rows]}


def finance(ws: str, period: str = "day") -> dict[str, Any]:
    st = advance(ws)
    clock, gen = st["clock"], st["generation"]
    prof = profile(ws)
    if period not in ("day", "week", "month"):
        raise ValueError("period must be day | week | month")
    a = datetime.combine(clock.date(), datetime.min.time()) if period == "day" else clock - timedelta(days=7 if period == "week" else 30)
    rows = _completed_between(ws, gen, a, clock)
    m = meta(ws)
    cur = m["currency"]
    priced = [r for r in rows if r["total_charge"] is not None]
    rev = sum(r["total_charge"] for r in priced)
    svc = sum((r["service_charge"] or 0) for r in priced)
    energy = sum((r["energy_kwh"] or 0) for r in rows)
    # Re-evaluate the selected *expense scenario* for all completed virtual
    # sessions, including sessions created before the reference estimate was added.
    # Neither the original source payments nor persisted customer charges change.
    cm = C.cost_model(ws)
    expense_by_session = {}
    if cm["tariff"] is not None:
        for r in rows:
            expense_by_session[r["id"]] = _cost_of(cm, r["start_at"], r["end_at"], r["energy_kwh"] or 0)
    cost = sum(expense_by_session.values()) if m["electricity_cost_configured"] else None
    tcache: dict = {}
    active = _sessions(ws, gen, PlatOpsSession.status == "ACTIVE")
    accruing = sum((_accrued(ws, r, clock, tcache) or 0) for r in active)
    per_charger = []
    for c in prof.charger_ids:
        rs = [r for r in rows if r["charger_id"] == c]
        rv = sum((r["total_charge"] or 0) for r in rs)
        per_charger.append({"charger_id": c, "sessions": len(rs), "energy_kwh": _r(sum((r["energy_kwh"] or 0) for r in rs), 1),
                            "revenue": _r(rv), "revenue_per_session": _r(rv / len(rs)) if rs else None})
    # trend: hourly buckets for a day, daily otherwise. Every period from the window start (or the site start, if later) to
    # now gets a bucket, so an hour or day without completed sessions is drawn as 0 instead of the cost line jumping over it.
    buckets: dict[str, dict] = {}
    first = max(a, st.get("started_clock") or a)
    if period == "day":
        h0 = first.replace(minute=0, second=0, microsecond=0)
        keys = [(h0 + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(int((clock - h0).total_seconds() // 3600) + 1)]
    else:
        keys = [(first.date() + timedelta(days=i)).isoformat() for i in range((clock.date() - first.date()).days + 1)]
    for k in keys:
        buckets[k] = {"period": k, "sessions": 0, "energy_kwh": 0.0, "revenue": 0.0, "electricity_cost": 0.0}
    for r in rows:
        k = r["completed_at"].strftime("%Y-%m-%dT%H:00") if period == "day" else r["completed_at"].date().isoformat()
        b = buckets.setdefault(k, {"period": k, "sessions": 0, "energy_kwh": 0.0, "revenue": 0.0, "electricity_cost": 0.0})
        b["sessions"] += 1
        b["energy_kwh"] += r["energy_kwh"] or 0
        b["revenue"] += r["total_charge"] or 0
        b["electricity_cost"] += expense_by_session.get(r["id"], 0)
    trend = [{**b, "energy_kwh": _r(b["energy_kwh"], 1), "revenue": _r(b["revenue"]),
              "electricity_cost": _r(b["electricity_cost"]) if m["electricity_cost_configured"] else None}
             for _, b in sorted(buckets.items())]
    by_tariff: dict[Any, dict] = {}
    for r in rows:
        k = r["tariff_id"] if r["tariff_id"] is not None else r["charge_basis"]
        b = by_tariff.setdefault(k, {"tariff_id": r["tariff_id"], "basis": r["charge_basis"], "sessions": 0, "energy_kwh": 0.0, "revenue": 0.0})
        b["sessions"] += 1
        b["energy_kwh"] += r["energy_kwh"] or 0
        b["revenue"] += r["total_charge"] or 0
    for b in by_tariff.values():
        if b["tariff_id"] is not None:
            t = tcache.get(b["tariff_id"]) or tcache.setdefault(b["tariff_id"], C.get_tariff(ws, b["tariff_id"]))
            b["description"] = f"v{t['version']} · {t['description']}"
        else:
            b["description"] = {"RECORDED_PRICING": "Recorded pricing of the source sessions", "NO_TARIFF": "No tariff configured"}.get(b["basis"], b["basis"])
        b["energy_kwh"] = _r(b["energy_kwh"], 1)
        b["average_price_per_kwh"] = _r(b["revenue"] / b["energy_kwh"], 3) if b["energy_kwh"] else None
        b["revenue"] = _r(b["revenue"])
    # "Free" means energy delivered at a zero price. A session that delivered no energy (most end in a fault) also costs 0,
    # but it is not free charging: counting it as "Free 4 (0 kWh)" under a tariff without free periods was wrong.
    no_energy_n = [r for r in priced if (r["energy_kwh"] or 0) <= 0]
    free_n = [r for r in priced if (r["total_charge"] or 0) == 0 and (r["energy_kwh"] or 0) > 0]
    paid_n = [r for r in priced if (r["total_charge"] or 0) > 0]
    return {"workspace": ws, "label": VIRTUAL, "indicator": INDICATOR, "period": period, "from": a.isoformat(), "to": clock.isoformat(),
            "currency": cur, "pricing": m["pricing"],
            "summary": {"sessions": len(rows), "energy_kwh": _r(energy, 1), "charging_revenue": _r(rev) if priced else None,
                        "energy_charges": _r(rev - svc) if priced else None, "service_charges": _r(svc) if priced else None,
                        "revenue_in_progress": _r(accruing), "electricity_cost": _r(cost),
                        "net_operating_contribution": _r(rev - cost) if (cost is not None and priced) else None,
                        "revenue_per_session": _r(rev / len(priced)) if priced else None,
                        "revenue_per_kwh": _r(rev / energy, 3) if (priced and energy) else None,
                        "revenue_per_charger": _r(rev / len(prof.charger_ids)) if priced else None},
            "electricity_cost_note": cm["note"] + (" Change it in Finance › Electricity cost." if cm["tariff"] is not None else
                                                   " Set it in Finance › Electricity cost."),
            "electricity_cost_basis": cm["basis"], "electricity_cost_mode": cm["mode"],
            "currency_symbol": T.currency_symbol(cur),
            "customer_tariff": _safe_tariff_card(ws, clock),
            "electricity_cost_schedule": {"basis": cm["basis"], "mode": cm["mode"], "currency": cm["currency"],
                                          "periods": cm["periods"], "source": cm["source"], "note": cm["note"]},
            "free_vs_paid": {"free_sessions": len(free_n), "free_energy_kwh": _r(sum((r["energy_kwh"] or 0) for r in free_n), 1),
                             "paid_sessions": len(paid_n), "paid_energy_kwh": _r(sum((r["energy_kwh"] or 0) for r in paid_n), 1),
                             "no_energy_sessions": len(no_energy_n), "unpriced_sessions": len(rows) - len(priced)},
            "by_charger": per_charger, "by_tariff": list(by_tariff.values()), "trend": trend,
            "sessions": [session_public(ws, r, clock, tcache) for r in sorted(rows, key=lambda r: r["completed_at"], reverse=True)[:25]]}


def _safe_tariff_card(ws: str, clock: datetime) -> Optional[dict[str, Any]]:
    try:
        return _tariff_card(ws, clock)
    except Exception:  # noqa: BLE001 — display-only card; the finance figures above never depend on it
        import logging
        logging.getLogger("evision.platform").exception("tariff card unavailable for %s", ws)
        return None


def _tariff_card(ws: str, clock: datetime) -> Optional[dict[str, Any]]:
    """The active customer tariff with today's schedule (virtual date) — shown in Finance beside the electricity cost."""
    t = C.active_tariff(ws)
    if t is None:
        return None
    nxt = C.next_scheduled(ws)
    return {"id": t["id"], "version": t["version"], "name": t["name"], "mode": t["mode"], "description": t["description"],
            "currency": t["currency"], "service_fee_per_kwh": float(t["definition"].get("service_fee_per_kwh") or 0),
            "today": T.hourly_schedule(t, clock.date()), "is_reference_adopted": C._is_reference(ws, t),
            "effective_text": (f"Since virtual time {datetime.fromisoformat(t['activated_virtual_at']):%d %b %Y, %H:%M}"
                               if t.get("activated_virtual_at") else "Since the virtual site started (workspace default)"),
            "scheduled": ({"version": nxt["version"], "description": nxt["description"], "effective_from": nxt["effective_from"]}
                          if nxt else None)}


def hourly_series(ws: str, hours: int = 24, charger_id: Optional[str] = None) -> tuple[datetime, list[dict]]:
    st = _st(ws)
    clock, gen = st["clock"], st["generation"]
    a = hour_start(hour_index(clock) - hours + 1)
    with store.platform() as s:
        arr = _hourly_actual(s, ws, gen, a, hours, clock, charger_id=charger_id)
    return clock, [{"period_start": (a + timedelta(hours=i)).isoformat(), "value": _r(v, 2),
                    "partial": i == hours - 1} for i, v in enumerate(arr)]


def forecast(ws: str, charger_id: Optional[str] = None) -> dict[str, Any]:
    st = advance(ws)
    clock, gen = st["clock"], st["generation"]
    prof = profile(ws)
    if charger_id is not None:
        if charger_id not in prof.charger_ids:
            raise ValueError("Unknown charging-post identifier for this workspace.")
        # Exact history of the selected virtual charger; hourly energy allocation is a disclosed estimate.
        _, series = hourly_series(ws, 48, charger_id=charger_id)
        with store.platform() as s:
            latest = s.execute(select(func.max(PlatOpsForecast.origin)).where(
                PlatOpsForecast.workspace == ws, PlatOpsForecast.generation == gen)).scalar()
            parent = s.execute(select(PlatOpsForecast).where(
                PlatOpsForecast.workspace == ws, PlatOpsForecast.generation == gen,
                PlatOpsForecast.origin == latest).limit(1)).scalar_one_or_none() if latest else None
            level_ratio = parent.level_ratio if parent else 1.0
        ratio = level_ratio
        ratio = ratio if ratio is not None else 1.0
        q = prof.charger_quantiles[charger_id]
        points = []
        if latest is not None:
            for hz in HORIZONS:
                target = latest + timedelta(hours=hz - 1)
                how = target.weekday() * 24 + target.hour
                values = q[how] * ratio
                points.append({"origin": latest.isoformat(), "target": target.isoformat(), "horizon": hz,
                               "p10": _r(values[0], 3), "p50": _r(values[1], 3),
                               "p90": _r(values[2], 3), "label": FORECAST})
        return {"workspace": ws, "label": VIRTUAL, "indicator": INDICATOR, "model": FORECAST_MODEL,
                "charger_id": charger_id, "clock": clock.isoformat(),
                "origin": latest.isoformat() if latest else None, "unit": "kWh per virtual charger-hour",
                "forecasts": points, "history": series, "level_ratio": ratio, "evaluation": [], "recent": [],
                "explanation": [
                    "Post-level P10/P50/P90 are empirical estimates from the SAME seeded virtual-site reference run, "
                    "restricted to the selected charger's virtual sessions. The latest site-wide demand adjustment "
                    "is applied to each individual charger; this is an unvalidated scenario forecast.",
                    "P10 and P90 are charger-specific ranges. Per-charger quantiles cannot be summed to obtain "
                    "site-wide quantiles. Outcomes represent virtual energy, NOT physical charger measurements.",
                    "Energy within a session is spread evenly over its duration as an estimate."],
                "note": NOT_TELEMETRY}
    with store.platform() as s:
        latest = s.execute(select(func.max(PlatOpsForecast.origin)).where(PlatOpsForecast.workspace == ws,
                                                                         PlatOpsForecast.generation == gen)).scalar()
        cur = s.execute(select(PlatOpsForecast).where(PlatOpsForecast.workspace == ws, PlatOpsForecast.generation == gen,
                                                      PlatOpsForecast.origin == latest).order_by(PlatOpsForecast.horizon)).scalars().all() if latest else []
        done = s.execute(select(PlatOpsForecast).where(PlatOpsForecast.workspace == ws, PlatOpsForecast.generation == gen,
                                                       PlatOpsForecast.actual.is_not(None)).order_by(PlatOpsForecast.target.desc()).limit(300)).scalars().all()
        fc = [{"origin": f.origin.isoformat(), "target": f.target.isoformat(), "horizon": f.horizon, "p10": f.p10, "p50": f.p50,
               "p90": f.p90, "label": FORECAST} for f in cur]
        ev = []
        for hz in HORIZONS:
            xs = [f for f in done if f.horizon == hz]
            if xs:
                err = [abs(f.actual - f.p50) for f in xs]
                cov = [f.p10 <= f.actual <= f.p90 for f in xs]
                tot = sum(f.actual for f in xs)
                ev.append({"horizon": hz, "origins": len(xs), "mae": _r(np.mean(err), 2), "wape": _r(sum(err) / tot, 4) if tot else None,
                           "bias": _r(np.mean([f.actual - f.p50 for f in xs]), 2), "p10_p90_coverage": _r(np.mean(cov), 3)})
        recent = [{"target": f.target.isoformat(), "horizon": f.horizon, "p10": f.p10, "p50": f.p50, "p90": f.p90, "actual": f.actual}
                  for f in done[:24]]
        ratio = cur[0].level_ratio if cur else None
    _, series = hourly_series(ws, 48)
    return {"workspace": ws, "label": VIRTUAL, "indicator": INDICATOR, "model": FORECAST_MODEL, "clock": clock.isoformat(),
            "origin": latest.isoformat() if latest else None, "unit": "kWh per virtual hour", "forecasts": fc, "history": series,
            "level_ratio": ratio, "evaluation": ev, "recent": recent,
            "explanation": [
                "Each forecast is the hour-of-week P10 / P50 / P90 of this virtual site's own behaviour (learned from its historical "
                "drivers), scaled by how busy the last 24 virtual hours were compared with normal (level ratio, clipped 0.7–1.4).",
                "Forecasts are issued at every virtual hour boundary for +1 h, +6 h and +24 h; each horizon is a separate target "
                "hour. On the chart the dashed line and shaded band only link those points; nothing is forecast for the hours "
                "in between.",
                "Bias is actual − forecast (P50), as everywhere in EVision: a negative bias means the forecasts ran high, "
                "a positive bias means they ran low.",
                "Evaluation compares forecasts with VIRTUAL outcomes. It shows the forecaster is working on this virtual site; it "
                "is not validation on genuine observations (see Historical Data › Forecasting for that)."],
            "note": NOT_TELEMETRY}


def insights(ws: str) -> dict[str, Any]:
    st = advance(ws)
    clock, gen = st["clock"], st["generation"]
    prof = profile(ws)
    a24 = clock - timedelta(hours=24)
    occ = _occupancy(ws, gen, prof, a24, clock)
    week = _sessions(ws, gen, and_(PlatOpsSession.status == "COMPLETED", PlatOpsSession.completed_at > clock - timedelta(days=7)))
    arr24 = _sessions(ws, gen, PlatOpsSession.arrival_at > a24)
    by_hour = np.zeros(24)
    for r in arr24:
        by_hour[r["arrival_at"].hour] += 1
    expected = np.zeros(24)
    for k in range(24):
        t = hour_start(hour_index(clock) - k)
        expected[t.hour] += prof.rate[:, t.weekday() * 24 + t.hour].sum()
    dur = [((r["end_at"] - r["start_at"]).total_seconds() / 60) for r in week]
    en = [r["energy_kwh"] or 0 for r in week]
    ab = [r for r in week if r["ended_abnormally"]]
    causes: dict[str, int] = {}
    for r in ab:
        causes[r["end_cause"] or "unspecified"] = causes.get(r["end_cause"] or "unspecified", 0) + 1
    ns24 = sum(1 for r in arr24 if r["status"] == "NOT_SERVED")
    return {"workspace": ws, "mode": "operations", "label": VIRTUAL, "evidence": INDICATOR, "as_of_label": f"Virtual time {clock:%d %b %Y %H:%M}",
            "summary": {"arrivals_last_24h": len(arr24), "not_served_last_24h": ns24,
                        "mean_charger_occupancy_last_24h": _r(np.mean(list(occ.values())) if occ else None, 4),
                        "busiest_charger": max(occ, key=occ.get) if occ else None,
                        "sessions_completed_last_7_days": len(week)},
            "arrival_pressure": {"arrivals_last_24h": len(arr24), "not_served_last_24h": ns24,
                                 "unserved_share": _r(ns24 / len(arr24), 4) if arr24 else None,
                                 "observed_queue_wait_minutes": None,
                                 "note": "This virtual-site model counts arrivals that find every post busy as NOT SERVED. "
                                         "It does not yet model FIFO queues or waiting time; no measured wait times are available."},
            "arrivals_by_hour_last_24h": {"label": "Arrivals per hour of day (last 24 virtual hours) vs the expected rate",
                                          "actual": [int(x) for x in by_hour], "expected": [_r(x, 2) for x in expected]},
            "charger_occupancy_last_24h": [{"charger_id": k, "occupancy": v} for k, v in occ.items()],
            "session_stats_last_7_days": {"sessions": len(week),
                                          "duration_minutes": {"p10": _r(np.percentile(dur, 10), 1), "p50": _r(np.percentile(dur, 50), 1),
                                                               "p90": _r(np.percentile(dur, 90), 1)} if dur else None,
                                          "energy_kwh": {"p10": _r(np.percentile(en, 10), 2), "p50": _r(np.percentile(en, 50), 2),
                                                         "p90": _r(np.percentile(en, 90), 2)} if en else None},
            "abnormal_endings_last_7_days": {"share": _r(len(ab) / len(week), 4) if week else None,
                                             "historical_share": _r(prof.historical_abnormal_share, 4),
                                             "causes": [{"cause": k, "sessions": v} for k, v in sorted(causes.items(), key=lambda kv: -kv[1])],
                                             "note": ("End causes come from the recorded sessions the virtual sessions copy."
                                                      if prof.kind == "SESSION_PATTERNS" else
                                                      "Not available — the drivers of this workspace contain no session end causes.")},
            "basis": prof.basis}


def infrastructure(ws: str) -> dict[str, Any]:
    stt = state(ws)
    clock = datetime.fromisoformat(stt["clock"])
    prof = profile(ws)
    occ = _occupancy(ws, stt["generation"], prof, clock - timedelta(hours=24), clock)
    rows = _sessions(ws, stt["generation"], and_(PlatOpsSession.status == "COMPLETED", PlatOpsSession.completed_at > clock - timedelta(hours=24)))
    assets = []
    for c in stt["chargers"]:
        rs = [r for r in rows if r["charger_id"] == c["charger_id"]]
        assets.append({"charger_id": c["charger_id"], "label": c["label"], "status": c["status"], "rating_kw": c["rating_kw"],
                       "occupancy_last_24h": occ.get(c["charger_id"]), "sessions_last_24h": len(rs),
                       "energy_kwh_last_24h": _r(sum((r["energy_kwh"] or 0) for r in rs), 1),
                       "last_end_cause": c["last_end_cause"]})
    rating_notes = sorted({ch["rating_note"] for ch in prof.chargers})
    return {"workspace": ws, "mode": "operations", "label": VIRTUAL, "evidence": INDICATOR, "as_of_label": f"Virtual time {clock:%d %b %Y %H:%M}",
            "assets": assets, "asset_count": len(assets), "counts": stt["counts"],
            "demand_vs_capacity": demand_vs_capacity(ws, stt["generation"], clock, prof),
            "capacity": {"note": " ".join(rating_notes) + " Site electrical capacity is not known and not assumed."}}


def demand_vs_capacity(ws: str, gen: int, clock: datetime, prof: Profile, days: int = 7) -> dict[str, Any]:
    """Chargers in use by hour of day (last N virtual days): mean and peak concurrent sessions against the number of chargers,
    plus arrivals that found every charger busy. Capacity is counted in CHARGERS (connection capacity) — power capacity is
    unknown and never assumed."""
    a = clock - timedelta(days=days)
    rows = _sessions(ws, gen, and_(PlatOpsSession.start_at.is_not(None), PlatOpsSession.start_at < clock, PlatOpsSession.end_at > a))
    ns = _sessions(ws, gen, and_(PlatOpsSession.status == "NOT_SERVED", PlatOpsSession.arrival_at > a))
    # sample concurrency every 10 virtual minutes
    step = timedelta(minutes=10)
    t = a
    by_hour: dict[int, list[int]] = {h: [] for h in range(24)}
    starts = sorted((r["start_at"], min(r["end_at"], clock)) for r in rows)
    while t < clock:
        n = sum(1 for s0, e0 in starts if s0 <= t < e0)
        by_hour[t.hour].append(n)
        t += step
    ns_by_hour = [0] * 24
    for r in ns:
        ns_by_hour[r["arrival_at"].hour] += 1
    cap = len(prof.charger_ids)
    hours = [{"hour": h, "mean_in_use": _r(np.mean(v), 2) if v else None, "peak_in_use": int(max(v)) if v else None,
              "not_served": ns_by_hour[h]} for h, v in by_hour.items()]
    return {"days": days, "chargers": cap, "hours": hours,
            "peak_hour": max(hours, key=lambda x: x["mean_in_use"] or 0)["hour"] if rows else None,
            "hours_at_capacity": sum(1 for x in hours if (x["peak_in_use"] or 0) >= cap),
            "note": f"Chargers in use (connected vehicles) by hour of day over the last {days} virtual days, sampled every "
                    "10 minutes, against the number of chargers. Electrical capacity is not in the data and is not assumed."}


def timeline(ws: str, hours: int = 24) -> dict[str, Any]:
    """Charging-session timeline: every session that overlapped the last N virtual hours, per charger (Gantt rows)."""
    hours = max(1, min(int(hours), 168))
    stt = state(ws, recent=1)
    clock = datetime.fromisoformat(stt["clock"])
    gen = stt["generation"]
    a = clock - timedelta(hours=hours)
    tcache: dict = {}
    rows = _sessions(ws, gen, and_(PlatOpsSession.start_at.is_not(None), PlatOpsSession.start_at < clock, PlatOpsSession.end_at > a),
                     PlatOpsSession.start_at)
    ns = _sessions(ws, gen, and_(PlatOpsSession.status == "NOT_SERVED", PlatOpsSession.arrival_at > a), PlatOpsSession.arrival_at)
    out = []
    for r in rows:
        p = session_public(ws, r, clock, tcache)
        out.append({**p, "bar_start": max(r["start_at"], a).isoformat(), "bar_end": min(r["end_at"], clock).isoformat()})
    return {"workspace": ws, "label": VIRTUAL, "from": a.isoformat(), "to": clock.isoformat(), "hours": hours,
            "chargers": [c["charger_id"] for c in stt["chargers"]], "currency": stt["currency"],
            "sessions": out, "not_served": [{"arrival_at": r["arrival_at"].isoformat(), "preferred_charger": r["preferred_charger"]}
                                            for r in ns],
            "note": "Each bar is one virtual session (start → end, or → now if still charging). Red marks are arrivals that found "
                    "every charger busy."}


def charger_detail(ws: str, charger_id: str) -> dict[str, Any]:
    """One virtual charger: status, session in progress, today's sessions, 24 h hourly energy, 7-day statistics, the next-hours
    forecast, and its recommendations — plus a pointer to the recorded history of the same post."""
    prof = profile(ws)
    if charger_id not in prof.charger_ids:
        raise LookupError("Unknown charger for this workspace.")
    stt = state(ws, recent=1)
    clock = datetime.fromisoformat(stt["clock"])
    gen = stt["generation"]
    ch = next(c for c in stt["chargers"] if c["charger_id"] == charger_id)
    tcache: dict = {}
    week = _sessions(ws, gen, and_(PlatOpsSession.charger_id == charger_id, PlatOpsSession.status == "COMPLETED",
                                   PlatOpsSession.completed_at > clock - timedelta(days=7)), PlatOpsSession.completed_at.desc())
    day0 = datetime.combine(clock.date(), datetime.min.time())
    today = [r for r in week if r["completed_at"] > day0]
    _, series = hourly_series(ws, 24, charger_id=charger_id)
    occ = _occupancy(ws, gen, prof, clock - timedelta(hours=24), clock).get(charger_id)
    ab = [r for r in week if r["ended_abnormally"]]
    causes: dict[str, int] = {}
    for r in ab:
        causes[r["end_cause"] or "unspecified"] = causes.get(r["end_cause"] or "unspecified", 0) + 1
    fc = forecast(ws, charger_id)
    dur = [((r["end_at"] - r["start_at"]).total_seconds() / 60) for r in week]
    rated = next(c for c in prof.chargers if c["id"] == charger_id)
    return {"workspace": ws, "label": VIRTUAL, "charger_id": charger_id, "label_text": ch["label"], "status": ch["status"],
            "rating_kw": ch["rating_kw"], "rating_note": rated.get("rating_note"), "clock": stt["clock"], "currency": stt["currency"],
            "session": ch["session"], "available_since": ch["available_since"],
            "occupancy_day": occ,
            "today": {"sessions": len(today), "energy_kwh": _r(sum((r["energy_kwh"] or 0) for r in today), 1),
                      "revenue": _r(sum((r["total_charge"] or 0) for r in today))},
            "last_7_days": {"sessions": len(week), "energy_kwh": _r(sum((r["energy_kwh"] or 0) for r in week), 1),
                            "revenue": _r(sum((r["total_charge"] or 0) for r in week)),
                            "median_duration_minutes": _r(np.median(dur), 1) if dur else None,
                            "abnormal_share": _r(len(ab) / len(week), 3) if week else None,
                            "end_causes": [{"cause": k, "sessions": v} for k, v in sorted(causes.items(), key=lambda kv: -kv[1])]},
            "hourly_energy_day": series, "forecast": fc["forecasts"],
            "recent_sessions": [session_public(ws, r, clock, tcache) for r in week[:15]],
            "recorded_history_available": prof.kind == "SESSION_PATTERNS",
            "note": NOT_TELEMETRY}


def sustainability(ws: str) -> dict[str, Any]:
    st = advance(ws)
    clock, gen = st["clock"], st["generation"]
    sv = C.get_settings(ws)["values"]
    ef = sv.get("emission_factor_kg_per_kwh")
    days = []
    with store.platform() as s:
        d0 = datetime.combine(clock.date(), datetime.min.time()) - timedelta(days=13)
        first = max(d0, datetime.combine(st["started_clock"].date(), datetime.min.time()))
        n = (hour_index(clock) - hour_index(first)) + 1
        arr = _hourly_actual(s, ws, gen, first, n, clock)
    for i in range(0, n, 24):
        d = (first + timedelta(hours=i)).date()
        e = float(arr[i:i + 24].sum())
        days.append({"date": d.isoformat(), "energy_kwh": _r(e, 1), "co2e_kg": _r(e * ef, 1) if ef is not None else None})
    today = days[-1] if days else {"energy_kwh": 0, "co2e_kg": 0}
    total_e = float(arr.sum()) if n else 0.0
    return {"workspace": ws, "mode": "operations", "label": "Electricity-related CO₂e of virtual operations (location-based)",
            "as_of_label": f"Virtual time {clock:%d %b %Y %H:%M}",
            "factor": {"kg_per_kwh": ef, "year": sv.get("emission_factor_year"), "source": sv.get("emission_factor_source"),
                       "class": sv.get("emission_factor_class")},
            "daily": days, "today": today,
            "last_14_virtual_days": {"energy_kwh": _r(total_e, 1), "co2e_kg": _r(total_e * ef, 1) if ef is not None else None},
            "method": "CO₂e = virtual energy delivered × the configured grid emission factor. No avoided emissions or savings are claimed.",
            "energy_label": VIRTUAL, "comparison": _sustainability_comparison(ws, days, ef)}


def _sustainability_comparison(ws: str, days: list[dict], ef: Optional[float]) -> dict[str, Any]:
    """Like-for-like comparisons: the virtual site's average day vs the recorded average day of the same workspace, and the
    CO₂e of one kWh under the configured factor. Evidence classes stay separate (virtual vs recorded)."""
    from app.platform.providers import provider
    full = [d for d in days[:-1]] or days                       # completed virtual days (today is partial)
    v_avg = float(np.mean([d["energy_kwh"] or 0 for d in full])) if full else None
    rec_avg, rec_label = None, None
    try:
        pv = provider(ws)
        per = pv.periods()
        if pv.kind == "MONTHLY_METER":
            last = per[-12:]
            rec_avg = sum(p.energy_kwh for p in last) / max(sum((p.end - p.start).days for p in last), 1)
            rec_label = "Recorded average day (last 12 metered months)"
        elif pv.kind == "SESSIONS":
            last = [p for p in per if p.start >= pv.last - timedelta(days=365)] if per and hasattr(per[0], "start") else []
            if last:
                rec_avg = sum(p.energy_kwh for p in last) / max((last[-1].end - last[0].start).days, 1)
                rec_label = "Recorded average day (last 365 recorded days)"
        else:
            hrs = pv.hourly[-24 * 365:]
            if hrs:
                rec_avg = sum(v for _, v in hrs) / (len(hrs) / 24)
                rec_label = "Research data average day (last 365 days)"
    except Exception:  # noqa: BLE001 — comparison is optional
        rec_avg = None
    rows = []
    if v_avg is not None:
        rows.append({"series": "Virtual site average day", "energy_kwh": _r(v_avg, 1), "co2e_kg": _r(v_avg * ef, 1) if ef is not None else None,
                     "evidence": VIRTUAL})
    if rec_avg is not None:
        rows.append({"series": rec_label, "energy_kwh": _r(rec_avg, 1), "co2e_kg": _r(rec_avg * ef, 1) if ef is not None else None,
                     "evidence": "HISTORICAL"})
    return {"rows": rows, "per_kwh_g": _r(ef * 1000, 0) if ef is not None else None,
            "note": "Same emission factor for both rows; they differ only in energy. Virtual and recorded values are different "
                    "evidence classes and are shown side by side, never merged."}


def alerts(ws: str) -> list[dict[str, Any]]:
    st = advance(ws)
    clock, gen = st["clock"], st["generation"]
    prof = profile(ws)
    m = meta(ws)
    out = []

    def add(sev, cat, title, detail):
        suggested = {"DEMAND": "Review the latest charging sessions and forecast errors before revising schedules.",
                     "FORECAST": "Review the forecast evaluation and recent demand shifts.",
                     "OPERATIONS": "Review affected charger activity and session completions.",
                     "FINANCE": "Review the active tariff and electricity cost assumptions.",
                     # Every category raised below has its own advice; CAPACITY, SESSIONS, OCCUPANCY, DATA and TARIFF
                     # alerts all said "Inspect the operational evidence."
                     "OCCUPANCY": "See which chargers are busiest in Infrastructure and guide drivers to free posts.",
                     "CAPACITY": "Check the busiest hours in Insights and test an extra post in Infrastructure › Expansion "
                                 "planning (what-if) before any real change.",
                     "SESSIONS": "Review the affected chargers and their recent sessions in Infrastructure.",
                     "DATA": "Set the electricity cost in Finance › Electricity cost.",
                     "TARIFF": "Activate a customer tariff in Tariffs."}
        out.append({"severity": sev, "category": cat, "title": title, "detail": detail, "label": VIRTUAL,
                    "why_it_matters": detail, "suggested_action": suggested.get(cat, "Inspect the operational evidence."),
                    "evidence_kind": VIRTUAL})

    with store.platform() as s:
        recent = s.execute(select(PlatOpsForecast).where(PlatOpsForecast.workspace == ws, PlatOpsForecast.generation == gen,
                                                         PlatOpsForecast.horizon == 1, PlatOpsForecast.actual.is_not(None))
                           .order_by(PlatOpsForecast.target.desc()).limit(24)).scalars().all()
        last3 = recent[:3]
        above = [f for f in last3 if f.actual > (f.p90 or 0) and (f.p90 or 0) > 0]
        if len(above) >= 2:
            add("WARNING", "DEMAND", "Demand above the forecast range",
                f"{len(above)} of the last 3 virtual hours were above the P90 forecast (latest {last3[0].actual:,.0f} kWh vs "
                f"P90 {last3[0].p90:,.0f} kWh).")
        if len(recent) >= 12:
            cov = np.mean([f.p10 <= f.actual <= f.p90 for f in recent])
            if cov < 0.5:
                add("INFO", "FORECAST", "Forecast range missed often",
                    f"Only {cov:.0%} of the last {len(recent)} hourly outcomes fell inside P10–P90 — the level adjustment is catching up.")
    occ6 = _occupancy(ws, gen, prof, clock - timedelta(hours=6), clock)
    if occ6 and np.mean(list(occ6.values())) >= 0.85:
        add("WARNING", "OCCUPANCY", "Chargers almost fully occupied",
            f"Mean charger occupancy over the last 6 virtual hours is {np.mean(list(occ6.values())):.0%}.")
    busy = [k for k, v in occ6.items() if v >= 0.95]
    if busy and len(busy) < len(occ6):
        add("INFO", "OCCUPANCY", f"Charger {busy[0]} continuously occupied", "Occupied ≥ 95 % of the last 6 virtual hours while others had capacity.")
    ns = len(_sessions(ws, gen, and_(PlatOpsSession.status == "NOT_SERVED", PlatOpsSession.arrival_at > clock - timedelta(hours=24))))
    if ns:
        add("WARNING", "CAPACITY", f"{n_of(ns, 'arrival')} not served in the last 24 virtual hours", "Every charger was busy when they arrived.")
    week = _sessions(ws, gen, and_(PlatOpsSession.status == "COMPLETED", PlatOpsSession.completed_at > clock - timedelta(hours=24)))
    if prof.historical_abnormal_share is not None and len(week) >= 20:
        sh = sum(1 for r in week if r["ended_abnormally"]) / len(week)
        if sh > prof.historical_abnormal_share + 0.10:
            add("WARNING", "SESSIONS", "Unusual share of abnormal session endings",
                f"{sh:.0%} of sessions in the last 24 virtual hours ended abnormally (historical {prof.historical_abnormal_share:.0%}). "
                "End causes are copied from the recorded sessions; they are not observed faults.")
        ab = [r for r in week if r["ended_abnormally"]]
        if ab:
            add("INFO", "SESSIONS", f"{n_of(len(ab), 'session')} ended abnormally in the last 24 virtual hours",
                f"End causes copied from recorded sessions (e.g. {ab[0]['end_cause'] or 'unspecified'}). These are not physical faults.")
    if not m["electricity_cost_configured"]:
        # The detail says why it matters; the advice (below the detail) says where to set it, so the two do not repeat.
        add("INFO", "DATA", "Electricity cost not configured", "Costs and net contribution cannot be shown until the electricity purchasing cost is set.")
    else:
        fin = finance(ws, "day")["summary"]
        if fin["net_operating_contribution"] is not None and fin["net_operating_contribution"] < 0:
            add("WARNING", "FINANCE", "Charging below electricity cost today",
                f"Revenue {m['currency']} {fin['charging_revenue']:,.0f} vs electricity cost {m['currency']} {fin['electricity_cost']:,.0f}.")
    t = C.active_tariff(ws)
    if t is None and prof.kind != "SESSION_PATTERNS":
        add("INFO", "TARIFF", "No customer tariff configured", "Virtual sessions are not charged until a tariff is activated.")
    order = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}
    return sorted(out, key=lambda x: order[x["severity"]])


def decision(ws: str) -> dict[str, Any]:
    st = advance(ws)
    clock, gen = st["clock"], st["generation"]
    prof = profile(ws)
    occ = _occupancy(ws, gen, prof, clock - timedelta(hours=24), clock)
    fc = forecast(ws)
    recs = []
    if occ:
        hi, lo = max(occ, key=occ.get), min(occ, key=occ.get)
        if occ[hi] >= 0.8 and occ[lo] <= 0.4:
            recs.append({"kind": "OPERATIONS", "title": f"Guide drivers from {hi} to {lo}",
                         "detail": f"{hi} was occupied {occ[hi]:.0%} of the last 24 virtual hours, {lo} only {occ[lo]:.0%}."})
    f6 = next((f for f in fc["forecasts"] if f["horizon"] == 6), None)
    if f6 and fc.get("level_ratio") and fc["level_ratio"] >= 1.15:
        recs.append({"kind": "DEMAND", "title": "Expect a busier period",
                     "detail": f"Recent demand is {fc['level_ratio'] - 1:+.0%} above normal; the +6 h forecast is {f6['p50']:,.0f} kWh."})
    ns = len(_sessions(ws, gen, and_(PlatOpsSession.status == "NOT_SERVED", PlatOpsSession.arrival_at > clock - timedelta(hours=24))))
    if ns:
        recs.append({"kind": "CAPACITY", "title": f"{n_of(ns, 'arrival')} could not charge",
                     "detail": "Test added capacity with an Infrastructure scenario (simulation) before any real decision."})
    t = C.active_tariff(ws)
    if prof.kind == "SESSION_PATTERNS" and (t is None or t["mode"] in ("FIXED", "FREE")):
        ins = insights(ws)["arrivals_by_hour_last_24h"]["actual"]
        peak = int(np.argmax(ins)) if any(ins) else None
        if peak is not None:
            recs.append({"kind": "TARIFF", "title": "Consider a time-of-use tariff (scenario)",
                         "detail": f"Arrivals peak around {peak:02d}:00. Preview an hourly tariff in Tariff Management to see its effect on new sessions."})
    if not recs:
        recs.append({"kind": "OPERATIONS", "title": "Operations normal", "detail": "No operational action needed at the moment."})
    mean_occ = np.mean(list(occ.values())) if occ else 0
    return {"action": "MONITOR", "mode": "operations", "label": VIRTUAL,
            "title": recs[0]["title"] if recs[0]["title"] != "Operations normal" else "Operations normal — keep monitoring.",
            "what": f"{sum(1 for c in state(ws, do_advance=False)['chargers'] if c['status'] == 'CHARGING')} of {len(prof.charger_ids)} chargers "
                    f"charging; mean occupancy {mean_occ:.0%} over the last 24 virtual hours.",
            "why": recs[0]["detail"],
            "do": "Act on the operational suggestions below; they concern day-to-day operation of the virtual site.",
            "evidence": [f"{r['title']} — {r['detail']}" for r in recs],
            "recommendations": recs,
            "safeguards": ("Operational recommendations only. Investment decisions need recent real evidence: the historical data "
                           "end in the past, so Historical Data › Decisions stays MONITOR / ABSTAIN. Virtual results never justify "
                           "building chargers.")}


def home(ws: str) -> dict[str, Any]:
    stt = state(ws)
    clock = datetime.fromisoformat(stt["clock"])
    fc = forecast(ws)
    fin = finance(ws, "day")
    occ = _occupancy(ws, stt["generation"], profile(ws), clock - timedelta(hours=24), clock)
    cur = stt["currency"]
    t = C.active_tariff(ws)
    f1 = next((f for f in fc["forecasts"] if f["horizon"] == 1), None)
    rev = fin["summary"]["charging_revenue"]
    free = t is not None and t["mode"] == "FREE"
    from app.platform.services import _kpi
    n_done = stt["today"]["sessions_completed"]
    done_text = f"{n_done} session{'' if n_done == 1 else 's'} completed today"
    kpis = [
        _kpi("active", "Active Sessions", stt["counts"]["charging"], "session" if stt["counts"]["charging"] == 1 else "sessions",
             "Chargers charging now", VIRTUAL,
             f"{stt['counts']['charging']} of {stt['counts']['chargers']} chargers occupied"),
        _kpi("energy", "Energy Delivered", stt["today"]["energy_kwh"], "kWh", "Virtual today, including sessions in progress", VIRTUAL,
             done_text, digits=1),
        _kpi("revenue", "Charging Revenue", 0.0 if free else (_r((rev or 0) + (stt["today"]["revenue_accruing"] or 0)) if rev is not None or stt["today"]["revenue_accruing"] else None),
             cur, "Completed today + accruing", VIRTUAL,
             # Symbol, not code ("+ ¥39.03 accruing"), so the caption matches the tile value and Finance.
             "Free customer charging" if free else (f"+ {T.currency_symbol(cur)}{stt['today']['revenue_accruing']:,.2f} accruing" if stt["today"]["revenue_accruing"] else
                                                    (None if rev is not None else "No customer tariff configured"))),
        _kpi("occupancy", "Charger Occupancy", _r(np.mean(list(occ.values())) * 100, 1) if occ else None, "%", "Last 24 virtual hours", VIRTUAL,
             digits=1),
        _kpi("forecast", "Forecast Demand", _r(f1["p50"], 1) if f1 else None, "kWh", "Next virtual hour (P50)", FORECAST,
             f"P10–P90 {f1['p10']:,.0f}–{f1['p90']:,.0f}" if f1 else "First forecast at the next virtual hour", digits=1),
    ]
    summary = [
        f"Virtual time {clock:%a %d %b, %H:%M}: {stt['counts']['charging']} of {stt['counts']['chargers']} chargers charging; "
        # The energy is today's total, sessions in progress included (as the Energy Delivered tile says), so it is not put
        # in brackets after the completed count, where it read as the energy of the completed sessions alone.
        f"{stt['today']['energy_kwh']:,.0f} kWh delivered so far today; {done_text}.",
        ("Customer charging is free; " + ("electricity cost is tracked in Finance." if fin["summary"]["electricity_cost"] is not None
                                          else "set the electricity cost in Finance to track it.")) if free else
        # Same money format as the revenue tile below it ("¥237.60 plus ¥8.45 accruing" adds up to the tile's ¥246.05).
        (f"Charging revenue today {T.currency_symbol(cur)}{(rev or 0):,.2f}" + (f" plus {T.currency_symbol(cur)}{stt['today']['revenue_accruing']:,.2f} accruing." if stt['today']['revenue_accruing'] else ".")
         if rev is not None else "No customer tariff configured — activate one in Tariff Management."),
        (f"Next virtual hour: about {f1['p50']:,.0f} kWh expected (P10–P90 {f1['p10']:,.0f}–{f1['p90']:,.0f})." if f1 else
         "The first forecast is issued at the next virtual hour."),
    ]
    dec = decision(ws)
    summary.append(f"Decision: {dec['action']} — {dec['title']}")
    _, series = hourly_series(ws, 24)
    chart = {"period": "HOUR", "unit": "kWh", "actual": [{"period_start": x["period_start"], "value": x["value"]} for x in series
                                                       if not x["partial"]],
             "actual_label": "Energy delivered", "forecast": [{"target": f["target"], "horizon": f["horizon"], "p50": f["p50"],
                                                               "p10": f["p10"], "p90": f["p90"]} for f in fc["forecasts"]],
             "forecast_label": FORECAST, "note": "Energy of the completed virtual hours (last 24 h). The hour in progress is the +1 h point; the dashed "
                                         "line and band only link the +1 h, +6 h and +24 h forecasts."}
    preview = {"clock": stt["clock"], "status": stt["status"], "seconds_per_hour": stt["seconds_per_hour"], "counts": stt["counts"],
               "chargers": [{"charger_id": c["charger_id"], "status": c["status"],
                             "progress": c["session"]["progress"] if c["session"] else None,
                             "energy_kwh": c["session"]["energy_kwh"] if c["session"] else None} for c in stt["chargers"]]}
    return {"as_of": stt["clock"], "as_of_label": f"Virtual time {clock:%d %b %Y %H:%M}", "kpis": kpis, "summary": summary,
            "decision": dec, "chart": chart, "operations": preview}


def verify(ws: str) -> dict[str, Any]:
    """Reproducibility check: regenerate the arrivals of recent virtual hours from the seed and compare with the stored rows."""
    st = advance(ws)
    prof = profile(ws)
    clock, gen = st["clock"], st["generation"]
    h1 = hour_index(clock) - 1
    h0 = max(hour_index(st["started_clock"]) + 1, h1 - 23)
    checked = mism = 0
    with store.platform() as s:
        for h in range(h0, h1 + 1):
            for a in prof.arrivals(st["seed"], gen, h):
                if a.arrival <= st["started_clock"]:
                    continue
                r = s.execute(select(PlatOpsSession).where(PlatOpsSession.workspace == ws, PlatOpsSession.generation == gen,
                                                           PlatOpsSession.session_key == a.key)).scalar_one_or_none()
                checked += 1
                if r is None or r.arrival_at != a.arrival or abs((r.energy_kwh or 0) - a.energy) > 1e-6:
                    mism += 1
    return {"workspace": ws, "checked_arrivals": checked, "mismatched": mism, "status": "REPRODUCIBLE" if mism == 0 else "MISMATCH",
            "method": "Each stored virtual session is regenerated from (seed, generation, virtual hour) and compared."}

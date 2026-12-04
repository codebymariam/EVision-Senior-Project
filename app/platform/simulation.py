"""FUTURE SIMULATION — hypothetical activity generated from a workspace's own historical patterns. Every output is SIMULATED,
stored only in evision_platform (plat_sim_runs / plat_sim_sessions / plat_sim_periods), never in history tables.

Session workspaces (model ``session-bootstrap-v1``):
* Training window: the last ``training_days`` of recorded history (default 365).
* Arrivals: for each real post and each hour of the week, the mean number of recorded session starts per hour in the
  training window × ``demand_multiplier`` → Poisson draws (seeded).
* Each simulated session draws an (energy, duration) pair from the same post's recorded sessions that started in the same
  4-hour block of the day (bootstrap — keeps the energy/duration relationship and the post's real behaviour).
* A session uses its own post when free; otherwise any free post (real or HYPOTHETICAL); otherwise it is counted as NOT
  SERVED (no queueing model — stated as an assumption).
* Optional, explicitly labelled assumptions: hypothetical extra posts, an assumed post rating (kW) and an assumed site
  capacity (kW) — used only to count simulated hours where concurrent assumed load would exceed the assumed capacity.
* Optional tariff → scenario payment per simulated session (FINANCIAL SCENARIO).
Period workspaces (KU months, research days) — model ``period-bootstrap-v1``: the seasonal-profile forecast path plus
residuals resampled (seeded) from the model's own historical backtest errors.

Same parameters + same seed ⇒ identical output (tested).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

import numpy as np
from sqlalchemy import select

from app.platform import forecasting as F
from app.platform import store, tariffs as T
from app.platform.models import PlatSimPeriod, PlatSimRun, PlatSimSession
from app.platform.providers import add_months, provider
from app.platform.workspaces import SIMULATED, WORKSPACES
from app.wording import n_of

SESSION_MODEL = "session-bootstrap-v1"
PERIOD_MODEL = "period-bootstrap-v1"
LIMITS = {"days": (1, 90), "months": (1, 24), "demand_multiplier": (0.2, 3.0), "extra_posts": (0, 16), "training_days": (28, 730)}


def _clip(name: str, v, default):
    lo, hi = LIMITS[name]
    try:
        v = type(default)(v if v is not None else default)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if not (lo <= v <= hi):
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return v


def run(workspace: str, params: dict[str, Any], by: str, tariff: Optional[dict[str, Any]] = None, kind: str = "FUTURE") -> dict[str, Any]:
    pv = provider(workspace)
    if pv.kind == "SESSIONS":
        return _run_sessions(workspace, pv, params, by, tariff, kind)
    return _run_periods(workspace, pv, params, by, tariff)


def _run_sessions(workspace, pv, params, by, tariff, kind) -> dict[str, Any]:
    seed = int(params.get("seed", 42))
    days = _clip("days", params.get("days"), 14)
    mult = _clip("demand_multiplier", params.get("demand_multiplier"), 1.0)
    extra = _clip("extra_posts", params.get("extra_posts"), 0)
    train_days = _clip("training_days", params.get("training_days"), 365)
    rating = params.get("assumed_post_rating_kw")
    capacity = params.get("assumed_site_capacity_kw")
    for nm, v in (("assumed_post_rating_kw", rating), ("assumed_site_capacity_kw", capacity)):
        if v is not None and not (0 < float(v) <= 10000):
            raise ValueError(f"{nm} must be between 0 and 10000 kW")
    hist_end = datetime.combine(pv.last.date(), datetime.min.time())     # midnight after which the source has no full days
    start = datetime.fromisoformat(params["start"]) if params.get("start") else hist_end + timedelta(days=1)
    start = datetime.combine(start.date(), datetime.min.time())
    t_end = hist_end
    t_start = t_end - timedelta(days=train_days)
    m = (pv.start >= np.datetime64(t_start)) & (pv.start < np.datetime64(t_end))
    if m.sum() < 50:
        raise ValueError("Not enough recorded sessions in the training window.")
    starts = pv.start[m].astype("datetime64[s]").astype(datetime)
    posts_m = pv.post[m]
    dur_h = ((pv.end[m] - pv.start[m]).astype(float) / 3600.0)
    energy = pv.energy[m]
    how = np.array([s.weekday() * 24 + s.hour for s in starts])
    block = np.array([s.hour // 4 for s in starts])
    weeks = train_days / 7.0
    rng = np.random.default_rng(seed)
    real = list(pv.post_ids)
    hyp = [f"HYPOTHETICAL-{i + 1}" for i in range(extra)]
    lam = {p: np.bincount(how[posts_m == p], minlength=168) / weeks * mult for p in real}
    pools = {(p, b): np.where((posts_m == p) & (block == b))[0] for p in real for b in range(6)}
    busy_until: dict[Any, datetime] = {p: start for p in real + hyp}
    sessions = []
    for hour in range(days * 24):
        t0 = start + timedelta(hours=hour)
        k = t0.weekday() * 24 + t0.hour
        for p in real:
            n = rng.poisson(lam[p][k])
            for _ in range(n):
                arr = t0 + timedelta(seconds=float(rng.uniform(0, 3600)))
                pool = pools[(p, t0.hour // 4)]
                if len(pool) == 0:
                    pool = np.where(posts_m == p)[0]
                j = pool[rng.integers(len(pool))]
                d = max(dur_h[j], 1 / 60)
                e = float(energy[j])
                chosen = p if busy_until[p] <= arr else next((q for q in real + hyp if busy_until[q] <= arr), None)
                if chosen is None:
                    sessions.append(dict(post_ref=str(p), hypothetical_post=False, arrival_at=arr, start_at=None, end_at=None,
                                         energy_kwh=None, served=False))
                    continue
                end = arr + timedelta(hours=d)
                busy_until[chosen] = end
                sessions.append(dict(post_ref=str(chosen), hypothetical_post=chosen in hyp, arrival_at=arr, start_at=arr, end_at=end,
                                     energy_kwh=e, served=True))
    sessions.sort(key=lambda x: x["arrival_at"])
    pay_total, exact_all = 0.0, True
    if tariff is not None:
        for x in sessions:
            if x["served"]:
                c, exact = T.session_charge(tariff, x["start_at"], x["end_at"], x["energy_kwh"])
                x["scenario_payment"] = round(c, 4)
                pay_total += c
                exact_all = exact_all and exact
    end = start + timedelta(days=days)
    served = [x for x in sessions if x["served"]]
    # occupancy per post and assumed-capacity check (hourly)
    span = days * 24 * 3600.0
    occ = {}
    for p in real + hyp:
        occ[str(p)] = sum(((min(x["end_at"], end) - x["start_at"]).total_seconds()) for x in served if x["post_ref"] == str(p)) / span
    # Peak simultaneous sessions in each hour, from exact start/end times. Counting every session that touched an hour
    # added back-to-back sessions on one post together (10:00-10:15 and 10:30-11:00 made 2), so the "peak concurrent"
    # could exceed the number of posts and the assumed-capacity check overstated load.
    events = sorted([(x["start_at"], 1) for x in served] + [(min(x["end_at"], end), -1) for x in served])  # ends first
    conc = np.zeros(days * 24)
    active, i = 0, 0
    for h in range(days * 24):
        h0, h1 = start + timedelta(hours=h), start + timedelta(hours=h + 1)
        while i < len(events) and events[i][0] <= h0:
            active += events[i][1]; i += 1
        peak = active
        while i < len(events) and events[i][0] < h1:
            active += events[i][1]; i += 1
            peak = max(peak, active)
        conc[h] = peak
    cap_hours = None
    if rating and capacity:
        cap_hours = int(np.sum(conc * float(rating) > float(capacity)))
    daily = {}
    for x in served:
        dkey = x["end_at"].date() if x["end_at"] < end else None
        if dkey is not None:
            daily.setdefault(dkey, [0.0, 0])
            daily[dkey][0] += x["energy_kwh"]
        sd = x["start_at"].date()
        daily.setdefault(sd, [0.0, 0])
        daily[sd][1] += 1
    assumptions = [
        f"Arrival rates: recorded starts per post and hour of week over the {train_days} days before {hist_end:%d %b %Y}"
        + (f", multiplied by {mult:g}." if mult != 1 else "."),
        "Energy and duration: resampled from the same post's recorded sessions in the same 4-hour block of the day.",
        "No queueing: an arrival that finds every post busy is counted as NOT SERVED.",
    ]
    if hyp:
        assumptions.append(f"{n_of(len(hyp), 'HYPOTHETICAL post')} added — not existing facilities.")
    if rating:
        assumptions.append(f"Assumed post rating {float(rating):g} kW (scenario input, not a verified rating).")
    if capacity:
        assumptions.append(f"Assumed site capacity {float(capacity):g} kW (scenario input, not a verified electrical limit).")
    if tariff is not None:
        assumptions.append(f"Scenario tariff v{tariff.get('version')} ({T.describe(tariff)}); "
                           + ("exact" if exact_all else T.ESTIMATE_METHOD))
    summary = {
        "label": SIMULATED, "model": SESSION_MODEL, "window": {"start": start.isoformat(), "end": end.isoformat()},
        "arrivals": len(sessions), "served": len(served), "not_served": len(sessions) - len(served),
        "energy_kwh": round(sum(x["energy_kwh"] for x in served), 3),
        "occupancy": {k: round(v, 4) for k, v in occ.items()}, "peak_concurrent": int(conc.max()) if len(conc) else 0,
        "assumed_capacity_exceeded_hours": cap_hours,
        "scenario_revenue": round(pay_total, 2) if tariff is not None else None,
        "currency": WORKSPACES[workspace]["currency"],
        "daily": [{"date": d.isoformat(), "energy_kwh": round(v[0], 3), "sessions": v[1]} for d, v in sorted(daily.items())],
        "training_window": {"from": t_start.isoformat(), "to": t_end.isoformat(), "recorded_sessions": int(m.sum())},
    }
    stored_params = {"seed": seed, "days": days, "demand_multiplier": mult, "extra_posts": extra, "training_days": train_days,
                     "start": start.isoformat(), "assumed_post_rating_kw": rating, "assumed_site_capacity_kw": capacity,
                     "tariff_id": tariff.get("id") if tariff else None}
    with store.platform() as s:
        r = PlatSimRun(workspace=workspace, kind=kind, params=stored_params, assumptions=assumptions, model_version=SESSION_MODEL,
                       status="COMPLETED", summary=summary, created_by=by)
        s.add(r)
        s.flush()
        rid = r.id
        s.bulk_insert_mappings(PlatSimSession, [{**x, "run_id": rid, "workspace": workspace, "label": SIMULATED,
                                                 "scenario_payment": x.get("scenario_payment")} for x in sessions])
    _simulation_forecast(workspace, rid, pv, start, summary)
    from app.platform import changes
    changes.log(workspace, "SIMULATION_RUN", f"Future simulation #{rid} ({days} days, seed {seed}) — SIMULATED data.", {"run_id": rid})
    return get(workspace, rid)


def _simulation_forecast(workspace, rid, pv, start: datetime, summary: dict) -> None:
    """Forecast issued at the simulation start from real history, compared with SIMULATED outcomes — labelled
    'simulation evaluation', never real-world validation."""
    per = pv.periods()
    origin = start if start <= per[-1].end else per[-1].end
    hist = F._hist(per, origin, "energy_kwh")
    sim_daily = {date.fromisoformat(d["date"]): d["energy_kwh"] for d in summary["daily"]}
    rows = []
    for f in F.forecast(per, start, pv.period, "energy_kwh", hist=hist):
        act = sim_daily.get(f.target)
        rows.append(dict(workspace=workspace, context="SIMULATION", run_ref=str(rid), origin=start, target=f.target,
                         period=pv.period, horizon=f.horizon, measure="energy_kwh", model=F.MODEL, p10=f.p10, p50=f.p50,
                         p90=f.p90, input_through=origin, input_count=len(hist), actual=act,
                         actual_kind="SIMULATED OUTCOME" if act is not None else None))
    with store.platform() as s:
        from app.platform.models import PlatForecast
        for r in rows:
            s.add(PlatForecast(**r))


def _run_periods(workspace, pv, params, by, tariff) -> dict[str, Any]:
    seed = int(params.get("seed", 42))
    mult = _clip("demand_multiplier", params.get("demand_multiplier"), 1.0)
    per = pv.periods()
    period = pv.period
    n = _clip("months", params.get("months"), 6) if period == "MONTH" else _clip("days", params.get("days"), 14)
    origin = per[-1].end
    hist = F._hist(per, origin, "energy_kwh")
    rng = np.random.default_rng(seed)
    res = F.residuals(hist, origin, period, 1, 120 if period == "DAY" else 18)
    if len(res) < 5:
        raise ValueError("Not enough history to estimate variability.")
    path = dict(hist)
    out = []
    for h in range(1, n + 1):
        tgt = F.target_start(origin, period, h)
        cutoff = tgt
        p50 = F._point(path, tgt, period, cutoff) or 0.0
        v = max(0.0, (p50 + float(rng.choice(res))) * mult)
        path[tgt] = v
        out.append((tgt, v))
    assumptions = [f"Seasonal-profile path from the recorded history ending {origin:%d %b %Y}, plus residuals resampled from the "
                   f"model's own past errors (seed {seed}); demand × {mult:g}.",
                   "KU: monthly totals only — no hourly or session behaviour is simulated." if period == "MONTH" else
                   "Research workspace: daily totals of the ACN Caltech research series."]
    revenue = None
    if tariff is not None:
        vals = [T.period_charge(tariff, v)[0] for _, v in out]
        revenue = None if any(v is None for v in vals) else round(sum(vals), 2)
        assumptions.append(f"Scenario tariff v{tariff.get('version')}: " + (T.period_charge(tariff, 1.0)[1]))
    summary = {"label": SIMULATED, "model": PERIOD_MODEL, "period": period, "energy_kwh": round(sum(v for _, v in out), 3),
               "values": [{"period_start": d.isoformat(), "energy_kwh": round(v, 3)} for d, v in out],
               "scenario_revenue": revenue, "currency": WORKSPACES[workspace]["currency"]}
    with store.platform() as s:
        r = PlatSimRun(workspace=workspace, kind="FUTURE", params={"seed": seed, "demand_multiplier": mult, "periods": n,
                                                                   "tariff_id": tariff.get("id") if tariff else None},
                       assumptions=assumptions, model_version=PERIOD_MODEL, status="COMPLETED", summary=summary, created_by=by)
        s.add(r)
        s.flush()
        rid = r.id
        for d, v in out:
            s.add(PlatSimPeriod(run_id=rid, workspace=workspace, period_start=d, period=period, energy_kwh=v))
    from app.platform import changes
    changes.log(workspace, "SIMULATION_RUN", f"Future simulation #{rid} ({n} {'months' if period == 'MONTH' else 'days'}, seed {seed}) — SIMULATED data.",
                {"run_id": rid})
    return get(workspace, rid)


def get(workspace: str, rid: int) -> dict[str, Any]:
    with store.platform() as s:
        r = s.get(PlatSimRun, rid)
        if r is None or r.workspace != workspace:
            raise LookupError("Simulation run not found")
        out = {"run_id": r.id, "workspace": r.workspace, "kind": r.kind, "label": SIMULATED, "model": r.model_version,
               "params": r.params, "assumptions": r.assumptions, "summary": r.summary, "status": r.status,
               "created_at": r.created_at.isoformat() if r.created_at else None}
        sess = s.execute(select(PlatSimSession).where(PlatSimSession.run_id == rid).order_by(PlatSimSession.arrival_at).limit(40)).scalars().all()
        out["sample_sessions"] = [{"post": x.post_ref, "hypothetical_post": x.hypothetical_post, "arrival": x.arrival_at.isoformat(),
                                   "start": x.start_at.isoformat() if x.start_at else None, "end": x.end_at.isoformat() if x.end_at else None,
                                   "energy_kwh": x.energy_kwh, "scenario_payment": x.scenario_payment, "served": x.served,
                                   "label": x.label} for x in sess]
        from app.platform.models import PlatForecast
        fc = s.execute(select(PlatForecast).where(PlatForecast.workspace == workspace, PlatForecast.context == "SIMULATION",
                                                  PlatForecast.run_ref == str(rid))).scalars().all()
        out["simulation_evaluation"] = {
            "label": "SIMULATION EVALUATION — forecast compared with SIMULATED outcomes (not real-world validation)",
            # Without this the table read as a failed forecast (Mall: P50 ≈ 2,300 kWh/day against ≈ 1,000–1,400 simulated).
            "note": ("The forecast is issued from the recorded history up to the start, so it follows the recent level; the "
                     "simulated arrivals follow the average rate over the whole training window (see Assumptions). When "
                     "recorded demand changed during that window, the two differ, and the gap shows that difference — it is "
                     "not a forecast error."),
            "rows": [{"target": f.target.isoformat(), "horizon": f.horizon, "p50": f.p50, "p10": f.p10, "p90": f.p90,
                      "simulated_outcome": f.actual} for f in fc]}
    return out


def list_runs(workspace: str) -> list[dict[str, Any]]:
    with store.platform() as s:
        rows = s.execute(select(PlatSimRun).where(PlatSimRun.workspace == workspace).order_by(PlatSimRun.id.desc()).limit(20)).scalars().all()
        return [{"run_id": r.id, "kind": r.kind, "created_at": r.created_at.isoformat() if r.created_at else None,
                 "params": r.params, "energy_kwh": (r.summary or {}).get("energy_kwh"), "label": SIMULATED} for r in rows]

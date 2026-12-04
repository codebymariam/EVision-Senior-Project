"""Mall Use Case (Simulated): operator analytics derived from stored sessions, meter readings and site telemetry.

Definitions used throughout (shown in the app):
* Metered energy   = sum of hourly charger meter readings (kWh). A missing reading stays missing (never 0); a site hour is
                     only "complete" when all six chargers reported.
* Energy sold      = energy of billed sessions (session records), recognised when a session ends.
* Revenue          = Σ session bills (energy × customer price + session fee where configured).
* Electricity cost = Σ session energy × purchase tariff (+ demand charge only if configured).
* Gross energy margin = revenue − electricity purchase cost. NOT profit.
* Operating result = gross margin − configured O&M / fixed costs / demand charges. Still excludes capital, financing,
                     taxes and any cost not entered, so it is never labelled net profit.
All values are SIMULATED.
"""

from __future__ import annotations

import math
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional

from sqlalchemy.orm import Session

from app import co2_reporting as co2r
from app import ops_analytics as oa
from app.mall import config as cfg
from app.mall import ops
from app.mall.models import (MallForecastDB, MallHourDB, MallMeterReadingDB, MallQuarantineDB, MallSessionDB,
                             MallStatusEventDB, MallUnservedDB)
from app.wording import n_of

HOUR = timedelta(hours=1)
FINAL = ops.FINAL_STATUSES


def _u(v: Optional[datetime]) -> Optional[datetime]:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc)


def _r(v, nd=3):
    return None if v is None else round(float(v), nd)


def local(t: datetime) -> datetime:
    return t.astimezone(cfg.ZONE)


# ============================================================================ dataset (cached per data version)
@dataclass
class Dataset:
    clock: datetime
    first_hour: datetime
    hours: dict[datetime, MallHourDB]
    readings: dict[str, dict[datetime, float]]           # charger -> hour_end -> kWh (only reported readings)
    peaks: dict[str, dict[datetime, float]]
    sessions: list[MallSessionDB]
    unserved: list[MallUnservedDB]
    events: list[MallStatusEventDB]
    settings: dict[str, Any]
    settings_version: int

    def site_kwh(self, t: datetime) -> Optional[float]:
        if t not in self.hours:
            return None
        vals = [self.readings[c].get(t) for c in cfg.CHARGER_IDS]
        return None if any(v is None for v in vals) else sum(vals)

    def hours_range(self, start: datetime, end: datetime) -> list[datetime]:
        out, t = [], start
        while t <= end:
            out.append(t)
            t += HOUR
        return out


_CACHE: dict[str, Any] = {"key": None, "data": None, "at": 0.0}


def load(db: Session) -> Optional[Dataset]:
    clock = ops.latest_hour(db)
    if clock is None:
        return None
    srow = ops.settings_row(db)
    n_sessions = db.query(MallSessionDB).count()
    n_active = db.query(MallSessionDB).filter(MallSessionDB.status == "ACTIVE").count()
    key = (clock.isoformat(), srow.version, n_sessions, n_active, db.query(MallStatusEventDB).count(), db.query(MallHourDB).count())
    if _CACHE["key"] == key and time.time() - _CACHE["at"] < 30:
        return _CACHE["data"]
    hours = {_u(h.hour_end): h for h in db.query(MallHourDB).all()}
    readings: dict[str, dict[datetime, float]] = {c: {} for c in cfg.CHARGER_IDS}
    peaks: dict[str, dict[datetime, float]] = {c: {} for c in cfg.CHARGER_IDS}
    for r in db.query(MallMeterReadingDB).all():
        readings[r.charger_id][_u(r.hour_end)] = r.energy_kwh
        peaks[r.charger_id][_u(r.hour_end)] = r.peak_kw or 0.0
    ds = Dataset(clock=clock, first_hour=min(hours), hours=hours, readings=readings, peaks=peaks,
                 sessions=db.query(MallSessionDB).order_by(MallSessionDB.arrival_at).all(),
                 unserved=db.query(MallUnservedDB).order_by(MallUnservedDB.arrival_at).all(),
                 events=db.query(MallStatusEventDB).order_by(MallStatusEventDB.start_at).all(),
                 settings=cfg.validate_settings(srow.values), settings_version=srow.version)
    _CACHE.update(key=key, data=ds, at=time.time())
    return ds


# ============================================================================ chargers
def charger_status(ds: Dataset, charger_id: str) -> dict[str, Any]:
    t = ds.clock
    for e in ds.events:
        if e.charger_id == charger_id and _u(e.start_at) <= t < (_u(e.end_at) or t + HOUR):
            return {"status": e.status, "group": "OFFLINE" if e.status == "OFFLINE" else "UNAVAILABLE", "reason": e.reason,
                    "since": e.start_at.isoformat(), "until": _u(e.end_at).isoformat() if e.end_at else None, "session": None}
    act = next((s for s in ds.sessions if s.charger_id == charger_id and s.status == "ACTIVE"), None)
    if act is not None:
        charging = act.charge_end_at is None and act.charge_start_at is not None
        return {"status": "CHARGING" if charging else ("WAITING_TO_CHARGE" if act.charge_start_at is None else "CONNECTED_IDLE"),
                "group": "ACTIVE", "reason": None, "since": act.connected_at.isoformat(), "until": None, "session": session_dict(act)}
    return {"status": "AVAILABLE", "group": "AVAILABLE", "reason": None, "since": None, "until": None, "session": None}


def session_dict(s: MallSessionDB) -> dict[str, Any]:
    return {"session_id": s.session_id, "charger_id": s.charger_id, "connector_id": s.connector_id, "charger_kind": s.charger_kind,
            "wanted_kind": s.wanted_kind, "arrival_at": _iso(s.arrival_at), "connected_at": _iso(s.connected_at),
            "charge_start_at": _iso(s.charge_start_at), "charge_end_at": _iso(s.charge_end_at), "departure_at": _iso(s.departure_at),
            "energy_kwh": _r(s.energy_kwh, 4), "requested_kwh": _r(s.requested_kwh, 4), "charging_minutes": _r(s.charging_minutes, 1),
            "connected_minutes": _r(s.connected_minutes, 1), "idle_minutes": _r(s.idle_minutes, 1), "queue_wait_minutes": _r(s.queue_wait_minutes, 1),
            "avg_power_kw": _r(s.avg_power_kw, 2), "peak_power_kw": _r(s.peak_power_kw, 2), "max_feasible_kw": _r(s.max_feasible_kw, 2),
            "vehicle_limit_kw": _r(s.vehicle_limit_kw, 1), "status": s.status, "interruption_reason": s.interruption_reason,
            "customer_price_aed_per_kwh": s.customer_price_aed_per_kwh, "purchase_tariff_aed_per_kwh": s.purchase_tariff_aed_per_kwh,
            "session_fee_aed": s.session_fee_aed, "billed_aed": _r(s.billed_aed, 2), "purchase_cost_aed": _r(s.purchase_cost_aed, 2),
            "gross_margin_aed": _r((s.billed_aed or 0) - (s.purchase_cost_aed or 0), 2) if s.billed_aed is not None else None,
            "settings_version": s.settings_version, "data_kind": "SIMULATED"}


def _iso(v):
    v = _u(v)
    return v.isoformat() if v else None


def _ended_between(ds: Dataset, a: datetime, b: datetime) -> list[MallSessionDB]:
    return [s for s in ds.sessions if s.status in FINAL and s.departure_at is not None and a < _u(s.departure_at) <= b]


def metered_kwh(ds: Dataset, a: datetime, b: datetime, charger: Optional[str] = None) -> dict[str, Any]:
    """Σ reported readings for hours ending in (a, b]; counts missing readings separately."""
    cs = [charger] if charger else list(cfg.CHARGER_IDS)
    tot, missing, hrs = 0.0, 0, 0
    for t in ds.hours_range(a + HOUR, b):
        hrs += 1
        for c in cs:
            v = ds.readings[c].get(t)
            if v is None:
                missing += 1
            else:
                tot += v
    return {"kwh": round(tot, 3), "hours": hrs, "missing_readings": missing}


def utilization(ds: Dataset, a: datetime, b: datetime, charger: Optional[str] = None) -> dict[str, Any]:
    cs = [charger] if charger else list(cfg.CHARGER_IDS)
    hours = max(1e-9, (b - a).total_seconds() / 3600)
    occ_min = 0.0
    for s in ds.sessions:
        if s.charger_id not in cs:
            continue
        st, en = _u(s.connected_at), _u(s.departure_at) or ds.clock
        lo, hi = max(st, a), min(en, b)
        if hi > lo:
            occ_min += (hi - lo).total_seconds() / 60
    rated = sum(cfg.BY_ID[c].rated_kw for c in cs)
    e = metered_kwh(ds, a, b, charger)["kwh"]
    cap = rated if charger else min(rated, float(ds.settings["site_limit_kw"]))
    return {"time_occupancy": _r(occ_min / 60 / (hours * len(cs)), 4), "energy_utilization": _r(e / (cap * hours), 4),
            "definition_time": "Share of the time a vehicle was plugged in (charging or idle).",
            "definition_energy": ("Energy delivered ÷ (rated power × hours)" if charger else
                                  "Energy delivered ÷ (min(nameplate, site limit) × hours)")}


def chargers_view(ds: Dataset) -> list[dict[str, Any]]:
    out = []
    day_start = local(ds.clock).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    for c in cfg.CHARGERS:
        st = charger_status(ds, c.charger_id)
        today = [s for s in _ended_between(ds, day_start, ds.clock) if s.charger_id == c.charger_id]
        last7 = [s for s in _ended_between(ds, ds.clock - timedelta(days=7), ds.clock) if s.charger_id == c.charger_id]
        out.append({**c.as_dict(), **{"status": st["status"], "status_group": st["group"], "status_reason": st["reason"],
                                     "status_since": st["since"], "status_until": st["until"], "active_session": st["session"],
                                     "energy_today_kwh": metered_kwh(ds, day_start, ds.clock, c.charger_id)["kwh"],
                                     "sessions_today": len(today), "revenue_today_aed": _r(sum(s.billed_aed or 0 for s in today), 2),
                                     "sessions_week": len(last7), "revenue_week_aed": _r(sum(s.billed_aed or 0 for s in last7), 2),
                                     "energy_week_kwh": metered_kwh(ds, ds.clock - timedelta(days=7), ds.clock, c.charger_id)["kwh"],
                                     "utilization_week": utilization(ds, ds.clock - timedelta(days=7), ds.clock, c.charger_id),
                                     "last_hour_kwh": ds.readings[c.charger_id].get(ds.clock),
                                     "last_hour_reading_missing": ds.readings[c.charger_id].get(ds.clock) is None}})
    return out


def charger_detail(ds: Dataset, db: Session, charger_id: str) -> dict[str, Any]:
    base = next(c for c in chargers_view(ds) if c["charger_id"] == charger_id)
    hours = ds.hours_range(ds.clock - 47 * HOUR, ds.clock)
    sess = [s for s in ds.sessions if s.charger_id == charger_id]
    events = [e for e in ds.events if e.charger_id == charger_id][-12:]
    return {**base,
            "hourly": [{"t": t.isoformat(), "kwh": ds.readings[charger_id].get(t), "peak_kw": ds.peaks[charger_id].get(t),
                        "status": "OBSERVED" if ds.readings[charger_id].get(t) is not None else "MISSING"} for t in hours],
            "recent_sessions": [session_dict(s) for s in sess[-25:]][::-1],
            "status_events": [{"status": e.status, "start": _iso(e.start_at), "end": _iso(e.end_at), "reason": e.reason} for e in events][::-1],
            "lifetime": {"sessions": sum(1 for s in sess if s.status in FINAL), "energy_kwh": _r(sum(s.energy_kwh for s in sess if s.status in FINAL), 1),
                         "revenue_aed": _r(sum(s.billed_aed or 0 for s in sess if s.status in FINAL), 2)},
            "forecasts": latest_forecasts(db, ds, charger_id)}


# ============================================================================ finance
def _period_bounds(ds: Dataset, period: str) -> list[tuple[str, datetime, datetime]]:
    """(label, start, end] buckets in local time, oldest first."""
    clk_local = local(ds.clock)
    first_local = local(ds.first_hour - HOUR)
    out = []
    if period == "day":
        d = clk_local.replace(hour=0, minute=0, second=0, microsecond=0)
        for k in range(89, -1, -1):
            s = d - timedelta(days=k)
            if s + timedelta(days=1) <= first_local:
                continue
            out.append((s.date().isoformat(), s.astimezone(timezone.utc), min((s + timedelta(days=1)).astimezone(timezone.utc), ds.clock)))
    elif period == "week":
        d = clk_local.replace(hour=0, minute=0, second=0, microsecond=0)
        monday = d - timedelta(days=d.weekday())
        for k in range(15, -1, -1):
            s = monday - timedelta(weeks=k)
            if s + timedelta(weeks=1) <= first_local:
                continue
            out.append((f"Week of {s.date().isoformat()}", s.astimezone(timezone.utc), min((s + timedelta(weeks=1)).astimezone(timezone.utc), ds.clock)))
    else:
        y, m = clk_local.year, clk_local.month
        months = []
        for _ in range(6):
            months.append((y, m))
            y, m = (y, m - 1) if m > 1 else (y - 1, 12)
        for y, m in reversed(months):
            s = datetime(y, m, 1, tzinfo=cfg.ZONE)
            e = datetime(y + (m == 12), (m % 12) + 1, 1, tzinfo=cfg.ZONE)
            if e <= first_local:
                continue
            out.append((f"{y}-{m:02d}", s.astimezone(timezone.utc), min(e.astimezone(timezone.utc), ds.clock)))
    return out


def money_block(ds: Dataset, a: datetime, b: datetime) -> dict[str, Any]:
    ss = _ended_between(ds, a, b)
    v = ds.settings
    revenue = sum(s.billed_aed or 0 for s in ss)
    cost = sum(s.purchase_cost_aed or 0 for s in ss)
    energy = sum(s.energy_kwh for s in ss)
    days = max(1e-9, (b - a).total_seconds() / 86400)
    om = None if v["om_cost_aed_per_charger_month"] is None else v["om_cost_aed_per_charger_month"] * len(cfg.CHARGERS) * days / 30.4375
    fixed = None if v["other_fixed_cost_aed_per_month"] is None else v["other_fixed_cost_aed_per_month"] * days / 30.4375
    demand = None
    if v["demand_charge_aed_per_kw_month"] is not None:
        peak = max((h.peak_kw or 0) for t, h in ds.hours.items() if a < t <= b) if any(a < t <= b for t in ds.hours) else 0.0
        demand = peak * v["demand_charge_aed_per_kw_month"] * days / 30.4375
    configured = [x for x in (om, fixed, demand) if x is not None]
    gross = revenue - cost
    return {"sessions": len(ss), "energy_sold_kwh": _r(energy, 2), "revenue_aed": _r(revenue, 2), "electricity_cost_aed": _r(cost, 2),
            "gross_margin_aed": _r(gross, 2), "gross_margin_pct": _r(gross / revenue, 4) if revenue else None,
            "om_cost_aed": _r(om, 2), "fixed_cost_aed": _r(fixed, 2), "demand_charge_aed": _r(demand, 2),
            "operating_result_aed": _r(gross - sum(configured), 2) if configured else None,
            "avg_session_kwh": _r(energy / len(ss), 2) if ss else None,
            "avg_charging_minutes": _r(statistics.fmean(s.charging_minutes or 0 for s in ss), 1) if ss else None,
            "avg_connected_minutes": _r(statistics.fmean(s.connected_minutes or 0 for s in ss), 1) if ss else None,
            "avg_revenue_per_session_aed": _r(revenue / len(ss), 2) if ss else None}


def finance(ds: Dataset, period: str = "day") -> dict[str, Any]:
    if period not in ("day", "week", "month"):
        raise ValueError("period must be day, week or month")
    buckets = [{"label": lab, "start": a.isoformat(), "end": b.isoformat(), "partial": (b - a) < ((timedelta(days=1) if period == "day" else timedelta(weeks=1)) if period != "month" else timedelta(days=28)),
                **money_block(ds, a, b)} for lab, a, b in _period_bounds(ds, period)]
    per_charger = []
    a30 = ds.clock - timedelta(days=30)
    for c in cfg.CHARGERS:
        ss = [s for s in _ended_between(ds, a30, ds.clock) if s.charger_id == c.charger_id]
        rev = sum(s.billed_aed or 0 for s in ss)
        cost = sum(s.purchase_cost_aed or 0 for s in ss)
        per_charger.append({"charger_id": c.charger_id, "type_label": "AC" if c.kind == "AC" else "DC Fast", "rated_kw": c.rated_kw,
                            "sessions": len(ss), "energy_sold_kwh": _r(sum(s.energy_kwh for s in ss), 1), "revenue_aed": _r(rev, 2),
                            "electricity_cost_aed": _r(cost, 2), "gross_margin_aed": _r(rev - cost, 2),
                            "utilization": utilization(ds, a30, ds.clock, c.charger_id)})
    day0 = local(ds.clock).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    return {"label": cfg.DATA_LABEL, "period": period, "buckets": buckets, "per_charger_last_thirty_days": per_charger,
            "totals": {"today": money_block(ds, day0, ds.clock), "last_seven_days": money_block(ds, ds.clock - timedelta(days=7), ds.clock),
                       "last_thirty_days": money_block(ds, a30, ds.clock),
                       "month_to_date": money_block(ds, local(ds.clock).replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc), ds.clock)},
            "prices": {k: ds.settings[k] for k in ("customer_price_aed_per_kwh", "purchase_tariff_aed_per_kwh", "session_fee_aed",
                                                   "demand_charge_aed_per_kw_month", "om_cost_aed_per_charger_month", "other_fixed_cost_aed_per_month")},
            "definitions": {
                "revenue": "Σ customer bills of sessions that ended in the period (energy × customer price + session fee where configured).",
                "electricity_cost": "Σ session energy × electricity purchase tariff.",
                "gross_margin": "Revenue − electricity purchase cost. This is NOT profit.",
                "operating_result": "Gross margin − the operating costs you configured (O&M, fixed costs, demand charge). Shown only when at least one is entered. It still excludes capital, financing, taxes and unentered costs, so it is not net profit.",
                "recognition": "Sessions are counted when they end (departure). Energy still flowing in an active session is in the metered energy but not yet billed."},
            "evidence": cfg.EXAMPLE_LABEL}


# ============================================================================ sessions
def session_analytics(ds: Dataset, days: int = 30) -> dict[str, Any]:
    a = ds.clock - timedelta(days=days)
    ss = _ended_between(ds, a, ds.clock)
    un = [u for u in ds.unserved if a < _u(u.arrival_at) <= ds.clock]
    arrivals = len(ss) + len([s for s in ds.sessions if s.status == "ACTIVE"]) + len(un)
    by_hour = [0] * 24
    for s in ss:
        by_hour[local(_u(s.arrival_at)).hour] += 1
    for u in un:
        by_hour[local(_u(u.arrival_at)).hour] += 1

    def hist(vals, edges):
        out = []
        for lo, hi in zip(edges, edges[1:]):
            out.append({"from": lo, "to": hi, "count": sum(1 for v in vals if lo <= v < hi)})
        return out

    status = defaultdict(int)
    for s in ss:
        status[s.status] += 1
    kinds = {}
    for k in ("AC", "DC"):
        ks = [s for s in ss if s.charger_kind == k]
        kinds[k] = {"sessions": len(ks), "energy_kwh": _r(sum(s.energy_kwh for s in ks), 1),
                    "avg_kwh": _r(statistics.fmean(s.energy_kwh for s in ks), 2) if ks else None,
                    "avg_charging_minutes": _r(statistics.fmean(s.charging_minutes or 0 for s in ks), 1) if ks else None,
                    "avg_connected_minutes": _r(statistics.fmean(s.connected_minutes or 0 for s in ks), 1) if ks else None,
                    "avg_power_kw": _r(statistics.fmean(s.avg_power_kw or 0 for s in ks if (s.charging_minutes or 0) > 0), 2) if ks else None}
    waits = sorted(s.queue_wait_minutes or 0 for s in ss)
    return {"label": cfg.DATA_LABEL, "window_days": days, "arrivals": arrivals, "completed_or_ended": len(ss),
            "status_counts": dict(status), "by_kind": kinds,
            "unserved": {"count": len(un), "share_of_arrivals": _r(len(un) / arrivals, 4) if arrivals else None,
                         "requested_kwh": _r(sum(u.requested_kwh or 0 for u in un), 1),
                         "by_reason": {r: sum(1 for u in un if u.reason == r) for r in sorted({u.reason for u in un})},
                         "by_kind": {k: sum(1 for u in un if u.wanted_kind == k) for k in ("AC", "DC")},
                         "definition": "Drivers who arrived but left without charging (waited longer than their patience or found a full queue)."},
            "arrivals_by_local_hour_per_day": [_r(x / days, 3) for x in by_hour],
            "energy_histogram": hist([s.energy_kwh for s in ss], [0, 5, 10, 15, 20, 30, 40, 60]),
            "connected_minutes_histogram": hist([s.connected_minutes or 0 for s in ss], [0, 30, 60, 90, 120, 180, 240, 360]),
            "idle_share": _r(sum(s.idle_minutes or 0 for s in ss) / max(1e-9, sum(s.connected_minutes or 0 for s in ss)), 4) if ss else None,
            "queue_wait": {"share_waited": _r(sum(1 for w in waits if w > 0) / len(waits), 4) if waits else None,
                           "p90_minutes": _r(oa._q(waits, 0.9), 1) if waits else None},
            "interruptions": [session_dict(s) for s in ss if s.status == "INTERRUPTED"][-10:],
            "definitions": {"idle": "Plugged in but not charging (charging finished, or waiting for power).",
                            "ended_by_driver": "The driver left before the requested energy was delivered."}}


def sessions_list(ds: Dataset, limit: int = 50, charger: Optional[str] = None, status: Optional[str] = None) -> list[dict[str, Any]]:
    xs = [s for s in ds.sessions if (charger is None or s.charger_id == charger) and (status is None or s.status == status)]
    xs.sort(key=lambda s: (_u(s.departure_at) or ds.clock + HOUR, s.session_id), reverse=True)
    return [session_dict(s) for s in xs[:limit]]


# ============================================================================ capacity
def capacity(ds: Dataset, days: int = 7) -> dict[str, Any]:
    limit = float(ds.settings["site_limit_kw"])
    hrs = [t for t in ds.hours_range(ds.clock - (days * 24 - 1) * HOUR, ds.clock)]
    rows = []
    for t in hrs:
        h = ds.hours.get(t)
        rows.append({"t": t.isoformat(), "peak_kw": _r(h.peak_kw, 2) if h else None, "avg_kw": _r(ds.site_kwh(t), 3),
                     "limit_kw": limit, "limit_binding_minutes": h.limit_binding_minutes if h else None,
                     "max_charging_sessions": h.max_charging_sessions if h else None, "max_queue": h.max_queue if h else None,
                     "status": "OBSERVED" if h else "MISSING", "complete": ds.site_kwh(t) is not None})
    seen = [r for r in rows if r["status"] == "OBSERVED"]
    near = [r for r in seen if (r["peak_kw"] or 0) >= 0.9 * limit]
    conc = defaultdict(int)
    for r in seen:
        conc[r["max_charging_sessions"] or 0] += 1
    curtailed = sum((ds.hours[datetime.fromisoformat(r["t"])].curtailed_kwh or 0) for r in seen)
    return {"label": cfg.DATA_LABEL, "window_days": days, "site_limit_kw": limit, "nameplate_kw": cfg.NAMEPLATE_KW,
            "hours": rows, "hours_at_or_above_ninety_pct": len(near), "hours_limit_binding": sum(1 for r in seen if (r["limit_binding_minutes"] or 0) > 0),
            "peak_kw": _r(max((r["peak_kw"] or 0) for r in seen), 2) if seen else None,
            "curtailed_kwh": _r(curtailed, 2), "max_concurrency_hours": {str(k): v for k, v in sorted(conc.items())},
            "notes": ["The 150 kW limit and 208 kW nameplate are illustrative simulation assumptions, not a verified electrical design.",
                      "Peak power is the highest 5-minute site power in each hour of the simulation (a meter would typically report 15- or 30-minute demand).",
                      "When chargers together request more than the limit, every charging session is scaled down proportionally (curtailed energy is delivered later or not at all)."]}


# ============================================================================ series for forecasting / history
def site_series(ds: Dataset) -> list[dict[str, Any]]:
    return [{"timestamp_hour": t.isoformat(), "energy_kwh": ds.site_kwh(t)} for t in sorted(ds.hours) if ds.site_kwh(t) is not None]


def charger_series(ds: Dataset, charger_id: str) -> list[dict[str, Any]]:
    return [{"timestamp_hour": t.isoformat(), "energy_kwh": v} for t, v in sorted(ds.readings[charger_id].items())]


def reading_rows(ds: Dataset, target: str) -> list[Any]:
    """Rows shaped like the virtual-site readings for app.forecast_history (missing = absent)."""
    out = []
    for t in sorted(ds.hours):
        v = ds.site_kwh(t) if target == "SITE" else ds.readings[target].get(t)
        if v is None:
            continue
        h = ds.hours[t]
        out.append(SimpleNamespace(timestamp_hour=t, energy_kwh=v, is_bootstrap=h.is_bootstrap, received_at=_u(h.received_at)))
    return out


def forecast_rows(db: Session, target: str, since: Optional[datetime] = None) -> list[MallForecastDB]:
    q = db.query(MallForecastDB).filter(MallForecastDB.target == target)
    if since is not None:
        q = q.filter(MallForecastDB.target_hour_end >= since)
    return q.order_by(MallForecastDB.origin).all()


def fc_dict(f: MallForecastDB, price: float, tariff: float, ef: float) -> dict[str, Any]:
    return {"forecast_id": f.id, "target": f.target, "origin": _iso(f.origin), "issued_at": _iso(f.issued_at),
            "target_hour_end": _iso(f.target_hour_end), "horizon_hours": f.horizon_hours,
            "p10_kwh": _r(f.p10_kwh, 4), "p50_kwh": _r(f.p50_kwh, 4), "p90_kwh": _r(f.p90_kwh, 4),
            "interval80_lower_kwh": _r(f.interval80_lower_kwh, 4), "interval80_upper_kwh": _r(f.interval80_upper_kwh, 4),
            "model_name": f.model_name, "model_version": f.model_version, "model_run_id": f.model_run_id,
            "model_label": "EVision quantile gradient boosting + conformal calibration (Team 1 method), trained on SIMULATED mall data",
            "calibration_method": f.calibration_method, "training_origin": _iso(f.training_origin),
            "derived": {"label": "DERIVED PROJECTION — forecast kWh × configured price / tariff / factor (not a forecast of its own)",
                        "revenue_aed_p50": _r(f.p50_kwh * price, 2), "revenue_aed_range": [_r(f.interval80_lower_kwh * price, 2), _r(f.interval80_upper_kwh * price, 2)],
                        "electricity_cost_aed_p50": _r(f.p50_kwh * tariff, 2), "co2_kg_p50": _r(f.p50_kwh * ef, 3),
                        "co2_kg_range": [_r(f.interval80_lower_kwh * ef, 3), _r(f.interval80_upper_kwh * ef, 3)]},
            "data_kind": "SIMULATED"}


def latest_forecasts(db: Session, ds: Dataset, target: str) -> dict[str, Any]:
    v = ds.settings
    rows = (db.query(MallForecastDB).filter(MallForecastDB.target == target, MallForecastDB.origin <= ds.clock)
            .order_by(MallForecastDB.origin.desc(), MallForecastDB.horizon_hours).limit(3).all())
    if not rows:
        return {"target": target, "available": False, "reason": "No forecast issued yet for this target.", "forecasts": []}
    origin = rows[0].origin
    batch = sorted([r for r in rows if r.origin == origin], key=lambda r: r.horizon_hours)
    fresh = _u(origin) == ds.clock
    return {"target": target, "available": True, "origin": _iso(origin), "matches_latest_hour": fresh,
            "note": None if fresh else "No forecast was issued for the newest hour (missing reading, update in progress, or the service failed); the latest earlier batch is shown.",
            "forecasts": [fc_dict(r, v["customer_price_aed_per_kwh"], v["purchase_tariff_aed_per_kwh"], v["emission_factor_kg_per_kwh"]) for r in batch]}


# ============================================================================ CO2e
def co2(ds: Dataset, db: Session, outlook: Optional[dict[str, Any]]) -> dict[str, Any]:
    v = {**ds.settings, "emission_factor_class": "HYPOTHETICAL"}
    hours = [oa.Hour(t, ds.site_kwh(t), "SIMULATED") for t in sorted(ds.hours) if ds.site_kwh(t) is not None]
    daily = oa.daily_totals(hours)[-30:]
    for d in daily:
        d["complete"] = d["complete"]
    ef = float(v["emission_factor_kg_per_kwh"])
    clk = ds.clock
    day0 = local(clk).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    mtd0 = local(clk).replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    energy = {}
    for k, a in (("today", day0), ("last24h", clk - timedelta(hours=24)), ("last7d", clk - timedelta(days=7)), ("month_to_date", mtd0)):
        kwh = metered_kwh(ds, a, clk)["kwh"]
        energy[k] = {"kwh": kwh, "co2_kg": _r(kwh * ef, 2)}
    lf = latest_forecasts(db, ds, "SITE")
    fcs = [{"horizon_hours": f["horizon_hours"], "target_hour_end": f["target_hour_end"], "p50_kwh": f["p50_kwh"],
            "lower_kwh": f["interval80_lower_kwh"], "upper_kwh": f["interval80_upper_kwh"]} for f in lf.get("forecasts", [])]
    out = co2r.site_co2(v, daily, energy, fcs, outlook)
    out["factor"] = co2r.factor_block(v, site_kind="MALL")
    out["historical"]["basis"] = "Metered hourly energy of the six simulated chargers (complete hours only) × hypothetical factor."
    out["limitations"] = [x for x in out["limitations"]] + ["Everything in the Mall Use Case is simulated, including these emissions."]
    return out


# ============================================================================ alerts
SEV_ORDER = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}


def alerts(ds: Dataset, db: Session, svc_state: dict[str, Any], control: dict[str, Any], expansion: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    clk = ds.clock

    def add(cat, sev, status, title, explanation, action, at=None, charger=None, key=None):
        out.append({"id": key or f"{cat}-{title}-{at}", "category": cat, "severity": sev, "status": status, "title": title,
                    "explanation": explanation, "action": action, "at": at, "charger_id": charger, "data_kind": "SIMULATED"})

    # operational: charger availability
    for c in cfg.CHARGERS:
        st = charger_status(ds, c.charger_id)
        if st["group"] == "OFFLINE":
            add("OPERATIONAL", "CRITICAL", "ACTIVE", f"{c.charger_id} offline", f"{st['reason']}. The charger cannot serve vehicles until it reconnects"
                + (f" (expected by {st['until']})." if st["until"] else "."), "Check the charger's power and network connection; dispatch a technician if it does not recover.",
                st["since"], c.charger_id, f"OFF-{c.charger_id}-{st['since']}")
        elif st["group"] == "UNAVAILABLE":
            add("OPERATIONAL", "WARNING", "ACTIVE", f"{c.charger_id} unavailable", f"{st['reason']}.",
                "Confirm the maintenance window and inform customers; the other chargers carry the demand meanwhile.", st["since"], c.charger_id,
                f"UNAV-{c.charger_id}-{st['since']}")
    for e in ds.events:
        end = _u(e.end_at)
        if end is not None and clk - timedelta(days=7) < end <= clk:
            add("OPERATIONAL", "INFO", "RESOLVED", f"{e.charger_id} was {e.status.lower()}", f"{e.reason}; from {_iso(e.start_at)} to {_iso(e.end_at)}.",
                "No action needed; review if it repeats.", _iso(e.start_at), e.charger_id, f"EV-{e.charger_id}-{_iso(e.start_at)}")
    for s in ds.sessions:
        if s.status == "INTERRUPTED" and s.departure_at and clk - timedelta(days=7) < _u(s.departure_at) <= clk:
            add("OPERATIONAL", "WARNING", "RESOLVED", f"Session interrupted on {s.charger_id}", f"{s.session_id}: {s.interruption_reason}. "
                f"{_r(s.energy_kwh, 2)} kWh of {_r(s.requested_kwh, 2)} kWh delivered.", "Check whether the customer needs a refund or support.",
                _iso(s.departure_at), s.charger_id, f"INT-{s.session_id}")
    # congestion / lost demand
    for label, hours, sev in (("last 24 hours", 24, "WARNING"), ("last 7 days", 168, "INFO")):
        a = clk - hours * HOUR
        un = [u for u in ds.unserved if a < _u(u.arrival_at) <= clk]
        served = [s for s in ds.sessions if a < _u(s.arrival_at) <= clk]
        arr = len(un) + len(served)
        if arr and len(un) / arr >= float(ds.settings["lost_demand_threshold"]):
            add("OPERATIONAL", sev, "ACTIVE", f"Possible charging congestion ({label})",
                f"{len(un)} of {arr} arriving drivers ({len(un) / arr:.0%}) left without charging — all chargers of their type were busy and the queue did not clear in time.",
                "Watch the evening peak; consider time-of-use pricing, idle fees or more chargers (see Insights → Planning).", clk.isoformat(),
                key=f"CONG-{hours}")
    # site demand approaching capacity
    limit = float(ds.settings["site_limit_kw"])
    recent = [(t, h) for t, h in ds.hours.items() if clk - 24 * HOUR < t <= clk and (h.peak_kw or 0) >= 0.9 * limit]
    if recent:
        t, h = max(recent, key=lambda x: x[0])
        add("OPERATIONAL", "WARNING", "ACTIVE" if t > clk - 3 * HOUR else "RESOLVED", "Site demand at or near the power limit",
            f"In {len(recent)} of the last 24 hours the site drew ≥ 90 % of the {limit:.0f} kW limit (latest {t.isoformat()}, {h.peak_kw:.0f} kW). "
            "Sessions were slowed down to stay within the limit.", "Review the power limit and charger mix; consider load management or a grid upgrade study.",
            t.isoformat(), key="NEARLIMIT")
    lf_site = latest_forecasts(db, ds, "SITE")
    for f in lf_site.get("forecasts", []):
        if f["interval80_upper_kwh"] is not None and f["interval80_upper_kwh"] >= 0.9 * limit:
            add("PLANNING", "INFO", "ACTIVE", f"+{f['horizon_hours']} h forecast range reaches the power limit",
                f"Forecast {f['p50_kwh']:.0f} kWh (up to {f['interval80_upper_kwh']:.0f} kWh) in the hour ending {f['target_hour_end']} vs {limit:.0f} kWh available.",
                "Expect curtailment in that hour; no action needed unless it repeats.", f["target_hour_end"], key=f"FCLIM-{f['horizon_hours']}")
    # forecast deviation (site +1 h)
    pairs = []
    for f in forecast_rows(db, "SITE", clk - 6 * HOUR):
        if f.horizon_hours == 1 and _u(f.target_hour_end) <= clk:
            a = ds.site_kwh(_u(f.target_hour_end))
            if a is not None:
                pairs.append((f, a))
    outside = [(f, a) for f, a in pairs if not (f.interval80_lower_kwh <= a <= f.interval80_upper_kwh)]
    if len(pairs) >= 4 and len(outside) >= 3:
        add("OPERATIONAL", "WARNING", "ACTIVE", "Demand deviating from forecast",
            f"{len(outside)} of the last {len(pairs)} hours fell outside the +1 h forecast's 80 % range.", "Check for unusual events or charger problems; forecasts adapt as new hours arrive.",
            clk.isoformat(), key="FCDEV")
    # unusual energy (same weekday-hour robust rule)
    hours = [oa.Hour(t, ds.site_kwh(t), "SIMULATED") for t in sorted(ds.hours) if ds.site_kwh(t) is not None]
    for u in oa.robust_flags(hours, timedelta(days=2), clk)[-3:]:
        add("OPERATIONAL", "INFO", "ACTIVE" if datetime.fromisoformat(u["hour_ending_utc"]) > clk - 6 * HOUR else "RESOLVED",
            "Unusual site energy", f"{u['kwh']:.1f} kWh in the hour ending {u['hour_ending_utc']} vs about {u['usual_kwh']:.1f} kWh usual for that weekday and hour ({u['direction'].lower()}).",
            "Check the chargers and meter for faults or unusual usage.", u["hour_ending_utc"], key=f"UNUS-{u['hour_ending_utc']}")
    # data quality: missing readings, stale feed, rejected data
    miss = [(t, [c for c in cfg.CHARGER_IDS if ds.readings[c].get(t) is None]) for t in ds.hours_range(clk - 167 * HOUR, clk)]
    miss = [(t, cs) for t, cs in miss if cs]
    if miss:
        latest_t, latest_cs = miss[-1]
        add("DATA_QUALITY", "WARNING", "ACTIVE" if latest_t == clk else "RESOLVED", "Missing meter readings",
            f"{n_of(sum(len(cs) for _, cs in miss), 'charger-hour reading')} missing in the last 7 days (latest: {', '.join(latest_cs)} at {latest_t.isoformat()}). "
            "Those hours stay missing — never set to zero; the site total for them is incomplete.", "Check the meter / data connection of the listed chargers.",
            latest_t.isoformat(), key="MISSREAD")
    gaps = [t for t in ds.hours_range(clk - 167 * HOUR, clk) if t not in ds.hours]
    if gaps:
        add("DATA_QUALITY", "WARNING", "RESOLVED", "Missing hours", f"{n_of(len(gaps), 'hour')} without any report in the last 7 days.",
            "Check the data source connection.", gaps[-1].isoformat(), key="MISSHOUR")
    if control.get("status") == "PLAYING" and svc_state.get("last_success_at"):
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(svc_state["last_success_at"])).total_seconds()
        stale_after = max(300.0, 3 * float(control.get("seconds_per_hour") or 3))
        if age > stale_after:
            add("DATA_QUALITY", "WARNING", "ACTIVE", "Stale data feed", f"No successful update for {int(age)} s while the data source is playing.",
                "Check that the Mall simulator service is running (./EVision.command status).", svc_state["last_success_at"], key="STALE")
    if svc_state.get("status") == "ERROR":
        add("DATA_QUALITY", "CRITICAL", "ACTIVE", "Forecast / data service error", svc_state.get("last_error") or "The Mall simulator service reported an error.",
            "Restart EVision or check logs/mall_simulator.log.", svc_state.get("last_success_at"), key="SVCERR")
    for q in db.query(MallQuarantineDB).order_by(MallQuarantineDB.id.desc()).limit(50).all():
        security = any(r.startswith(("ENERGY_ABOVE", "PEAK_ABOVE", "SITE_ENERGY_ABOVE", "CONFLICTING", "POWER_ABOVE", "SECURITY_")) for r in q.reasons or [])
        cat = "SECURITY" if security else "DATA_QUALITY"
        add(cat, "WARNING" if not q.is_test else "INFO", "TEST" if q.is_test else "ACTIVE",
            ("Implausible or conflicting data rejected" if security else "Invalid data rejected") + f" ({q.kind.lower()})",
            f"{q.ref}: {', '.join(q.reasons or [])}. The data was quarantined and is not used." + (" Injected by an acceptance test." if q.is_test else ""),
            ("Open Security Center → Quarantine: the reading had no matching accepted device-signed record (v20.1)."
             if any(r.startswith("SECURITY_") for r in q.reasons or []) else
             "Investigate the data source; repeated physically impossible values can indicate a faulty or tampered integration.") if security
            else "Check the data source for malformed records.", _iso(q.received_at), key=f"Q-{q.id}")
    # planning
    if expansion and expansion.get("decision"):
        d = expansion["decision"]
        if d["action"] != "MONITOR" or (expansion.get("current") or {}).get("lost_share", 0) >= float(ds.settings["lost_demand_threshold"]):
            add("PLANNING", "WARNING" if d["action"] == "EXPAND_CONDITIONAL" else "INFO", "ACTIVE",
                f"Expansion planning: {d['action'].replace('_', ' · ')}", d["summary"], "Review Insights → Planning (simulated expansion scenarios; conditional).",
                clk.isoformat(), key="EXPAND")
    out.sort(key=lambda a: ({"ACTIVE": 0, "TEST": 2, "RESOLVED": 1}[a["status"]], SEV_ORDER[a["severity"]], -(datetime.fromisoformat(a["at"]).timestamp() if a["at"] else 0)))
    return out


# ============================================================================ overview (Home)
def overview(ds: Dataset, db: Session, svc_state: dict[str, Any], control: dict[str, Any], outlook: Optional[dict[str, Any]],
             expansion: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    clk = ds.clock
    chargers = chargers_view(ds)
    groups = {g: sum(1 for c in chargers if c["status_group"] == g) for g in ("ACTIVE", "AVAILABLE", "UNAVAILABLE", "OFFLINE")}
    day0 = local(clk).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    limit = float(ds.settings["site_limit_kw"])
    last48 = []
    for t in ds.hours_range(clk - 47 * HOUR, clk):
        h = ds.hours.get(t)
        last48.append({"t": t.isoformat(), "kwh": _r(ds.site_kwh(t), 3), "peak_kw": _r(h.peak_kw, 2) if h else None,
                       "status": "OBSERVED" if ds.site_kwh(t) is not None else "MISSING"})
    # 7-day sparkline by day
    spark = []
    for k in range(13, -1, -1):
        a = day0 - timedelta(days=k)
        b = min(a + timedelta(days=1), clk)
        m = money_block(ds, a, b)
        spark.append({"date": local(a).date().isoformat(), "energy_kwh": metered_kwh(ds, a, b)["kwh"], "revenue_aed": m["revenue_aed"],
                      "sessions": m["sessions"], "partial": b < a + timedelta(days=1)})
    al = alerts(ds, db, svc_state, control, expansion)
    active = [a for a in al if a["status"] == "ACTIVE"]
    sa = session_analytics(ds, 7)
    return {
        "label": cfg.DATA_LABEL, "workspace": cfg.WORKSPACE_NAME, "available": True, "clock": clk.isoformat(),
        "control": control, "service": svc_state,
        "kpis": {"today": money_block(ds, day0, clk), "today_metered": metered_kwh(ds, day0, clk),
                 "last_seven_days": money_block(ds, clk - timedelta(days=7), clk),
                 "utilization_today": utilization(ds, day0, clk), "utilization_week": utilization(ds, clk - timedelta(days=7), clk),
                 "current_site_kw": _r((ds.site_kwh(clk) or 0.0), 3), "current_hour_complete": ds.site_kwh(clk) is not None,
                 "current_peak_kw": _r(ds.hours[clk].peak_kw, 2) if clk in ds.hours else None,
                 "lost_demand_share_week": sa["unserved"]["share_of_arrivals"],
                 "active_sessions": sum(1 for c in chargers if c["active_session"]),
                 "queue_now": None},
        "status_counts": groups, "chargers": chargers,
        "demand_vs_capacity": {"hours": last48, "limit_kw": limit, "nameplate_kw": cfg.NAMEPLATE_KW,
                               "unit": "kWh in each hour (= average kW); the limit applies to instantaneous kW"},
        "trend_days": spark,
        "forecast": latest_forecasts(db, ds, "SITE"),
        "co2": co2(ds, db, outlook),
        "alerts_top": active[:5], "alert_counts": {s: sum(1 for a in active if a["severity"] == s) for s in ("CRITICAL", "WARNING", "INFO")},
        "settings_version": ds.settings_version, "prices": {"customer_price_aed_per_kwh": ds.settings["customer_price_aed_per_kwh"],
                                                            "purchase_tariff_aed_per_kwh": ds.settings["purchase_tariff_aed_per_kwh"]},
    }


def demand_trends(ds: Dataset) -> dict[str, Any]:
    hours = [oa.Hour(t, ds.site_kwh(t), "SIMULATED") for t in sorted(ds.hours) if ds.site_kwh(t) is not None]
    daily = oa.daily_totals(hours)[-60:]
    per_charger_daily = {}
    for c in cfg.CHARGER_IDS:
        ch = [oa.Hour(t, v, "SIMULATED") for t, v in sorted(ds.readings[c].items())]
        per_charger_daily[c] = [{"date": d["date"], "kwh": d["kwh"], "complete": d["complete"]} for d in oa.daily_totals(ch)[-30:]]
    return {"label": cfg.DATA_LABEL, "daily": daily, "hour_of_day": oa.hour_of_day_profile(hours), "weekday": oa.weekday_profile(hours),
            "per_charger_daily": per_charger_daily,
            "basis": f"From {len(hours):,} complete simulated hours — a description of the past, not a forecast."}

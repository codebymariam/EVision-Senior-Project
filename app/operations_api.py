"""Operator-facing APIs: operations analytics, operator settings, EV Growth & Infrastructure Outlook.

Virtual site (External Research tenant):   /api/v1/site/operations, /api/v1/site/operator-settings, /api/v1/site/outlook/*
KU (Khalifa University tenant):            /api/v1/ku/operations, /api/v1/ku/operator-settings, /api/v1/ku/outlook/*

Reads existing observations only; never writes measured data. Operator settings and planning scenarios are
stored in app.planning_store (virtual site: evision_othercompany; KU: separate store, never evision_ku).
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import co2_reporting as co2r
from app import ev_outlook as eo
from app import explanations as xai
from app import ops_analytics as oa
from app import planning_store as ps
from app.wording import by_n, n_of

SITE_CONTEXT = "SITE:OTHERCOMPANY_MAIN"
SITE_LABEL = "SIMULATED SITE"
SITE_NOTE = "Readings come from the virtual site's simulated data source (synthetic history + simulated incoming hours)."
KU_LABEL = "KU MEASURED · monthly Facilities data"
PLANNING_NOTE_SITE = ("No expansion is recommended from the +1 h / +6 h / +24 h forecasts: they describe individual hours only. "
                      "Use EV Growth & Infrastructure Outlook for long-term capacity planning.")


def _iso(v: Optional[datetime]) -> Optional[str]:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc).isoformat()


def _r(v, nd=3):
    return None if v is None else round(v, nd)


# ============================================================================ virtual site
def _site_hours(db: Session) -> tuple[list[oa.Hour], Any]:
    from app import sim_site as ss
    rows = ss.readings(db)
    hours = [oa.Hour(ss._utc(r.timestamp_hour), float(r.energy_kwh), "SIMULATED_HISTORY" if r.is_bootstrap else "SIMULATED_LIVE") for r in rows]
    return hours, rows


def site_settings(db: Session) -> dict[str, Any]:
    ps.ensure_tables(db.get_bind())
    return ps.get_settings(db, SITE_CONTEXT)


def _money(kwh, st) -> dict[str, Any]:
    v = st["values"]
    return {"kwh": _r(kwh), "co2_kg": _r(oa.co2_kg(kwh, v["emission_factor_kg_per_kwh"]), 2),
            "cost_aed": _r(oa.cost_aed(kwh, v["tariff_aed_per_kwh"]), 2)}


def site_capacity(cfg: dict[str, Any]) -> dict[str, Any]:
    from app import site_optimizer as opt
    P = opt.per_charger_kw(cfg)
    return {"chargers": cfg["chargers"], "per_charger_kw": P, "availability": cfg["availability"], "nameplate_kw": round(P * cfg["chargers"], 3),
            "available_kw": round(cfg["availability"] * P * cfg["chargers"], 3), "electrical_limit_kw": cfg["electrical_limit_kw"],
            "base_load_kw": cfg["base_load_kw"], "electrical_headroom_kw": opt.electrical_headroom_kw(cfg),
            "hourly_capacity_kwh": round(opt.hourly_capacity_kwh(cfg, cfg["chargers"]), 4), "notes": opt.capacity_notes(cfg),
            "source": "Site setup (operator-declared)"}


def site_operations(db: Session) -> dict[str, Any]:
    from app import sim_site as ss
    from app.research_models import SimulatorQuarantineDB
    st = site_settings(db)
    v = st["values"]
    hours, rows = _site_hours(db)
    out: dict[str, Any] = {"context": "SITE", "label": SITE_LABEL, "data_note": SITE_NOTE, "settings": st,
                           "planning_note": PLANNING_NOTE_SITE, "generated_at": _iso(oa.now_utc())}
    if not hours:
        out.update(available=False, reason="No readings yet. Start EVision.command (it starts the simulated data source).")
        return out
    clock = hours[-1].end_utc
    _, cfg = ss._cfg(db)
    cap = site_capacity(cfg)
    C = cap["hourly_capacity_kwh"]
    win = (v["operating_start_hour"], v["operating_end_hour"])
    tot = oa.energy_totals(hours, clock)
    for k in ("today", "last24h", "last7d", "month_to_date"):
        tot[k] = _money(tot[f"{k}_kwh"], st)
    last24 = [h for h in hours if h.end_utc > clock - timedelta(hours=24)]
    last7 = [h for h in hours if h.end_utc > clock - timedelta(days=7)]
    util = {"latest_hour": _r(hours[-1].kwh / C, 4) if C else None,
            "latest_hour_in_operating_window": oa.in_operating_window(hours[-1].local_start.hour, *win),
            "last24h": oa.utilization(last24, C, win), "last7d": oa.utilization(last7, C, win),
            "operating_hours_per_day": oa.operating_hours_per_day(*win), "window_label": st["labels"]["operating_window"],
            "definition": "Energy delivered in operating hours ÷ (available capacity per hour × operating hours)."}

    # forecasts (each target hour separately) with capacity, CO2 and cost
    fc_list = []
    try:
        aw = ss.recommendation(db)
        for t in aw.get("target_hours", []):
            fc_list.append({"horizon_hours": t["horizon_hours"], "target_hour_end": t["target_hour_end"], "origin": t["origin"],
                            "p50_kwh": t["p50_kwh"], "lower_kwh": t["interval80_lower_kwh"], "upper_kwh": t["interval80_upper_kwh"],
                            "co2_kg_p50": _r(oa.co2_kg(t["p50_kwh"], v["emission_factor_kg_per_kwh"]), 2),
                            "cost_aed_p50": _r(oa.cost_aed(t["p50_kwh"], v["tariff_aed_per_kwh"]), 2),
                            "capacity_kwh": t["capacity_kwh"], "headroom_kwh_p50": t["headroom_at_p50_kwh"],
                            "utilization_p50": _r(t["p50_kwh"] / C, 4) if C else None, "risk": t["risk"]})
        planning = {"action": aw["action"], "rule": aw["rule"], "reason": aw.get("reason"), "trust": aw.get("trust_action")}
    except HTTPException:
        planning = {"action": "ABSTAIN", "rule": "NO_DATA", "reason": "No forecasts yet.", "trust": None}

    fc_rows = ss.forecasts(db, since=clock - timedelta(days=8))
    pairs = ss.matured_pairs(rows, fc_rows)
    recent_from = _iso(clock - timedelta(days=7))
    outside = oa.outside_forecast_range(pairs.get(1, []), recent_from)
    unusual = oa.robust_flags(hours, timedelta(days=7), clock)
    reliability = {f"h{h}": oa.range_hit_rate(pairs.get(h, [])) for h in (1, 6, 24)}

    live = [h for h in hours if h.kind == "SIMULATED_LIVE"]
    gaps = oa.gaps(live)[-5:]
    q = (db.query(SimulatorQuarantineDB).filter(SimulatorQuarantineDB.site_id == ss.SITE_ID)
         .order_by(SimulatorQuarantineDB.id.desc()).limit(300).all())
    q_real = [x for x in q if not ss.is_acceptance_record(x)]
    state = ss._state(db)
    ctl = ss.control(db)

    peak_month = max((h.kwh for h in hours if (h.local_start.year, h.local_start.month) == (hours[-1].local_start.year, hours[-1].local_start.month)), default=None)
    dc = oa.demand_charge(peak_month, v["demand_charge_aed_per_kw_month"], v["demand_charge_basis"], peak_estimate_basis="HOURLY_AVERAGE_KW")

    daily = oa.daily_totals(hours)[-30:]
    for d in daily:
        d.update(_money(d["kwh"], st))
    dvc = [{"hour_ending_utc": h.end_utc.isoformat(), "kwh": round(h.kwh, 4), "kind": h.kind,
            "utilization": _r(h.kwh / C, 4) if C else None,
            "in_operating_window": oa.in_operating_window(h.local_start.hour, *win)} for h in hours[-48:]]

    out.update({
        "available": True, "clock": clock.isoformat(), "control": {"status": ctl.status, "seconds_per_hour": ctl.seconds_per_hour},
        "energy": tot, "capacity": cap, "utilization": util, "forecasts": fc_list, "planning": planning,
        "demand_vs_capacity": {"hours": dvc, "capacity_kwh_per_hour": C},
        "daily": daily,
        "profiles": {"hour_of_day": oa.hour_of_day_profile(hours), "weekday": oa.weekday_profile(hours),
                     "basis": f"Historical pattern from {len(hours):,} simulated hours — a description of the past, not a forecast."},
        "forecast_reliability": reliability,
        "abnormal": {"outside_forecast_range": outside[-20:], "unusual_hours": unusual[-20:],
                     "definition": "Outside the +1 h forecast's 80 % range, or far from earlier readings at the same weekday and hour (modified z > 3.5 and at least 50 % away from the usual value)."},
        "data_quality": {"recent_gaps": gaps, "quarantined_recent": len(q_real), "test_injections_isolated": len(q) - len(q_real),
                         "feed_status": state.service_status if state else "NOT_REPORTED",
                         "last_update": _iso(state.last_successful_update_at) if state else None,
                         "coverage_last_7_days": round(len(last7) / 168, 4)},
        "demand_charge": dc,
    })
    out["summary"] = site_summary(out)
    out["recommendations"] = site_recommendations(out)
    out["outlook"] = latest_outlook_summary(db, SITE_CONTEXT, lambda: site_outlook_context(db))
    out["co2"] = co2r.site_co2(v, daily, tot, fc_list, out["outlook"])
    return out


def site_summary(o: dict[str, Any]) -> list[str]:
    e, u, cap = o["energy"], o["utilization"], o["capacity"]
    lines = []
    if e.get("peak_last_24_hours"):
        p = e["peak_last_24_hours"]
        pu = p["kwh"] / cap["hourly_capacity_kwh"] if cap["hourly_capacity_kwh"] else None
        lines.append(f"Last 24 h: {e['last24h_kwh']:,.1f} kWh delivered; busiest hour {p['local_hour_start']:02d}:00 with {p['kwh']:.2f} kWh"
                     + (f" ({pu:.0%} of the declared hourly capacity)." if pu is not None else "."))
    if u["last7d"].get("value") is not None:
        lines.append(f"Average utilization over operating hours in the last 7 days: {u['last7d']['value']:.0%}.")
    nxt = next((f for f in o["forecasts"] if f["horizon_hours"] == 1), None)
    if nxt:
        lines.append(f"Next hour: about {nxt['p50_kwh']:.2f} kWh expected (likely range {nxt['lower_kwh']:.2f}–{nxt['upper_kwh']:.2f}); "
                     + ("within capacity." if nxt["risk"] == "WITHIN_CAPACITY" else "capacity could be tight."))
    n_ab = len(o["abnormal"]["unusual_hours"])
    if n_ab:
        lines.append(f"{n_of(n_ab, 'unusual hour')} in the last 7 days — see Alerts.")
    return lines


def site_recommendations(o: dict[str, Any]) -> list[dict[str, Any]]:
    out = []

    def add(sev, cat, title, reason, action):
        out.append({"severity": sev, "category": cat, "title": title, "reason": reason, "action": action})

    if not o["capacity"]["electrical_limit_kw"]:
        add("INFO", "SETUP", "Electrical limit not entered", "Capacity checks assume chargers are never limited by the electrical supply.",
            "Enter the electrical limit and other site load in Site setup.")
    if o["settings"]["values"]["tariff_aed_per_kwh"] is None:
        add("INFO", "SETUP", "Tariff not set", "Electricity cost estimates are hidden until a tariff is entered.", "Enter the tariff (AED/kWh) in Settings.")
    for f in o["forecasts"]:
        if f["risk"] != "WITHIN_CAPACITY":
            add("WARNING", "CAPACITY", f"Capacity could be tight in {f['horizon_hours']} h",
                f"Expected {f['p50_kwh']:.2f} kWh (range up to {f['upper_kwh']:.2f}) vs {f['capacity_kwh']:.2f} kWh available in that hour.",
                "Check charger availability for that hour; if this repeats, review long-term needs in EV Growth & Infrastructure Outlook.")
        if f["p50_kwh"] > 0 and (f["upper_kwh"] - f["lower_kwh"]) / f["p50_kwh"] >= 1.0:
            add("INFO", "UNCERTAINTY", f"Wide forecast range in {f['horizon_hours']} h",
                f"Likely range {f['lower_kwh']:.2f}–{f['upper_kwh']:.2f} kWh is wider than the expected value itself.",
                "Treat this forecast as indicative; rely on live readings for operational decisions.")
    ab = o["abnormal"]
    if ab["unusual_hours"]:
        last = ab["unusual_hours"][-1]
        add("WARNING", "CONSUMPTION", f"{n_of(len(ab['unusual_hours']), 'unusual hour')} in the last 7 days",
            f"Latest: {last['kwh']:.2f} kWh vs about {last['usual_kwh']:.2f} kWh usual for that weekday and hour ({last['direction'].lower()}).",
            "Check the chargers and meter for faults or unusual usage at those times.")
    if len(ab["outside_forecast_range"]) >= 10:
        add("INFO", "CONSUMPTION", "Readings often outside the forecast range",
            f"{len(ab['outside_forecast_range'])} hours in the last 7 days fell outside the next-hour 80 % range.",
            "Usage may be changing; review recent trends in Insights.")
    dq = o["data_quality"]
    if dq["recent_gaps"]:
        g = dq["recent_gaps"][-1]
        add("WARNING", "DATA", "Missing readings", f"{n_of(g['missing_hours'], 'hour')} missing before {g['before_utc']}; never filled with zeros.",
            "Check the data source connection.")
    if dq["quarantined_recent"]:
        add("WARNING", "DATA", "Invalid readings rejected", f"{n_of(dq['quarantined_recent'], 'reading')} failed validation and {by_n(dq['quarantined_recent'], 'was', 'were')} quarantined.",
            "Review the data source for invalid or duplicate values.")
    if dq["feed_status"] == "ERROR":
        add("CRITICAL", "DATA", "Forecast service error", "The forecasting service reported an error; forecasts may be stale.", "Restart EVision or check the logs.")
    order = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}
    return sorted(out, key=lambda a: order[a["severity"]])


def site_outlook_context(db: Session) -> dict[str, Any]:
    from app import sim_site as ss
    hours, _ = _site_hours(db)
    st = site_settings(db)
    _, cfg = ss._cfg(db)
    cap = site_capacity(cfg)
    clock = hours[-1].end_utc if hours else oa.now_utc()
    days = oa.daily_totals(hours, complete_only=True)
    mb: dict[str, Any] = {"status": "UNAVAILABLE", "annual_kwh": None, "coverage_days": 0, "note": "No readings yet."}
    if hours:
        cov = len(hours) / 24.0
        if len(hours) >= 8760:
            mb = {"status": "MEASURED", "annual_kwh": round(sum(h.kwh for h in hours[-8760:]), 1), "coverage_days": round(cov, 1),
                  "note": "Sum of the last 8,760 simulated hours (simulated site)."}
        elif days:
            mean_day = statistics.fmean(d["kwh"] for d in days)
            mb = {"status": "PROVISIONAL", "annual_kwh": round(mean_day * 365, 1), "coverage_days": round(cov, 1),
                  "note": f"Annualised from {len(days)} complete simulated days (mean day × 365). Less than a year: seasonality is not observed."}
    prof = None
    hod = oa.hour_of_day_profile(hours)
    if hours and all(p["mean_kwh"] is not None for p in hod):
        tot = sum(p["mean_kwh"] for p in hod)
        if tot > 0:
            dd = None
            if len(days) >= 14:
                vals = sorted(d["kwh"] for d in days)
                dd = round(max(1.0, oa._q(vals, 0.95) / statistics.fmean(vals)), 3)
            prof = {"shares": [round(p["mean_kwh"] / tot, 6) for p in hod], "source": "Derived from simulated readings (hour-of-day mean)",
                    "design_day_factor_suggested": dd, "design_day_basis": "95th-percentile day ÷ average day (complete simulated days)"}
    return {"context": SITE_CONTEXT, "label": SITE_LABEL, "data_kind": "SIMULATED",
            "default_start_year": clock.astimezone(oa.DUBAI).year, "measured_baseline": mb, "derived_profile": prof,
            "settings": st["values"], "settings_labels": st["labels"], "emission_label": st["labels"]["emissions"],
            "capacity_defaults": {"existing_kw": cap["nameplate_kw"], "existing_chargers": cap["chargers"], "availability": cap["availability"],
                                  "added_charger_kw": cap["per_charger_kw"], "electrical_limit_kw": cap["electrical_limit_kw"],
                                  "base_load_kw": cap["base_load_kw"], "max_additional_chargers": 10,
                                  "source": "Site setup (operator-declared)"}}


# ============================================================================ KU
def _ku_inventory():
    from app import ku_service as svc
    return svc.inventory()


def ku_settings(campus: str) -> dict[str, Any]:
    with ps.ku_session() as s:
        return ps.get_settings(s, f"KU:{campus}")


def ku_replay_view(db: Session, campus: str) -> dict[str, Any]:
    """Read-only replay state: in REPLAY mode only months ≤ the replay clock are visible (no look-ahead).
    Uses db.get (never creates or changes the replay row)."""
    from app.ku_lab_store import KUReplayStateDB
    from app.ku_monthly import add_months
    row = db.get(KUReplayStateDB, campus)
    if row is None or row.mode != "REPLAY" or not row.cutoff:
        return {"mode": row.mode if row else "HISTORICAL", "visible_through": None}
    return {"mode": "REPLAY", "visible_through": add_months(row.cutoff, row.revealed_count or 0)}


def _ku_series(db: Session, campus: str):
    """Measured monthly series as visible in the current KU mode (REPLAY hides months after the replay clock)."""
    import copy
    from app import ku_service as svc
    ser = svc.campus_series(db, campus)
    vis = ku_replay_view(db, campus)["visible_through"]
    if vis is None:
        return ser
    keep = [(m, x) for m, x in zip(ser.months, ser.values) if m <= vis]
    out = copy.copy(ser)
    out.months = [m for m, _ in keep]
    out.values = [x for _, x in keep]
    return out


def ku_capacity(campus: str, ser, st_values: dict[str, Any]) -> dict[str, Any]:
    inv = _ku_inventory()["campuses"][campus]
    covered = set(ser.covered_asset_ids or [])
    assets = [a for a in inv["assets"] if a["asset_id"] in covered]
    avail = st_values.get("availability")
    if campus == "MAIN":
        kw = sum(a["listed_kw"] or 0 for a in assets)
        basis, evidence = "Listed kW of the metered chargers (meter ↔ charger linked by meter number)", "VERIFIED"
    else:
        kw = sum((a.get("load_setting_kw") or a["listed_kw"] or 0) for a in assets)
        basis = "Load-setting kW of chargers mapped to the metered feeders (mapping by building name; feeder scope unverified)"
        evidence = "CONDITIONAL"
    return {"basis": basis, "evidence": evidence, "listed_kw": round(kw, 2), "covered_assets": len(assets),
            "listed_assets": inv["summary"]["listed_assets"], "availability": avail if avail is not None else 1.0,
            "availability_label": "operator-declared" if avail is not None else "nameplate (availability not declared)",
            "available_kw": round(kw * (avail if avail is not None else 1.0), 2),
            "electrical_limit_kw": None, "electrical_limit_label": "UNKNOWN — not in Facilities sources",
            "most_common_kw": _most_common_kw(inv["assets"])}


def _most_common_kw(assets) -> Optional[float]:
    vals = [a["listed_kw"] for a in assets if a.get("listed_kw")]
    return max(set(vals), key=vals.count) if vals else None


def ku_operations(db: Session, campus: str) -> dict[str, Any]:
    st = ku_settings(campus)
    v = st["values"]
    ser = _ku_series(db, campus)
    inv = _ku_inventory()["campuses"][campus]
    rv = ku_replay_view(db, campus)
    out: dict[str, Any] = {"context": "KU", "campus": campus, "campus_name": inv["campus_name"], "label": KU_LABEL,
                           "scope_label": ser.scope_label, "settings": st, "generated_at": _iso(oa.now_utc()),
                           "mode": rv["mode"], "visible_through": rv["visible_through"],
                           "mode_note": (f"Replay: only months up to {rv['visible_through']} are shown (later months stay hidden)."
                                         if rv["visible_through"] else None)}
    if not ser.months:
        out.update(available=False, reason=ser.reason or "No monthly energy imported.")
        return out
    cap = ku_capacity(campus, ser, v)
    op_h = oa.operating_hours_per_day(v["operating_start_hour"], v["operating_end_hour"])
    series = []
    for m, kwh in zip(ser.months, ser.values):
        series.append({"month": m, "kwh": round(kwh, 1), "kwh_per_day": round(kwh / oa.month_days(m), 2),
                       "co2_kg": _r(oa.co2_kg(kwh, v["emission_factor_kg_per_kwh"]), 1),
                       "cost_aed": _r(oa.cost_aed(kwh, v["tariff_aed_per_kwh"]), 0),
                       "utilization": _r(oa.monthly_utilization(kwh, m, cap["available_kw"], op_h), 4)})
    last = series[-1]
    prev = series[-2] if len(series) > 1 else None
    yoy_m = f"{int(last['month'][:4]) - 1}{last['month'][4:]}"
    yoy = next((x for x in series if x["month"] == yoy_m), None)
    last12 = series[-12:]
    complete12 = len(last12) == 12 and _consecutive([x["month"] for x in last12])
    sum12 = sum(x["kwh"] for x in last12)
    out.update({
        "available": True, "series": series,
        "latest": {"month": last["month"], "kwh": last["kwh"], "co2_kg": last["co2_kg"], "cost_aed": last["cost_aed"],
                   "utilization": last["utilization"],
                   "previous_month_kwh": prev["kwh"] if prev else None,
                   "change_vs_previous_pct": _r((last["kwh"] / prev["kwh"] - 1) * 100, 1) if prev and prev["kwh"] else None,
                   "same_month_last_year_kwh": yoy["kwh"] if yoy else None,
                   "change_vs_last_year_pct": _r((last["kwh"] / yoy["kwh"] - 1) * 100, 1) if yoy and yoy["kwh"] else None},
        "last12": {"months": len(last12), "complete": complete12, "from": last12[0]["month"], "to": last12[-1]["month"],
                   **_money(sum12, st),
                   "average_utilization": _r(statistics.fmean([x["utilization"] for x in last12 if x["utilization"] is not None]), 4)
                   if any(x["utilization"] is not None for x in last12) else None},
        "capacity": cap, "operating_hours_per_day": op_h,
        "utilization_definition": "Monthly energy ÷ (available kW × operating hours per day × days). Monthly data shows averages only — not peaks."
                                  + (" SAN: CONDITIONAL — feeder scope requires verification from authorized source records."
                                     if campus == "SAN" else ""),
        "month_profile": oa.month_of_year_profile(ser.months, ser.values),
        "unusual_months": oa.unusual_months(ser.months, ser.values),
        "data_quality": {"excluded_months": ser.excluded_months, "metered_assets": inv["summary"]["metered_assets"],
                         "listed_assets": inv["summary"]["listed_assets"],
                         "coverage_note": (f"{inv['summary']['metered_assets']} of {inv['summary']['listed_assets']} listed chargers are individually metered."
                                           if campus == "MAIN" else
                                           "SAN energy is metered on EV-labelled feeders; the feeder scope (EV-only or not) is unverified.")},
    })
    out["recommendations"] = ku_recommendations(out)
    out["outlook"] = latest_outlook_summary_ku(campus, lambda: ku_outlook_context(db, campus))
    fc_rows, fc_note = _ku_forecast_rows(db, campus, rv)
    out["co2"] = co2r.ku_co2(v, series, fc_rows, fc_note, out["outlook"], campus)
    return out


def _ku_forecast_rows(db: Session, campus: str, rv: dict[str, Any]) -> tuple[list[dict[str, Any]], Optional[str]]:
    """Use the shared selected model for measured KU demand without fitting the research lab."""
    from app.platform.providers import KUProvider
    from app.platform import forecast_selection as selected
    from datetime import datetime
    try:
        provider=KUProvider(campus)
        periods=provider.periods()
        cutoff=rv.get("visible_through")
        if cutoff:
            periods=[p for p in periods if p.start.strftime("%Y-%m")<=cutoff]
        if not periods:
            return [],"No complete monthly energy observations."
        origin=max(p.end for p in periods)
        points=selected.forecast(periods,origin,"MONTH")
        return [{"target_month":p.target.strftime("%Y-%m"),"month":p.target.strftime("%Y-%m"),
                 "horizon_months":p.horizon,"p50_kwh":p.p50,"p10_kwh":p.p10,"p90_kwh":p.p90} for p in points],"Shared selected forecast of measured monthly demand."
    except Exception as exc:
        return [],f"KU demand forecast unavailable: {type(exc).__name__}"


def _consecutive(ms: list[str]) -> bool:
    idx = [int(m[:4]) * 12 + int(m[5:7]) for m in ms]
    return all(b == a + 1 for a, b in zip(idx, idx[1:]))


def ku_recommendations(o: dict[str, Any]) -> list[dict[str, Any]]:
    out = []

    def add(sev, cat, title, reason, action):
        out.append({"severity": sev, "category": cat, "title": title, "reason": reason, "action": action})

    if o["settings"]["values"]["tariff_aed_per_kwh"] is None:
        add("INFO", "SETUP", "Tariff not set", "Electricity cost estimates are hidden until a tariff is entered.", "Enter the tariff (AED/kWh) in Settings.")
    for u in o["unusual_months"][-3:]:
        add("WARNING", "CONSUMPTION", f"Unusual month: {u['month']}",
            f"{u['kwh']:,.0f} kWh: {u['yoy_change_pct']:+.0f}% vs the same month last year, while earlier year-over-year changes were typically {u['usual_yoy_change_pct']:+.0f}% ({u['direction'].lower()}).",
            "Confirm the meter reading with Facilities and check for charger outages or new chargers.")
    if o["campus"] == "MAIN":
        add("INFO", "DATA", "Metered subset only", o["data_quality"]["coverage_note"] + " Energy from the unmetered chargers is not included.",
            "Ask Facilities to meter the newer chargers so total campus demand can be measured.")
    else:
        add("WARNING", "DATA", "Feeder scope unverified", o["data_quality"]["coverage_note"],
            "Ask Facilities to confirm which loads each feeder supplies.")
    add("INFO", "PLANNING", "Electrical limit unknown", "Feeder and transformer limits are not in the Facilities data, so capacity checks cannot include them.",
        "Request the electrical limits from Facilities before planning expansion.")
    lu = o["latest"].get("utilization")
    if lu is not None and lu >= 0.5:
        add("WARNING", "CAPACITY", "High average utilization",
            f"Metered chargers averaged {lu:.0%} of their available energy in {o['latest']['month']} — peaks are likely much higher.",
            "Review EV Growth & Infrastructure Outlook and charger availability.")
    order = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}
    return sorted(out, key=lambda a: order[a["severity"]])


def ku_outlook_context(db: Session, campus: str) -> dict[str, Any]:
    st = ku_settings(campus)
    ser = _ku_series(db, campus)
    cap = ku_capacity(campus, ser, st["values"]) if ser.months else None
    mb: dict[str, Any] = {"status": "UNAVAILABLE", "annual_kwh": None, "coverage_days": 0, "note": "No monthly energy imported."}
    if ser.months:
        last12 = list(zip(ser.months, ser.values))[-12:]
        days = sum(oa.month_days(m) for m, _ in last12)
        if len(last12) == 12 and _consecutive([m for m, _ in last12]):
            mb = {"status": "MEASURED", "annual_kwh": round(sum(v for _, v in last12), 1), "coverage_days": days,
                  "period": f"{last12[0][0]} – {last12[-1][0]}",
                  "note": f"Last 12 measured months ({last12[0][0]} – {last12[-1][0]}); {ser.scope_label}."}
        else:
            per_day = sum(v for _, v in last12) / days
            mb = {"status": "PROVISIONAL", "annual_kwh": round(per_day * 365, 1), "coverage_days": days,
                  "period": f"{last12[0][0]} – {last12[-1][0]}",
                  "note": f"Only {n_of(len(last12), 'measured month')}: annualised (kWh per day × 365). Seasonality not fully observed; {ser.scope_label}."}
    last_year = int(ser.months[-1][:4]) if ser.months else oa.now_utc().year
    return {"context": f"KU:{campus}", "label": KU_LABEL, "data_kind": "KU_MEASURED", "default_start_year": last_year,
            "measured_baseline": mb, "derived_profile": None,
            "profile_note": "KU data is monthly: no hourly profile can be derived. Capacity results need an explicitly hypothetical profile.",
            "settings": st["values"], "settings_labels": st["labels"], "emission_label": st["labels"]["emissions"],
            "capacity_defaults": None if cap is None else {
                "existing_kw": cap["listed_kw"], "existing_chargers": cap["covered_assets"], "availability": cap["availability"],
                "added_charger_kw": cap["most_common_kw"], "electrical_limit_kw": None, "base_load_kw": None, "max_additional_chargers": 10,
                "source": cap["basis"] + " — matches the measured series. Electrical limit UNKNOWN."}}


# ============================================================================ outlook helpers
def latest_outlook_summary(db: Session, context: str, ctx_fn: Callable[[], dict]) -> Optional[dict[str, Any]]:
    ps.ensure_tables(db.get_bind())
    items = [x for x in ps.list_scenarios(db, context) if not x["is_example"]]
    return _summ(items, ctx_fn)


def latest_outlook_summary_ku(campus: str, ctx_fn: Callable[[], dict]) -> Optional[dict[str, Any]]:
    with ps.ku_session() as s:
        items = [x for x in ps.list_scenarios(s, f"KU:{campus}") if not x["is_example"]]
    return _summ(items, ctx_fn)


def _summ(items, ctx_fn):
    if not items:
        return None
    sc = items[0]
    try:
        res = eo.evaluate(sc["payload"], ctx_fn())
    except eo.OutlookError as exc:
        return {"scenario_id": sc["scenario_id"], "name": sc["name"], "error": str(exc)}
    base = next(p for p in res["scenarios"] if p["key"] == "base")
    by = {p["key"]: {r["year"]: r.get("co2_t") for r in p["rows"]} for p in res["scenarios"]}
    co2_by_year = [{"year": r["year"], "low_t": by["low"].get(r["year"]), "base_t": by["base"].get(r["year"]), "high_t": by["high"].get(r["year"])}
                   for r in base["rows"]]
    return {"scenario_id": sc["scenario_id"], "name": sc["name"], "version": sc["version"], "decision": res["decision"]["action"],
            "co2_by_year": co2_by_year,
            "pressure_threshold_year": base["pressure_threshold_year"], "pressure_threshold": res["load"]["pressure_threshold"],
            "annual_kwh_end": base["annual_kwh_end"], "end_year": base["rows"][-1]["year"],
            "baseline_status": res["baseline"]["status"], "label": "Operator-declared scenario · conditional"}


def _outlook_routes(r: APIRouter, prefix: str, ctx_dep, session_dep, context_of):
    """Shared outlook endpoints. ctx_dep returns (context_dict); session_dep yields a planning-store session."""

    @r.get(prefix + "/context")
    def _ctx(ctx=Depends(ctx_dep)):
        return ctx

    @r.get(prefix + "/template")
    def _tpl(ctx=Depends(ctx_dep)):
        return {"scenario": eo.example_template(ctx), "label": "EXAMPLE ONLY — generic demonstration values, not any organisation's data."}

    @r.get(prefix + "/scenarios")
    def _list(ctx=Depends(ctx_dep), s=Depends(session_dep)):
        return {"context": ctx["context"], "scenarios": ps.list_scenarios(s, ctx["context"])}

    def _validated(body, ctx):
        try:
            eo.validate(body.get("scenario") or {}, ctx)
        except eo.OutlookError as exc:
            raise HTTPException(422, str(exc))
        return body["scenario"]

    @r.post(prefix + "/scenarios")
    def _create(body: dict = Body(...), ctx=Depends(ctx_dep), s=Depends(session_dep), user=Depends(context_of)):
        sc = _validated(body, ctx)
        return ps.save_scenario(s, ctx["context"], {**sc, "name": str(sc.get("name") or "Untitled scenario")[:160]}, user)

    @r.put(prefix + "/scenarios/{scenario_id}")
    def _update(scenario_id: str, body: dict = Body(...), ctx=Depends(ctx_dep), s=Depends(session_dep), user=Depends(context_of)):
        if ps.get_scenario(s, ctx["context"], scenario_id) is None:
            raise HTTPException(404, "Scenario not found.")
        sc = _validated(body, ctx)
        return ps.save_scenario(s, ctx["context"], {**sc, "name": str(sc.get("name") or "Untitled scenario")[:160]}, user, scenario_id)

    @r.delete(prefix + "/scenarios/{scenario_id}")
    def _delete(scenario_id: str, ctx=Depends(ctx_dep), s=Depends(session_dep), user=Depends(context_of)):
        if not ps.delete_scenario(s, ctx["context"], scenario_id, user):
            raise HTTPException(404, "Scenario not found.")
        return {"deleted": scenario_id}

    @r.post(prefix + "/evaluate")
    def _evaluate(body: dict = Body(...), ctx=Depends(ctx_dep)):
        try:
            return eo.evaluate(body.get("scenario") or {}, ctx)
        except eo.OutlookError as exc:
            raise HTTPException(422, str(exc))

    @r.get(prefix + "/scenarios/{scenario_id}/evaluation")
    def _eval_saved(scenario_id: str, ctx=Depends(ctx_dep), s=Depends(session_dep)):
        sc = ps.get_scenario(s, ctx["context"], scenario_id)
        if sc is None:
            raise HTTPException(404, "Scenario not found.")
        try:
            res = eo.evaluate(sc["payload"], ctx)
        except eo.OutlookError as exc:
            raise HTTPException(422, str(exc))
        res["scenario_ref"] = {"scenario_id": sc["scenario_id"], "version": sc["version"], "name": sc["name"], "is_example": sc["is_example"]}
        return res

    @r.post(prefix + "/scenarios/{scenario_id}/record")
    def _record(scenario_id: str, ctx=Depends(ctx_dep), s=Depends(session_dep), user=Depends(context_of)):
        sc = ps.get_scenario(s, ctx["context"], scenario_id)
        if sc is None:
            raise HTTPException(404, "Scenario not found.")
        res = eo.evaluate(sc["payload"], ctx)
        rid = ps.record_evaluation(s, ctx["context"], sc, res, user)
        return {"record_id": rid, "scenario_id": scenario_id, "version": sc["version"], "input_checksum": res["input_checksum"],
                "decision": res["decision"]["action"]}

    @r.get(prefix + "/scenarios/{scenario_id}/explanation")
    def _explain_saved(scenario_id: str, ctx=Depends(ctx_dep), s=Depends(session_dep)):
        """Why this decision? — derived only from the evaluated saved scenario."""
        sc = ps.get_scenario(s, ctx["context"], scenario_id)
        if sc is None:
            raise HTTPException(404, "Scenario not found.")
        try:
            res = eo.evaluate(sc["payload"], ctx)
        except eo.OutlookError as exc:
            raise HTTPException(422, str(exc))
        out = xai.outlook_decision_explanation(res, sc["name"])
        out["is_example"] = sc["is_example"]
        return out

    @r.get(prefix + "/records")
    def _records(ctx=Depends(ctx_dep), s=Depends(session_dep)):
        return {"records": ps.list_records(s, ctx["context"])}


# ============================================================================ explanations (v19.2)
def site_forecast_explanation(db: Session, horizon: int = 1, forecast_id: Optional[int] = None) -> dict[str, Any]:
    from app import forecast_history as fh
    from app import sim_site as ss
    from app.models import Team1SimulatorForecastDB
    if horizon not in (1, 6, 24):
        raise HTTPException(422, "horizon must be 1, 6 or 24")
    rows = ss.readings(db)
    if not rows:
        return {"available": False, "reason": "No simulated readings yet."}
    clock = ss._utc(rows[-1].timestamp_hour)
    if forecast_id is not None:
        f = db.get(Team1SimulatorForecastDB, forecast_id)
        if f is None or f.site_id != ss.SITE_ID or ss._utc(f.origin) > clock:
            raise HTTPException(404, "Forecast not found.")
        fc = ss._fc(f)
    else:
        batch = [b for b in ss.latest_batch(db, clock) if b["origin"] == ss._iso(clock)]
        fc = next((b for b in batch if b["horizon_hours"] == horizon), None)
        if fc is None:
            return {"available": False, "reason": "No forecast has been issued for the newest reading yet (the forecast may be updating or the service failed — see Alerts)."}
    origin = ss._utc(datetime.fromisoformat(fc["origin"]))
    target = ss._utc(datetime.fromisoformat(fc["target_hour_end"]))
    all_fc = ss.forecasts(db, since=target - timedelta(hours=1))
    near = [r for r in rows if ss._utc(r.timestamp_hour) >= origin - timedelta(hours=200)]
    hist = fh.build_history(near, all_fc, clock, "24h", fc["horizon_hours"], state=ss._state(db), control=ss.control(db))
    pairs = ss.matured_pairs(rows, ss.pairing_forecasts(db))   # shared by accuracy and the trust rule
    perf = ss.performance(db, pairs)
    tr = ss.trust(db, rows, pairs=pairs)
    importance = None
    if fc.get("model_run_id"):
        # Importance only reads the run's held-out window and the input hours before it (see xai.IMPORTANCE_LOOKBACK).
        trained = ss._utc(datetime.fromisoformat(fc["training_origin"])) if fc.get("training_origin") else None
        recs = [{"timestamp_hour": ss._iso(r.timestamp_hour), "energy_kwh": float(r.energy_kwh)} for r in rows
                if trained is None or ss._utc(r.timestamp_hour) >= trained - xai.IMPORTANCE_LOOKBACK]
        importance = xai.model_importance(recs, fc["model_run_id"], int(fc["horizon_hours"]))
        contributions = xai.model_contributions(recs, fc["model_run_id"], int(fc["horizon_hours"]), fc["origin"], fc["p50_kwh"])
    else:
        contributions = None
    out = xai.site_forecast_explanation(forecast=fc, readings=near,
                                        forecasts=all_fc, clock=clock, perf=perf, trust=tr, freshness=hist["freshness"],
                                        importance=importance, history_start=ss._iso(rows[0].timestamp_hour),
                                        contributions=contributions)
    out["available"] = True
    out["is_latest"] = forecast_id is None or origin == clock
    return out


def site_decision_explanation(db: Session) -> dict[str, Any]:
    from app import sim_site as ss
    try:
        short = xai.awareness_decision_explanation(ss.recommendation(db))
    except HTTPException as exc:
        short = {"kind": "DECISION", "decision_type": "SHORT_TERM_TARGET_HOURS", "action": "ABSTAIN", "action_label": "ABSTAIN",
                 "plain_summary": [str(exc.detail)], "available": False}
    return {"context": "SITE", "label": SITE_LABEL, "short_term": short, "outlook": _outlook_explanation(db, SITE_CONTEXT, lambda: site_outlook_context(db))}


def ku_decision_explanation(db: Session, campus: str) -> dict[str, Any]:
    with ps.ku_session() as s:
        items = [x for x in ps.list_scenarios(s, f"KU:{campus}") if not x["is_example"]]
    return {"context": "KU", "campus": campus, "label": KU_LABEL, "short_term": None,
            "short_term_note": "KU has monthly data only: there is no hourly short-term status. The campus decision card (Home) explains the KU planning status.",
            "outlook": _explain_first(items, lambda: ku_outlook_context(db, campus))}


def _outlook_explanation(db: Session, context: str, ctx_fn) -> dict[str, Any]:
    ps.ensure_tables(db.get_bind())
    return _explain_first([x for x in ps.list_scenarios(db, context) if not x["is_example"]], ctx_fn)


def _explain_first(items, ctx_fn) -> dict[str, Any]:
    if not items:
        return {"available": False, "reason": "No saved EV growth scenario yet. Create one in Insights → EV growth outlook to get a planning decision."}
    sc = items[0]
    try:
        res = eo.evaluate(sc["payload"], ctx_fn())
    except eo.OutlookError as exc:
        return {"available": False, "reason": f"The saved scenario '{sc['name']}' cannot be evaluated: {exc}"}
    out = xai.outlook_decision_explanation(res, sc["name"])
    out["available"] = True
    out["scenario_id"] = sc["scenario_id"]
    return out


# ============================================================================ routers
def build_operations_routers(get_db: Callable[..., Any]) -> list[APIRouter]:
    site = APIRouter(prefix="/api/v1/site", tags=["Virtual site — operations & outlook"])
    ku = APIRouter(prefix="/api/v1/ku", tags=["KU — operations & outlook"])

    def site_db(db=Depends(get_db)):
        if db.info.get("organization") != "OTHERCOMPANY":
            raise HTTPException(403, "The virtual charging site belongs to the External Research workspace.")
        ps.ensure_tables(db.get_bind())
        return db

    def ku_db(db=Depends(get_db)):
        if db.info.get("organization") != "KU":
            raise HTTPException(403, "The KU workspace is only available to the Khalifa University tenant.")
        return db

    def user_of(db=Depends(get_db)):
        return db.info.get("email")

    def campus_of(campus: str = Query("MAIN")) -> str:
        c = campus.upper()
        if c not in ("MAIN", "SAN"):
            raise HTTPException(400, "campus must be MAIN or SAN")
        return c

    # ---- virtual site
    @site.get("/operations")
    def _site_ops(db=Depends(site_db)):
        return site_operations(db)

    @site.get("/operator-settings")
    def _site_get_settings(db=Depends(site_db)):
        return site_settings(db)

    @site.put("/operator-settings")
    def _site_put_settings(body: dict = Body(...), db=Depends(site_db)):
        try:
            return ps.save_settings(db, SITE_CONTEXT, body.get("values") or body, db.info.get("email"))
        except ps.SettingsError as exc:
            raise HTTPException(422, str(exc))

    def site_ctx(db=Depends(site_db)):
        return site_outlook_context(db)

    def site_store(db=Depends(site_db)):
        return db

    _outlook_routes(site, "/outlook", site_ctx, site_store, user_of)

    @site.get("/explain/forecast")
    def _site_explain_forecast(horizon: int = Query(1), forecast_id: Optional[int] = Query(None), db=Depends(site_db)):
        """Why this forecast? — model, data, inputs, recent accuracy, change since the earlier forecast, evidence level."""
        return site_forecast_explanation(db, horizon, forecast_id)

    @site.get("/explain/decision")
    def _site_explain_decision(db=Depends(site_db)):
        """Why this decision? — short-term target-hour status and the saved EV growth outlook decision."""
        return site_decision_explanation(db)

    # ---- KU
    @ku.get("/operations")
    def _ku_ops(campus: str = Depends(campus_of), db=Depends(ku_db)):
        return ku_operations(db, campus)

    @ku.get("/explain/decision")
    def _ku_explain_decision(campus: str = Depends(campus_of), db=Depends(ku_db)):
        return ku_decision_explanation(db, campus)

    @ku.get("/operator-settings")
    def _ku_get_settings(campus: str = Depends(campus_of), _=Depends(ku_db)):
        return ku_settings(campus)

    @ku.put("/operator-settings")
    def _ku_put_settings(body: dict = Body(...), campus: str = Depends(campus_of), db=Depends(ku_db)):
        with ps.ku_session() as s:
            try:
                return ps.save_settings(s, f"KU:{campus}", body.get("values") or body, db.info.get("email"))
            except ps.SettingsError as exc:
                raise HTTPException(422, str(exc))

    def ku_ctx(campus: str = Depends(campus_of), db=Depends(ku_db)):
        return ku_outlook_context(db, campus)

    def ku_store(_=Depends(ku_db)):
        s = ps.ku_session()
        try:
            yield s
        finally:
            s.close()

    _outlook_routes(ku, "/outlook", ku_ctx, ku_store, user_of)
    return [site, ku]

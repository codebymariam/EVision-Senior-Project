"""v21.5 — Decision support at two connected levels.

1. Contextual recommendations inside each module (Activity, Insights, Forecasting, Infrastructure, Tariffs, Finance,
   Sustainability, Security) — ``recommendations(ws, module)``.
2. The Decisions hub — ``hub(ws)`` — every recommendation, prioritised, with its evidence, the charger-level view, the
   pricing trade-off, the investment decision (MONITOR / ABSTAIN safeguards), risks, and the decision history.

Both levels come from ONE function (``_all``), so a recommendation shown in Forecasting is the SAME object, with the SAME
identifier and evidence, in Decisions. Identifiers are stable: ``<module>.<rule>[.<charger>]``.

Rules
* A recommendation is produced only when its rule's evidence threshold is met — screens without evidence show none.
* Each states its basis (VIRTUAL OPERATIONS · HISTORICAL · CONFIGURATION · SECURITY), its evidence values and its uncertainty.
* Operational recommendations concern day-to-day operation. Investment is decided ONLY by the historical decision engine
  (``services.decision``), which says MONITOR or ABSTAIN unless recent, sufficient real evidence exists — never from virtual or
  what-if results. Nothing here can produce INVEST.
* Operator status (acknowledged / done / dismissed) is stored as insert-only rows in ``plat_recommendation_status``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np
from sqlalchemy import and_, func, select

from app.platform import config_store as C
from app.platform import operations as OPS
from app.platform import store
from app.platform import tariffs as T
from app.platform.models import PlatDecision, PlatOpsForecast, PlatOpsSession, PlatRecommendationStatus
from app.platform.workspaces import WORKSPACES
from app.wording import by_n, n_of

MODULES = ("activity", "insights", "forecasting", "infrastructure", "tariffs", "finance", "sustainability", "security")
PRIORITY = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
STATUSES = ("OPEN", "ACKNOWLEDGED", "DONE", "DISMISSED")
MODULE_TITLES = {"activity": "Activity", "insights": "Insights", "forecasting": "Forecasting", "infrastructure": "Infrastructure",
                 "tariffs": "Tariffs", "finance": "Finance", "sustainability": "Sustainability", "security": "Security Center",
                 "decisions": "Decisions"}
SAFEGUARDS = [
    "INVEST is never produced from virtual operations, what-if scenarios or security tests.",
    "ABSTAIN when the evidence is too old, too short or incomplete for the decision; MONITOR when it is adequate but does not "
    "justify a change.",
    "Unknown charger ratings and site electrical capacity are never assumed in a recommendation.",
    "Each recommendation names its evidence and its uncertainty; when the evidence threshold is not met, nothing is shown.",
]


def _r(v, nd=2):
    return None if v is None else round(float(v), nd)


def _rec(rid: str, module: str, priority: str, title: str, why: str, action: str, evidence: list[str], basis: str,
         uncertainty: str, links: Optional[list[str]] = None, scope: str = "SITE", kind: str = "OPERATIONAL",
         metrics: Optional[dict] = None) -> dict[str, Any]:
    mods = [module] + [m for m in (links or []) if m != module]
    return {"id": rid, "module": module, "module_title": MODULE_TITLES[module], "priority": priority, "kind": kind,
            "title": title, "why": why, "action": action, "evidence": evidence, "basis": basis, "uncertainty": uncertainty,
            "scope": scope, "metrics": metrics or {},
            "links": [{"module": m, "title": MODULE_TITLES[m]} for m in mods]}


def _money(ws: str, v: Optional[float]) -> str:
    if v is None:
        return "—"
    return f"{T.currency_symbol(WORKSPACES[ws]['currency'])}{v:,.2f}"


def _open_security(ws: str) -> int:
    try:
        from app.security import store as sstore
        from app.security.models import SecAudit
        with sstore.session_scope() as db:
            return int(db.execute(select(func.count()).select_from(SecAudit).where(
                SecAudit.tenant == ws, SecAudit.is_test.is_(False), SecAudit.review_status == "OPEN",
                (SecAudit.status == "quarantined") | ((SecAudit.status == "failed") & (SecAudit.channel == "forecast_integrity")))).scalar() or 0)
    except Exception:  # noqa: BLE001 — security store unavailable: no security recommendation
        return 0


# ============================================================================ evidence snapshot (one read of every source)
def _snapshot(ws: str) -> dict[str, Any]:
    st = OPS.state(ws)
    clock = datetime.fromisoformat(st["clock"])
    gen = st["generation"]
    prof = OPS.profile(ws)
    occ24 = OPS._occupancy(ws, gen, prof, clock - timedelta(hours=24), clock)
    ins = OPS.insights(ws)
    fc = OPS.forecast(ws)
    week = OPS._sessions(ws, gen, and_(PlatOpsSession.status == "COMPLETED", PlatOpsSession.completed_at > clock - timedelta(days=7)))
    fin = OPS.finance(ws, "week")
    tariff = C.active_tariff(ws)
    cm = C.cost_model(ws)
    settings = C.get_settings(ws)["values"]
    return {"st": st, "clock": clock, "gen": gen, "prof": prof, "occ24": occ24, "ins": ins, "fc": fc, "week": week, "fin": fin,
            "tariff": tariff, "cost": cm, "settings": settings, "currency": WORKSPACES[ws]["currency"]}


# ============================================================================ rules per module
def _activity(ws: str, x: dict) -> list[dict]:
    out = []
    ap = x["ins"]["arrival_pressure"]
    if ap["not_served_last_24h"]:
        share = ap["unserved_share"] or 0
        out.append(_rec("activity.unserved", "activity", "HIGH" if share >= 0.05 else "MEDIUM",
                        f"{n_of(ap['not_served_last_24h'], 'arrival')} found every charger busy",
                        f"{share:.1%} of the {ap['arrivals_last_24h']} arrivals in the last 24 virtual hours could not start "
                        "charging. Drivers who cannot charge may not come back.",
                        "Check the busiest hours in Insights, guide drivers to free posts at those times, and test an extra post "
                        "with Infrastructure › Expansion planning (what-if) before any real change.",
                        [f"Arrivals (24 h): {ap['arrivals_last_24h']}", f"Not served (24 h): {ap['not_served_last_24h']}",
                         f"Unserved share: {share:.1%}"],
                        "VIRTUAL OPERATIONS",
                        "Virtual arrivals follow recorded patterns; the model counts lost arrivals but does not model queues or "
                        "waiting time.", ["insights", "infrastructure"], kind="CAPACITY",
                        metrics={"not_served": ap["not_served_last_24h"], "unserved_share": share}))
    return out


def _infrastructure(ws: str, x: dict) -> list[dict]:
    out = []
    occ = x["occ24"]
    if not occ:
        return out
    vals = list(occ.values())
    mean = float(np.mean(vals))
    hi, lo = max(occ, key=occ.get), min(occ, key=occ.get)
    if occ[hi] >= 0.6 and occ[hi] >= 1.5 * max(mean, 1e-9) and occ[lo] <= 0.5 * mean:
        out.append(_rec(f"infrastructure.rebalance.{hi}", "infrastructure", "MEDIUM",
                        f"Balance use between charger {hi} and charger {lo}",
                        f"Charger {hi} was occupied {occ[hi]:.0%} of the last 24 virtual hours while charger {lo} was occupied "
                        f"{occ[lo]:.0%} (site mean {mean:.0%}). Uneven use wears one charger and makes drivers wait at it.",
                        f"Use signage or the app to direct drivers from {hi} to {lo}; check that {lo} has no access or "
                        "reliability problem that keeps drivers away.",
                        [f"Occupancy {hi}: {occ[hi]:.0%}", f"Occupancy {lo}: {occ[lo]:.0%}", f"Site mean: {mean:.0%}"],
                        "VIRTUAL OPERATIONS", "One virtual day; confirm the pattern over several days before acting.",
                        ["activity", "insights"], scope=hi, metrics={"busiest": hi, "least_used": lo}))
    if mean >= 0.8:
        out.append(_rec("infrastructure.saturation", "infrastructure", "HIGH",
                        "Chargers are almost always occupied",
                        f"Mean occupancy over the last 24 virtual hours is {mean:.0%}. Little spare capacity remains for peaks.",
                        "Run an Infrastructure what-if with one or two extra posts and compare unserved arrivals; collect real "
                        "occupancy data before any investment (Decisions keeps investment at MONITOR / ABSTAIN).",
                        [f"Mean occupancy (24 h): {mean:.0%}", f"Chargers: {len(vals)}"], "VIRTUAL OPERATIONS",
                        "Virtual demand reproduces recorded patterns; real current demand is unknown.", ["decisions"], kind="CAPACITY"))
    share0 = x["prof"].historical_abnormal_share
    if share0 is not None:
        for cid in x["prof"].charger_ids:
            rs = [r for r in x["week"] if r["charger_id"] == cid]
            if len(rs) < 8:
                continue
            sh = sum(1 for r in rs if r["ended_abnormally"]) / len(rs)
            if sh >= max(2 * share0, share0 + 0.15):
                causes: dict[str, int] = {}
                for r in rs:
                    if r["ended_abnormally"]:
                        causes[r["end_cause"] or "unspecified"] = causes.get(r["end_cause"] or "unspecified", 0) + 1
                top = max(causes, key=causes.get)
                out.append(_rec(f"infrastructure.inspect.{cid}", "infrastructure", "MEDIUM",
                                f"Inspect charger {cid}: many sessions ended abnormally",
                                f"{sh:.0%} of its {len(rs)} sessions in the last 7 virtual days ended abnormally (site history "
                                f"{share0:.0%}); most often \"{top}\".",
                                f"Check charger {cid} and its connectors; compare with its recorded history in Infrastructure › "
                                "charger detail.",
                                [f"Charger {cid}, last 7 virtual days: {sh:.0%} of {len(rs)} sessions ended abnormally",
                                 f"Recorded site share: {share0:.0%}",
                                 f"Most frequent cause: {top} ({causes[top]})"],
                                "VIRTUAL OPERATIONS",
                                "End causes are copied from recorded sessions of this post; they are not live fault signals.",
                                ["activity"], scope=cid, kind="MAINTENANCE"))
    return out


def _forecasting(ws: str, x: dict) -> list[dict]:
    out = []
    fc = x["fc"]
    f24 = [f for f in fc["forecasts"] if f["horizon"] in (6, 24)]
    hist = [h["value"] or 0 for h in fc["history"][-24:]]
    if f24 and hist and np.mean(hist) > 0:
        peak = max(f24, key=lambda f: f["p50"] or 0)
        ratio = (peak["p50"] or 0) / float(np.mean(hist))
        if ratio >= 1.3:
            t = datetime.fromisoformat(peak["target"])
            out.append(_rec("forecasting.peak_ahead", "forecasting", "MEDIUM",
                            f"Busy period expected around {t:%a %H:00}",
                            f"The +{peak['horizon']} h forecast is {peak['p50']:,.0f} kWh (P10–P90 {peak['p10']:,.0f}–"
                            f"{peak['p90']:,.0f}), {ratio:.1f}× the average of the last 24 virtual hours.",
                            "Make sure every charger is available before then (no maintenance), and expect more drivers.",
                            [f"Forecast P50 +{peak['horizon']} h: {peak['p50']:,.1f} kWh",
                             f"Last 24 h average: {np.mean(hist):,.1f} kWh per hour",
                             f"Level ratio: {fc.get('level_ratio') or 1:.2f}"],
                            "VIRTUAL OPERATIONS", "Forecast of the virtual site; see the P10–P90 range and the scored accuracy.",
                            ["activity"], kind="DEMAND", metrics={"target": peak["target"], "p50": peak["p50"]}))
    ev = [e for e in fc["evaluation"] if e["horizon"] == 1]
    if ev and ev[0]["origins"] >= 12 and (ev[0]["p10_p90_coverage"] or 0) < 0.6:
        out.append(_rec("forecasting.coverage_low", "forecasting", "LOW",
                        "Treat the next-hour forecast range with caution",
                        f"Only {ev[0]['p10_p90_coverage']:.0%} of {ev[0]['origins']} scored hours fell inside P10–P90 "
                        f"(target 80 %). WAPE {ev[0]['wape'] or 0:.0%}.",
                        "Use the P90 value for planning, and compare with the recorded backtest under Recorded forecasts.",
                        [f"Coverage: {ev[0]['p10_p90_coverage']:.0%}", f"Scored hours: {ev[0]['origins']}",
                         f"MAE: {ev[0]['mae']} kWh"], "VIRTUAL OPERATIONS",
                        "Scored against virtual outcomes, not real measurements.", kind="DEMAND"))
    return out


def _insights(ws: str, x: dict) -> list[dict]:
    out = []
    a = x["ins"]["arrivals_by_hour_last_24h"]
    act, exp = sum(a["actual"]), sum(a["expected"])
    if exp >= 10 and abs(act / exp - 1) >= 0.3:
        up = act > exp
        out.append(_rec("insights.demand_shift", "insights", "MEDIUM" if up else "LOW",
                        f"Arrivals {act / exp - 1:+.0%} versus the usual pattern",
                        f"{act} arrivals in the last 24 virtual hours against about {exp:,.0f} expected for these hours.",
                        "Check whether the change continues before changing schedules or prices; Forecasting already "
                        "adjusts its level to recent demand.",
                        [f"Arrivals (24 h): {act}", f"Expected: {exp:,.1f}"], "VIRTUAL OPERATIONS",
                        "Day-to-day variation is normal; one day is weak evidence.", ["forecasting"], kind="DEMAND"))
    return out


def _tariffs(ws: str, x: dict) -> list[dict]:
    out = []
    t, cm = x["tariff"], x["cost"]
    if t is not None and C._is_reference(ws, t):
        out.append(_rec("tariffs.confirm_adopted", "tariffs", "MEDIUM",
                        "Confirm the customer prices — the imported schedule is an adopted scenario",
                        "Customer prices are the seven imported time-of-use rates. The dataset does not show the prices drivers "
                        "were actually charged per kWh, so this is a working assumption.",
                        "Edit the rates in Tariffs if the operator's real prices differ, and save them as a new version.",
                        ["Active tariff: " + t["description"], "Source: Time-of-use_Price.csv (reference)"],
                        "CONFIGURATION", "Until confirmed, customer revenue figures are scenario values.", ["finance"],
                        kind="PRICING"))
    if t is not None and t["mode"] != "FREE" and cm["tariff"] is not None:
        # periods where the customer energy price is below the electricity cost price (same clock, virtual today)
        day = x["clock"].date()
        fee = float(t["definition"].get("service_fee_per_kwh") or 0)
        below, equal = [], []
        for h in range(24):
            at = datetime.combine(day, datetime.min.time()) + timedelta(hours=h, minutes=30)
            p = T.price_at(t, at) + fee
            c = T.price_at(cm["tariff"], at) if cm["flat"] is None else cm["flat"]
            if p + 1e-9 < c:
                below.append(h)
            elif abs(p - c) <= 1e-9:
                equal.append(h)
        if below:
            out.append(_rec("tariffs.below_cost_hours", "tariffs", "HIGH",
                            f"Customer price is below the electricity cost in {n_of(len(below), 'hour')} of the day",
                            "In these hours each kWh sold costs more to buy than it earns: "
                            + ", ".join(f"{h:02d}:00" for h in below[:8]) + ("…" if len(below) > 8 else "") + ".",
                            "Raise the rate of those periods in Tariffs (or add a service fee), then compare with the reference.",
                            [f"Hours below cost: {len(below)}", f"Electricity cost basis: {cm['basis']}"],
                            "CONFIGURATION", "Uses the configured electricity cost; verify it against the real supply contract.",
                            ["finance"], kind="PRICING"))
        elif len(equal) == 24:
            out.append(_rec("tariffs.no_margin", "tariffs", "LOW",
                            "Prices only cover the electricity cost",
                            "Customer prices equal the electricity cost in every hour, so charging earns no margin for "
                            "maintenance, payment fees or the chargers themselves.",
                            "If the site should recover its costs, add a service fee per kWh in Tariffs and compare the effect.",
                            ["Customer price = electricity cost in 24 of 24 hours"], "CONFIGURATION",
                            "Other operating costs are not in the data.", ["finance"], kind="PRICING"))
    return out


def _finance(ws: str, x: dict) -> list[dict]:
    out = []
    s, cm = x["fin"]["summary"], x["cost"]
    if cm["tariff"] is None:
        out.append(_rec("finance.cost_missing", "finance", "LOW", "Set the electricity purchasing cost",
                        "Without it, Finance cannot show the cost of the energy delivered or the net operating contribution.",
                        "Enter a flat cost or a time-of-day schedule in Finance › Electricity cost, with its source.",
                        ["Electricity cost: not configured"], "CONFIGURATION", "—", kind="FINANCIAL"))
    elif s["net_operating_contribution"] is not None and s["net_operating_contribution"] < 0 and (s["charging_revenue"] or 0) > 0:
        out.append(_rec("finance.negative_contribution", "finance", "HIGH",
                        "Charging earned less than its electricity cost over 7 virtual days",
                        f"Revenue {_money(ws, s['charging_revenue'])} against electricity cost {_money(ws, s['electricity_cost'])}.",
                        "Review the periods priced below cost in Tariffs.",
                        [f"Revenue (7 d): {_money(ws, s['charging_revenue'])}", f"Electricity cost (7 d): {_money(ws, s['electricity_cost'])}",
                         f"Net: {_money(ws, s['net_operating_contribution'])}"], "VIRTUAL OPERATIONS",
                        f"Cost basis: {cm['basis']}; not verified spending.", ["tariffs"], kind="FINANCIAL"))
    t = x["tariff"]
    if t is not None and t["mode"] == "FREE" and s["electricity_cost"]:
        out.append(_rec("finance.free_charging_cost", "finance", "LOW",
                        "Free charging has an electricity cost",
                        f"Customers paid nothing; the electricity for the last 7 virtual days cost about {_money(ws, s['electricity_cost'])}.",
                        "Keep it visible in budgeting; if a fee is ever considered, preview it in Tariffs first.",
                        [f"Energy (7 d): {s['energy_kwh']:,.0f} kWh", f"Electricity cost (7 d): {_money(ws, s['electricity_cost'])}"],
                        "VIRTUAL OPERATIONS", f"Cost basis: {cm['basis']}.", ["tariffs"], kind="FINANCIAL"))
    return out


def _sustainability(ws: str, x: dict) -> list[dict]:
    v = x["settings"]
    if v.get("emission_factor_kg_per_kwh") is None:
        return [_rec("sustainability.set_factor", "sustainability", "LOW", "Enter a grid emission factor",
                     "No emission factor is configured for this workspace, so the CO₂e of the energy delivered cannot be shown.",
                     "Enter the location-based factor of the grid that supplies the site (kg CO₂e per kWh) with its source "
                     "in Sustainability.", ["Emission factor: not configured"], "CONFIGURATION",
                     "Research data have no site location, so no default factor is assumed.", kind="SUSTAINABILITY")]
    if v.get("emission_factor_class") != "OPERATOR_ENTERED":
        # The source text may already name the year and end in a sentence, so it is quoted as given, not wrapped.
        src = str(v.get("emission_factor_source") or "not recorded").strip()
        year = v.get("emission_factor_year")
        return [_rec("sustainability.confirm_factor", "sustainability", "LOW",
                     "Confirm the grid emission factor",
                     f"CO₂e uses the default factor {v.get('emission_factor_kg_per_kwh')} kg CO₂e/kWh"
                     f"{f' (reference year {year})' if year else ''}. Source: {src}{'' if src.endswith('.') else '.'}",
                     "If the site has a supplier-specific or newer factor, enter it in Sustainability with its source.",
                     [f"Factor: {v.get('emission_factor_kg_per_kwh')} kg CO₂e/kWh", f"Class: {v.get('emission_factor_class')}"],
                     "CONFIGURATION", "A location-based grid average; not the site's own measured emissions.",
                     kind="SUSTAINABILITY")]
    return []


def _security(ws: str, x: dict) -> list[dict]:
    n = _open_security(ws)
    if not n:
        return []
    return [_rec("security.open_incidents", "security", "HIGH" if n >= 5 else "MEDIUM",
                 f"{n_of(n, 'security investigation')} {by_n(n, 'is', 'are')} open",
                 "Readings were rejected or a forecast-integrity check failed and nobody has reviewed them yet.",
                 "Open Security Center › Incidents, review the evidence and record a verdict.",
                 [f"Open investigations: {n}"], "SECURITY",
                 "Statistical flags are not confirmed attacks until reviewed.", kind="SECURITY")]


RULES = {"activity": _activity, "insights": _insights, "forecasting": _forecasting, "infrastructure": _infrastructure,
         "tariffs": _tariffs, "finance": _finance, "sustainability": _sustainability, "security": _security}


# ============================================================================ status
def _statuses(ws: str) -> dict[str, dict]:
    with store.platform() as s:
        rows = s.execute(select(PlatRecommendationStatus).where(PlatRecommendationStatus.workspace == ws)
                         .order_by(PlatRecommendationStatus.id)).scalars().all()
        out = {}
        for r in rows:
            out[r.rec_id] = {"status": r.status, "note": r.note, "at": r.created_at.isoformat() if r.created_at else None}
        return out


def set_status(ws: str, rec_id: str, status: str, note: Optional[str], by: str) -> dict[str, Any]:
    status = (status or "").upper()
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if not rec_id or len(rec_id) > 120 or rec_id.split(".")[0] not in MODULES + ("decisions",):
        raise ValueError("unknown recommendation identifier")
    current = {r["id"]: r for r in _all(ws)}
    if rec_id not in current:
        raise LookupError("This recommendation is not active now (its evidence threshold is no longer met).")
    with store.platform() as s:
        s.add(PlatRecommendationStatus(workspace=ws, rec_id=rec_id, status=status, note=(note or "")[:500] or None,
                                       title=current[rec_id]["title"][:200], created_by=by))
    from app.platform import changes
    changes.log(ws, "RECOMMENDATION_STATUS", f"Recommendation \"{current[rec_id]['title']}\" marked {status.lower()}.", {"rec_id": rec_id})
    return {**current[rec_id], **{"status": status}}


# ============================================================================ public
def _all(ws: str, x: Optional[dict] = None) -> list[dict]:
    x = x or _snapshot(ws)
    recs = []
    for m in MODULES:
        recs += RULES[m](ws, x)
    st = _statuses(ws)
    for r in recs:
        s = st.get(r["id"])
        r["status"] = s["status"] if s else "OPEN"
        r["status_at"] = s["at"] if s else None
        r["status_note"] = s["note"] if s else None
    recs.sort(key=lambda r: (r["status"] in ("DONE", "DISMISSED"), PRIORITY[r["priority"]], r["module"]))
    return recs


def recommendations(ws: str, module: Optional[str] = None) -> dict[str, Any]:
    if module is not None and module not in MODULES + ("home",):
        raise ValueError(f"module must be one of {', '.join(MODULES + ('home',))}")
    recs = _all(ws)
    if module == "home":
        recs = [r for r in recs if r["status"] not in ("DONE", "DISMISSED")][:3]
    elif module:
        recs = [r for r in recs if r["module"] == module or module in [l["module"] for l in r["links"]]]
    return {"workspace": ws, "module": module, "recommendations": recs,
            "note": ("Shown only when the evidence threshold is met. Open Decisions for the full analysis of any item."),
            "safeguards": SAFEGUARDS}


def _charger_table(ws: str, x: dict) -> list[dict]:
    rows = []
    rev_by = {c["charger_id"]: c for c in x["fin"]["by_charger"]}
    for cid in x["prof"].charger_ids:
        rs = [r for r in x["week"] if r["charger_id"] == cid]
        ab = sum(1 for r in rs if r["ended_abnormally"])
        occ = x["occ24"].get(cid)
        role = ("High use" if occ is not None and occ >= 0.7 else "Under-used" if occ is not None and occ <= 0.15 else "Normal")
        # key names avoid digit+letter components ("24h", "7d") so every JSON decoder maps them identically
        rows.append({"charger_id": cid, "occupancy_day": occ, "sessions_week": len(rs),
                     "energy_kwh_week": _r(sum((r["energy_kwh"] or 0) for r in rs), 1),
                     "revenue_week": (rev_by.get(cid) or {}).get("revenue"),
                     "abnormal_share_week": _r(ab / len(rs), 3) if rs else None, "role": role})
    return rows


def _tradeoffs(ws: str, x: dict) -> list[dict]:
    """Pricing trade-off on the SAME completed virtual sessions (7 virtual days): active tariff vs the imported reference vs
    free, each against the configured electricity cost. Scenario arithmetic only — no demand response is assumed."""
    rows = x["week"]
    if not rows:
        return []
    cm = x["cost"]
    cost = sum((OPS._cost_of(cm, r["start_at"], r["end_at"], r["energy_kwh"] or 0) or 0) for r in rows) if cm["tariff"] else None
    options = []
    t = x["tariff"]
    if t is not None:
        options.append(("Active tariff", t))
    ref = C.reference_info(ws)
    if ref and not (t and C._is_reference(ws, t)):
        options.append(("Imported reference schedule", {"mode": "IMPORTED_TOU", "currency": "CNY",
                                                        "definition": T.normalize("IMPORTED_TOU", {}, "CNY", C.tou_reference(ws))}))
    if not (t and t["mode"] == "FREE"):
        options.append(("Free charging", {"mode": "FREE", "currency": x["currency"], "definition": {"price_per_kwh": 0.0}}))
    out = []
    energy = sum((r["energy_kwh"] or 0) for r in rows)
    for name, tar in options:
        rev = sum(T.session_charge(tar, r["start_at"], r["end_at"], r["energy_kwh"] or 0)[0] for r in rows)
        out.append({"option": name, "revenue": _r(rev), "electricity_cost": _r(cost), "net": _r(rev - cost) if cost is not None else None,
                    "revenue_per_kwh": _r(rev / energy, 3) if energy else None, "sessions": len(rows), "energy_kwh": _r(energy, 1)})
    return out


def hub(ws: str) -> dict[str, Any]:
    from app.platform import services as S
    x = _snapshot(ws)
    recs = _all(ws, x)
    invest = S.decision(ws, "historical")
    ops_dec = OPS.decision(ws)
    with store.platform() as s:
        dec_rows = s.execute(select(PlatDecision).where(PlatDecision.workspace == ws).order_by(PlatDecision.id.desc()).limit(20)).scalars().all()
        st_rows = s.execute(select(PlatRecommendationStatus).where(PlatRecommendationStatus.workspace == ws)
                            .order_by(PlatRecommendationStatus.id.desc()).limit(30)).scalars().all()
        history = ([{"at": d.at.isoformat() if d.at else None, "kind": "INVESTMENT DECISION", "title": f"{d.action} — {d.title}"}
                    for d in dec_rows] +
                   [{"at": r.created_at.isoformat() if r.created_at else None, "kind": f"RECOMMENDATION {r.status}",
                     "title": r.title or r.rec_id, "rec_id": r.rec_id, "note": r.note} for r in st_rows])
    history.sort(key=lambda h: h["at"] or "", reverse=True)
    counts = {p: sum(1 for r in recs if r["priority"] == p and r["status"] not in ("DONE", "DISMISSED")) for p in PRIORITY}
    risks = [
        "Virtual operations reproduce recorded patterns; they are not live measurements of today's demand.",
        "Forecast ranges (P10–P90) describe the virtual site; their scored accuracy is shown in Forecasting.",
        "Charger ratings and site electrical capacity are " + ("listed for KU's metered chargers only" if ws == "KU" else
                                                               "a stated research configuration" if ws == "OTHERCOMPANY" else
                                                               "not in the data") + "; power-based capacity is never assumed.",
        "Electricity cost: " + x["cost"]["basis"].lower() + " — " + x["cost"]["note"],
    ]
    return {"workspace": ws, "as_of_label": f"Virtual time {x['clock']:%d %b %Y %H:%M}", "currency": x["currency"],
            "currency_symbol": T.currency_symbol(x["currency"]),
            "counts": counts, "recommendations": recs,
            "investment": invest, "operations": {"action": ops_dec["action"], "title": ops_dec["title"], "what": ops_dec["what"]},
            "chargers": _charger_table(ws, x), "tradeoffs": _tradeoffs(ws, x),
            "tradeoff_note": ("Same completed virtual sessions of the last 7 virtual days priced under each option. Demand is held "
                              "fixed — how drivers would react to a price change is not modelled."
                              # A net of exactly zero is by construction when the price and the cost are the same schedule;
                              # say so, so it is not read as a coincidence or an error.
                              + (" The active tariff is the imported time-of-use schedule, which is also the electricity-cost "
                                 "estimate, so it recovers that cost exactly and its net is zero."
                                 if x["cost"]["mode"] == "SOURCE_TOU" and C._is_reference(ws, x["tariff"]) else "")),
            "risks": risks, "history": history[:40], "safeguards": SAFEGUARDS}

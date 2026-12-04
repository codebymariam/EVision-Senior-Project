"""Mall Use Case (Simulated): infrastructure expansion scenarios by re-running the SAME session simulator.

For each candidate (charger mix × shared site power limit) and each demand-growth multiplier, the deterministic arrival
stream of the last WINDOW_DAYS days is replayed through the session simulator (identical seeds → identical drivers, so
the comparison isolates the infrastructure). Outputs: served energy, lost demand, utilization, curtailment, revenue,
electricity cost and gross margin; annualised and compared with illustrative capital and O&M assumptions.

Decision (declared rule, always CONDITIONAL, never an engineering or investment approval):
  ABSTAIN               cost assumptions missing, or fewer than WINDOW_DAYS days of simulated data
  EXPAND · CONDITIONAL  current lost demand ≥ threshold AND the best candidate's incremental net benefit is positive at
                        baseline demand AND at +25 % demand
  MONITOR               otherwise (with the trigger that would change it)
All inputs and outputs are SIMULATED / illustrative.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.mall import config as cfg
from app.mall.engine import STEPS_PER_HOUR, EngineParams, MallEngine, Prices

WINDOW_DAYS = 14
WARMUP_DAYS = 1
GROWTH = (1.0, 1.25, 1.5)

CANDIDATES = (
    {"key": "C0", "label": "Current: 4 AC + 2 DC · 150 kW", "add_ac": 0, "add_dc": 0, "limit_add_kw": 0},
    {"key": "C1", "label": "+2 AC (8 chargers) · 150 kW", "add_ac": 2, "add_dc": 0, "limit_add_kw": 0},
    {"key": "C2", "label": "+2 AC (8 chargers) · 200 kW", "add_ac": 2, "add_dc": 0, "limit_add_kw": 50},
    {"key": "C3", "label": "+2 AC +2 DC (10 chargers) · 200 kW", "add_ac": 2, "add_dc": 2, "limit_add_kw": 50},
    {"key": "C4", "label": "+2 AC +2 DC (10 chargers) · 250 kW", "add_ac": 2, "add_dc": 2, "limit_add_kw": 100},
)

_CACHE: dict[str, Any] = {}


def _chargers(add_ac: int, add_dc: int) -> tuple:
    extra = [cfg.ChargerSpec(f"MALL-{7 + i:02d}", "AC", 22.0) for i in range(add_ac)]
    extra += [cfg.ChargerSpec(f"MALL-{7 + add_ac + i:02d}", "DC", 60.0) for i in range(add_dc)]
    return tuple(cfg.CHARGERS) + tuple(extra)


def simulate(candidate: dict[str, Any], growth: float, end: datetime, settings: dict[str, Any], seed: int = cfg.DEFAULT_SEED,
             days: int = WINDOW_DAYS) -> dict[str, Any]:
    """Replay days (+1 warm-up day) ending at `end` (an hour end) with the candidate infrastructure."""
    limit = float(settings["site_limit_kw"]) + candidate["limit_add_kw"]
    p = EngineParams(seed=seed, chargers=_chargers(candidate["add_ac"], candidate["add_dc"]), site_limit_kw=limit, demand_multiplier=growth)
    e = MallEngine(p)
    end_h = int(round((end - p.start).total_seconds() / 3600))
    start_h = max(0, end_h - (days + WARMUP_DAYS) * 24)
    e.state["step"] = start_h * STEPS_PER_HOUR
    prices = Prices.from_settings(settings)
    measure_from = end_h - days * 24
    agg = {"arrivals": 0, "sessions": 0, "unserved": 0, "unserved_kwh": 0.0, "energy_kwh": 0.0, "revenue": 0.0, "cost": 0.0,
           "binding_h": 0, "curtailed": 0.0, "peak": 0.0}
    for h in range(start_h, end_h):
        pk = e.advance_hour(prices)
        if h < measure_from:
            continue
        agg["arrivals"] += pk["site"]["arrivals"]
        agg["unserved"] += len(pk["unserved"])
        agg["unserved_kwh"] += sum(u["requested_kwh"] for u in pk["unserved"])
        agg["energy_kwh"] += pk["site"]["energy_kwh"]
        agg["binding_h"] += 1 if pk["site"]["limit_binding_minutes"] > 0 else 0
        agg["curtailed"] += pk["site"]["curtailed_kwh"]
        agg["peak"] = max(agg["peak"], pk["site"]["peak_kw"])
        for s in pk["sessions_ended"]:
            agg["sessions"] += 1
            agg["revenue"] += s["billed_aed"]
            agg["cost"] += s["purchase_cost_aed"]
    k = 365.0 / days
    n = len(p.chargers)
    nameplate = sum(c.rated_kw for c in p.chargers)
    return {"candidate": candidate["key"], "growth": growth, "chargers": n, "site_limit_kw": limit, "nameplate_kw": nameplate,
            "arrivals": agg["arrivals"], "sessions": agg["sessions"], "lost_drivers": agg["unserved"],
            "lost_share": round(agg["unserved"] / agg["arrivals"], 4) if agg["arrivals"] else None,
            "lost_kwh_requested": round(agg["unserved_kwh"], 1), "energy_kwh": round(agg["energy_kwh"], 1),
            "energy_utilization": round(agg["energy_kwh"] / (min(nameplate, limit) * days * 24), 4),
            "hours_limit_binding": agg["binding_h"], "curtailed_kwh": round(agg["curtailed"], 1), "peak_kw": round(agg["peak"], 1),
            "revenue_aed": round(agg["revenue"], 0), "electricity_cost_aed": round(agg["cost"], 0),
            "gross_margin_aed": round(agg["revenue"] - agg["cost"], 0),
            "annual": {"energy_kwh": round(agg["energy_kwh"] * k, 0), "revenue_aed": round(agg["revenue"] * k, 0),
                       "electricity_cost_aed": round(agg["cost"] * k, 0), "gross_margin_aed": round((agg["revenue"] - agg["cost"]) * k, 0),
                       "lost_kwh_requested": round(agg["unserved_kwh"] * k, 0)}}


def crf(r: float, years: int) -> float:
    return 1.0 / years if r <= 0 else r * (1 + r) ** years / ((1 + r) ** years - 1)


def annual_cost(candidate: dict[str, Any], s: dict[str, Any]) -> Optional[dict[str, Any]]:
    keys = ("capex_ac_charger_aed", "capex_dc_charger_aed", "grid_upgrade_aed_per_kw")
    if any(s.get(k) is None for k in keys):
        return None
    capex = candidate["add_ac"] * s["capex_ac_charger_aed"] + candidate["add_dc"] * s["capex_dc_charger_aed"] + candidate["limit_add_kw"] * s["grid_upgrade_aed_per_kw"]
    annuity = capex * crf(s["discount_rate"], s["asset_life_years"])
    om = capex * s["om_pct_of_capex_per_year"]
    return {"capex_aed": round(capex, 0), "annualised_capex_aed": round(annuity, 0), "om_aed_per_year": round(om, 0),
            "total_aed_per_year": round(annuity + om, 0)}


def evaluate(settings: dict[str, Any], clock: datetime, history_hours: int, seed: int = cfg.DEFAULT_SEED) -> dict[str, Any]:
    if history_hours < (WINDOW_DAYS + WARMUP_DAYS) * 24:
        return {"available": False, "decision": {"action": "ABSTAIN", "summary": f"Needs at least {WINDOW_DAYS + WARMUP_DAYS} days of simulated data."}}
    # align the window end to the last completed local midnight so results are stable (and cached) within a day
    end = clock.astimezone(cfg.ZONE).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    key = hashlib.sha256(json.dumps({"s": settings, "end": end.isoformat(), "seed": seed}, sort_keys=True, default=str).encode()).hexdigest()
    if key in _CACHE:
        return _CACHE[key]
    runs = {c["key"]: {g: simulate(c, g, end, settings, seed) for g in GROWTH} for c in CANDIDATES}
    rows = []
    for c in CANDIDATES:
        cost = annual_cost(c, settings)
        per_g = []
        for g in GROWTH:
            r, base = runs[c["key"]][g], runs["C0"][g]
            inc_margin = r["annual"]["gross_margin_aed"] - base["annual"]["gross_margin_aed"]
            per_g.append({**r, "incremental_gross_margin_aed_per_year": round(inc_margin, 0),
                          "incremental_net_benefit_aed_per_year": None if cost is None else round(inc_margin - cost["total_aed_per_year"], 0)})
        rows.append({"key": c["key"], "label": c["label"], "add_ac": c["add_ac"], "add_dc": c["add_dc"], "limit_add_kw": c["limit_add_kw"],
                     "cost": cost, "by_growth": per_g})
    cur = runs["C0"][1.0]
    thr = float(settings["lost_demand_threshold"])
    missing_costs = any(r["cost"] is None for r in rows[1:])
    best = None
    if not missing_costs:
        ranked = sorted(rows[1:], key=lambda r: -(r["by_growth"][0]["incremental_net_benefit_aed_per_year"] or -1e18))
        best = ranked[0]
    flags = ["SIMULATED_DEMAND", "ILLUSTRATIVE_COSTS", "ENGINEERING_REVIEW_REQUIRED"]
    if missing_costs:
        action, reasons = "ABSTAIN", ["Capital or grid-upgrade cost assumptions are missing; enter them in Settings to compare options."]
    else:
        b0 = best["by_growth"][0]["incremental_net_benefit_aed_per_year"]
        b1 = best["by_growth"][1]["incremental_net_benefit_aed_per_year"]
        if (cur["lost_share"] or 0) >= thr and b0 > 0 and b1 > 0:
            action = "EXPAND_CONDITIONAL"
            reasons = [f"At current simulated demand {cur['lost_share']:.0%} of arriving drivers leave without charging (threshold {thr:.0%}).",
                       f"'{best['label']}' adds about AED {best['by_growth'][0]['incremental_gross_margin_aed_per_year']:,.0f} gross margin per year "
                       f"against AED {best['cost']['total_aed_per_year']:,.0f} per year of annualised capital + O&M (net ≈ AED {b0:,.0f}/yr; "
                       f"≈ AED {b1:,.0f}/yr at +25 % demand).",
                       "Conditional on the illustrative costs and the simulated demand; the electrical design must be verified by an engineer."]
        else:
            action = "MONITOR"
            why = []
            if (cur["lost_share"] or 0) < thr:
                why.append(f"Lost demand at current simulated demand is {cur['lost_share']:.0%} (below the {thr:.0%} review threshold).")
            if b0 <= 0:
                why.append(f"The best option ('{best['label']}') does not cover its annualised cost at current demand (net ≈ AED {b0:,.0f}/yr).")
            elif b1 <= 0:
                why.append(f"The best option is only positive at current demand, not robust at +25 % demand (net ≈ AED {b1:,.0f}/yr).")
            reasons = why or ["No option is both needed and economically positive under the assumptions."]
    lost_g = next((g for g in GROWTH if (runs["C0"][g]["lost_share"] or 0) >= thr), None)
    econ = None
    if not missing_costs:
        for gi, g in enumerate(GROWTH):
            ok = [r for r in rows[1:] if (r["by_growth"][gi]["incremental_net_benefit_aed_per_year"] or 0) > 0]
            if ok:
                econ = (g, max(ok, key=lambda r: r["by_growth"][gi]["incremental_net_benefit_aed_per_year"]))
                break
    parts = []
    if lost_g == GROWTH[0]:
        parts.append(f"Lost demand is already at or above the {thr:.0%} threshold at today's simulated demand ({cur['lost_share']:.0%}).")
    elif lost_g:
        parts.append(f"Lost demand reaches the {thr:.0%} threshold at about {lost_g:.2f}× today's simulated demand.")
    else:
        parts.append(f"Lost demand stays below {thr:.0%} even at {GROWTH[-1]:.2f}× demand.")
    if econ:
        parts.append(f"The first option that covers its annualised cost is '{econ[1]['label']}' at about {econ[0]:.2f}× demand.")
    elif not missing_costs:
        parts.append(f"No option covers its annualised cost up to {GROWTH[-1]:.2f}× demand under the current price and cost assumptions.")
    trig = {"lost_demand_growth_multiplier": lost_g, "economic_growth_multiplier": econ[0] if econ else None,
            "economic_candidate": econ[1]["key"] if econ else None, "text": " ".join(parts)}
    summary = " ".join(reasons)
    result = {
        "available": True, "label": "SIMULATED EXPANSION SCENARIOS — conditional, illustrative costs, not an engineering or investment approval",
        "window": {"days": WINDOW_DAYS, "end": end.isoformat(), "warmup_days": WARMUP_DAYS,
                   "method": "Same arrivals replayed through the session simulator for every option (deterministic seeds)."},
        "growth_multipliers": list(GROWTH), "candidates": rows, "current": cur,
        "decision": {"action": action, "label": "CONDITIONAL", "reasons": reasons, "summary": summary, "flags": flags,
                     "best_candidate": best["key"] if best else None,
                     "trigger": trig},
        "assumptions": {k: settings[k] for k in ("capex_ac_charger_aed", "capex_dc_charger_aed", "grid_upgrade_aed_per_kw", "om_pct_of_capex_per_year",
                                                 "asset_life_years", "discount_rate", "lost_demand_threshold", "customer_price_aed_per_kwh",
                                                 "purchase_tariff_aed_per_kwh", "site_limit_kw")},
        "notes": ["Costs are fictional examples (editable in Settings), not quotes.",
                  "Growth multipliers scale the simulated arrival rate; they are scenarios, not probabilities or forecasts.",
                  "Adding chargers does not add power: unless the site limit is raised, extra chargers share the same kW.",
                  "Gross margin excludes staff, rent, financing and taxes; the net benefit uses only the capital and O&M entered."],
    }
    _CACHE.clear()
    _CACHE[key] = result
    return result


def decision_explanation(res: dict[str, Any]) -> dict[str, Any]:
    """'Why this decision?' structure (same fields as the v19.2 decision explanations)."""
    if not res.get("available"):
        return {"available": False, "reason": res["decision"]["summary"], "action": "ABSTAIN", "action_label": "ABSTAIN"}
    d, cur = res["decision"], res["current"]
    best = next((c for c in res["candidates"] if c["key"] == d.get("best_candidate")), None)
    by = lambda c, i: c["by_growth"][i]  # noqa: E731
    return {
        "available": True, "kind": "DECISION", "decision_type": "MALL_EXPANSION_SIMULATION", "action": d["action"],
        "action_label": {"EXPAND_CONDITIONAL": "EXPAND · CONDITIONAL"}.get(d["action"], d["action"]),
        "scenario_name": "Simulated expansion scenarios", "plain_summary": [f"Decision: {d['action'].replace('_', ' · ')} (conditional)."] + d["reasons"],
        "demand_used": {"description": f"Simulated arrivals of the last {res['window']['days']} days replayed with each option, at 1.0×, 1.25× and 1.5× demand.",
                        "baseline": {"status": "SIMULATED", "annual_kwh": cur["annual"]["energy_kwh"],
                                     "note": f"{cur['arrivals']} arrivals, {cur['sessions']} sessions, {cur['lost_drivers']} lost drivers in the window.",
                                     "basis": "Annualised from the window (×365/14)"},
                        "end_of_horizon_annual_kwh": None, "end_year": None},
        "capacity": {"hourly_capacity_kwh": cur["site_limit_kw"], "available_kw": cur["site_limit_kw"], "current_pressure": None,
                     "electrical_headroom_kw": None, "notes": [f"Nameplate {cur['nameplate_kw']:.0f} kW shares a {cur['site_limit_kw']:.0f} kW site limit "
                                                               f"(binding in {cur['hours_limit_binding']} h of the window)."],
                     "source": "Simulation assumptions"},
        "approaches_capacity": (f"Current option: {cur['lost_share']:.0%} of drivers lost, utilization {cur['energy_utilization']:.0%} of the usable power, "
                                f"limit binding {cur['hours_limit_binding']} h in {res['window']['days']} days."),
        "assumptions": [f"Capital: AC AED {res['assumptions']['capex_ac_charger_aed']:,.0f}, DC AED {res['assumptions']['capex_dc_charger_aed']:,.0f}, "
                        f"grid upgrade AED {res['assumptions']['grid_upgrade_aed_per_kw']:,.0f}/kW (fictional examples)." if res['assumptions']['capex_ac_charger_aed'] is not None
                        else "Capital costs not entered.",
                        f"O&M {res['assumptions']['om_pct_of_capex_per_year']:.0%} of capital per year; {res['assumptions']['asset_life_years']} years; discount {res['assumptions']['discount_rate']:.0%}.",
                        f"Prices: AED {res['assumptions']['customer_price_aed_per_kwh']}/kWh charged, AED {res['assumptions']['purchase_tariff_aed_per_kwh']}/kWh purchased."],
        "uncertainty": "Demand growth is explored with scenario multipliers (not probabilities); each run is one deterministic simulated replay.",
        "constraints": ["Electrical design and grid upgrade feasibility are NOT verified — engineering review required.",
                        "Costs are illustrative; replace them with quotes before relying on the comparison."],
        "why": d["summary"],
        "what_would_change_it": [d["trigger"]["text"], "Different prices or costs (Settings).",
                                 "Measured session data from a real site instead of simulated demand."] +
                                ([f"For '{best['label']}': net benefit {by(best, 0)['incremental_net_benefit_aed_per_year']:,.0f} AED/yr at 1.0×, "
                                  f"{by(best, 1)['incremental_net_benefit_aed_per_year']:,.0f} at 1.25×, {by(best, 2)['incremental_net_benefit_aed_per_year']:,.0f} at 1.5×."]
                                 if best and by(best, 0)["incremental_net_benefit_aed_per_year"] is not None else []),
        "evidence_strength": "CONDITIONAL — simulated demand and fictional costs; a demonstration of the method, not an engineering or investment recommendation.",
    }

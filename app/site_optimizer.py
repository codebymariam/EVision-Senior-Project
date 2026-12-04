"""Team 2 planning for the virtual charging site (Alia simulator) — v18.4.1, SDP manuscript conformant.

Pure functions only (no database), so every equation is unit-tested (tests/test_sim_site.py).

What changed from v18.4 (methodology correction)
-------------------------------------------------
v18.4 stitched +1/+6/+24 h forecasts issued at different times into a 24-hour "typical day", repeated it over the
planning years and could return INVEST. The SDP manuscript's forecast-to-decision contract forbids that:
"If only h1/h6/h24 point targets arrive, restrict the display to target hour awareness and withhold a full day/annual
charger recommendation. Do not add horizon 1, 6, and 24 outputs." v18.4.1 therefore:

* analyses each Team 1 forecast for its own target hour only (``target_hour_awareness``) — demand, calibrated
  uncertainty and conditional capacity risk; the site action is MONITOR or ABSTAIN, never INVEST;
* keeps the CVaR optimizer as a NON-OPERATIONAL RESEARCH DEMONSTRATION for ONE target hour (``research_demo``),
  with costs aligned to that one-hour evaluation period.

Units and equations (manuscript notation)
-----------------------------------------
* Demand d = Team 1 forecast energy in one target hour (kWh). Never kW, never summed across horizons.
* Usable charger power  C_use = a · P · (n + x), with P = min(ports × port kW, charger kW) and availability a applied
  to charger power only.
* Served-energy bound in a Δt = 1 h period:  e ≤ Δt · C_use  and, only when an electrical limit F is declared,
  e ≤ Δt · max(0, F − B) with base site load B (UNKNOWN unless provided; then B = 0 is used and flagged).
  Hourly capacity = min(a·P·(n+x), max(0, F − B)) · 1 h.
* Design constraint (only when F is declared): P · (n + x) + B ≤ F.
* Capital is annualised with the capital-recovery factor CRF(r, L) = r(1+r)^L / ((1+r)^L − 1) (CRF = 1/L at r = 0);
  annual cost per added charger = (hardware + installation) · CRF + opex. For a one-hour evaluation period the
  annual cost is aligned by ÷ 8,760 h (declared convention). Recourse Q (unserved kWh penalty + shortfall-hour
  penalty) is for the same hour.
* Objective (risk-aware planner): K(x) + Σ p_ω Q(x, ω) + λ · CVaR_α(Q(x, ·)), capital outside the tail term.
* Three scenarios (lower / P50 / upper of ONE hour's forecast) with ILLUSTRATIVE weights. With a three-point
  distribution CVaR_α equals the worst scenario's loss whenever 1 − α ≤ weight of the worst scenario; such α values
  are reported as having an identical tail, not as different results.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Optional

from app.team2_planning import SCENARIO_WEIGHT_SETS, cvar

VERSION = "site-planning-1.1 (target-hour, SDP-conformant)"
HOURS_PER_YEAR = 8760.0
HORIZONS = (1, 6, 24)
ALPHAS = (0.80, 0.90, 0.95)

WITHHELD = ("Full-day and annual investment recommendations are withheld. Team 1 supplies forecasts only for +1, +6 and "
            "+24 h; the SDP manuscript requires a full set of consecutive target hours from one origin, or jointly generated "
            "paths, before a full-day or annual charger recommendation can be made. Each forecast is analysed for its own "
            "target hour only.")
DEMO_LABEL = "NON-OPERATIONAL RESEARCH DEMONSTRATION — hypothetical, one target hour, not a recommendation"
AWARENESS_LABEL = "SIMULATED SITE · TARGET-HOUR CAPACITY AWARENESS — not an investment recommendation"

DEFAULT_CONFIG: dict[str, Any] = {
    "chargers": 2,
    "charger_kw": 7.4,
    "ports_per_charger": 1,
    "port_kw": 7.4,
    "availability": 0.85,
    "electrical_limit_kw": None,          # F — UNKNOWN unless declared
    "base_load_kw": None,                 # B — UNKNOWN unless declared
    "max_additional_chargers": 4,
    "cost_unit": "illustrative cost units",
    "capex_per_charger": 6000.0,
    "installation_per_charger": 3000.0,
    "opex_per_charger_year": 400.0,
    "planning_years": 8,                  # asset life L used in the capital-recovery factor
    "discount_rate": 0.0,                 # r — declared convention (0 % unless changed)
    "unserved_penalty_per_kwh": 1.5,
    "overload_penalty_per_event": 5.0,
    "cvar_alpha": 0.90,
    "risk_weight": 0.5,
    "scenario_weights": "legacy_0.2_0.6_0.2",
    "scenario_basis": "calibrated_interval",
}

FIELD_INFO: dict[str, tuple[str, str]] = {
    "chargers": ("chargers", "Current number of chargers at the virtual site (n)"),
    "charger_kw": ("kW", "Maximum power one charger can deliver"),
    "ports_per_charger": ("ports", "Connectors per charger"),
    "port_kw": ("kW", "Maximum power per port"),
    "availability": ("fraction", "Charger availability a — applied to charger power only"),
    "electrical_limit_kw": ("kW", "Upstream electrical limit F; empty = UNKNOWN (no electrical bound applied)"),
    "base_load_kw": ("kW", "Other site load B sharing the limit; empty = UNKNOWN (treated as 0 and flagged)"),
    "max_additional_chargers": ("chargers", "Largest expansion the demonstration may consider"),
    "capex_per_charger": ("cost units", "Hardware cost per added charger"),
    "installation_per_charger": ("cost units", "Installation / civils per added charger"),
    "opex_per_charger_year": ("cost units / year", "Operating and maintenance cost per added charger"),
    "planning_years": ("years", "Asset life L for the capital-recovery factor"),
    "discount_rate": ("fraction / year", "Discount rate r for annualising capital (declared convention)"),
    "unserved_penalty_per_kwh": ("cost units / kWh", "Penalty per kWh of model-implied unserved energy"),
    "overload_penalty_per_event": ("cost units / hour", "Penalty for a target hour with a shortfall"),
    "cvar_alpha": ("probability", "CVaR tail level α"),
    "risk_weight": ("λ", "Weight on the CVaR tail (0 = risk-neutral)"),
}


class SiteConfigError(ValueError):
    pass


def validate_config(raw: dict[str, Any]) -> dict[str, Any]:
    cfg = {**DEFAULT_CONFIG, **{k: v for k, v in (raw or {}).items() if k in DEFAULT_CONFIG}}

    def num(name, lo=None, hi=None, integer=False, allow_none=False):
        v = cfg[name]
        if v is None or v == "":
            if allow_none:
                cfg[name] = None
                return
            raise SiteConfigError(f"{name} is required")
        try:
            v = int(v) if integer else float(v)
        except (TypeError, ValueError):
            raise SiteConfigError(f"{name} must be a number")
        if not math.isfinite(v) or (lo is not None and v < lo) or (hi is not None and v > hi):
            raise SiteConfigError(f"{name} must be between {lo} and {hi}")
        cfg[name] = v

    num("chargers", 0, 500, integer=True)
    num("charger_kw", 0.1, 1000)
    num("ports_per_charger", 1, 8, integer=True)
    num("port_kw", 0.1, 1000)
    num("availability", 0.05, 1.0)
    num("electrical_limit_kw", 0.1, 100000, allow_none=True)
    num("base_load_kw", 0.0, 100000, allow_none=True)
    num("max_additional_chargers", 0, 50, integer=True)
    for name in ("capex_per_charger", "installation_per_charger", "opex_per_charger_year",
                 "unserved_penalty_per_kwh", "overload_penalty_per_event"):
        num(name, 0, 1e9)
    num("planning_years", 1, 40, integer=True)
    num("discount_rate", 0.0, 0.5)
    num("cvar_alpha", 0.5, 0.99)
    num("risk_weight", 0, 10)
    if cfg["scenario_weights"] not in SCENARIO_WEIGHT_SETS:
        raise SiteConfigError(f"scenario_weights must be one of {sorted(SCENARIO_WEIGHT_SETS)}")
    if cfg["scenario_basis"] not in ("calibrated_interval", "raw_quantiles"):
        raise SiteConfigError("scenario_basis must be calibrated_interval or raw_quantiles")
    cfg["cost_unit"] = str(cfg.get("cost_unit") or DEFAULT_CONFIG["cost_unit"])[:60]
    return cfg


# ----------------------------------------------------------------------------- physical capacity
def per_charger_kw(cfg: dict[str, Any]) -> float:
    """P: a charger cannot exceed its own rating nor the sum of its ports."""
    return min(cfg["ports_per_charger"] * cfg["port_kw"], cfg["charger_kw"])


def electrical_headroom_kw(cfg: dict[str, Any]) -> Optional[float]:
    """max(0, F − B) when F is declared; None when F is UNKNOWN (no electrical bound is applied)."""
    if cfg["electrical_limit_kw"] is None:
        return None
    return max(0.0, cfg["electrical_limit_kw"] - (cfg["base_load_kw"] or 0.0))


def hourly_capacity_kwh(cfg: dict[str, Any], chargers: int) -> float:
    """Δt = 1 h:  min(a · P · chargers, max(0, F − B)) · 1 h. Availability never scales the electrical limit."""
    usable_kw = cfg["availability"] * per_charger_kw(cfg) * chargers
    head = electrical_headroom_kw(cfg)
    return (usable_kw if head is None else min(usable_kw, head)) * 1.0


def design_feasible(cfg: dict[str, Any], chargers: int) -> tuple[bool, Optional[str]]:
    """Manuscript design inequality P·(n+x) + B ≤ F, only when F is declared."""
    if cfg["electrical_limit_kw"] is None:
        return True, None
    load = per_charger_kw(cfg) * chargers + (cfg["base_load_kw"] or 0.0)
    if load <= cfg["electrical_limit_kw"] + 1e-9:
        return True, None
    return False, f"nameplate {per_charger_kw(cfg) * chargers:g} kW + base load {cfg['base_load_kw'] or 0:g} kW exceeds the declared {cfg['electrical_limit_kw']:g} kW limit"


def capacity_notes(cfg: dict[str, Any]) -> list[str]:
    notes = []
    if cfg["electrical_limit_kw"] is None:
        notes.append("Electrical limit F UNKNOWN: no electrical bound applied (ENGINEERING REVIEW before any real use).")
    elif cfg["base_load_kw"] is None:
        notes.append("Base site load B UNKNOWN: treated as 0 kW, so electrical headroom may be overstated.")
    return notes


# ----------------------------------------------------------------------------- costs
def capital_recovery_factor(rate: float, years: int) -> float:
    if rate <= 0:
        return 1.0 / years
    g = (1.0 + rate) ** years
    return rate * g / (g - 1.0)


def annual_cost_per_added_charger(cfg: dict[str, Any]) -> float:
    return (cfg["capex_per_charger"] + cfg["installation_per_charger"]) * capital_recovery_factor(cfg["discount_rate"], cfg["planning_years"]) \
        + cfg["opex_per_charger_year"]


def period_cost(cfg: dict[str, Any], added: int, period_hours: float = 1.0) -> dict[str, float]:
    """Annualised capital and opex for `added` chargers, aligned to the evaluation period (one target hour)."""
    crf = capital_recovery_factor(cfg["discount_rate"], cfg["planning_years"])
    share = period_hours / HOURS_PER_YEAR
    capital = added * (cfg["capex_per_charger"] + cfg["installation_per_charger"]) * crf * share
    opex = added * cfg["opex_per_charger_year"] * share
    return {"capital": capital, "opex": opex}


# ----------------------------------------------------------------------------- scenarios and CVaR
def scenarios_for_hour(f: dict[str, Any], basis: str) -> list[float]:
    lo, hi = (("interval80_lower_kwh", "interval80_upper_kwh") if basis == "calibrated_interval" else ("p10_kwh", "p90_kwh"))
    return [float(f[lo]), float(f["p50_kwh"]), float(f[hi])]


def tail_set(weights: list[float], losses: list[float], alpha: float) -> tuple[int, ...]:
    """Indices of scenarios carrying the (1 − α) tail mass of the loss distribution (sorted worst first)."""
    order = sorted(range(len(losses)), key=lambda i: losses[i], reverse=True)
    remaining, used = 1.0 - alpha, []
    for i in order:
        if remaining <= 1e-12:
            break
        used.append(i)
        remaining -= min(weights[i], remaining)
    return tuple(used)


def alpha_tail_report(weights: list[float], losses: list[float], alphas=ALPHAS) -> dict[str, Any]:
    tails = {a: tail_set(weights, losses, a) for a in alphas}
    values = {a: cvar(losses, weights, a) for a in alphas}
    identical = len({tails[a] for a in alphas}) == 1 and len({round(values[a], 9) for a in alphas}) == 1
    worst_w = max(weights[i] for i in range(len(weights)) if losses[i] == max(losses)) if losses else 0
    return {"alphas": list(alphas), "cvar": {f"{a:.2f}": round(values[a], 6) for a in alphas}, "identical_tail": identical,
            "note": (f"With three scenarios the worst carries weight {worst_w:g}; α = {', '.join(f'{a:.2f}' for a in alphas)} "
                     "all select the same tail, so CVaR is identical — α has no effect here." if identical else
                     "The selected α values select different tail scenarios.")}


# ----------------------------------------------------------------------------- target-hour awareness (operational display)
def target_hour_awareness(cfg: dict[str, Any], batch: list[dict[str, Any]], *, trust_action: str, trust_reason: str,
                          service_error: bool = False) -> dict[str, Any]:
    """Per-target-hour demand, uncertainty and conditional capacity risk. Never INVEST."""
    cap = hourly_capacity_kwh(cfg, cfg["chargers"])
    rows = []
    for f in sorted(batch, key=lambda x: x["horizon_hours"]):
        lo, mid, hi = scenarios_for_hour(f, "calibrated_interval")
        short = {"lower": max(0.0, lo - cap), "p50": max(0.0, mid - cap), "upper": max(0.0, hi - cap)}
        risk = ("CAPACITY_SHORT_AT_LOWER_BOUND" if short["lower"] > 1e-9 else
                "CAPACITY_SHORT_AT_P50" if short["p50"] > 1e-9 else
                "UPPER_BOUND_EXCEEDS_CAPACITY" if short["upper"] > 1e-9 else "WITHIN_CAPACITY")
        rows.append({**f, "capacity_kwh": round(cap, 4), "shortfall_kwh": {k: round(v, 4) for k, v in short.items()},
                     "risk": risk, "headroom_at_p50_kwh": round(cap - mid, 4)})
    t = (trust_action or "UNAVAILABLE").upper()
    out: dict[str, Any] = {
        "mode": "TARGET_HOUR_AWARENESS", "version": VERSION, "label": AWARENESS_LABEL, "withheld": WITHHELD,
        "config": cfg, "target_hours": rows, "investment_recommendation": None,
        "capacity": {"per_charger_kw": per_charger_kw(cfg), "usable_kw": round(cfg["availability"] * per_charger_kw(cfg) * cfg["chargers"], 4),
                     "electrical_headroom_kw": electrical_headroom_kw(cfg), "hourly_capacity_kwh": round(cap, 4),
                     "electrical_limit_applied": cfg["electrical_limit_kw"] is not None, "notes": capacity_notes(cfg)},
        "trust_action": t, "trust_reason": trust_reason,
        "assumptions": [
            "Each Team 1 forecast is evaluated for its own target hour (kWh in that hour). Horizons are never added or stitched into a day.",
            "Capacity = min(availability × charger power × chargers, max(0, electrical limit − base load)) × 1 h.",
            "Risk flags compare the hour's calibrated 80 % bounds and P50 with that capacity; they are conditional on the declared configuration.",
        ],
    }
    if service_error:
        out.update(action="ABSTAIN", rule="FORECAST_SERVICE_ERROR", trust_to_action=f"Trust {t} → action ABSTAIN (forecast service error)",
                   reason="The forecast service reported an error; target-hour analysis is not refreshed.")
    elif not rows:
        out.update(action="ABSTAIN", rule="NO_FORECAST", trust_to_action=f"Trust {t} → action ABSTAIN (no forecast)",
                   reason="No forecast batch has been issued at the current simulated clock.")
    elif t == "NOT_EVALUATED" or t not in ("LOCAL", "ABSTAIN"):
        out.update(action="ABSTAIN", rule="INSUFFICIENT_FORECAST_EVIDENCE", trust_to_action=f"Trust {t} → action ABSTAIN (insufficient evidence)",
                   reason=f"Forecast trust is {t}: {trust_reason}")
    elif t == "ABSTAIN":
        out.update(action="MONITOR", rule="TRUST_ABSTAIN_REVIEW", trust_to_action="Trust ABSTAIN → action MONITOR (review)",
                   reason=("The forecast trust rule returned ABSTAIN (insufficient confidence). Team 1 rule: ABSTAIN → MONITOR / review. "
                           "Target-hour risk flags are shown for information only."))
    else:
        flagged = [r for r in rows if r["risk"] != "WITHIN_CAPACITY"]
        out.update(action="MONITOR", rule="TARGET_HOUR_RISK_FLAGGED" if flagged else "TARGET_HOURS_WITHIN_CAPACITY",
                   trust_to_action="Trust LOCAL → action MONITOR (target-hour awareness)",
                   reason=(("Capacity risk at " + ", ".join(f"+{r['horizon_hours']} h ({r['risk'].replace('_', ' ').lower()})" for r in flagged)
                            + ". Monitor; an investment decision needs full-day forecasts.") if flagged else
                           "All forecast target hours are within the assumed capacity. Monitor; an investment decision needs full-day forecasts."))
    return out


# ----------------------------------------------------------------------------- research demonstration (one target hour)
def evaluate_hour(cfg: dict[str, Any], f: dict[str, Any]) -> list[dict[str, Any]]:
    demand = scenarios_for_hour(f, cfg["scenario_basis"])
    weights = SCENARIO_WEIGHT_SETS[cfg["scenario_weights"]]["weights"]
    rows = []
    for added in range(0, cfg["max_additional_chargers"] + 1):
        total = cfg["chargers"] + added
        feasible, why = design_feasible(cfg, total)
        cap = hourly_capacity_kwh(cfg, total)
        k = period_cost(cfg, added)
        q, per = [], {}
        for name, d in zip(("low", "central", "high"), demand):
            u = max(0.0, d - cap)
            z = 1 if u > 1e-9 else 0
            loss = cfg["unserved_penalty_per_kwh"] * u + cfg["overload_penalty_per_event"] * z
            q.append(loss)
            per[name] = {"demand_kwh": round(d, 4), "unserved_kwh": round(u, 4), "shortfall_event": z, "recourse_cost": round(loss, 6)}
        expected = sum(w * x for w, x in zip(weights, q))
        tail = cvar(q, weights, cfg["cvar_alpha"])
        kk = k["capital"] + k["opex"]
        rows.append({"added_chargers": added, "total_chargers": total, "total_ports": total * cfg["ports_per_charger"],
                     "nameplate_kw": round(per_charger_kw(cfg) * total, 3), "feasible": feasible, "infeasible_reason": why,
                     "hourly_capacity_kwh": round(cap, 4), "capital_cost": round(k["capital"], 6), "opex_cost": round(k["opex"], 6),
                     "expected_recourse": round(expected, 6), "cvar_recourse": round(tail, 6),
                     "objective_deterministic": round(kk + q[1], 6), "objective_expected": round(kk + expected, 6),
                     "objective_cvar": round(kk + expected + cfg["risk_weight"] * tail, 6), "scenarios": per,
                     "tail": alpha_tail_report(weights, q)})
    return rows


def _best(rows, key):
    feasible = [r for r in rows if r["feasible"]]
    return min(feasible, key=lambda r: (r[key], r["added_chargers"])) if feasible else None


def research_demo(cfg: dict[str, Any], f: Optional[dict[str, Any]], *, trust_action: str, trust_reason: str) -> dict[str, Any]:
    """Deterministic / stochastic / CVaR selection for ONE target hour. Hypothetical, never an operational action."""
    out: dict[str, Any] = {
        "mode": "RESEARCH_DEMONSTRATION", "operational": False, "version": VERSION, "label": DEMO_LABEL, "withheld": WITHHELD,
        "config": cfg, "trust": {"action": trust_action, "reason": trust_reason,
                                 "note": "Trust does not gate a hypothetical demonstration; it is shown for context only."},
        "evaluation_period": "one target hour (Δt = 1 h)",
        "cost_convention": (f"Capital annualised with CRF(r = {cfg['discount_rate']:.2%}, L = {cfg['planning_years']} years) = "
                            f"{capital_recovery_factor(cfg['discount_rate'], cfg['planning_years']):.4f}; capital + opex per year ÷ {HOURS_PER_YEAR:,.0f} h "
                            "aligned to the one-hour evaluation period; recourse costs for the same hour."),
        "assumptions": [
            f"Scenarios = calibrated lower bound / P50 / upper bound of this hour with weights {SCENARIO_WEIGHT_SETS[cfg['scenario_weights']]['weights']} "
            f"({SCENARIO_WEIGHT_SETS[cfg['scenario_weights']]['classification']}, not calibrated probabilities).",
            "Objective = K(x) + Σ p·Q + λ·CVaR_α(Q); capital outside the tail term (SDP manuscript risk-aware planner).",
            "One target hour only: this cannot size chargers for a day or a year.",
            "Costs are user-declared illustrative units, not verified prices.",
        ],
        "warnings": capacity_notes(cfg),
    }
    if f is None:
        out.update(status="UNAVAILABLE", reason="No forecast for the selected target hour at the current simulated clock.")
        return out
    out["target"] = f
    rows = evaluate_hour(cfg, f)
    out["candidates"] = rows
    picks = {"deterministic": _best(rows, "objective_deterministic"), "stochastic": _best(rows, "objective_expected"),
             "cvar": _best(rows, "objective_cvar")}
    out["methods"] = {k: (None if v is None else {"added_chargers": v["added_chargers"], "total_chargers": v["total_chargers"]})
                      for k, v in picks.items()}
    best = picks["cvar"]
    if best is None:
        out.update(status="INFEASIBLE", reason="No candidate satisfies the declared electrical limit and base load.")
        return out
    base = next(r for r in rows if r["added_chargers"] == 0)
    out.update(status="COMPUTED", hypothetical_choice={"added_chargers": best["added_chargers"], "total_chargers": best["total_chargers"]},
               selected=best,
               tail=best["tail"],
               comparison_to_current={"objective_current": base["objective_cvar"], "objective_selected": best["objective_cvar"],
                                      "difference": round(base["objective_cvar"] - best["objective_cvar"], 6)},
               reason=(f"HYPOTHETICAL: for the +{f['horizon_hours']} h target hour the CVaR objective is lowest with "
                       f"{best['total_chargers']} chargers (+{best['added_chargers']}). This is a research demonstration for one hour, "
                       "not an investment recommendation."))
    out["sensitivity"] = demo_sensitivity(cfg, f)
    return out


def demo_sensitivity(cfg: dict[str, Any], f: dict[str, Any]) -> list[dict[str, Any]]:
    def choice(c):
        r = _best(evaluate_hour(c, f), "objective_cvar")
        return None if r is None else r["added_chargers"]

    out = []
    best = _best(evaluate_hour(cfg, f), "objective_cvar")
    tail = best["tail"] if best else None
    if tail and tail["identical_tail"]:
        out.append({"variant": "α = 0.80 / 0.90 / 0.95", "added_chargers": choice(cfg), "identical": True,
                    "note": "Identical tail with three scenarios — α has no effect; not reported as separate results."})
    else:
        for a in ALPHAS:
            out.append({"variant": f"α = {a:.2f}", "added_chargers": choice({**cfg, "cvar_alpha": a}), "identical": False, "note": None})
    for label, change in [
        ("Risk-neutral (λ = 0)", {"risk_weight": 0.0}),
        ("Twice the risk weight", {"risk_weight": cfg["risk_weight"] * 2 if cfg["risk_weight"] else 1.0}),
        ("Alternative scenario weights", {"scenario_weights": "swanson_0.3_0.4_0.3" if cfg["scenario_weights"] != "swanson_0.3_0.4_0.3" else "legacy_0.2_0.6_0.2"}),
        ("Half the unserved-energy penalty", {"unserved_penalty_per_kwh": cfg["unserved_penalty_per_kwh"] * 0.5}),
        ("Double the unserved-energy penalty", {"unserved_penalty_per_kwh": cfg["unserved_penalty_per_kwh"] * 2}),
        ("Availability −10 points", {"availability": max(0.05, cfg["availability"] - 0.10)}),
        ("Discount rate 8 %", {"discount_rate": 0.08}),
        ("Raw P10/P90 instead of calibrated bounds", {"scenario_basis": "raw_quantiles" if cfg["scenario_basis"] != "raw_quantiles" else "calibrated_interval"}),
    ]:
        out.append({"variant": label, "added_chargers": choice({**cfg, **change}), "identical": False, "note": None})
    return out


def checksum(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()

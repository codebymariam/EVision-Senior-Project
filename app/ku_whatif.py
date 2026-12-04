"""KU What-If Analysis and explainable INVEST / MONITOR / ABSTAIN decision.

CONDITIONAL RESEARCH RESULT — read this first
---------------------------------------------
Monthly kWh cannot prove how many chargers are needed: arrival pattern,
charging duration, simultaneity, occupancy, port configuration, delivered vs
desired energy, feeder/transformer limits and base building load are all
missing.  This module therefore computes a *shortfall proxy* under DECLARED
assumptions that the user can see and change:

    peak-window power proxy (kW) =
        monthly demand x peak_window_share / operating_days / peak_window_hours
    deliverable capacity (kW)    = sum(asset kW on the chosen basis) x availability
    shortfall proxy (kWh/month)  = max(0, proxy - capacity) x peak_window_hours x operating_days

Demand uncertainty comes from the selected forecast model's own rolling-origin
validation errors (empirical scenarios, equal weight, deterministic).  Tail
risk is CVaR_alpha of the shortfall proxy.

Rules enforced:
* the VERIFIED inventory is never mutated (scenarios are deep copies);
* cost evidence is UNKNOWN unless the user enters a value, which is labelled
  SENSITIVITY COST (AED);
* electrical (feeder/transformer) limits stay UNKNOWN unless the user enters
  one, which is labelled USER ASSUMPTION;
* every INVEST/MONITOR/ABSTAIN result is a CONDITIONAL RESEARCH RESULT.
"""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

import numpy as np

from app.ku_inventory import charger_types
from app.ku_model_lab import band_of
from app.ku_monthly import month_label

WHATIF_VERSION = "ku-whatif-1.0"
NAMESPACE = uuid.UUID("2b1f0c55-7a2e-4b8f-9a61-3f4d5e6c7b80")

DEFAULT_ASSUMPTIONS: dict[str, Any] = {
    "growth_pct": 0.0,
    "availability": 0.95,
    "operating_days_per_month": 22,
    "peak_window_hours": 4.0,
    "peak_window_share": 0.5,
    "capacity_basis": "LISTED_KW",
    "cvar_alpha": 0.90,
    "material_shortfall_share": 0.01,
    "cost_per_added_asset_aed": None,
    "penalty_per_unserved_kwh_aed": None,
    "electrical_limit_kw": None,
}
ASSUMPTION_LABELS = {
    "growth_pct": "Demand-growth scenario (%) applied to the forecast",
    "availability": "Assumed share of listed capacity available",
    "operating_days_per_month": "Operating days per month with charging demand",
    "peak_window_hours": "Daily peak-window length (h)",
    "peak_window_share": "Share of daily energy delivered in the peak window",
    "capacity_basis": "Capacity basis (LISTED_KW or LOAD_SETTING_KW)",
    "cvar_alpha": "CVaR tail level (risk tolerance)",
    "material_shortfall_share": "Shortfall counted as material above this share of P50 demand",
    "cost_per_added_asset_aed": "Installed cost per added asset (AED)",
    "penalty_per_unserved_kwh_aed": "Penalty per unserved kWh (AED)",
    "electrical_limit_kw": "Electrical (feeder/transformer) limit (kW)",
}
NEXT_EVIDENCE = [
    "Session-level logs (arrival time, plug-in duration, energy per session) to measure simultaneity",
    "Confirmed port/connector configuration per listed asset",
    "Feeder / transformer rating and base building load",
    "Documented installed-cost quotation for each charger type",
]


def _classify(key: str, value: Any) -> str:
    if key == "cost_per_added_asset_aed":
        return "UNKNOWN" if value is None else "SENSITIVITY COST"
    if key == "penalty_per_unserved_kwh_aed":
        return "UNKNOWN" if value is None else "SENSITIVITY INPUT"
    if key == "electrical_limit_kw":
        return "UNKNOWN" if value is None else "USER ASSUMPTION"
    return "DECLARED ASSUMPTION" if value == DEFAULT_ASSUMPTIONS.get(key) else "USER ASSUMPTION"


def validate_assumptions(a: dict[str, Any]) -> dict[str, Any]:
    out = dict(DEFAULT_ASSUMPTIONS)
    for k, v in (a or {}).items():
        if k not in DEFAULT_ASSUMPTIONS:
            raise ValueError(f"unknown assumption {k}")
        out[k] = v
    if not 0 < float(out["availability"]) <= 1:
        raise ValueError("availability must be in (0, 1]")
    if not 1 <= int(out["operating_days_per_month"]) <= 31:
        raise ValueError("operating_days_per_month must be 1..31")
    if not 0 < float(out["peak_window_hours"]) <= 24:
        raise ValueError("peak_window_hours must be in (0, 24]")
    if not 0 < float(out["peak_window_share"]) <= 1:
        raise ValueError("peak_window_share must be in (0, 1]")
    if out["capacity_basis"] not in {"LISTED_KW", "LOAD_SETTING_KW"}:
        raise ValueError("capacity_basis must be LISTED_KW or LOAD_SETTING_KW")
    if not 0.5 <= float(out["cvar_alpha"]) < 1:
        raise ValueError("cvar_alpha must be in [0.5, 1)")
    if float(out["growth_pct"]) <= -100:
        raise ValueError("growth_pct must be > -100")
    for k in ("cost_per_added_asset_aed", "penalty_per_unserved_kwh_aed", "electrical_limit_kw"):
        if out[k] is not None and float(out[k]) < 0:
            raise ValueError(f"{k} must be >= 0")
    return out


def cvar(values: np.ndarray, alpha: float) -> float:
    """CVaR_alpha (equal-weight scenarios): mean of the worst (1-alpha) tail, VaR-interpolated."""
    v = np.sort(np.asarray(values, dtype=float))
    n = len(v)
    if n == 0:
        return float("nan")
    k = int(np.floor(alpha * n))
    tail = v[k:]
    return float(np.mean(tail)) if len(tail) else float(v[-1])


# ----------------------------------------------------------------------------- configuration
def base_configuration(campus_inventory: dict[str, Any], covered_asset_ids: list[str]) -> dict[str, Any]:
    """Deep copy of the VERIFIED assets that the demand series covers."""
    covered = set(covered_asset_ids)
    assets = [copy.deepcopy(a) for a in campus_inventory["assets"] if a["asset_id"] in covered]
    excluded = [a["asset_id"] for a in campus_inventory["assets"] if a["asset_id"] not in covered]
    return {"campus": campus_inventory["campus"], "assets": assets, "out_of_demand_scope": excluded,
            "scope_note": (f"{len(assets)} of {len(campus_inventory['assets'])} listed assets are covered by the metered demand series; "
                           f"{len(excluded)} listed assets have no meter in the series and are excluded from the capacity comparison.")}


def apply_changes(config: dict[str, Any], changes: list[dict[str, Any]], campus_inventory: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return a NEW scenario configuration; ``config`` and the inventory are untouched."""
    scen = copy.deepcopy(config)
    types = {t["type_id"]: t for t in charger_types(campus_inventory)}
    log = []
    added = 0
    for ch in changes or []:
        action = ch.get("action")
        if action == "add":
            t = types.get(ch.get("type_id"))
            if t is None:
                raise ValueError(f"unknown charger type {ch.get('type_id')}; choose a type observed in the verified inventory")
            for _ in range(int(ch.get("count", 1))):
                added += 1
                scen["assets"].append({
                    "asset_id": f"SCENARIO-ADD-{added:02d}", "evidence": "SCENARIO", "record_type": "HYPOTHETICAL_ASSET",
                    "make": t["make"], "model": t.get("model"), "listed_kw": t["listed_kw"], "load_setting_kw": t.get("load_setting_kw"),
                    "port_count": None, "port_count_evidence": "UNKNOWN", "based_on_type": t["type_id"],
                })
            log.append({"action": "add", "type_id": t["type_id"], "count": int(ch.get("count", 1)),
                        "type": f"{t['make']}{' ' + t['model'] if t.get('model') else ''} — {t['listed_kw']:g} kW listed"})
        elif action == "remove":
            aid = ch.get("asset_id")
            before = len(scen["assets"])
            scen["assets"] = [a for a in scen["assets"] if a["asset_id"] != aid]
            if len(scen["assets"]) == before:
                raise ValueError(f"asset {aid} is not in the scenario configuration")
            log.append({"action": "remove", "asset_id": aid, "note": "Removed from the hypothetical scenario only; the verified asset is unchanged."})
        elif action in ("change_type", "upgrade"):
            aid, t = ch.get("asset_id"), types.get(ch.get("type_id"))
            if t is None:
                raise ValueError(f"unknown charger type {ch.get('type_id')}")
            hit = next((a for a in scen["assets"] if a["asset_id"] == aid), None)
            if hit is None:
                raise ValueError(f"asset {aid} is not in the scenario configuration")
            hit.update({"make": t["make"], "model": t.get("model"), "listed_kw": t["listed_kw"],
                        "load_setting_kw": t.get("load_setting_kw"), "evidence": "SCENARIO", "based_on_type": t["type_id"]})
            log.append({"action": "change_type", "asset_id": aid, "type_id": t["type_id"]})
        else:
            raise ValueError(f"unknown action {action!r} (add | remove | change_type)")
    return scen, log


def capacity_kw(config: dict[str, Any], basis: str) -> tuple[float, list[str]]:
    total, notes = 0.0, []
    for a in config["assets"]:
        kw = a.get("load_setting_kw") if basis == "LOAD_SETTING_KW" else a.get("listed_kw")
        if kw is None and basis == "LOAD_SETTING_KW":
            kw = a.get("listed_kw")
            notes.append(f"{a['asset_id']}: no load setting in source; listed kW used.")
        total += float(kw or 0.0)
    return total, notes


# ----------------------------------------------------------------------------- evaluation
def _demand_scenarios(run: dict[str, Any], target_month: str, growth_pct: float) -> tuple[np.ndarray, dict[str, Any]]:
    row = next(r for r in run["forecast"] if r["target_month"] == target_month)
    lo, hi = band_of(row["horizon_months"])
    errs = run.get("selected_validation_errors", {}).get(f"{lo}-{hi}", [])
    g = 1.0 + float(growth_pct) / 100.0
    if errs:
        d = np.maximum(0.0, row["p50_kwh"] + np.asarray(errs, dtype=float)) * g
        method = f"{len(errs)} equal-weight empirical scenarios: P50 + selected model's validation errors (horizon band {lo}–{hi})"
    else:
        d = np.array([row["p50_kwh"] * g])
        method = "Single deterministic scenario (no validation errors available)"
    return d, {"p50_kwh": row["p50_kwh"], "interval_lo_kwh": row["interval_lo_kwh"], "interval_hi_kwh": row["interval_hi_kwh"],
               "growth_multiplier": g, "scenario_method": method, "n_scenarios": len(d), "horizon_months": row["horizon_months"]}


def evaluate_configuration(config: dict[str, Any], demand: np.ndarray, a: dict[str, Any]) -> dict[str, Any]:
    cap_kw, notes = capacity_kw(config, a["capacity_basis"])
    deliverable_kw = cap_kw * float(a["availability"])
    days, hours, share = int(a["operating_days_per_month"]), float(a["peak_window_hours"]), float(a["peak_window_share"])
    proxy_kw = demand * share / days / hours
    short_kw = np.maximum(0.0, proxy_kw - deliverable_kw)
    short_kwh = short_kw * hours * days
    util = proxy_kw / deliverable_kw if deliverable_kw > 0 else np.full_like(proxy_kw, np.inf)
    alpha = float(a["cvar_alpha"])
    elec = a.get("electrical_limit_kw")
    return {
        "asset_count": len(config["assets"]),
        "listed_kw_total": round(sum(float(x.get("listed_kw") or 0) for x in config["assets"]), 3),
        "capacity_basis": a["capacity_basis"], "capacity_kw": round(cap_kw, 3),
        "deliverable_kw": round(deliverable_kw, 3), "capacity_notes": notes,
        "peak_proxy_kw_p50": round(float(np.median(proxy_kw)), 3),
        "peak_proxy_kw_max": round(float(np.max(proxy_kw)), 3),
        "utilization_proxy_p50": round(float(np.median(util)), 4) if np.isfinite(np.median(util)) else None,
        "utilization_proxy_max": round(float(np.max(util)), 4) if np.all(np.isfinite(util)) else None,
        "expected_shortfall_kwh": round(float(np.mean(short_kwh)), 3),
        "cvar_shortfall_kwh": round(cvar(short_kwh, alpha), 3),
        "prob_shortfall": round(float(np.mean(short_kwh > 0)), 4),
        "cvar_alpha": alpha,
        "electrical_limit_check": ("NOT CHECKED — electrical limit UNKNOWN" if elec is None else
                                   ("WITHIN USER-ASSUMED LIMIT" if cap_kw <= float(elec) else "EXCEEDS USER-ASSUMED LIMIT")),
    }


def planning_status(ev: dict[str, Any], p50_kwh: float, a: dict[str, Any], forecast_ok: bool, interval_ok: bool) -> tuple[str, str]:
    if not forecast_ok:
        return "ABSTAIN", "No validated demand forecast for this campus/scope."
    if not interval_ok:
        return "ABSTAIN", "Forecast uncertainty is not quantified (interval unavailable)."
    if ev["asset_count"] == 0 or ev["deliverable_kw"] <= 0:
        return "ABSTAIN", "No assets in the demand scope to compare against."
    material = float(a["material_shortfall_share"]) * p50_kwh
    if ev["cvar_shortfall_kwh"] > material:
        return "INVEST", (f"Modeled tail shortfall proxy CVaR{int(ev['cvar_alpha'] * 100)} = {ev['cvar_shortfall_kwh']:,.0f} kWh/month "
                          f"exceeds the materiality threshold ({material:,.0f} kWh) under the declared assumptions.")
    return "MONITOR", (f"No material modeled shortfall (CVaR{int(ev['cvar_alpha'] * 100)} {ev['cvar_shortfall_kwh']:,.0f} kWh ≤ "
                       f"{material:,.0f} kWh threshold) under the declared assumptions.")


def demand_trend(months: list[str], values: list[float]) -> dict[str, Any] | None:
    if len(values) < 24:
        return None
    last, prev = float(sum(values[-12:])), float(sum(values[-24:-12]))
    return {"last_12_kwh": round(last, 1), "previous_12_kwh": round(prev, 1),
            "change_pct": round((last - prev) / prev * 100, 1) if prev else None,
            "window": f"{month_label(months[-12])}–{month_label(months[-1])} vs {month_label(months[-24])}–{month_label(months[-13])}"}


def decision_explanation(status: str, status_reason: str, *, ev: dict[str, Any], fc: dict[str, Any], trend: dict[str, Any] | None,
                         campus_summary: dict[str, Any], config: dict[str, Any], a: dict[str, Any], model_name: str | None,
                         facilities_notes: list[str]) -> dict[str, Any]:
    why = [status_reason]
    if trend and trend.get("change_pct") is not None:
        why.append(f"Metered demand {trend['change_pct']:+.1f}% over the last 12 months ({trend['window']}).")
    if fc.get("interval_lo_kwh") is not None and fc.get("p50_kwh"):
        rel = (fc["interval_hi_kwh"] - fc["interval_lo_kwh"]) / fc["p50_kwh"]
        why.append(f"Forecast uncertainty: 80% interval {fc['interval_lo_kwh']:,.0f}–{fc['interval_hi_kwh']:,.0f} kWh "
                   f"(width {rel:.0%} of P50){' from ' + model_name if model_name else ''}.")
    why.append(f"Infrastructure: {campus_summary['listed_assets']} listed assets VERIFIED from facilities inventory; "
               f"{ev['asset_count']} in the metered demand scope ({ev['listed_kw_total']:g} kW listed).")
    if ev.get("utilization_proxy_p50") is not None:
        why.append(f"Peak-window utilization proxy (median scenario): {ev['utilization_proxy_p50']:.0%} of deliverable capacity "
                   f"({ev['peak_proxy_kw_p50']:,.0f} kW vs {ev['deliverable_kw']:,.0f} kW) — an assumption-driven proxy, not measured concurrency.")
    why.append("Port/connector count: UNKNOWN (not stated in the facilities source).")
    why.append("Electrical (feeder/transformer) limit: " + ("UNKNOWN." if a.get("electrical_limit_kw") is None else f"{a['electrical_limit_kw']:g} kW (USER ASSUMPTION)."))
    why.append("Occupancy / simultaneous-charging data: unavailable (monthly energy only).")
    for n in facilities_notes:
        why.append(f"Facilities note: {n}.")
    nxt = list(NEXT_EVIDENCE)
    if campus_summary.get("unmetered_assets"):
        nxt.insert(1, f"Energy meters on the {campus_summary['unmetered_assets']} unmetered listed assets")
    return {"action": status, "evidence_class": "CONDITIONAL RESEARCH RESULT", "why": why, "next_evidence_needed": nxt,
            "explanation_type": "DECISION EXPLANATION (separate from the forecast-model explanation)"}


def run_whatif(*, campus_inventory: dict[str, Any], series_months: list[str], series_values: list[float],
               covered_asset_ids: list[str], run: dict[str, Any] | None, target_month: str | None,
               changes: list[dict[str, Any]], assumptions: dict[str, Any] | None, name: str | None = None,
               facilities_notes: list[str] | None = None, created_at: str | None = None,
               demand_scope: str = "METERED", extra_demand: dict[str, Any] | None = None) -> dict[str, Any]:
    """demand_scope METERED: demand = metered forecast, capacity = metered assets.
    demand_scope FULL_CAMPUS_ESTIMATED: demand = metered forecast + INFERRED energy of unmetered assets
    (``extra_demand`` = {"low","expected","high"} kWh/month, ESTIMATED), capacity = every listed asset."""
    a = validate_assumptions(assumptions or {})
    created_at = created_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    base = base_configuration(campus_inventory, covered_asset_ids)
    scen, change_log = apply_changes(base, changes, campus_inventory)
    forecast_ok = bool(run and run.get("status") == "OK")
    payload_key = json.dumps({"campus": campus_inventory["campus"], "run": run.get("forecast_run_id") if run else None,
                              "target": target_month, "changes": changes, "a": a, "scope": demand_scope,
                              "extra": extra_demand}, sort_keys=True, default=str)
    scenario_id = str(uuid.uuid5(NAMESPACE, hashlib.sha256(payload_key.encode()).hexdigest()))
    result: dict[str, Any] = {
        "scenario_id": scenario_id, "name": name or _auto_name(change_log, a), "whatif_version": WHATIF_VERSION,
        "campus": campus_inventory["campus"], "created_at": created_at,
        "evidence_class": "CONDITIONAL RESEARCH RESULT",
        "limitation": ("Monthly kWh cannot determine the exact number of chargers required. Results are a shortfall PROXY "
                       "under the declared assumptions; they are not a sizing requirement."),
        "base_inventory": {"source_label": "KU INFRASTRUCTURE — VERIFIED INVENTORY", "evidence": "VERIFIED",
                           "asset_ids": [x["asset_id"] for x in base["assets"]], "scope_note": base["scope_note"],
                           "out_of_demand_scope": base["out_of_demand_scope"]},
        "scenario_inventory": {"source_label": "SCENARIO INFRASTRUCTURE", "evidence": "SCENARIO",
                               "assets": [{k: x.get(k) for k in ("asset_id", "evidence", "make", "model", "listed_kw", "load_setting_kw", "port_count_evidence")} for x in scen["assets"]]},
        "changes": change_log,
        "added_assets": sum(c["count"] for c in change_log if c["action"] == "add"),
        "removed_assets": sum(1 for c in change_log if c["action"] == "remove"),
        "assumptions": [{"key": k, "label": ASSUMPTION_LABELS[k], "value": a[k], "classification": _classify(k, a[k])} for k in DEFAULT_ASSUMPTIONS],
        "planning_method": "CVaR of a peak-window shortfall proxy over empirical forecast-error scenarios",
        "demand_scope": demand_scope,
        "demand_scope_label": ("Metered demand vs metered assets" if demand_scope == "METERED" else
                               "Estimated full-campus demand (metered forecast + INFERRED unmetered) vs all listed assets"),
        "forecast_source": None, "current": None, "scenario": None, "comparison": None, "cost": None, "decision": None,
    }
    if not forecast_ok or target_month is None:
        reason = (run or {}).get("reason") or "No forecast run is available for this campus."
        result["decision"] = {"current": "ABSTAIN", "scenario": "ABSTAIN", "impact": "ABSTAIN → ABSTAIN", "reason": reason}
        result["status"] = "UNAVAILABLE"
        result["reason"] = reason
        return result
    demand, fc = _demand_scenarios(run, target_month, a["growth_pct"])
    if demand_scope == "FULL_CAMPUS_ESTIMATED" and extra_demand:
        g = 1.0 + float(a["growth_pct"]) / 100.0
        extra = np.array([extra_demand["low"], extra_demand["expected"], extra_demand["high"]], dtype=float) * g
        demand = (demand[:, None] + extra[None, :]).ravel()
        fc = {**fc, "p50_kwh": fc["p50_kwh"] + float(extra_demand["expected"]),
              "interval_lo_kwh": None if fc["interval_lo_kwh"] is None else fc["interval_lo_kwh"] + float(extra_demand["low"]),
              "interval_hi_kwh": None if fc["interval_hi_kwh"] is None else fc["interval_hi_kwh"] + float(extra_demand["high"]),
              "range_note": "Full-campus range = metered interval bounds + inferred unmetered low/high (conservative band; sums of bounds).",
              "inferred_unmetered_kwh": {k: extra_demand[k] for k in ("low", "expected", "high")},
              "scenario_method": fc["scenario_method"] + f" + INFERRED unmetered energy (low / expected / high, equal weight) → {len(demand)} scenarios",
              "n_scenarios": len(demand)}
    result["forecast_source"] = {"forecast_run_id": run["forecast_run_id"], "vintage": run["forecast_vintage"],
                                 "model": run["selected"]["name"], "target_month": target_month, **fc}
    cur = evaluate_configuration(base, demand, a)
    sc = evaluate_configuration(scen, demand, a)
    interval_ok = fc["interval_lo_kwh"] is not None
    cur_s, cur_r = planning_status(cur, fc["p50_kwh"] * fc["growth_multiplier"], a, True, interval_ok)
    sc_s, sc_r = planning_status(sc, fc["p50_kwh"] * fc["growth_multiplier"], a, True, interval_ok)
    result["current"], result["scenario"] = cur, sc
    result["comparison"] = {
        "asset_count": [cur["asset_count"], sc["asset_count"]],
        "listed_kw_total": [cur["listed_kw_total"], sc["listed_kw_total"]],
        "deliverable_kw": [cur["deliverable_kw"], sc["deliverable_kw"]],
        "utilization_proxy_p50": [cur["utilization_proxy_p50"], sc["utilization_proxy_p50"]],
        "expected_shortfall_kwh": [cur["expected_shortfall_kwh"], sc["expected_shortfall_kwh"]],
        "cvar_shortfall_kwh": [cur["cvar_shortfall_kwh"], sc["cvar_shortfall_kwh"]],
        "cvar_reduction_kwh": round(cur["cvar_shortfall_kwh"] - sc["cvar_shortfall_kwh"], 3),
    }
    cost_unit = a["cost_per_added_asset_aed"]
    n_add = result["added_assets"]
    if cost_unit is None:
        cost = {"evidence": "UNKNOWN", "added_capital_aed": None,
                "note": "No verified cost quotation and no sensitivity value entered. Enter an assumed installed cost per added asset (AED) to run a cost sensitivity."}
    else:
        cap = float(cost_unit) * n_add
        red = result["comparison"]["cvar_reduction_kwh"]
        cost = {"evidence": "SENSITIVITY COST", "currency": "AED", "cost_per_added_asset_aed": float(cost_unit),
                "added_capital_aed": round(cap, 2), "cost_difference_aed": round(cap, 2),
                "cost_per_kwh_cvar_reduction_aed": round(cap / red, 2) if red > 0 else None,
                "removal_savings_aed": None if result["removed_assets"] else 0.0,
                "note": "User-entered sensitivity value, not a quotation." + (" Removal savings/salvage are UNKNOWN." if result["removed_assets"] else "")}
        pen = a["penalty_per_unserved_kwh_aed"]
        if pen is not None:
            cost["objective_current_aed"] = round(float(pen) * cur["cvar_shortfall_kwh"], 2)
            cost["objective_scenario_aed"] = round(cap + float(pen) * sc["cvar_shortfall_kwh"], 2)
            cost["objective_note"] = "Objective = added capital + penalty × CVaR shortfall proxy (single month, SENSITIVITY INPUTS)."
    result["cost"] = cost
    trend = demand_trend(series_months, series_values)
    summary = {"listed_assets": len(campus_inventory["assets"]),
               "unmetered_assets": sum(1 for x in campus_inventory["assets"] if not x.get("metered"))}
    result["decision"] = {
        "current": cur_s, "scenario": sc_s, "impact": f"{cur_s} → {sc_s}",
        "current_explanation": decision_explanation(cur_s, cur_r, ev=cur, fc=fc, trend=trend, campus_summary=summary, config=base, a=a,
                                                    model_name=run["selected"]["name"], facilities_notes=facilities_notes or []),
        "scenario_explanation": decision_explanation(sc_s, sc_r, ev=sc, fc=fc, trend=trend, campus_summary=summary, config=scen, a=a,
                                                     model_name=run["selected"]["name"], facilities_notes=facilities_notes or []),
    }
    result["status"] = "OK"
    return result


def _auto_name(log: list[dict[str, Any]], a: dict[str, Any]) -> str:
    parts = []
    adds = sum(c["count"] for c in log if c["action"] == "add")
    rems = sum(1 for c in log if c["action"] == "remove")
    if adds:
        parts.append(f"+{adds} charger{'s' if adds > 1 else ''}")
    if rems:
        parts.append(f"−{rems} charger{'s' if rems > 1 else ''}")
    if any(c["action"] == "change_type" for c in log):
        parts.append("type change")
    if a["growth_pct"]:
        parts.append(f"{a['growth_pct']:+g}% demand")
    if a["cvar_alpha"] != DEFAULT_ASSUMPTIONS["cvar_alpha"]:
        parts.append(f"CVaR{int(a['cvar_alpha'] * 100)}")
    return ", ".join(parts) or "Baseline (no changes)"


def export_row(r: dict[str, Any]) -> dict[str, Any]:
    """Flat row for the What-If research export."""
    a = {x["key"]: x["value"] for x in r["assumptions"]}
    cur, sc = r.get("current") or {}, r.get("scenario") or {}
    cost = r.get("cost") or {}
    return {
        "scenario_id": r["scenario_id"], "name": r["name"], "campus": r["campus"], "created_at": r["created_at"],
        "base_inventory_assets": len(r["base_inventory"]["asset_ids"]),
        "scenario_changes": json.dumps(r["changes"]), "added_assets": r["added_assets"], "removed_assets": r["removed_assets"],
        "rated_kw_current": cur.get("listed_kw_total"), "rated_kw_scenario": sc.get("listed_kw_total"),
        "assumed_availability": a["availability"], "cost_assumption_aed": a["cost_per_added_asset_aed"],
        "cost_evidence": cost.get("evidence"), "growth_assumption_pct": a["growth_pct"],
        "forecast_run_id": (r.get("forecast_source") or {}).get("forecast_run_id"),
        "forecast_vintage": (r.get("forecast_source") or {}).get("vintage"),
        "target_month": (r.get("forecast_source") or {}).get("target_month"),
        "planning_method": r["planning_method"], "cvar_alpha": a["cvar_alpha"],
        "expected_shortfall_current_kwh": cur.get("expected_shortfall_kwh"), "expected_shortfall_scenario_kwh": sc.get("expected_shortfall_kwh"),
        "cvar_shortfall_current_kwh": cur.get("cvar_shortfall_kwh"), "cvar_shortfall_scenario_kwh": sc.get("cvar_shortfall_kwh"),
        "added_capital_aed": cost.get("added_capital_aed"), "objective_scenario_aed": cost.get("objective_scenario_aed"),
        "final_action_current": (r.get("decision") or {}).get("current"), "final_action_scenario": (r.get("decision") or {}).get("scenario"),
        "evidence_classification": r["evidence_class"],
    }

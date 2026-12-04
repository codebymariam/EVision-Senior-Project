"""Team 2 risk-aware infrastructure planning for External Research.

Scope and honesty rules (see docs/PARAMETER_REGISTRY.md):

* Demand inputs are Team 1 forecasts of ENERGY in ONE target hour (h1/h6/h24)
  or the MAXIMUM HOURLY ENERGY over a window (peak24/peak48). They are never
  summed across horizons and never turned into instantaneous kW.
* Charger capacity is converted in the valid direction only:
  rated kW x availability x 1 h = maximum energy (kWh) servable in one hour.
* With only marginal per-hour forecasts there is no joint multi-hour path, so
  every result is a CONDITIONAL RESEARCH RESULT for the selected target hour,
  not a daily or annual charger sizing.
* Scenario weights for P10-type / P50 / P90-type points are an explicit,
  user-selectable assumption (ILLUSTRATIVE or SENSITIVITY), not calibrated
  probabilities.
* CVaR follows the manuscript form: K(x) + E[Q] + lambda * CVaR_alpha(Q), with
  deterministic capital K outside the tail term.
* Team 1 ABSTAIN bars INVEST. Missing trust decisions yield ABSTAIN.
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from app.wording import n_of


APP_VERSION = "EVision-v18"
PROFILE_PATH = Path(__file__).resolve().parents[1] / "data" / "infrastructure_profiles.json"

SCENARIO_WEIGHT_SETS = {
    "legacy_0.2_0.6_0.2": {
        "weights": [0.2, 0.6, 0.2],
        "classification": "ILLUSTRATIVE",
        "note": "v17 default three-point weights; not quantile-implied probabilities.",
    },
    "swanson_0.3_0.4_0.3": {
        "weights": [0.3, 0.4, 0.3],
        "classification": "SENSITIVITY",
        "note": "Swanson-type three-point discretization of 10/50/90 points; an approximation, not a calibrated joint distribution.",
    },
}
SCENARIO_BASES = {
    "calibrated_interval": "Lower/upper calibrated (or fixed planning) bounds with P50",
    "raw_quantiles": "Raw P10/P50/P90 model quantiles (not calibrated)",
}
METHODS = ("deterministic", "stochastic", "cvar")


class PlanningInputError(ValueError):
    """Request is missing required, explicit assumptions."""


def load_profiles() -> list[dict]:
    payload = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    return payload["profiles"]


def profile_by_id(profile_id: str) -> Optional[dict]:
    for profile in load_profiles():
        if profile["profile_id"] == profile_id:
            return profile
    return None


def cvar(losses: list[float], probabilities: list[float], alpha: float) -> float:
    """Discrete CVaR_alpha: mean of the worst (1 - alpha) probability mass."""
    tail = 1.0 - alpha
    if tail <= 0:
        return max(losses)
    pairs = sorted(zip(losses, probabilities), key=lambda item: item[0], reverse=True)
    remaining = tail
    total = 0.0
    for loss, probability in pairs:
        if remaining <= 1e-15:
            break
        used = min(probability, remaining)
        total += loss * used
        remaining -= used
    return total / tail


def _hourly_capacity_kwh(chargers: int, rated_kw: float, availability: float, feeder_limit_kw: Optional[float]) -> float:
    # Power (kW) x 1 hour x availability = energy (kWh) servable in one hour.
    charger_energy = chargers * rated_kw * availability * 1.0
    if feeder_limit_kw is not None:
        charger_energy = min(charger_energy, feeder_limit_kw * 1.0)
    return charger_energy


def evaluate_candidates(
    demands: list[float],
    probabilities: list[float],
    current_chargers: int,
    max_additional: int,
    rated_kw: float,
    availability: float,
    feeder_limit_kw: Optional[float],
    capital_per_charger: float,
    unserved_penalty_per_kwh: float,
    event_penalty: float,
    alpha: float,
    risk_weight: float,
) -> list[dict]:
    rows = []
    for added in range(0, max_additional + 1):
        total = current_chargers + added
        nameplate_kw = total * rated_kw
        feasible = feeder_limit_kw is None or nameplate_kw <= feeder_limit_kw + 1e-9
        capacity = _hourly_capacity_kwh(total, rated_kw, availability, feeder_limit_kw)
        capital = added * capital_per_charger
        recourse = []
        shortfalls = []
        events = []
        for demand in demands:
            shortfall = max(0.0, demand - capacity)
            event = 1.0 if shortfall > 1e-12 else 0.0
            recourse.append(unserved_penalty_per_kwh * shortfall + event_penalty * event)
            shortfalls.append(shortfall)
            events.append(event)
        expected_recourse = sum(p * q for p, q in zip(probabilities, recourse))
        tail = cvar(recourse, probabilities, alpha)
        rows.append({
            "total_chargers": total,
            "added_chargers": added,
            "nameplate_kw": round(nameplate_kw, 4),
            "feasible": feasible,
            "infeasible_reason": None if feasible else f"Nameplate {nameplate_kw:g} kW exceeds declared feeder limit {feeder_limit_kw:g} kW",
            "hourly_capacity_kwh": round(capacity, 6),
            "capital_cost": round(capital, 6),
            "expected_recourse": round(expected_recourse, 6),
            "cvar_recourse": round(tail, 6),
            "expected_shortfall_kwh": round(sum(p * s for p, s in zip(probabilities, shortfalls)), 6),
            "shortfall_event_probability": round(sum(p * e for p, e in zip(probabilities, events)), 6),
            "scenario_shortfall_kwh": [round(value, 6) for value in shortfalls],
            "objective_expected": round(capital + expected_recourse, 6),
            "objective_cvar": round(capital + expected_recourse + risk_weight * tail, 6),
        })
    return rows


def _select(rows: list[dict], key: str) -> Optional[dict]:
    feasible = [row for row in rows if row["feasible"]]
    if not feasible:
        return None
    # Ties resolved toward fewer added chargers.
    return min(feasible, key=lambda row: (row[key], row["added_chargers"]))


def _registry(entries: dict) -> list[dict]:
    return [
        {"parameter": name, "value": value, "unit": unit, "classification": classification, "source": source}
        for name, (value, unit, classification, source) in entries.items()
    ]


def build_scenarios(values: dict, basis: str, weight_set: str) -> tuple[list[float], dict]:
    if basis not in SCENARIO_BASES:
        raise PlanningInputError(f"scenario_basis must be one of {list(SCENARIO_BASES)}")
    if weight_set not in SCENARIO_WEIGHT_SETS:
        raise PlanningInputError(f"scenario_weights must be one of {list(SCENARIO_WEIGHT_SETS)}")
    if basis == "calibrated_interval":
        low, high = values.get("interval_lower_kwh"), values.get("interval_upper_kwh")
    else:
        low, high = values.get("p10_kwh"), values.get("p90_kwh")
    p50 = values.get("p50_kwh")
    if None in (low, p50, high):
        raise PlanningInputError(f"Scenario basis {basis!r} requires values that this forecast does not provide")
    for number in (low, p50, high):
        if not math.isfinite(float(number)) or float(number) < 0:
            raise PlanningInputError("Forecast values must be finite and nonnegative")
    if not (float(low) <= float(p50) <= float(high)):
        raise PlanningInputError("Scenario points are out of order (low <= P50 <= high required)")
    return [float(low), float(p50), float(high)], SCENARIO_WEIGHT_SETS[weight_set]


def plan(
    *,
    dataset_id: str,
    stream_type: str,
    data_mode: str,
    site_or_zone: str,
    history_days: Optional[int],
    task_or_horizon: str,
    target_kind: str,
    forecast_reference: dict,
    trust_action: str,
    selected_forecast_source: Optional[str],
    forecast_values: Optional[dict],
    profile: dict,
    costs: dict,
    risk: dict,
    primary_method: str,
    planning_scenario_id: Optional[str] = None,
    tenant_id: str = "OTHERCOMPANY",
    now: Optional[datetime] = None,
) -> dict:
    """Return a complete, storable Team 2 decision-run record."""
    now = now or datetime.now(timezone.utc)
    if primary_method not in METHODS:
        raise PlanningInputError(f"optimizer_method must be one of {METHODS}")
    warnings: list[str] = []

    evidence_type = profile.get("infrastructure_evidence_type", "UNKNOWN")
    current = profile.get("current_chargers")
    rated_kw = profile.get("charger_rated_kw")
    availability = profile.get("availability_factor")
    max_additional = profile.get("max_additional_chargers")
    feeder = profile.get("feeder_limit_kw")
    infra_missing = [
        name for name, value in (
            ("current_chargers", current), ("charger_rated_kw", rated_kw),
            ("availability_factor", availability), ("max_additional_chargers", max_additional),
        ) if value is None
    ]

    capital = costs.get("capital_cost_per_added_charger")
    penalty = costs.get("unserved_penalty_per_kwh")
    event_penalty = costs.get("shortfall_event_penalty", 0.0)
    cost_basis = costs.get("cost_basis")
    if cost_basis != "NORMALIZED":
        raise PlanningInputError(
            "cost_basis must be 'NORMALIZED' for External Research: no verified currency costs exist for these datasets."
        )
    if capital is None or penalty is None:
        raise PlanningInputError("Explicit capital_cost_per_added_charger and unserved_penalty_per_kwh are required")
    for name, value in (("capital_cost_per_added_charger", capital), ("unserved_penalty_per_kwh", penalty), ("shortfall_event_penalty", event_penalty)):
        if not math.isfinite(float(value)) or float(value) < 0:
            raise PlanningInputError(f"{name} must be finite and nonnegative")

    alpha = float(risk.get("cvar_alpha", 0.90))
    risk_weight = float(risk.get("risk_weight", 0.25))
    threshold = float(risk.get("monitor_width_ratio_threshold", 0.60))
    basis = risk.get("scenario_basis", "calibrated_interval")
    weight_set = risk.get("scenario_weights", "legacy_0.2_0.6_0.2")
    if not (0 < alpha < 1):
        raise PlanningInputError("cvar_alpha must be in (0, 1)")
    if risk_weight < 0 or not math.isfinite(risk_weight):
        raise PlanningInputError("risk_weight must be finite and nonnegative")

    result_label = (
        "CONDITIONAL RESEARCH RESULT — single target hour"
        if target_kind == "single_hour_energy"
        else "CONDITIONAL RESEARCH RESULT — peak hourly energy over the task window"
    )
    if evidence_type != "VERIFIED":
        warnings.append(f"Infrastructure evidence is {evidence_type}; the result is conditional on assumed infrastructure.")
    warnings.append("Only a marginal per-hour forecast is available (no joint multi-hour path); this is not a daily or annual charger sizing.")
    warnings.append("Costs are NORMALIZED sensitivity units declared for the same one-hour evaluation window.")
    if feeder is None:
        warnings.append("Feeder/transformer limit UNKNOWN; no electrical constraint applied (ENGINEERING REVIEW REQUIRED before any real use).")
    else:
        warnings.append("Declared feeder limit is applied to nameplate kW; base load and diversity are not modeled.")

    registry = _registry({
        "current_chargers": (current, "chargers", profile.get("fields", {}).get("charger_inventory", {}).get("status", evidence_type), profile.get("profile_id")),
        "charger_rated_kw": (rated_kw, "kW", profile.get("fields", {}).get("rated_power", {}).get("status", evidence_type), profile.get("profile_id")),
        "availability_factor": (availability, "fraction of hour", profile.get("fields", {}).get("availability_factor", {}).get("status", "ILLUSTRATIVE"), profile.get("profile_id")),
        "feeder_limit_kw": (feeder, "kW", profile.get("fields", {}).get("feeder_or_transformer_limit", {}).get("status", "UNKNOWN"), profile.get("profile_id")),
        "max_additional_chargers": (max_additional, "chargers", "SENSITIVITY", "candidate set definition"),
        "capital_cost_per_added_charger": (capital, "normalized units per added charger (allocated to the evaluation hour)", "SENSITIVITY", "user-declared"),
        "unserved_penalty_per_kwh": (penalty, "normalized units per kWh of model-implied unserved energy", "SENSITIVITY", "user-declared"),
        "shortfall_event_penalty": (event_penalty, "normalized units per shortfall event", "SENSITIVITY", "user-declared"),
        "cvar_alpha": (alpha, "probability", "SENSITIVITY", "user-declared"),
        "risk_weight": (risk_weight, "dimensionless", "SENSITIVITY", "user-declared"),
        "scenario_weights": (SCENARIO_WEIGHT_SETS.get(weight_set, {}).get("weights"), "probabilities", SCENARIO_WEIGHT_SETS.get(weight_set, {}).get("classification", "UNKNOWN"), weight_set),
        "monitor_width_ratio_threshold": (threshold, "(upper - lower) / P50", "ILLUSTRATIVE", "v17 MONITOR threshold carried forward"),
        "planning_horizon": ("one target hour", "-", "DOCUMENTED", "Research-data target semantics"),
    })

    inputs_for_checksum = {
        "dataset_id": dataset_id, "site_or_zone": site_or_zone, "history_days": history_days,
        "task_or_horizon": task_or_horizon, "forecast_reference": forecast_reference,
        "trust_action": trust_action, "forecast_values": forecast_values, "profile": profile,
        "costs": costs, "risk": {"alpha": alpha, "risk_weight": risk_weight, "threshold": threshold, "basis": basis, "weights": weight_set},
        "primary_method": primary_method,
    }
    checksum = hashlib.sha256(json.dumps(inputs_for_checksum, sort_keys=True, default=str).encode()).hexdigest()
    decision_run_id = "t2run-" + uuid.uuid4().hex
    scenario_id = planning_scenario_id or f"T2-{dataset_id}-{profile.get('profile_id', 'CUSTOM')}-{checksum[:10]}"

    record = {
        "decision_run_id": decision_run_id,
        "planning_scenario_id": scenario_id,
        "created_at": now.isoformat(),
        "tenant_id": tenant_id,
        "dataset_id": dataset_id,
        "stream_type": stream_type,
        "data_mode": data_mode,
        "site_or_zone": site_or_zone,
        "history_days": history_days,
        "task_or_horizon": task_or_horizon,
        "target_kind": target_kind,
        "forecast_reference": forecast_reference,
        "trust_action": trust_action,
        "selected_forecast_source": selected_forecast_source,
        "forecast_values_used": forecast_values or {},
        "infrastructure_profile_id": profile.get("profile_id", "CUSTOM"),
        "infrastructure_profile": profile,
        "infrastructure_evidence_type": evidence_type,
        "cost_assumptions": {**costs, "cost_basis": cost_basis},
        "capacity_assumptions": {
            "conversion": "hourly capacity kWh = chargers x rated kW x availability x 1 h (feeder-capped if declared)",
            "current_chargers": current, "charger_rated_kw": rated_kw,
            "availability_factor": availability, "feeder_limit_kw": feeder,
            "max_additional_chargers": max_additional,
        },
        "risk_parameters": {
            "cvar_alpha": alpha, "risk_weight": risk_weight,
            "scenario_basis": basis, "scenario_basis_description": SCENARIO_BASES.get(basis),
            "scenario_weights": weight_set,
            "monitor_width_ratio_threshold": threshold,
            "cvar_form": "K(x) + E[Q(x, w)] + lambda * CVaR_alpha(Q(x, w)); capital outside tail term",
        },
        "parameter_registry": registry,
        "optimizer_method": primary_method,
        "method_results": {},
        "candidate_actions": [],
        "status": "COMPLETED",
        "result_label": result_label,
        "objective_value": None,
        "expected_shortfall_kwh": None,
        "tail_metric": None,
        "warnings": warnings,
        "input_checksum": checksum,
        "app_version": APP_VERSION,
    }

    def finish(action: str, rule: str, reason: str, status: Optional[str] = None):
        record["infrastructure_action"] = action
        record["action_rule_id"] = rule
        record["action_reason"] = reason
        if status:
            record["status"] = status
        return record

    trust = (trust_action or "UNAVAILABLE").upper()
    if trust == "ABSTAIN":
        record["warnings"].append("The forecast trust gate returned ABSTAIN; the rejected models' intervals are not used for planning.")
        return finish(
            "MONITOR", "UPSTREAM_TRUST_ABSTAIN",
            "INSUFFICIENT FORECAST CONFIDENCE — MONITOR / REVIEW. Trust-gate ABSTAIN bars an automatic INVEST; no planning optimization was run on an untrusted forecast.",
        )
    if trust not in {"TRANSFER", "LOCAL", "NOT_EVALUATED"}:
        return finish("ABSTAIN", "MISSING_TRUST_DECISION",
                      "No forecast trust decision is available for this forecast (UNAVAILABLE); EVision will not plan from it.")
    if infra_missing:
        return finish("ABSTAIN", "INFRASTRUCTURE_EVIDENCE_UNKNOWN",
                      f"Required infrastructure inputs are UNKNOWN: {', '.join(infra_missing)}. ENGINEERING REVIEW REQUIRED.")
    if not forecast_values:
        return finish("ABSTAIN", "NO_FORECAST_VALUES", "No forecast values were selected for planning.")

    if not (isinstance(current, int) and current >= 0 and isinstance(max_additional, int) and 0 <= max_additional <= 200):
        raise PlanningInputError("current_chargers and max_additional_chargers must be nonnegative integers (max_additional <= 200)")
    if float(rated_kw) <= 0 or not (0 < float(availability) <= 1):
        raise PlanningInputError("charger_rated_kw must be > 0 and availability_factor in (0, 1]")
    if feeder is not None and float(feeder) <= 0:
        raise PlanningInputError("feeder_limit_kw must be > 0 when declared")

    demands, weight_info = build_scenarios(forecast_values, basis, weight_set)
    weights = weight_info["weights"]
    p50 = demands[1]
    common = dict(
        current_chargers=current, max_additional=max_additional, rated_kw=float(rated_kw),
        availability=float(availability), feeder_limit_kw=(float(feeder) if feeder is not None else None),
        capital_per_charger=float(capital), unserved_penalty_per_kwh=float(penalty),
        event_penalty=float(event_penalty), alpha=alpha,
    )
    deterministic_rows = evaluate_candidates(demands=[p50], probabilities=[1.0], risk_weight=0.0, **common)
    stochastic_rows = evaluate_candidates(demands=demands, probabilities=weights, risk_weight=0.0, **common)
    cvar_rows = evaluate_candidates(demands=demands, probabilities=weights, risk_weight=risk_weight, **common)
    selections = {
        "deterministic": (_select(deterministic_rows, "objective_expected"), deterministic_rows, "objective_expected"),
        "stochastic": (_select(stochastic_rows, "objective_expected"), stochastic_rows, "objective_expected"),
        "cvar": (_select(cvar_rows, "objective_cvar"), cvar_rows, "objective_cvar"),
    }
    for method, (best, rows, key) in selections.items():
        record["method_results"][method] = None if best is None else {
            "selected_total_chargers": best["total_chargers"],
            "selected_added_chargers": best["added_chargers"],
            "objective": best[key],
            "capital_cost": best["capital_cost"],
            "expected_recourse": best["expected_recourse"],
            "expected_shortfall_kwh": best["expected_shortfall_kwh"],
            "cvar_recourse": best["cvar_recourse"],
            "shortfall_event_probability": best["shortfall_event_probability"],
            "scenarios_kwh": [p50] if method == "deterministic" else demands,
            "scenario_weights": [1.0] if method == "deterministic" else weights,
        }
    primary_best, primary_rows, primary_key = selections[primary_method]
    record["candidate_actions"] = primary_rows
    if primary_best is None:
        record["warnings"].append("No candidate satisfies the declared feeder constraint.")
        return finish("ABSTAIN", "INFEASIBLE_CONSTRAINTS",
                      "INFEASIBLE: no candidate configuration satisfies the declared constraints. No action can be recommended.",
                      status="INFEASIBLE")
    record["objective_value"] = primary_best[primary_key]
    record["expected_shortfall_kwh"] = primary_best["expected_shortfall_kwh"]
    record["tail_metric"] = primary_best["cvar_recourse"]
    largest_feasible = max((row for row in primary_rows if row["feasible"]), key=lambda row: row["hourly_capacity_kwh"])
    if largest_feasible["hourly_capacity_kwh"] + 1e-9 < p50:
        record["warnings"].append("Even the largest feasible candidate cannot serve the P50 energy of this target hour.")

    width_ratio = (demands[2] - demands[0]) / max(p50, 1e-9)
    record["risk_parameters"]["observed_width_ratio"] = round(width_ratio, 6)
    if width_ratio > threshold:
        return finish("MONITOR", "UNCERTAINTY_ABOVE_THRESHOLD",
                      f"Interval width ratio {width_ratio:.2f} exceeds the declared threshold {threshold:.2f}; more evidence is recommended before expansion.")
    if primary_best["added_chargers"] > 0:
        if trust == "NOT_EVALUATED":
            return finish("MONITOR", "NO_TRUST_EVALUATION",
                          f"The {primary_method} plan adds {n_of(primary_best['added_chargers'], 'charger')}, but this forecast has no trust evaluation and comes from {data_mode}; INVEST is not issued.")
        return finish("INVEST", "RISK_AWARE_EXPANSION",
                      f"{primary_method.upper()} selects {primary_best['total_chargers']} chargers (+{primary_best['added_chargers']}) for this target hour under the declared SCENARIO assumptions.")
    return finish("MONITOR", "CURRENT_CAPACITY_SUFFICIENT",
                  "The assumed current configuration serves this target hour under the declared assumptions; continue monitoring.")


def realized_outcome(record: dict, observed_kwh: float) -> dict:
    """Realized planning loss and regret for one hidden later outcome.

    The oracle is an ex-post lower bound over the SAME candidate set; it is
    not a deployable competitor.
    """
    rows = record.get("candidate_actions") or []
    if not rows or record.get("status") != "COMPLETED" or record.get("infrastructure_action") is None:
        return {"status": "NOT_EVALUABLE", "reason": "Run has no optimized candidate set."}
    costs = record["cost_assumptions"]
    penalty = float(costs["unserved_penalty_per_kwh"])
    event_penalty = float(costs.get("shortfall_event_penalty", 0.0))
    feasible = [row for row in rows if row["feasible"]]
    method = record["optimizer_method"]
    selected = record["method_results"].get(method)
    if not selected or not feasible:
        return {"status": "NOT_EVALUABLE", "reason": "No feasible selected candidate."}

    def loss(row):
        shortfall = max(0.0, observed_kwh - row["hourly_capacity_kwh"])
        return row["capital_cost"] + penalty * shortfall + (event_penalty if shortfall > 1e-12 else 0.0), shortfall

    chosen = next(row for row in feasible if row["total_chargers"] == selected["selected_total_chargers"])
    chosen_loss, chosen_shortfall = loss(chosen)
    oracle = min(feasible, key=lambda row: (loss(row)[0], row["added_chargers"]))
    oracle_loss, _ = loss(oracle)
    return {
        "status": "EVALUATED",
        "observed_kwh": observed_kwh,
        "chosen_total_chargers": chosen["total_chargers"],
        "realized_loss": chosen_loss,
        "realized_shortfall_kwh": chosen_shortfall,
        "oracle_total_chargers": oracle["total_chargers"],
        "oracle_loss": oracle_loss,
        "regret": chosen_loss - oracle_loss,
        "note": "Oracle = ex-post minimum over the same candidate set (optimistic reference, not deployable).",
    }

from typing import Dict, List, Optional, Sequence


DEFAULT_SCENARIO_PROBABILITIES = [0.20, 0.60, 0.20]


def discrete_cvar(
    losses: Sequence[float],
    probabilities: Sequence[float],
    alpha: float
) -> float:
    """
    Weighted CVaR of the worst (1-alpha) probability mass.
    """
    if not losses:
        return 0.0

    tail_mass = 1.0 - alpha
    if tail_mass <= 0:
        return max(losses)

    pairs = sorted(
        zip(losses, probabilities),
        key=lambda x: x[0],
        reverse=True
    )

    remaining = tail_mass
    weighted_tail_loss = 0.0

    for loss, probability in pairs:
        if remaining <= 0:
            break

        used_probability = min(probability, remaining)
        weighted_tail_loss += loss * used_probability
        remaining -= used_probability

    if remaining > 1e-12:
        weighted_tail_loss += pairs[-1][0] * remaining

    return weighted_tail_loss / tail_mass


def _evaluate_candidates(
    demands: Sequence[float],
    probabilities: Sequence[float],
    current_chargers: int,
    max_additional_chargers: int,
    capacity_kwh_per_charger: float,
    charger_cost_aed: float,
    unserved_penalty_aed_per_kwh: float,
    overload_penalty_aed: float,
    risk_alpha: float,
    risk_weight: float,
) -> List[Dict]:
    candidates = []

    for total_chargers in range(
        current_chargers,
        current_chargers + max_additional_chargers + 1
    ):
        added_chargers = max(0, total_chargers - current_chargers)
        capacity = total_chargers * capacity_kwh_per_charger
        infrastructure_cost = added_chargers * charger_cost_aed

        scenario_losses = []
        scenario_unserved = []
        scenario_overloads = []

        for demand in demands:
            unserved = max(float(demand) - capacity, 0.0)
            overloaded = 1.0 if float(demand) > capacity else 0.0

            loss = (
                infrastructure_cost
                + unserved_penalty_aed_per_kwh * unserved
                + overload_penalty_aed * overloaded
            )

            scenario_losses.append(loss)
            scenario_unserved.append(unserved)
            scenario_overloads.append(overloaded)

        expected_cost = sum(
            p * loss
            for p, loss in zip(probabilities, scenario_losses)
        )

        expected_unserved = sum(
            p * value
            for p, value in zip(probabilities, scenario_unserved)
        )

        overload_probability = sum(
            p * value
            for p, value in zip(probabilities, scenario_overloads)
        )

        cvar = discrete_cvar(
            scenario_losses,
            probabilities,
            risk_alpha
        )

        risk_adjusted_objective = expected_cost + risk_weight * cvar

        candidates.append({
            "total_chargers": total_chargers,
            "added_chargers": added_chargers,
            "capacity_kwh": round(capacity, 3),
            "expected_cost_aed": round(expected_cost, 2),
            "expected_unserved_kwh": round(expected_unserved, 3),
            "overload_probability": round(overload_probability, 4),
            "cvar_aed": round(cvar, 2),
            "risk_adjusted_objective": round(risk_adjusted_objective, 2),
        })

    return candidates


def _apply_decision_gate(
    best: Dict,
    transfer_decision: str,
    uncertainty_ratio: float,
    monitor_uncertainty_threshold: float,
    current_chargers: int
):
    if transfer_decision == "ABSTAIN":
        return (
            "ABSTAIN",
            "Forecasting/transfer layer abstained, so the platform does not "
            "make an infrastructure commitment."
        )

    if uncertainty_ratio > monitor_uncertainty_threshold:
        return (
            "MONITOR",
            f"Forecast uncertainty is high "
            f"(uncertainty ratio={uncertainty_ratio:.2f}); continue monitoring "
            "before committing investment."
        )

    if best["total_chargers"] > current_chargers:
        return (
            "INVEST",
            f"Risk-aware planning recommends increasing chargers from "
            f"{current_chargers} to {best['total_chargers']}."
        )

    return (
        "MONITOR",
        "Current charger capacity is sufficient under the selected planning "
        "assumptions; continue monitoring."
    )


def _decision_explanation(
    *,
    decision: str,
    summary: str,
    transfer_decision: str,
    p10: float,
    p50: float,
    p90: float,
    uncertainty_ratio: float,
    monitor_uncertainty_threshold: float,
    method: str,
    risk_alpha: float,
    risk_weight: float,
    scenario_probabilities: Sequence[float],
    current_chargers: int,
    recommended_chargers: int,
    expected_cost_aed: float,
    expected_unserved_kwh: float,
    overload_probability: float,
    cvar_aed: float,
) -> Dict:
    """Return a trace of the exact optimizer rules and evidence used.

    This is a transparent rule trace, not a model attribution or SHAP output.
    It deliberately reports the observed values and triggered rules instead of
    inventing per-feature causal contributions.
    """
    if transfer_decision == "ABSTAIN":
        rule_id = "UPSTREAM_ABSTAIN"
    elif uncertainty_ratio > monitor_uncertainty_threshold:
        rule_id = "UNCERTAINTY_ABOVE_MONITOR_THRESHOLD"
    elif recommended_chargers > current_chargers:
        rule_id = "RISK_AWARE_CAPACITY_EXPANSION"
    else:
        rule_id = "CURRENT_CAPACITY_SUFFICIENT"

    gate_effect = (
        "BLOCKS_INFRASTRUCTURE_COMMITMENT"
        if transfer_decision == "ABSTAIN"
        else "PLANNING_ALLOWED_WITH_PROVIDED_FORECAST"
    )
    uncertainty_triggered = uncertainty_ratio > monitor_uncertainty_threshold
    plan_is_gated = transfer_decision == "ABSTAIN" or uncertainty_triggered
    factors = [
        {
            "name": "Forecast source decision",
            "value_display": transfer_decision,
            "effect": gate_effect,
            "detail": (
                "The upstream forecast marked this case ABSTAIN, so the "
                "infrastructure gate blocks a commitment."
                if transfer_decision == "ABSTAIN"
                else "The optimizer used this upstream decision as an input; "
                "it did not independently re-evaluate the transfer model."
            ),
        },
        {
            "name": "Forecast range",
            "value_display": f"P10 {p10:.2f} · P50 {p50:.2f} · P90 {p90:.2f} kWh",
            "effect": "PLANNING_INPUT",
            "detail": "These are the demand scenarios evaluated by the selected planning method.",
        },
        {
            "name": "Uncertainty ratio",
            "value_display": (
                f"{uncertainty_ratio:.2f} vs threshold "
                f"{monitor_uncertainty_threshold:.2f}"
            ),
            "effect": "TRIGGERS_MONITOR" if uncertainty_triggered else "BELOW_MONITOR_THRESHOLD",
            "detail": (
                (
                    "The P10-to-P90 spread is above the configured threshold. "
                    "It triggers the monitoring check, but the upstream ABSTAIN "
                    "rule takes precedence in the final decision."
                    if transfer_decision == "ABSTAIN"
                    else "The P10-to-P90 spread is above the configured threshold, so the optimizer selected MONITOR."
                )
                if uncertainty_triggered
                else "The P10-to-P90 spread did not trigger the configured monitoring rule."
            ),
        },
        {
            "name": "Risk-aware plan",
            "value_display": (
                f"Candidate: {recommended_chargers} total chargers "
                f"({max(0, recommended_chargers - current_chargers)} added)"
            ),
            "effect": (
                "DIAGNOSTIC_PLAN_ONLY"
                if plan_is_gated
                else "EXPANSION_SELECTED" if recommended_chargers > current_chargers
                else "NO_ADDITION_SELECTED"
            ),
            "detail": (
                f"The {method.upper()} objective selected the lowest risk-adjusted "
                "cost among the evaluated charger counts. "
                + (
                    f"The final {decision} gate means this candidate is diagnostic and is not an investment approval."
                    if plan_is_gated else "The decision gate permits this candidate to inform the recommendation."
                )
            ),
        },
        {
            "name": "Planning evidence",
            "value_display": (
                f"Expected cost AED {expected_cost_aed:,.2f} · CVaR AED "
                f"{cvar_aed:,.2f} · overload {overload_probability:.1%} · "
                f"unserved {expected_unserved_kwh:.2f} kWh"
            ),
            "effect": "SELECTED_SCENARIO_METRICS",
            "detail": (
                f"CVaR alpha={risk_alpha:.2f}, risk weight={risk_weight:.2f}; "
                f"scenario probabilities={list(scenario_probabilities)}. "
                "Costs depend on the displayed planning assumptions."
            ),
        },
    ]
    return {
        "method": "Explicit optimizer rule trace (not SHAP)",
        "rule_id": rule_id,
        "decision": decision,
        "summary": summary,
        "factors": factors,
    }


def optimize_infrastructure(
    p10: float,
    p50: float,
    p90: float,
    transfer_decision: str,
    current_chargers: int,
    max_additional_chargers: int,
    capacity_kwh_per_charger: float,
    charger_cost_aed: float,
    unserved_penalty_aed_per_kwh: float,
    overload_penalty_aed: float,
    risk_alpha: float,
    risk_weight: float,
    monitor_uncertainty_threshold: float,
    method: str = "cvar",
) -> Dict:
    """
    Infrastructure sizing using one of three planning methods:

    deterministic:
        Uses P50 only.

    stochastic:
        Uses P10/P50/P90 scenarios and minimizes expected cost.

    cvar:
        Uses P10/P50/P90 scenarios and minimizes
        expected cost + risk_weight * CVaR.

    Units:
        p10/p50/p90 = kWh demand over the forecast horizon.
        capacity_kwh_per_charger = usable kWh per charger over SAME horizon.
    """
    method = method.lower()

    if method == "deterministic":
        demands = [p50]
        probabilities = [1.0]
        effective_risk_weight = 0.0
    elif method == "stochastic":
        demands = [p10, p50, p90]
        probabilities = DEFAULT_SCENARIO_PROBABILITIES
        effective_risk_weight = 0.0
    elif method == "cvar":
        demands = [p10, p50, p90]
        probabilities = DEFAULT_SCENARIO_PROBABILITIES
        effective_risk_weight = risk_weight
    else:
        raise ValueError(
            "method must be deterministic, stochastic, or cvar"
        )

    uncertainty_ratio = (p90 - p10) / max(p50, 1e-9)

    candidates = _evaluate_candidates(
        demands=demands,
        probabilities=probabilities,
        current_chargers=current_chargers,
        max_additional_chargers=max_additional_chargers,
        capacity_kwh_per_charger=capacity_kwh_per_charger,
        charger_cost_aed=charger_cost_aed,
        unserved_penalty_aed_per_kwh=unserved_penalty_aed_per_kwh,
        overload_penalty_aed=overload_penalty_aed,
        risk_alpha=risk_alpha,
        risk_weight=effective_risk_weight,
    )

    best = min(
        candidates,
        key=lambda row: row["risk_adjusted_objective"]
    )

    final_decision, reason = _apply_decision_gate(
        best=best,
        transfer_decision=transfer_decision,
        uncertainty_ratio=uncertainty_ratio,
        monitor_uncertainty_threshold=monitor_uncertainty_threshold,
        current_chargers=current_chargers,
    )

    result = {
        "method": method,
        "scenario_probabilities": (
            probabilities if len(probabilities) > 1 else [1.0]
        ),
        "recommended_chargers": best["total_chargers"],
        "added_chargers": best["added_chargers"],
        "expected_cost_aed": best["expected_cost_aed"],
        "expected_unserved_kwh": best["expected_unserved_kwh"],
        "overload_probability": best["overload_probability"],
        "cvar_aed": best["cvar_aed"],
        "risk_adjusted_objective": best["risk_adjusted_objective"],
        "uncertainty_ratio": round(uncertainty_ratio, 4),
        "infrastructure_decision": final_decision,
        "reason": reason,
        "candidates": candidates,
    }
    result["decision_explanation"] = _decision_explanation(
        decision=final_decision,
        summary=reason,
        transfer_decision=transfer_decision,
        p10=p10,
        p50=p50,
        p90=p90,
        uncertainty_ratio=uncertainty_ratio,
        monitor_uncertainty_threshold=monitor_uncertainty_threshold,
        method=method,
        risk_alpha=risk_alpha,
        risk_weight=effective_risk_weight,
        scenario_probabilities=probabilities,
        current_chargers=current_chargers,
        recommended_chargers=best["total_chargers"],
        expected_cost_aed=best["expected_cost_aed"],
        expected_unserved_kwh=best["expected_unserved_kwh"],
        overload_probability=best["overload_probability"],
        cvar_aed=best["cvar_aed"],
    )
    return result


def compare_methods(
    p10: float,
    p50: float,
    p90: float,
    transfer_decision: str,
    current_chargers: int,
    max_additional_chargers: int,
    capacity_kwh_per_charger: float,
    charger_cost_aed: float,
    unserved_penalty_aed_per_kwh: float,
    overload_penalty_aed: float,
    risk_alpha: float,
    risk_weight: float,
    monitor_uncertainty_threshold: float,
) -> Dict:
    results = {}

    for method in ["deterministic", "stochastic", "cvar"]:
        results[method] = optimize_infrastructure(
            p10=p10,
            p50=p50,
            p90=p90,
            transfer_decision=transfer_decision,
            current_chargers=current_chargers,
            max_additional_chargers=max_additional_chargers,
            capacity_kwh_per_charger=capacity_kwh_per_charger,
            charger_cost_aed=charger_cost_aed,
            unserved_penalty_aed_per_kwh=unserved_penalty_aed_per_kwh,
            overload_penalty_aed=overload_penalty_aed,
            risk_alpha=risk_alpha,
            risk_weight=risk_weight,
            monitor_uncertainty_threshold=monitor_uncertainty_threshold,
            method=method,
        )

    return {
        "forecast": {
            "p10": p10,
            "p50": p50,
            "p90": p90,
            "uncertainty_ratio": round(
                (p90 - p10) / max(p50, 1e-9),
                4
            ),
        },
        "results": results,
    }


def sensitivity_analysis(
    p10: float,
    p50: float,
    p90: float,
    transfer_decision: str,
    current_chargers: int,
    max_additional_chargers: int,
    capacity_kwh_per_charger: float,
    charger_cost_aed: float,
    unserved_penalty_aed_per_kwh: float,
    overload_penalty_aed: float,
    monitor_uncertainty_threshold: float,
    alphas: Optional[Sequence[float]] = None,
    risk_weights: Optional[Sequence[float]] = None,
) -> List[Dict]:
    alphas = list(alphas or [0.80, 0.90, 0.95])
    risk_weights = list(risk_weights or [0.0, 0.25, 0.50, 1.00])

    rows = []

    for alpha in alphas:
        for weight in risk_weights:
            result = optimize_infrastructure(
                p10=p10,
                p50=p50,
                p90=p90,
                transfer_decision=transfer_decision,
                current_chargers=current_chargers,
                max_additional_chargers=max_additional_chargers,
                capacity_kwh_per_charger=capacity_kwh_per_charger,
                charger_cost_aed=charger_cost_aed,
                unserved_penalty_aed_per_kwh=unserved_penalty_aed_per_kwh,
                overload_penalty_aed=overload_penalty_aed,
                risk_alpha=float(alpha),
                risk_weight=float(weight),
                monitor_uncertainty_threshold=monitor_uncertainty_threshold,
                method="cvar",
            )

            rows.append({
                "risk_alpha": float(alpha),
                "risk_weight": float(weight),
                "recommended_chargers": result["recommended_chargers"],
                "added_chargers": result["added_chargers"],
                "expected_cost_aed": result["expected_cost_aed"],
                "expected_unserved_kwh": result["expected_unserved_kwh"],
                "overload_probability": result["overload_probability"],
                "cvar_aed": result["cvar_aed"],
                "risk_adjusted_objective": result[
                    "risk_adjusted_objective"
                ],
                "decision": result["infrastructure_decision"],
            })

    return rows

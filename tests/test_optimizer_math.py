import unittest

from app.optimizer import optimize_infrastructure


def optimize(p10, p50, p90, decision="LOCAL", method="cvar"):
    return optimize_infrastructure(
        p10=p10,
        p50=p50,
        p90=p90,
        transfer_decision=decision,
        current_chargers=0,
        max_additional_chargers=4,
        capacity_kwh_per_charger=100,
        charger_cost_aed=5,
        unserved_penalty_aed_per_kwh=2,
        overload_penalty_aed=0,
        risk_alpha=0.9,
        risk_weight=0.25,
        monitor_uncertainty_threshold=0.6,
        method=method,
    )


class OptimizerTests(unittest.TestCase):
    def test_deterministic_p50_case(self):
        result = optimize(50, 150, 250, method="deterministic")
        self.assertEqual(result["recommended_chargers"], 2)
        self.assertEqual(result["method"], "deterministic")
        self.assertEqual(result["expected_unserved_kwh"], 0)

    def test_stochastic_and_cvar_report_tail_metrics(self):
        stochastic = optimize(50, 100, 250, method="stochastic")
        cvar = optimize(50, 100, 250, method="cvar")
        self.assertIn("cvar_aed", stochastic)
        self.assertEqual(len(cvar["scenario_probabilities"]), 3)
        self.assertTrue(all(row["risk_adjusted_objective"] >= 0 for row in cvar["candidates"]))

    def test_abstain_gates_infrastructure_commitment(self):
        result = optimize(50, 400, 700, decision="ABSTAIN")
        self.assertEqual(result["infrastructure_decision"], "ABSTAIN")
        self.assertIn("abstained", result["reason"].lower())
        trace = result["decision_explanation"]
        self.assertEqual(trace["method"], "Explicit optimizer rule trace (not SHAP)")
        self.assertEqual(trace["rule_id"], "UPSTREAM_ABSTAIN")
        uncertainty = next(row for row in trace["factors"] if row["name"] == "Uncertainty ratio")
        self.assertEqual(uncertainty["effect"], "TRIGGERS_MONITOR")
        self.assertIn("upstream ABSTAIN", uncertainty["detail"])
        plan = next(row for row in trace["factors"] if row["name"] == "Risk-aware plan")
        self.assertEqual(plan["effect"], "DIAGNOSTIC_PLAN_ONLY")

    def test_high_uncertainty_trace_explains_monitor(self):
        result = optimize(50, 400, 700, decision="LOCAL")
        self.assertEqual(result["infrastructure_decision"], "MONITOR")
        trace = result["decision_explanation"]
        self.assertEqual(trace["rule_id"], "UNCERTAINTY_ABOVE_MONITOR_THRESHOLD")
        uncertainty = next(row for row in trace["factors"] if row["name"] == "Uncertainty ratio")
        self.assertIn("optimizer selected MONITOR", uncertainty["detail"])
        plan = next(row for row in trace["factors"] if row["name"] == "Risk-aware plan")
        self.assertEqual(plan["effect"], "DIAGNOSTIC_PLAN_ONLY")


if __name__ == "__main__":
    unittest.main(verbosity=2)

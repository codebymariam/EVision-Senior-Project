"""EV Growth & Infrastructure Outlook — equation, unit and decision-rule tests (pure, no database)."""

import copy
import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import ev_outlook as eo  # noqa: E402

FLAT = [1 / 24] * 24
PEAKY = [0.0] * 6 + [0.05] * 4 + [0.1] * 2 + [0.05] * 8 + [0.0] * 4   # sums to 1.0


def ctx(**over):
    c = {"context": "TEST", "label": "TEST", "default_start_year": 2026,
         "measured_baseline": {"status": "MEASURED", "annual_kwh": 36000.0, "coverage_days": 365, "note": "test"},
         "derived_profile": {"shares": PEAKY, "source": "test", "design_day_factor_suggested": 1.0},
         "settings": {"tariff_aed_per_kwh": None, "emission_factor_kg_per_kwh": 0.243, "operating_start_hour": 0, "operating_end_hour": 24,
                      "demand_charge_aed_per_kw_month": None, "demand_charge_basis": None, "availability": None},
         "emission_label": "test", "capacity_defaults": {"existing_kw": 20.0, "existing_chargers": 2, "availability": 1.0,
                                                          "added_charger_kw": 10.0, "electrical_limit_kw": None, "base_load_kw": None,
                                                          "max_additional_chargers": 6, "source": "test"}}
    c.update(over)
    return c


def scen(**over):
    s = {"name": "t", "horizon_years": 5, "start_year": 2026, "baseline": {"mode": "MEASURED"},
         # implied = 40 · 0.5 · 1 · 6 · 300 = 36,000 kWh/yr = the measured baseline (reconciled)
         "current": {"fleet_vehicles": 40, "participation": 0.5, "sessions_per_vehicle_day": 1.0, "kwh_per_session": 6.0, "operating_days_per_year": 300},
         "scenarios": {k: {"fleet_growth_pct_per_year": 0.0} for k in eo.KEYS},
         "load": {"profile_mode": "DERIVED", "design_day_factor": 1.0, "peak_days_per_year": 0, "pressure_threshold": 0.8}}
    for k, v in over.items():
        s[k] = v
    return s


def costs(**over):
    c = {"capex_per_charger_aed": 10000, "install_per_charger_aed": 5000, "opex_per_charger_year_aed": 500, "discount_rate": 0.0,
         "asset_life_years": 10, "lead_time_months": 0, "unserved_penalty_aed_per_kwh": 5.0}
    c.update(over)
    return c


class EnergyTests(unittest.TestCase):
    def test_no_growth_means_no_change_and_no_double_counting(self):
        r = eo.evaluate(scen(), ctx())
        self.assertEqual(r["baseline"]["projection_basis"], "ANCHORED")
        for p in r["scenarios"]:
            for row in p["rows"]:
                self.assertAlmostEqual(row["annual_kwh"], 36000.0, places=1)

    def test_anchored_energy_scales_with_activity_only(self):
        s = scen(scenarios={k: {"fleet_milestones": [{"year": 2031, "vehicles": 80}]} for k in eo.KEYS})
        r = eo.evaluate(s, ctx())
        self.assertAlmostEqual(r["scenarios"][1]["rows"][-1]["annual_kwh"], 72000.0, places=1)   # fleet ×2 → energy ×2, not ×2 + baseline

    def test_bottom_up_formula(self):
        s = scen(baseline={"mode": "BOTTOM_UP"})
        r = eo.evaluate(s, ctx())
        self.assertAlmostEqual(r["baseline"]["annual_kwh"], 40 * 0.5 * 1.0 * 6.0 * 300)
        self.assertEqual(r["baseline"]["projection_basis"], "BOTTOM_UP")

    def test_mismatch_is_not_rescaled_and_blocks_decisions(self):
        s = scen()
        s["current"]["kwh_per_session"] = 12.0          # implies 72,000 vs 36,000 measured (+100 %)
        r = eo.evaluate(s, ctx())
        self.assertEqual(r["reconciliation"]["status"], "MISMATCH")
        self.assertEqual(r["baseline"]["projection_basis"], "BOTTOM_UP_UNRECONCILED")
        self.assertAlmostEqual(r["scenarios"][1]["rows"][0]["annual_kwh"], 72000.0, places=1)   # declared inputs as given
        self.assertEqual(r["decision"]["action"], "ABSTAIN")

    def test_reconciled_within_tolerance_reports_calibration_factor(self):
        s = scen()
        s["current"]["kwh_per_session"] = 6.6           # +10 %
        r = eo.evaluate(s, ctx())
        self.assertEqual(r["reconciliation"]["status"], "RECONCILED")
        self.assertAlmostEqual(r["reconciliation"]["calibration_factor"], 36000 / 39600, places=4)

    def test_growth_rate_path(self):
        self.assertAlmostEqual(eo.fleet_path(100, {"fleet_milestones": [], "fleet_growth_pct_per_year": 10}, 2026, 3)[-1], 133.1)

    def test_milestones_interpolate_then_hold(self):
        p = eo.fleet_path(100, {"fleet_milestones": [{"year": 2028, "vehicles": 200}]}, 2026, 4)
        self.assertEqual(p, [150.0, 200.0, 200.0, 200.0])

    def test_co2_and_cost_units(self):
        c = ctx()
        c["settings"] = {**c["settings"], "tariff_aed_per_kwh": 0.5}
        s = scen(emissions_change_pct_per_year=-10.0)
        r = eo.evaluate(s, c)
        row = r["scenarios"][1]["rows"][0]
        self.assertAlmostEqual(row["cost_aed"], 18000.0)
        self.assertAlmostEqual(row["co2_t"], 36000 * 0.243 * 0.9 / 1000, places=3)

    def test_tariff_not_set_gives_no_cost(self):
        r = eo.evaluate(scen(), ctx())
        self.assertIsNone(r["scenarios"][0]["rows"][0]["cost_aed"])
        self.assertEqual(r["financial"]["tariff_label"], "Tariff not set")


class LoadAndCapacityTests(unittest.TestCase):
    def test_day_split_conserves_annual_energy(self):
        E, D, P, rho = 50000.0, 300, 20, 1.5
        typ = eo.day_split(E, D, P, rho)
        self.assertAlmostEqual((D - P) * typ + P * rho * typ, E)

    def test_design_hour_is_rho_typical_max_share(self):
        s = scen(load={"profile_mode": "DERIVED", "design_day_factor": 1.5, "peak_days_per_year": 20, "pressure_threshold": 0.8})
        r = eo.evaluate(s, ctx())
        typ = 36000 / (280 + 1.5 * 20)
        self.assertAlmostEqual(r["scenarios"][1]["rows"][0]["design_hour_kwh"], 1.5 * typ * 0.1, places=3)

    def test_capacity_availability_on_chargers_and_electrical_limit(self):
        cap = {"existing_kw": 20, "availability": 0.8, "added_charger_kw": 10, "electrical_limit_kw": 30, "base_load_kw": 15}
        self.assertAlmostEqual(eo.capacity_kwh(cap, 0), 15.0)          # min(0.8·20 = 16, 30 − 15 = 15)
        self.assertFalse(eo.feasible(cap, 0)[0])                        # 20 + 15 > 30
        cap["base_load_kw"] = 0
        self.assertAlmostEqual(eo.capacity_kwh(cap, 1), 24.0)          # min(0.8·30, 30)
        self.assertTrue(eo.feasible(cap, 1)[0])
        self.assertFalse(eo.feasible(cap, 2)[0])

    def test_pressure_and_utilization_definitions(self):
        r = eo.evaluate(scen(), ctx())
        row = r["scenarios"][1]["rows"][0]
        self.assertAlmostEqual(row["capacity_pressure"], row["design_hour_kwh"] / 20.0, places=3)
        self.assertAlmostEqual(row["utilization"], 36000 / (20.0 * 24 * 300), places=4)

    def test_utilization_uses_operating_window(self):
        c = ctx()
        c["settings"] = {**c["settings"], "operating_start_hour": 6, "operating_end_hour": 22}
        r = eo.evaluate(scen(), c)
        self.assertAlmostEqual(r["scenarios"][1]["rows"][0]["utilization"], 36000 / (20.0 * 16 * 300), places=4)

    def test_unserved_energy(self):
        self.assertEqual(eo.unserved(36000, 300, 0, 1.0, PEAKY, 1e6), 0.0)
        # flat profile, typical day 120 kWh → 5 kWh per hour; capacity 4 → 1 kWh/h short × 24 h × 300 days
        self.assertAlmostEqual(eo.unserved(36000, 300, 0, 1.0, FLAT, 4.0), 7200.0)

    def test_chargers_needed_respects_electrical_limit(self):
        cap = {"existing_kw": 20, "availability": 1.0, "added_charger_kw": 10, "electrical_limit_kw": None, "base_load_kw": None}
        self.assertEqual(eo.chargers_needed(cap, 35.0), 2)
        cap["electrical_limit_kw"] = 30
        self.assertIsNone(eo.chargers_needed(cap, 35.0))

    def test_unknown_profile_keeps_energy_but_withholds_capacity_results(self):
        r = eo.evaluate(scen(load={"profile_mode": "UNKNOWN"}), ctx(derived_profile=None))
        row = r["scenarios"][1]["rows"][0]
        self.assertIsNotNone(row["annual_kwh"])
        self.assertIsNone(row["design_hour_kwh"])
        self.assertIsNone(row["capacity_pressure"])
        self.assertEqual(r["decision"]["action"], "ABSTAIN")

    def test_hypothetical_profile_is_normalised(self):
        s = scen(load={"profile_mode": "HYPOTHETICAL", "hourly_shares": [2] * 24})
        v = eo.validate(s, ctx(derived_profile=None))
        self.assertAlmostEqual(sum(v["load"]["hourly_shares"]), 1.0)


class DemandChargeTests(unittest.TestCase):
    def _r(self, basis):
        c = ctx()
        c["settings"] = {**c["settings"], "demand_charge_aed_per_kw_month": 20.0, "demand_charge_basis": basis}
        return eo.evaluate(scen(), c)

    def test_applied_only_with_hourly_average_convention(self):
        r = self._r("HOURLY_AVERAGE_KW")
        row = r["scenarios"][1]["rows"][0]
        self.assertAlmostEqual(row["demand_charge_aed_upper"], round(row["design_hour_kwh"] * 20 * 12, 0), places=0)
        r = self._r("SUBHOURLY_15MIN")
        self.assertIsNone(r["scenarios"][1]["rows"][0]["demand_charge_aed_upper"])
        self.assertFalse(r["financial"]["demand_charge_applied"])


class ExpansionAndDecisionTests(unittest.TestCase):
    def growth(self, pct=40.0, **over):
        return scen(scenarios={k: {"fleet_growth_pct_per_year": pct} for k in eo.KEYS}, costs=costs(**over))

    def test_zero_penalty_prefers_no_expansion(self):
        r = eo.evaluate(self.growth(unserved_penalty_aed_per_kwh=0.0), ctx())
        self.assertEqual(r["expansion"]["choice"]["added_chargers"], 0)
        self.assertEqual(r["decision"]["action"], "MONITOR")

    def test_high_penalty_prefers_expansion_and_needs_engineering_review(self):
        r = eo.evaluate(self.growth(unserved_penalty_aed_per_kwh=1000.0), ctx())
        self.assertGreater(r["expansion"]["choice"]["added_chargers"], 0)
        self.assertEqual(r["decision"]["action"], "EXPAND_CONDITIONAL")
        self.assertIn("ENGINEERING_REVIEW_REQUIRED", r["decision"]["flags"])

    def test_lead_time_delays_added_capacity(self):
        a = eo.evaluate(self.growth(unserved_penalty_aed_per_kwh=1000.0, lead_time_months=0), ctx())
        b = eo.evaluate(self.growth(unserved_penalty_aed_per_kwh=1000.0, lead_time_months=24), ctx())
        self.assertEqual(b["expansion"]["first_year_with_added_capacity"], 2026 + 3)
        x = a["expansion"]["candidates"][2]["by_scenario"][1]["unserved_kwh_total"]
        y = b["expansion"]["candidates"][2]["by_scenario"][1]["unserved_kwh_total"]
        self.assertGreater(y, x)

    def test_provisional_baseline_never_expands(self):
        c = ctx(measured_baseline={"status": "PROVISIONAL", "annual_kwh": 36000.0, "coverage_days": 100, "note": "short"})
        r = eo.evaluate(self.growth(unserved_penalty_aed_per_kwh=1000.0), c)
        self.assertEqual(r["decision"]["action"], "MONITOR")
        self.assertIn("PROVISIONAL_BASELINE", r["decision"]["flags"])

    def test_missing_costs_withhold_expansion(self):
        s = self.growth()
        s["costs"] = {}
        r = eo.evaluate(s, ctx())
        self.assertEqual(r["expansion"]["status"], "UNAVAILABLE")
        self.assertEqual(r["decision"]["action"], "ABSTAIN")

    def test_objective_identity(self):
        r = eo.evaluate(self.growth(unserved_penalty_aed_per_kwh=50.0), ctx())
        lam = r["scenario"]["risk"]["risk_weight"]
        for c in r["expansion"]["candidates"]:
            self.assertAlmostEqual(c["objective_aed"], c["pv_capital_aed"] + c["expected_pv_unserved_aed"] + lam * c["cvar_pv_unserved_aed"], delta=2)
            self.assertGreaterEqual(c["cvar_pv_unserved_aed"] + 1, c["expected_pv_unserved_aed"])

    def test_never_outputs_invest(self):
        for pen in (0.0, 50.0, 1000.0):
            blob = json.dumps(eo.evaluate(self.growth(unserved_penalty_aed_per_kwh=pen), ctx()))
            self.assertNotIn('"INVEST"', blob)
            self.assertIn("not probabilities", blob)

    def test_trigger_interpolates_crossing(self):
        r = eo.evaluate(self.growth(pct=20.0, unserved_penalty_aed_per_kwh=0.0), ctx())
        base = r["scenarios"][1]
        trig = r["decision"]["trigger"]
        if trig and not trig["already_above"]:
            ys = [row for row in base["rows"] if row["year"] in (trig["year"] - 1, trig["year"])]
            self.assertTrue(ys[0]["fleet_vehicles"] <= trig["fleet_vehicles"] <= ys[-1]["fleet_vehicles"])

    def test_weights_must_sum_to_one(self):
        with self.assertRaises(eo.OutlookError):
            eo.validate(scen(weights={"low": 0.5, "base": 0.5, "high": 0.5}), ctx())

    def test_declared_baseline_requires_source(self):
        with self.assertRaises(eo.OutlookError):
            eo.validate(scen(baseline={"mode": "DECLARED", "declared_annual_kwh": 1000}), ctx())

    def test_example_template_is_labelled_and_valid(self):
        t = eo.example_template(ctx())
        self.assertTrue(t["is_example"])
        self.assertIn("Example only", t["name"])
        eo.evaluate(t, ctx())

    def test_sensitivity_symmetry_for_linear_drivers(self):
        r = eo.evaluate(self.growth(), ctx())
        s = next(x for x in r["sensitivity"] if x["parameter"] == "Energy per session")
        self.assertAlmostEqual(s["annual_kwh_high"] - s["annual_kwh_base"], s["annual_kwh_base"] - s["annual_kwh_low"], delta=2)


if __name__ == "__main__":
    unittest.main()

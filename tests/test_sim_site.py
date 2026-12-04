"""Virtual charging site (v18.4.1): SDP-conformant equations, target-hour awareness, research demo, trust rule,
forecast↔actual matching and isolation of acceptance-test injections."""

import math
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from app import sim_site
from app import site_optimizer as opt
from app.team2_planning import cvar

T0 = datetime(2026, 10, 1, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)


def fcd(h, p50, lo=None, hi=None):
    lo = p50 if lo is None else lo
    hi = p50 if hi is None else hi
    return {"forecast_id": h, "horizon_hours": h, "origin": T0.isoformat(), "issued_at": T0.isoformat(),
            "target_hour_end": (T0 + h * H).isoformat(), "p10_kwh": lo, "p50_kwh": p50, "p90_kwh": hi,
            "interval80_lower_kwh": lo, "interval80_upper_kwh": hi}


def batch(p50=5.0, lo=4.0, hi=6.0):
    return [fcd(h, p50, lo, hi) for h in (1, 6, 24)]


class ForecastRevisionTests(unittest.TestCase):
    @staticmethod
    def stored_forecast(origin_hour, horizon, p50, forecast_id):
        origin = T0 + H * origin_hour
        target = origin + H * horizon
        return SimpleNamespace(
            id=forecast_id, origin=origin, issued_at=origin, target_hour_end=target,
            horizon_hours=horizon, p10_kwh=max(0, p50 - 2), p50_kwh=p50,
            p90_kwh=p50 + 2, interval80_lower_kwh=max(0, p50 - 3),
            interval80_upper_kwh=p50 + 3, model_name="model", model_version="v1",
            model_run_id="run", calibration_method="test", training_origin=T0,
        )

    def test_same_target_reforecast_keeps_older_predictions(self):
        # At 08:00, fresh +1 targets 09:00. Earlier +6 (03:00), +24 (previous day 09:00)
        # target precisely 09:00, so both should be preserved when available.
        current = T0 + 8 * H
        old24 = self.stored_forecast(-15, 24, 16.0, 1)
        old6 = self.stored_forecast(3, 6, 19.0, 2)
        new1 = self.stored_forecast(8, 1, 22.0, 3)
        # Different target +24 remains independent.
        other = self.stored_forecast(8, 24, 40.0, 4)
        future_origin = self.stored_forecast(9, 1, 99.0, 5)
        old_target = self.stored_forecast(1, 1, 3.0, 6)
        batch = [sim_site._fc(new1), sim_site._fc(other)]
        result = sim_site.revisions_for_latest_batch(batch,
                                                       [old24, old6, new1, other, future_origin, old_target], current)
        self.assertEqual(len(result), 2)
        r = result[0]
        self.assertEqual(r["latest"]["p50_kwh"], 22.0)
        self.assertEqual([(f["horizon_hours"], f["p50_kwh"]) for f in r["earlier"]], [(24, 16.0), (6, 19.0)])
        self.assertEqual(result[1]["earlier"], [])

    def test_new_reading_matures_prior_prediction_and_generates_revision_view(self):
        # 08:00 reading arrives: compare it with the forecast issued at 07:00;
        # show the 09:00 target as updated at 08:00 vs its earlier 03:00 forecast.
        received = [SimpleNamespace(timestamp_hour=T0 + i * H, energy_kwh=float(i + 10),
                                    is_bootstrap=(i <= 6), received_at=T0 + i * H + timedelta(minutes=1))
                    for i in range(6, 9)]
        forecast_8 = self.stored_forecast(7, 1, 15.0, 8)
        forecast_9_old = self.stored_forecast(3, 6, 18.0, 9)
        forecast_9_new = self.stored_forecast(8, 1, 22.0, 10)
        past_future = self.stored_forecast(9, 1, 999.0, 11)
        existing = [forecast_9_old, forecast_8, forecast_9_new, past_future]
        with patch.object(sim_site, "readings", return_value=received), \
             patch.object(sim_site, "forecasts", return_value=existing), \
             patch.object(sim_site, "latest_batch", return_value=[sim_site._fc(forecast_9_new)]):
            view = sim_site.timeline(object(), hours=3)
        self.assertEqual(view["simulated_clock"], (T0 + 8 * H).isoformat())
        pair = next(p for p in view["pairs_h1"] if p["target_hour_end"] == (T0 + 8 * H).isoformat())
        self.assertEqual((pair["p50_kwh"], pair["actual_kwh"]), (15.0, 18.0))
        revised = view["forecast_revisions"][0]
        self.assertEqual(revised["target_hour_end"], (T0 + 9 * H).isoformat())
        self.assertEqual(revised["latest"]["p50_kwh"], 22.0)
        self.assertEqual([f["p50_kwh"] for f in revised["earlier"]], [18.0])
        self.assertNotIn(999.0, [f["p50_kwh"] for f in revised["earlier"]])

    def test_no_future_origin_or_stale_latest_batch(self):
        current = T0 + 8 * H
        stale = self.stored_forecast(7, 1, 10.0, 10)
        future = self.stored_forecast(9, 1, 12.0, 11)
        self.assertEqual(sim_site.revisions_for_latest_batch([sim_site._fc(stale)], [stale], current), [])
        self.assertEqual(sim_site.revisions_for_latest_batch([sim_site._fc(future)], [future], current), [])


class CapacityEquationTests(unittest.TestCase):
    def test_availability_scales_charger_power_only(self):
        cfg = opt.validate_config({"chargers": 2, "charger_kw": 7.4, "port_kw": 7.4, "availability": 0.85})
        self.assertAlmostEqual(opt.hourly_capacity_kwh(cfg, 2), 0.85 * 7.4 * 2)

    def test_electrical_limit_is_not_scaled_by_availability(self):
        # min(a·P·n, F − B) · 1 h — the limit binds at exactly F − B, never a·F.
        cfg = opt.validate_config({"charger_kw": 22, "port_kw": 22, "availability": 0.9, "electrical_limit_kw": 20})
        self.assertAlmostEqual(opt.hourly_capacity_kwh(cfg, 4), 20.0)
        cfg_b = opt.validate_config({**cfg, "base_load_kw": 5})
        self.assertAlmostEqual(opt.hourly_capacity_kwh(cfg_b, 4), 15.0)

    def test_ports_limit_charger_power(self):
        cfg = opt.validate_config({"charger_kw": 22, "ports_per_charger": 2, "port_kw": 7.4})
        self.assertAlmostEqual(opt.per_charger_kw(cfg), 14.8)

    def test_unknown_limit_applies_no_electrical_bound_and_is_flagged(self):
        cfg = opt.validate_config({})
        self.assertIsNone(opt.electrical_headroom_kw(cfg))
        self.assertTrue(any("UNKNOWN" in n for n in opt.capacity_notes(cfg)))
        cfg_f = opt.validate_config({"electrical_limit_kw": 50})
        self.assertTrue(any("Base site load B UNKNOWN" in n for n in opt.capacity_notes(cfg_f)))

    def test_design_constraint_includes_base_load(self):
        cfg = opt.validate_config({"charger_kw": 7.4, "port_kw": 7.4, "electrical_limit_kw": 20, "base_load_kw": 6})
        self.assertTrue(opt.design_feasible(cfg, 1)[0])        # 7.4 + 6 ≤ 20
        self.assertFalse(opt.design_feasible(cfg, 2)[0])       # 14.8 + 6 > 20

    def test_invalid_inputs_rejected(self):
        for bad in ({"availability": 2}, {"discount_rate": 0.9}, {"base_load_kw": -1}, {"scenario_weights": "x"}):
            with self.assertRaises(opt.SiteConfigError):
                opt.validate_config(bad)


class CostConventionTests(unittest.TestCase):
    def test_crf_zero_rate_is_straight_line(self):
        self.assertAlmostEqual(opt.capital_recovery_factor(0.0, 8), 1 / 8)

    def test_crf_positive_rate(self):
        r, n = 0.08, 10
        self.assertAlmostEqual(opt.capital_recovery_factor(r, n), r * (1 + r) ** n / ((1 + r) ** n - 1))

    def test_period_alignment_to_one_hour(self):
        cfg = opt.validate_config({"capex_per_charger": 8760, "installation_per_charger": 0, "opex_per_charger_year": 8760,
                                   "planning_years": 1, "discount_rate": 0})
        k = opt.period_cost(cfg, 2)
        self.assertAlmostEqual(k["capital"], 2.0)   # 2 × 8760 × CRF(0,1)=1 ÷ 8760
        self.assertAlmostEqual(k["opex"], 2.0)


class CvarTests(unittest.TestCase):
    def test_cvar_matches_tail_mean(self):
        self.assertAlmostEqual(cvar([0, 10, 100], [0.2, 0.6, 0.2], 0.8), 100.0)
        self.assertAlmostEqual(cvar([0, 10, 100], [0.2, 0.6, 0.2], 0.6), 55.0)

    def test_three_point_alphas_reported_as_identical_tail(self):
        rep = opt.alpha_tail_report([0.2, 0.6, 0.2], [0, 10, 100])
        self.assertTrue(rep["identical_tail"])
        self.assertEqual(len(set(rep["cvar"].values())), 1)
        rep2 = opt.alpha_tail_report([0.3, 0.4, 0.3], [0, 10, 100], alphas=(0.5, 0.9))
        self.assertFalse(rep2["identical_tail"])

    def test_sensitivity_collapses_identical_alpha_rows(self):
        cfg = opt.validate_config({"chargers": 1})
        s = opt.demo_sensitivity(cfg, fcd(6, 9.0, 7.0, 11.0))
        alpha_rows = [r for r in s if r["variant"].startswith("α")]
        self.assertEqual(len(alpha_rows), 1)
        self.assertTrue(alpha_rows[0]["identical"])


class AwarenessTests(unittest.TestCase):
    def test_never_invest_for_any_trust_or_shortfall(self):
        cfg = opt.validate_config({"chargers": 1})
        for t in ("LOCAL", "ABSTAIN", "NOT_EVALUATED", "UNAVAILABLE"):
            r = opt.target_hour_awareness(cfg, batch(50.0, 40.0, 60.0), trust_action=t, trust_reason="x")
            self.assertIn(r["action"], ("MONITOR", "ABSTAIN"))
            self.assertIsNone(r["investment_recommendation"])
            self.assertIn("withheld", r["withheld"])

    def test_trust_abstain_maps_to_monitor_review(self):
        r = opt.target_hour_awareness(opt.validate_config({}), batch(), trust_action="ABSTAIN", trust_reason="lost")
        self.assertEqual((r["action"], r["rule"]), ("MONITOR", "TRUST_ABSTAIN_REVIEW"))
        self.assertEqual(r["trust_to_action"], "Trust ABSTAIN → action MONITOR (review)")

    def test_not_evaluated_and_missing_forecast_abstain(self):
        cfg = opt.validate_config({})
        self.assertEqual(opt.target_hour_awareness(cfg, batch(), trust_action="NOT_EVALUATED", trust_reason="few")["action"], "ABSTAIN")
        self.assertEqual(opt.target_hour_awareness(cfg, [], trust_action="LOCAL", trust_reason="ok")["rule"], "NO_FORECAST")

    def test_each_target_hour_analysed_separately_never_summed(self):
        cfg = opt.validate_config({"chargers": 1, "charger_kw": 5, "port_kw": 5, "availability": 1.0})
        b = [fcd(1, 3.0, 2.0, 4.0), fcd(6, 4.5, 3.0, 6.0), fcd(24, 6.0, 5.5, 7.0)]
        r = opt.target_hour_awareness(cfg, b, trust_action="LOCAL", trust_reason="ok")
        risks = {x["horizon_hours"]: x["risk"] for x in r["target_hours"]}
        self.assertEqual(risks, {1: "WITHIN_CAPACITY", 6: "UPPER_BOUND_EXCEEDS_CAPACITY", 24: "CAPACITY_SHORT_AT_LOWER_BOUND"})
        self.assertEqual(len(r["target_hours"]), 3)


class ResearchDemoTests(unittest.TestCase):
    def test_demo_is_non_operational_one_hour(self):
        cfg = opt.validate_config({"chargers": 1})
        r = opt.research_demo(cfg, fcd(6, 9.0, 7.0, 11.0), trust_action="ABSTAIN", trust_reason="x")
        self.assertFalse(r["operational"])
        self.assertNotIn("action", r)
        self.assertEqual(r["evaluation_period"], "one target hour (Δt = 1 h)")
        self.assertIn("HYPOTHETICAL", r["reason"])

    def test_objective_components_by_hand(self):
        cfg = opt.validate_config({"chargers": 1, "charger_kw": 5, "port_kw": 5, "availability": 1.0, "max_additional_chargers": 1,
                                   "capex_per_charger": 8760, "installation_per_charger": 0, "opex_per_charger_year": 0,
                                   "planning_years": 1, "discount_rate": 0, "unserved_penalty_per_kwh": 10,
                                   "overload_penalty_per_event": 2, "risk_weight": 1.0, "cvar_alpha": 0.9})
        rows = opt.evaluate_hour(cfg, fcd(1, 6.0, 5.0, 8.0))
        r0, r1 = rows
        # n=1: cap 5 → unserved low 0, central 1, high 3 → Q = 0, 12, 32; E = 0.6·12 + 0.2·32 = 13.6; CVaR_0.9 = 32
        self.assertAlmostEqual(r0["expected_recourse"], 13.6)
        self.assertAlmostEqual(r0["cvar_recourse"], 32.0)
        self.assertAlmostEqual(r0["objective_cvar"], 13.6 + 32.0)
        # n=2: cap 10, no shortfall; capital 8760·1 ÷ 8760 = 1 per hour
        self.assertAlmostEqual(r1["capital_cost"], 1.0)
        self.assertAlmostEqual(r1["objective_cvar"], 1.0)
        self.assertGreaterEqual(r0["cvar_recourse"], r0["expected_recourse"])

    def test_infeasible_when_limit_and_base_load_exclude_all(self):
        cfg = opt.validate_config({"chargers": 1, "electrical_limit_kw": 5, "base_load_kw": 2})
        self.assertEqual(opt.research_demo(cfg, fcd(1, 3.0), trust_action="LOCAL", trust_reason="ok")["status"], "INFEASIBLE")


def pair(i, actual, p50, s24, s168=None):
    t = T0 + i * H
    return {"target_hour_end": t.isoformat(), "origin": (t - H).isoformat(), "actual_kwh": actual, "p50_kwh": p50,
            "lower": p50 - 1, "upper": p50 + 1, "seasonal24_kwh": s24, "seasonal168_kwh": s168}


def pairs_all(model_err, base_err, n=60):
    # actual = 0 so errors are exactly representable (boundary test at the 2 % margin)
    p = [pair(i, 0.0, model_err, base_err, base_err * 2) for i in range(n)]
    return {1: p, 6: p, 24: p}


class TrustRuleTests(unittest.TestCase):
    def test_local_when_model_beats_baseline_by_margin(self):
        r = sim_site.trust_rule(pairs_all(0.50, 1.00), batch(5, 4, 6), 5.0, False)
        self.assertEqual(r["overall"], "LOCAL")

    def test_abstain_when_model_does_not_beat_baseline_by_two_percent(self):
        r = sim_site.trust_rule(pairs_all(0.99, 1.00), batch(5, 4, 6), 5.0, False)   # 1 % better only
        self.assertEqual(r["overall"], "ABSTAIN")
        self.assertIn("does not beat", r["overall_reason"])

    def test_margin_boundary(self):
        self.assertEqual(sim_site.trust_rule(pairs_all(0.98, 1.00), batch(5, 4, 6), 5.0, False)["overall"], "LOCAL")

    def test_not_evaluated_below_min_pairs(self):
        r = sim_site.trust_rule(pairs_all(0.1, 1.0, n=sim_site.TRUST_MIN_PAIRS - 1), batch(), 5.0, False)
        self.assertEqual(r["overall"], "NOT_EVALUATED")

    def test_anomaly_and_width_rules_abstain(self):
        self.assertEqual(sim_site.trust_rule(pairs_all(0.1, 1.0), batch(), 5.0, True)["overall"], "ABSTAIN")
        wide = batch(5.0, 0.0, 12.0)    # width 12 > 2 × 5
        r = sim_site.trust_rule(pairs_all(0.1, 1.0), wide, 5.0, False)
        self.assertEqual(r["overall"], "ABSTAIN")
        self.assertIn("training mean", r["overall_reason"])

    def test_precedence_abstain_over_not_evaluated(self):
        p = pairs_all(0.99, 1.0)
        p[24] = p[24][:10]
        self.assertEqual(sim_site.trust_rule(p, batch(), 5.0, False)["overall"], "ABSTAIN")

    def test_comparison_uses_same_hours(self):
        p = [pair(i, 5.0, 5.5, 6.0 if i < 30 else None) for i in range(60)]
        r = sim_site.trust_rule({1: p, 6: p, 24: p}, batch(), 5.0, False)
        self.assertEqual(r["horizons"]["1"]["n_pairs"], 60)
        self.assertAlmostEqual(r["horizons"]["1"]["best_baseline_mae_kwh"], 1.0)
        self.assertAlmostEqual(r["horizons"]["1"]["model_mae_kwh"], 0.5)

    def test_acceptance_injections_are_isolated(self):
        inj = SimpleNamespace(raw_payload={"record": {"data_source": "simulator_fault_injector.py (negative energy)"}}, timestamp_text="x")
        real = SimpleNamespace(raw_payload={"record": {"data_source": "Hourly simulator"}}, timestamp_text="x")
        self.assertTrue(sim_site.is_acceptance_record(inj))
        self.assertFalse(sim_site.is_acceptance_record(real))


def fc(origin, h, p50=5.0, issued=None):
    return SimpleNamespace(id=hash((origin, h)) % 10_000, origin=origin, issued_at=issued or origin, target_hour_end=origin + h * H,
                           horizon_hours=h, p10_kwh=p50 - 1, p50_kwh=p50, p90_kwh=p50 + 1, interval80_lower_kwh=p50 - 1.5,
                           interval80_upper_kwh=p50 + 1.5, model_name="m", model_version="v", model_run_id="r", calibration_method="c",
                           training_origin=origin)


def reading(t, kwh, received=None, boot=False):
    return SimpleNamespace(timestamp_hour=t, energy_kwh=kwh, received_at=received or t, is_bootstrap=boot)


class MatchingTests(unittest.TestCase):
    def test_matching_requires_actual_received_after_issue(self):
        f = fc(T0, 1, issued=T0 + timedelta(minutes=1))
        late = reading(T0 + H, 5.5, received=T0 + timedelta(minutes=2))
        early = reading(T0 + H, 5.5, received=T0)
        self.assertEqual(len(sim_site.matured_pairs([late], [f])[1]), 1)
        self.assertEqual(len(sim_site.matured_pairs([early], [f])[1]), 0)

    def test_seasonal_baselines_only_use_readings_known_at_origin(self):
        o = T0 + 200 * H
        rs = [reading(T0 + i * H, float(i)) for i in range(0, 230)]
        p = sim_site.matured_pairs(rs, [fc(o, 24)])[24][0]
        self.assertEqual(p["seasonal24_kwh"], 200.0)
        self.assertEqual(p["seasonal168_kwh"], 56.0)


if __name__ == "__main__":
    unittest.main()

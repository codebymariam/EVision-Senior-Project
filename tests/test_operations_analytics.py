"""Operator analytics (pure) and planning store tests: formulas, operating windows, no future leakage, store isolation."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import ops_analytics as oa  # noqa: E402
from app import planning_store as ps  # noqa: E402

UTC = timezone.utc


def hours(n, start=datetime(2026, 9, 1, 0, tzinfo=UTC), kwh=lambda i: 5.0):
    return [oa.Hour(start + timedelta(hours=i + 1), kwh(i), "SIMULATED_LIVE") for i in range(n)]


class ConversionTests(unittest.TestCase):
    def test_co2_and_cost(self):
        self.assertAlmostEqual(oa.co2_kg(100, 0.243), 24.3)
        self.assertIsNone(oa.cost_aed(100, None))
        self.assertAlmostEqual(oa.cost_aed(100, 0.3), 30.0)

    def test_demand_charge_needs_matching_convention(self):
        self.assertFalse(oa.demand_charge(10, None, None, peak_estimate_basis="HOURLY_AVERAGE_KW")["applied"])
        self.assertFalse(oa.demand_charge(10, 20, "SUBHOURLY_15MIN", peak_estimate_basis="HOURLY_AVERAGE_KW")["applied"])
        self.assertFalse(oa.demand_charge(None, 20, "HOURLY_AVERAGE_KW", peak_estimate_basis="NONE")["applied"])
        d = oa.demand_charge(10, 20, "HOURLY_AVERAGE_KW", peak_estimate_basis="HOURLY_AVERAGE_KW")
        self.assertTrue(d["applied"])
        self.assertAlmostEqual(d["aed"], 200.0)

    def test_operating_window(self):
        self.assertEqual(oa.operating_hours_per_day(0, 24), 24)
        self.assertEqual(oa.operating_hours_per_day(7, 22), 15)
        self.assertEqual(oa.operating_hours_per_day(20, 6), 10)
        self.assertTrue(oa.in_operating_window(23, 20, 6))
        self.assertFalse(oa.in_operating_window(12, 20, 6))


class TotalsTests(unittest.TestCase):
    def test_today_is_local_dubai_day(self):
        # hour ending 2026-09-01 21:00 UTC starts 00:00 local on 2 Sep (UTC+4)
        hs = hours(24, start=datetime(2026, 9, 1, 0, tzinfo=UTC))
        t = oa.energy_totals(hs, hs[-1].end_utc)
        self.assertEqual(t["today_local_date"], "2026-09-02")
        self.assertEqual(t["today_hours"], 4)          # local 00:00–03:00 on 2 Sep
        self.assertAlmostEqual(t["last24h_kwh"], 120.0)

    def test_nothing_after_clock_is_counted(self):
        hs = hours(48)
        clock = hs[23].end_utc
        t = oa.energy_totals(hs, clock)
        self.assertAlmostEqual(t["last7d_kwh"], 24 * 5.0)


class UtilizationTests(unittest.TestCase):
    def test_all_day(self):
        u = oa.utilization(hours(24), 10.0, (0, 24))
        self.assertAlmostEqual(u["value"], 0.5)
        self.assertEqual(u["operating_hours"], 24)

    def test_operating_window_excludes_off_hours(self):
        hs = hours(24, start=datetime(2026, 9, 1, 20, tzinfo=UTC), kwh=lambda i: 8.0 if 6 <= i < 18 else 1.0)
        u = oa.utilization(hs, 10.0, (6, 18))       # local 06–18 = first 12 hours after local midnight
        self.assertEqual(u["operating_hours"], 12)
        self.assertAlmostEqual(u["value"], 0.8)
        self.assertAlmostEqual(u["energy_outside_window_kwh"], 12.0)

    def test_monthly_utilization(self):
        self.assertAlmostEqual(oa.monthly_utilization(242 * 24 * 31 * 0.1, "2025-12", 242, 24), 0.1)
        self.assertIsNone(oa.monthly_utilization(100, "2025-12", None, 24))


class AnomalyTests(unittest.TestCase):
    def week_pattern(self, weeks=6, spike_at=None, spike=40.0):
        n = weeks * 168
        return hours(n, kwh=lambda i: (spike if i == spike_at else 5.0 + (i % 24) * 0.2 + ((i // 24) % 3) * 0.05))

    def test_planted_spike_is_flagged(self):
        n = 6 * 168
        hs = self.week_pattern(spike_at=n - 5)
        flags = oa.robust_flags(hs, timedelta(days=7), hs[-1].end_utc)
        self.assertTrue(any(f["hour_ending_utc"] == hs[n - 5].end_utc.isoformat() and f["direction"] == "HIGH" for f in flags))

    def test_flags_use_earlier_readings_only(self):
        n = 6 * 168
        base = self.week_pattern()
        later_spike = self.week_pattern(spike_at=n - 1)
        clock = base[n - 10].end_utc
        a = oa.robust_flags(base, timedelta(days=7), clock)
        b = oa.robust_flags(later_spike, timedelta(days=7), clock)
        self.assertEqual(a, b)

    def test_unusual_month_seasonal_pattern_not_flagged_but_anomaly_is(self):
        months, vals = [], []
        for y in (2022, 2023, 2024):
            for m in range(1, 13):
                months.append(f"{y}-{m:02d}")
                vals.append(1000 * (2.0 if m in (8, 9) else 1.0) * (1 + 0.02 * ((m * 7 + y) % 5)))
        self.assertEqual(oa.unusual_months(months, vals), [])
        vals[-3] *= 3                                    # 2024-10 tripled
        flagged = oa.unusual_months(months, vals)
        self.assertEqual([f["month"] for f in flagged], ["2024-10"])

    def test_outside_forecast_range(self):
        pairs = [{"target_hour_end": "2026-09-30T10:00:00+00:00", "actual_kwh": 9, "p50_kwh": 5, "lower": 3, "upper": 7},
                 {"target_hour_end": "2026-09-30T11:00:00+00:00", "actual_kwh": 5, "p50_kwh": 5, "lower": 3, "upper": 7}]
        out = oa.outside_forecast_range(pairs, "2026-09-30T00:00:00+00:00")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["direction"], "HIGH")


class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        s = ps.validate_settings({})
        self.assertIsNone(s["tariff_aed_per_kwh"])
        self.assertEqual(s["emission_factor_kg_per_kwh"], 0.243)
        self.assertEqual(s["emission_factor_class"], "DOCUMENTED_ESTIMATE")
        self.assertEqual(ps.settings_labels(s)["tariff"], "Tariff not set")

    def test_demand_charge_both_or_neither(self):
        with self.assertRaises(ps.SettingsError):
            ps.validate_settings({"demand_charge_aed_per_kw_month": 20})
        with self.assertRaises(ps.SettingsError):
            ps.validate_settings({"demand_charge_aed_per_kw_month": 20, "demand_charge_basis": "MONTHLY_GUESS"})
        ps.validate_settings({"demand_charge_aed_per_kw_month": 20, "demand_charge_basis": "SUBHOURLY_15MIN"})

    def test_edited_factor_becomes_operator_declared(self):
        self.assertEqual(ps.validate_settings({"emission_factor_kg_per_kwh": 0.4})["emission_factor_class"], "OPERATOR_DECLARED")

    def test_invalid_values_rejected(self):
        for bad in ({"tariff_aed_per_kwh": -1}, {"operating_start_hour": 30}, {"availability": 2}):
            with self.assertRaises(ps.SettingsError):
                ps.validate_settings(bad)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["EVISION_KU_PLANNING_DB"] = f"sqlite:///{self.tmp.name}/ku.sqlite"

    def tearDown(self):
        os.environ.pop("EVISION_KU_PLANNING_DB", None)
        self.tmp.cleanup()

    def test_ku_store_is_separate_and_versioned(self):
        with ps.ku_session() as s:
            self.assertTrue(str(s.get_bind().url).startswith("sqlite"))
            a = ps.save_settings(s, "KU:MAIN", {"tariff_aed_per_kwh": 0.3}, "t")
            b = ps.save_settings(s, "KU:MAIN", {"tariff_aed_per_kwh": 0.35}, "t")
            self.assertEqual((a["version"], b["version"]), (1, 2))
            self.assertEqual(ps.get_settings(s, "KU:SAN")["version"], 0)
            sc = ps.save_scenario(s, "KU:MAIN", {"name": "x"}, "t")
            sc2 = ps.save_scenario(s, "KU:MAIN", {"name": "x2"}, "t", sc["scenario_id"])
            self.assertEqual(sc2["version"], 2)
            self.assertEqual(len(ps.list_scenarios(s, "KU:MAIN")), 1)
            self.assertTrue(ps.delete_scenario(s, "KU:MAIN", sc["scenario_id"], "t"))
            self.assertEqual(ps.list_scenarios(s, "KU:MAIN"), [])

    def test_refuses_evision_ku_as_store(self):
        os.environ["EVISION_KU_PLANNING_DB"] = "postgresql://u:p@localhost/evision_ku"
        with self.assertRaises(RuntimeError):
            ps.ku_session()


if __name__ == "__main__":
    unittest.main()

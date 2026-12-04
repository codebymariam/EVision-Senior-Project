import csv
import importlib.util
import unittest
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.team1_handoff import (
    gated_forecast_details,
    join_monitor_invest_episode,
    load_team1_handoff,
    outcomes_available_as_of,
)
from app.team1_metrics import emissions_kg, evaluate_aligned_simulator_forecasts
from app.team1_simulator_forecast import Team1QuantileForecaster


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEAM1_ROOT = PROJECT_ROOT / "integrations" / "team1"
SIM_ROOT = TEAM1_ROOT / "alia_logger"
SEED_CSV = SIM_ROOT / "results" / "run1" / "SYNTHETIC_completed_hours.csv"
LATEST_CSV = (
    SIM_ROOT / "results" / "run1" / "benchmark" / "hybrid_flag_only" / "latest_forecasts.csv"
)


def load_alia_generator():
    path = SIM_ROOT / "source" / "live_logger_simulator.py"
    spec = importlib.util.spec_from_file_location("test_alia_logger_simulator", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Team1IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = load_team1_handoff(PROJECT_ROOT)

    def test_handoff_exports_and_historical_data_are_present(self):
        self.assertEqual(len(self.assets["forecasts"]), 2016)
        self.assertEqual(len(self.assets["outcomes"]), 2016)
        self.assertEqual(len(self.assets["urbanev"]), 40320)
        self.assertEqual(len(self.assets["events"]), 24192)
        self.assertIn("ACN_PROXY_V1", self.assets["passport"])

    def test_historical_outcomes_are_hidden_until_available_at(self):
        forecast = self.assets["forecasts"].iloc[0]
        outcome = self.assets["outcomes"].set_index("record_id").loc[forecast["record_id"]]
        available_at = pd.Timestamp(outcome["available_at"])
        before = outcomes_available_as_of(
            self.assets["forecasts"], self.assets["outcomes"], available_at - pd.Timedelta(microseconds=1)
        )
        at_time = outcomes_available_as_of(
            self.assets["forecasts"], self.assets["outcomes"], available_at
        )
        self.assertNotIn(forecast["record_id"], set(before["record_id"]))
        self.assertIn(forecast["record_id"], set(at_time["record_id"]))

    def test_gate_uses_only_selected_source_and_abstain_has_no_forecast(self):
        transfer = gated_forecast_details({
            "gate_action": "TRANSFER", "TRANSFER_p50": 12, "TRANSFER_fixed_lo": 8,
            "TRANSFER_fixed_hi": 16, "LOCAL_p50": 99, "LOCAL_fixed_lo": 90,
            "LOCAL_fixed_hi": 110,
        })
        self.assertEqual(transfer["forecast_source"], "TRANSFER")
        self.assertEqual(transfer["p50_kwh"], 12)
        local = gated_forecast_details({
            "gate_action": "LOCAL", "TRANSFER_p50": 12, "TRANSFER_fixed_lo": 8,
            "TRANSFER_fixed_hi": 16, "LOCAL_p50": 22, "LOCAL_fixed_lo": 18,
            "LOCAL_fixed_hi": 26,
        })
        self.assertEqual(local["forecast_source"], "LOCAL")
        self.assertEqual(local["p50_kwh"], 22)
        abstain = gated_forecast_details({"gate_action": "ABSTAIN", "LOCAL_p50": 22})
        self.assertIsNone(abstain["p50_kwh"])
        self.assertIsNone(abstain["forecast_source"])

    def test_monitor_invest_episode_joins_on_source_clock_keys(self):
        joined = join_monitor_invest_episode(
            self.assets["events"], self.assets["urbanev"], "GATED_2"
        )
        self.assertEqual(len(joined), 7)
        self.assertTrue(joined["gate_action"].notna().all())
        self.assertTrue((joined["forecast_task"] == joined["task"]).all())
        self.assertTrue((joined["source_clock_time"] == joined["origin"]).all())

    def test_seed_fits_and_matches_team1_smoke_forecast_artifact(self):
        with SEED_CSV.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 2402)
        for row in rows:
            row["energy_kwh"] = float(row["energy_kwh"])
        model = Team1QuantileForecaster().fit(rows)
        prediction = model.predict(rows)
        expected = pd.read_csv(LATEST_CSV).sort_values("horizon").reset_index(drop=True)
        observed = pd.DataFrame(prediction["forecasts"]).sort_values("horizon_hours").reset_index(drop=True)
        for actual_column, expected_column in (
            ("p10_kwh", "P10_kWh"),
            ("p50_kwh", "P50_kWh"),
            ("p90_kwh", "P90_kWh"),
            ("interval80_lower_kwh", "lower80_kWh"),
            ("interval80_upper_kwh", "upper80_kWh"),
        ):
            np.testing.assert_allclose(
                observed[actual_column].to_numpy(),
                expected[expected_column].to_numpy(),
                rtol=0,
                atol=1e-8,
            )
        self.assertEqual(set(observed["horizon_hours"]), {1, 6, 24})
        self.assertEqual(set(observed["data_mode"]), {"SIMULATED"})

    def test_next_completed_simulated_hour_produces_fresh_forecasts(self):
        with SEED_CSV.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        for row in rows:
            row["energy_kwh"] = float(row["energy_kwh"])

        module = load_alia_generator()
        drift = 0.0
        zone = ZoneInfo("Asia/Dubai")
        for row in rows:
            end = pd.Timestamp(row["timestamp_hour"]).to_pydatetime()
            interval_start = (end - timedelta(hours=1)).astimezone(zone)
            drift = module.next_drift(drift, interval_start)
        latest_end = pd.Timestamp(rows[-1]["timestamp_hour"]).to_pydatetime()
        next_end = latest_end + timedelta(hours=1)
        next_start = (next_end - timedelta(hours=1)).astimezone(zone)
        next_drift = module.next_drift(drift, next_start)
        next_row = {
            "timestamp_hour": next_end.isoformat(),
            "energy_kwh": round(module.generate_reading(next_start, next_drift, 9.5), 2),
        }
        result = Team1QuantileForecaster().fit(rows).predict(rows + [next_row])
        self.assertEqual(pd.Timestamp(result["origin"]), pd.Timestamp(next_end))
        self.assertEqual(
            [pd.Timestamp(point["target_hour_end"]) for point in result["forecasts"]],
            [pd.Timestamp(next_end + timedelta(hours=h)) for h in (1, 6, 24)],
        )

    def test_exact_post_issue_alignment_and_emissions_arithmetic(self):
        forecast = {
            "horizon_hours": 1,
            "issued_at": "2026-01-01T00:05:00+00:00",
            "target_hour_end": "2026-01-01T01:00:00+00:00",
            "p50_kwh": 8.0,
            "interval80_lower_kwh": 6.0,
            "interval80_upper_kwh": 10.0,
        }
        reading = {
            "timestamp_hour": "2026-01-01T01:00:00+00:00",
            "received_at": "2026-01-01T01:01:00+00:00",
            "energy_kwh": 10.0,
        }
        metrics = evaluate_aligned_simulator_forecasts([forecast], [reading])
        self.assertEqual(metrics["metrics_by_horizon"]["1"]["n_aligned_forecasts"], 1)
        self.assertEqual(metrics["metrics_by_horizon"]["1"]["current_error_kwh"], 2.0)
        self.assertEqual(emissions_kg(10, 0.4), 4.0)
        self.assertAlmostEqual(emissions_kg(10, 0.243), 2.43)
        with self.assertRaises(ValueError):
            emissions_kg(float("nan"), 0.4)

    def test_unaligned_or_pre_issue_reading_does_not_score(self):
        forecast = {
            "horizon_hours": 6,
            "issued_at": "2026-01-01T00:05:00+00:00",
            "target_hour_end": "2026-01-01T06:00:00+00:00",
            "p50_kwh": 8.0,
            "interval80_lower_kwh": 6.0,
            "interval80_upper_kwh": 10.0,
        }
        pre_issue = {
            "timestamp_hour": "2026-01-01T06:00:00+00:00",
            "received_at": "2026-01-01T00:04:00+00:00",
            "energy_kwh": 10.0,
        }
        offset_mismatch = {
            "timestamp_hour": "2026-01-01T06:00:01+00:00",
            "received_at": "2026-01-01T06:01:00+00:00",
            "energy_kwh": 10.0,
        }
        metrics = evaluate_aligned_simulator_forecasts([forecast], [pre_issue, offset_mismatch])
        self.assertEqual(metrics["metrics_by_horizon"]["6"]["n_aligned_forecasts"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

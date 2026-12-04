import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.forecasting import infer_forecast


class ForecastMathTests(unittest.TestCase):
    def test_supported_horizons_return_ordered_energy_quantiles_and_explanation(self):
        now = datetime(2026, 9, 27, 12, tzinfo=timezone.utc)
        inputs = [
            {
                "id": index + 1,
                "timestamp": now - timedelta(minutes=5 * (5 - index)),
                "power_kw": float(4 + index),
                "data_mode": "SIMULATED",
            }
            for index in range(5)
        ]
        for horizon in (1, 6, 24):
            result = infer_forecast(inputs, horizon, now)
            self.assertLessEqual(result["p10"], result["p50"])
            self.assertLessEqual(result["p50"], result["p90"])
            self.assertEqual(result["forecast_time"], now + timedelta(hours=horizon))
            self.assertEqual(result["data_mode"], "SIMULATED")
            self.assertEqual(result["model_name"], "EVisionRollingBaseline")
            self.assertTrue(result["model_version"])
            self.assertTrue(result["explanations"])
            self.assertIn("not SHAP", result["explanation_method"])
            self.assertIn("not SHAP", result["explanation_text"])

    def test_live_ku_input_is_labelled_as_inferred(self):
        now = datetime.now(timezone.utc)
        result = infer_forecast([{
            "id": 1,
            "timestamp": now - timedelta(seconds=5),
            "power_kw": 8.0,
            "data_mode": "LIVE KU",
        }], 1, now)
        self.assertEqual(result["data_mode"], "KU INFERRED")

    def test_mixed_input_modes_are_not_mislabelled_as_live_or_single_source(self):
        now = datetime(2026, 9, 27, 12, tzinfo=timezone.utc)
        points = [
            {
                "id": 1,
                "timestamp": now - timedelta(minutes=5),
                "power_kw": 5.0,
                "data_mode": "HISTORICAL",
            },
            {
                "id": 2,
                "timestamp": now - timedelta(minutes=1),
                "power_kw": 7.0,
                "data_mode": "LIVE KU",
            },
        ]
        result = infer_forecast(points, 1, now)
        self.assertEqual(result["data_mode"], "MIXED INPUTS")
        self.assertIn("HISTORICAL", result["data_source"])
        self.assertIn("LIVE KU", result["data_source"])

    def test_time_of_day_explanation_uses_configured_site_timezone(self):
        now = datetime(2026, 9, 27, 12, tzinfo=timezone.utc)
        site_timezone = ZoneInfo("Asia/Dubai")
        target_hour = (now + timedelta(hours=1)).astimezone(site_timezone).hour
        matching_points = []
        for days_ago in (1, 2, 3):
            local = datetime(
                2026, 9, 27 - days_ago, target_hour, 0,
                tzinfo=site_timezone,
            )
            matching_points.append({
                "id": days_ago,
                "timestamp": local.astimezone(timezone.utc),
                "power_kw": 8.0,
                "data_mode": "HISTORICAL",
            })
        matching_points.extend([
            {
                "id": 10 + index,
                "timestamp": now - timedelta(minutes=3 - index),
                "power_kw": 4.0 + index,
                "data_mode": "HISTORICAL",
            }
            for index in range(3)
        ])
        result = infer_forecast(
            matching_points, 1, now, timezone_name="Asia/Dubai"
        )
        time_feature = next(
            feature for feature in result["explanations"]
            if feature["feature"] == "Time of day"
        )
        self.assertIn(f"{target_hour:02d}:00", time_feature["human_text"])

    def test_no_readings_and_unsupported_horizon_fail_explicitly(self):
        with self.assertRaises(ValueError):
            infer_forecast([], 1)
        with self.assertRaises(ValueError):
            infer_forecast([{"power_kw": 1, "timestamp": datetime.now(timezone.utc)}], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)

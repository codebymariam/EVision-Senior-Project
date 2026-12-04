import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.measurement_validation import validate_measurement


class MeasurementValidationTests(unittest.TestCase):
    def measurement(self, **updates):
        values = {
            "power_kw": 7.0,
            "energy_kwh": 0.4,
            "voltage_v": 230.0,
            "current_a": 30.0,
            "timestamp": datetime.now(timezone.utc),
        }
        values.update(updates)
        return SimpleNamespace(**values)

    def test_normal_reading_passes_bounded_sanity_rules(self):
        accepted, reasons, score = validate_measurement(self.measurement())
        self.assertTrue(accepted)
        self.assertEqual(reasons, [])
        self.assertEqual(score, 0.95)

    def test_999_kw_is_rejected_with_power_out_of_range_reason(self):
        accepted, reasons, score = validate_measurement(
            self.measurement(power_kw=999.0)
        )
        self.assertFalse(accepted)
        self.assertIn("POWER_OUT_OF_RANGE", reasons)
        self.assertEqual(score, 0.20)


if __name__ == "__main__":
    unittest.main(verbosity=2)

import unittest
from datetime import datetime, timedelta, timezone

from app.forecast_evaluation import is_aligned_measurement_window


class ForecastEvaluationTests(unittest.TestCase):
    def test_regular_completed_window_is_aligned(self):
        start = datetime(2026, 9, 27, 12, tzinfo=timezone.utc)
        timestamps = [start + timedelta(minutes=minute) for minute in (0, 10, 20, 30)]
        self.assertTrue(
            is_aligned_measurement_window(
                timestamps, start, start + timedelta(minutes=30)
            )
        )

    def test_sparse_or_uncovered_window_is_not_scored(self):
        start = datetime(2026, 9, 27, 12, tzinfo=timezone.utc)
        sparse = [start, start + timedelta(minutes=30)]
        self.assertFalse(
            is_aligned_measurement_window(
                sparse, start, start + timedelta(minutes=30)
            )
        )
        uncovered = [
            start + timedelta(minutes=20),
            start + timedelta(minutes=25),
            start + timedelta(minutes=30),
        ]
        self.assertFalse(
            is_aligned_measurement_window(
                uncovered, start, start + timedelta(minutes=30)
            )
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)

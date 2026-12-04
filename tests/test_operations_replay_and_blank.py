"""v19.0 additions: KU operator analytics respect Replay (no look-ahead); blank outlook scenarios hold no invented values."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import ev_outlook as eo  # noqa: E402
from app import operations_api as api  # noqa: E402


class _DB:
    """Read-only fake: db.get returns the replay row; any write would raise AttributeError."""
    def __init__(self, row):
        self.row = row

    def get(self, model, key):
        return self.row


def _series():
    months = [f"2025-{m:02d}" for m in range(1, 13)]
    return SimpleNamespace(months=list(months), values=[float(i * 100) for i in range(1, 13)], scope_label="test",
                           covered_asset_ids=[], excluded_months=[], reason=None)


class KUReplayTests(unittest.TestCase):
    def test_historical_mode_shows_all_months(self):
        with mock.patch("app.ku_service.campus_series", return_value=_series()):
            ser = api._ku_series(_DB(None), "MAIN")
        self.assertEqual(ser.months[-1], "2025-12")

    def test_replay_hides_months_after_the_replay_clock(self):
        row = SimpleNamespace(mode="REPLAY", cutoff="2025-06", revealed_count=2)
        with mock.patch("app.ku_service.campus_series", return_value=_series()):
            ser = api._ku_series(_DB(row), "MAIN")
        self.assertEqual(ser.months[-1], "2025-08")
        self.assertEqual(len(ser.months), len(ser.values))
        self.assertTrue(all(m <= "2025-08" for m in ser.months))

    def test_replay_view_does_not_create_state(self):
        db = _DB(None)
        self.assertEqual(api.ku_replay_view(db, "SAN"), {"mode": "HISTORICAL", "visible_through": None})
        self.assertFalse(hasattr(db, "add"))


class BlankScenarioTests(unittest.TestCase):
    CTX = {"default_start_year": 2026, "settings": {}, "derived_profile": None,
           "capacity_defaults": {"existing_kw": 14.8, "existing_chargers": 2, "added_charger_kw": 7.4}}

    def test_blank_drivers_are_rejected_not_assumed(self):
        blank = {"name": "New scenario", "baseline": {"mode": "BOTTOM_UP"},
                 "current": {"fleet_vehicles": 0, "participation": 0, "sessions_per_vehicle_day": 0, "kwh_per_session": 0,
                             "operating_days_per_year": 365},
                 "scenarios": {k: {} for k in ("low", "base", "high")}, "load": {"profile_mode": "UNKNOWN"}}
        with self.assertRaises(eo.OutlookError):
            eo.validate(blank, self.CTX)

    def test_missing_growth_is_required(self):
        s = {"name": "x", "baseline": {"mode": "BOTTOM_UP"},
             "current": {"fleet_vehicles": 10, "participation": 0.5, "sessions_per_vehicle_day": 0.5, "kwh_per_session": 10,
                         "operating_days_per_year": 365},
             "scenarios": {k: {} for k in ("low", "base", "high")}, "load": {"profile_mode": "UNKNOWN"}}
        with self.assertRaises(eo.OutlookError) as cm:
            eo.validate(s, self.CTX)
        self.assertIn("fleet_growth_pct_per_year", str(cm.exception))


if __name__ == "__main__":
    unittest.main()

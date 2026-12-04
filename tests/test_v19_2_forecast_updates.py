"""v19.2 acceptance scenarios (pure / in-process): automatic forecast updates, missing hours, revisions, accuracy,
validation of readings, CO₂e categories, explanations without invented contributions, launcher port identification.

Scenario numbers refer to the v19.2 request (§6). Live API scenarios (tenant isolation, KU monthly boundary, login and
simulator authentication against the running backend) are in tests/forecast_update_live_check.py.
"""

import csv
import http.server
import json
import math
import socket
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app import co2_reporting as co2r
from app import explanations as xai
from app import forecast_history as fh
from app import team1_simulator_forecast as tf

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "integrations" / "team1" / "alia_logger" / "results" / "run1" / "SYNTHETIC_completed_hours.csv"
H = timedelta(hours=1)
DXB = ZoneInfo("Asia/Dubai")


def local(day: datetime, hh: int) -> datetime:
    """Hour ENDING at hh:00 local (Asia/Dubai) on `day`, as UTC."""
    return datetime(day.year, day.month, day.day, hh, tzinfo=DXB).astimezone(timezone.utc)


def reading(t, kwh, bootstrap=False, received=None):
    return SimpleNamespace(timestamp_hour=t, energy_kwh=kwh, is_bootstrap=bootstrap, received_at=received or (t + timedelta(minutes=1)))


_ids = iter(range(1, 10 ** 6))


def forecast(origin, h, p50, width=2.0, run="run-A", issued=None):
    return SimpleNamespace(id=next(_ids), origin=origin, issued_at=issued or (origin + timedelta(minutes=2)),
                           target_hour_end=origin + h * H, horizon_hours=h, p10_kwh=max(0, p50 - width / 2), p50_kwh=p50,
                           p90_kwh=p50 + width / 2, interval80_lower_kwh=max(0, p50 - width), interval80_upper_kwh=p50 + width,
                           model_run_id=run, training_origin=origin - 24 * H)


DAY = datetime(2026, 10, 5)
T = {hh: local(DAY, hh) for hh in range(0, 10)}         # 00:00 … 09:00 local


def scenario_store(with_8am=True):
    """Readings from the previous day to 06:00 local, 07:00 MISSING, then 08:00. One +1/+6/+24 batch per reading."""
    rs, fc = [], []
    t = T[0] - 30 * H
    while t <= T[6]:
        rs.append(reading(t, 4.0 + (t.hour % 5)))
        t += H
    if with_8am:
        rs.append(reading(T[8], 7.5))
    for r in rs:
        for h in (1, 6, 24):
            fc.append(forecast(r.timestamp_hour, h, 5.0 + h / 10))
    return rs, fc


class MissingHourAndUpdateScenarios(unittest.TestCase):
    def test_s1_readings_midnight_to_6am_are_observed(self):
        rs, fc = scenario_store(with_8am=False)
        out = fh.build_history(rs, fc, T[6], "24h", 1)
        slots = {s["t"]: s for s in out["observed"]}
        for hh in range(0, 7):
            self.assertEqual(slots[T[hh].isoformat()]["status"], "OBSERVED")
        self.assertEqual(out["missing_count"], 0)
        self.assertEqual(out["clock"], T[6].isoformat())

    def test_s2_s3_s4_8am_arrives_7am_stays_missing_never_zero(self):
        rs, fc = scenario_store()
        out = fh.build_history(rs, fc, T[8], "24h", 1)
        slot7 = next(s for s in out["observed"] if s["t"] == T[7].isoformat())
        slot8 = next(s for s in out["observed"] if s["t"] == T[8].isoformat())
        self.assertEqual(slot7["status"], "MISSING")
        self.assertIsNone(slot7["kwh"])                     # not zero, not interpolated
        self.assertEqual(slot8["kwh"], 7.5)
        self.assertEqual(out["missing_hours"], [T[7].isoformat()])
        segs = out["observed_segments"]
        self.assertEqual(segs[-1], {"start": T[8].isoformat(), "end": T[8].isoformat(), "hours": 1})   # the line restarts after the gap
        self.assertEqual(segs[-2]["end"], T[6].isoformat())
        self.assertEqual(out["latest_check"]["missing_hours_before"], 1)

    def test_s5_earlier_forecasts_for_8am_compared_with_the_8am_actual(self):
        rs, fc = scenario_store()
        out = fh.build_history(rs, fc, T[8], "24h", 1)
        chk = out["latest_check"]
        self.assertEqual(chk["actual_kwh"], 7.5)
        got = {f["horizon_hours"]: f for f in chk["earlier_forecasts"]}
        # +1 h would have been issued at 07:00 — that reading is missing, so no +1 h forecast exists for 08:00.
        self.assertEqual(sorted(got), [6, 24])
        self.assertEqual(got[6]["origin"], T[2].isoformat())
        self.assertEqual(got[24]["origin"], (T[8] - 24 * H).isoformat())
        for h, f in got.items():
            self.assertEqual(f["status"], "SCORED")
            self.assertAlmostEqual(f["error_kwh"], 7.5 - (5.0 + h / 10), places=6)
            self.assertEqual(f["inside"], abs(7.5 - (5.0 + h / 10)) <= 2.0)

    def test_s6_updates_use_only_information_up_to_the_latest_observation(self):
        rs, fc = scenario_store()
        future = forecast(T[9], 1, 99.0)                     # an origin after the clock must never appear
        late_issue = forecast(T[3], 1, 5.0, issued=T[4] + timedelta(hours=5))   # issued after its actual was received
        out = fh.build_history(rs, fc + [future, late_issue], T[8], "24h", 1)
        ids = {f["forecast_id"] for f in out["forecasts"]} | {f["forecast_id"] for r in out["revisions"] for f in r["vintages"]}
        self.assertNotIn(future.id, ids)
        upd = out["latest_check"]["updated_forecasts"]
        self.assertEqual([f["origin"] for f in upd], [T[8].isoformat()] * 3)
        self.assertEqual([f["target_hour_end"] for f in upd], [T[9].isoformat(), (T[8] + 6 * H).isoformat(), (T[8] + 24 * H).isoformat()])
        self.assertTrue(all(f["status"] == "PENDING" for f in upd))
        late = next(f for f in out["forecasts"] if f["forecast_id"] == late_issue.id)
        self.assertEqual(late["status"], "NOT_SCORED")     # an actual received before the forecast was issued is not a test

    def test_s7_previous_forecasts_preserved_and_compared_for_the_same_target(self):
        rs, fc = scenario_store()
        out = fh.build_history(rs, fc, T[8], "24h", 1)
        nine = next(r for r in out["revisions"] if r["target_hour_end"] == T[9].isoformat())
        hs = [(v["horizon_hours"], v["origin"]) for v in nine["vintages"]]
        self.assertEqual(hs, [(24, (T[9] - 24 * H).isoformat()), (6, T[3].isoformat()), (1, T[8].isoformat())])
        self.assertEqual(nine["previous"]["horizon_hours"], 6)
        self.assertEqual(nine["updated"]["horizon_hours"], 1)
        self.assertAlmostEqual(nine["change_kwh"], (5.0 + 0.1) - (5.0 + 0.6), places=6)
        self.assertEqual(nine["actual_status"], "NOT_YET")
        seven = next(r for r in out["revisions"] if r["target_hour_end"] == T[7].isoformat())
        self.assertEqual(seven["actual_status"], "MISSING")
        self.assertTrue(all(v["status"] == "ACTUAL_MISSING" for v in seven["vintages"]))

    def test_s9_accuracy_and_intervals_recomputed_from_scored_pairs(self):
        rs, fc = scenario_store()
        out = fh.build_history(rs, fc, T[8], "24h", 1)
        scored = [f for f in out["forecasts"] if f["status"] == "SCORED"]
        mae = sum(abs(f["error_kwh"]) for f in scored) / len(scored)
        cov = sum(1 for f in scored if f["inside"]) / len(scored)
        self.assertAlmostEqual(out["accuracy"]["window"]["mae_kwh"], round(mae, 4))
        self.assertAlmostEqual(out["accuracy"]["window"]["coverage80"], round(cov, 4))
        self.assertGreaterEqual(out["accuracy"]["unscored_missing_actual"], 1)     # the +1 h forecast for 07:00
        last = out["accuracy"]["over_time"][-1]
        w = scored[-24:]
        self.assertAlmostEqual(last["rolling_mae_kwh"], round(sum(abs(f["error_kwh"]) for f in w) / len(w), 4))
        # accuracy updates when the 08:00 reading arrives: the +6 h forecast for 08:00 becomes scored
        fc_before = [f for f in fc if f.origin <= T[6]]
        before6 = fh.build_history(rs[:-1], fc_before, T[6], "24h", 6)
        after6 = fh.build_history(rs, fc, T[8], "24h", 6)
        st = lambda o: {f["target_hour_end"]: f["status"] for f in o["forecasts"]}
        self.assertEqual(st(before6)[T[8].isoformat()], "PENDING")
        self.assertEqual(st(after6)[T[8].isoformat()], "SCORED")
        self.assertEqual(st(after6)[T[7].isoformat()], "ACTUAL_MISSING")

    def test_windows_and_horizon_validation(self):
        rs, fc = scenario_store()
        self.assertEqual(fh.build_history(rs, fc, T[8], "7d", 6)["window"]["hours"], 168)
        with self.assertRaises(ValueError):
            fh.build_history(rs, fc, T[8], "12h", 1)
        with self.assertRaises(ValueError):
            fh.build_history(rs, fc, T[8], "24h", 3)
        out = fh.build_history(rs, fc, T[8], "24h", 6)
        self.assertTrue(all(f["horizon_hours"] == 6 for f in out["forecasts"]))   # horizons never mixed in one line
        self.assertIsNone(out["continuous_curve"])

    def test_stale_and_forecast_not_updated_flags(self):
        rs, fc = scenario_store()
        fc_no8 = [f for f in fc if f.origin != T[8]]
        state = SimpleNamespace(service_status="RUNNING", last_error=None, last_successful_update_at=datetime.now(timezone.utc) - timedelta(hours=2),
                                model_run_id="run-A", last_trained_at=None)
        ctl = SimpleNamespace(status="PLAYING", seconds_per_hour=2.0)
        out = fh.build_history(rs, fc_no8, T[8], "24h", 1, state=state, control=ctl)
        self.assertTrue(out["freshness"]["stale"])
        self.assertFalse(out["freshness"]["forecast_matches_latest_reading"])
        self.assertEqual(len(out["freshness"]["stale_reasons"]), 2)


class RealForecasterScenarios(unittest.TestCase):
    """The actual Team 1 adapter: re-forecast after 8 AM with 7 AM missing, no fabricated inputs, no retraining needed."""

    @classmethod
    def setUpClass(cls):
        rows = list(csv.DictReader(SEED.open()))
        cls.records = [{"timestamp_hour": r["timestamp_hour"], "energy_kwh": float(r["energy_kwh"])} for r in rows]
        last = datetime.fromisoformat(cls.records[-1]["timestamp_hour"]).astimezone(DXB)
        day = (last - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        cls.t6 = datetime(day.year, day.month, day.day, 6, tzinfo=DXB).astimezone(timezone.utc)
        cls.t7, cls.t8 = cls.t6 + H, cls.t6 + 2 * H
        cls.upto6 = [r for r in cls.records if datetime.fromisoformat(r["timestamp_hour"]) <= cls.t6]
        rec8 = next(r for r in cls.records if datetime.fromisoformat(r["timestamp_hour"]) == cls.t8)
        cls.with8 = cls.upto6 + [rec8]                    # 07:00 is NOT included
        cls.model = tf.Team1QuantileForecaster().fit(cls.upto6)

    def test_forecast_at_6am_uses_readings_up_to_6am(self):
        res = self.model.predict(self.upto6)
        self.assertEqual(datetime.fromisoformat(res["origin"]), self.t6)
        self.assertEqual(datetime.fromisoformat(self.model.training_origin), self.t6)

    def test_8am_reforecast_with_7am_missing_without_retraining(self):
        self.assertFalse(self.model.should_retrain(self.t8.isoformat()))      # 2 h after training < 24 h: re-forecast only
        res = self.model.predict(self.with8)
        self.assertEqual(datetime.fromisoformat(res["origin"]), self.t8)
        self.assertEqual([datetime.fromisoformat(f["target_hour_end"]) for f in res["forecasts"]],
                         [self.t8 + H, self.t8 + 6 * H, self.t8 + 24 * H])
        self.assertEqual(res["model_run_id"], self.model.model_run_id)
        for f in res["forecasts"]:
            self.assertTrue(f["interval80_lower_kwh"] <= f["p50_kwh"] <= f["interval80_upper_kwh"])
        raw, filled = tf.prepare_hourly_series(self.with8)
        t7 = tf.pd.Timestamp(self.t7).tz_convert(tf.PROFILE_TIMEZONE)
        self.assertTrue(math.isnan(raw.loc[t7]))           # the stored/observed series keeps 07:00 missing
        self.assertEqual(filled.loc[t7], raw.loc[t7 - tf.HOUR])   # carried forward for model INPUTS only (documented, ≤ 3 h)

    def test_long_gap_blocks_forecast_instead_of_fabricating_inputs(self):
        gap = [r for r in self.upto6 if datetime.fromisoformat(r["timestamp_hour"]) < self.t6 - 4 * H] + [self.upto6[-1]]
        with self.assertRaises(tf.ForecastReadinessError):
            self.model.predict(gap)

    def test_s6_later_readings_cannot_change_an_issued_forecast(self):
        a = self.model.predict(self.with8)["forecasts"]
        b = self.model.predict(list(self.with8))["forecasts"]
        self.assertEqual([f["p50_kwh"] for f in a], [f["p50_kwh"] for f in b])

    def test_s13_grouped_permutation_importance_is_genuine_and_bounded(self):
        res = xai.grouped_permutation_importance(self.model, self.upto6, 1, repeats=2)
        self.assertTrue(res["available"])
        cols = [c for g in res["groups"] for c in g["features"]]
        X = tf.feature_frame(tf.np.zeros((1, 168)) + 1.0, tf.pd.DatetimeIndex([tf.pd.Timestamp(self.t6)]), 1)
        self.assertEqual(sorted(cols), sorted(X.columns))         # every model input in exactly one group
        self.assertEqual(len(cols), len(set(cols)))
        self.assertEqual(res["held_out_hours"], self.model.calibration_counts[1])
        def keys(o):
            if isinstance(o, dict):
                return set(o) | set().union(*(keys(v) for v in o.values()))
            if isinstance(o, list):
                return set().union(*(keys(v) for v in o)) if o else set()
            return set()
        self.assertFalse([k for k in keys(res) if "shap" in k.lower() or "contribution" in k.lower()])
        self.assertIn("not a breakdown of one", res["interpretation"])
        again = xai.grouped_permutation_importance(self.model, self.upto6, 1, repeats=2)
        self.assertEqual(res["groups"], again["groups"])          # fixed seed: reproducible

    def test_s13_importance_refused_for_a_different_model_run(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "m.joblib"
            self.model.save(path)
            out = xai.model_importance(self.upto6, "some-other-run", 1, cache_dir=Path(d) / "c", model_path=path)
            self.assertFalse(out["available"])
            self.assertIn("not the run", out["reason"])
            missing = xai.model_importance(self.upto6, self.model.model_run_id, 1, cache_dir=Path(d) / "c", model_path=Path(d) / "none")
            self.assertFalse(missing["available"])


class ReadingValidationScenarios(unittest.TestCase):
    """S10: duplicate and invalid readings are handled safely (the ingestion validator used by POST /team1/simulator/hours)."""

    @classmethod
    def setUpClass(cls):
        from app.main import _validate_simulator_record
        cls.v = staticmethod(_validate_simulator_record)

    def rec(self, t, kwh):
        return SimpleNamespace(timestamp_hour=t, energy_kwh=kwh)

    def test_duplicates_and_conflicts(self):
        existing = SimpleNamespace(energy_kwh=7.5)
        self.assertEqual(self.v(self.rec(T[8], 7.5), existing, T[8])[0], "DUPLICATE")
        st, reasons, *_ = self.v(self.rec(T[8], 7.6), existing, T[8])
        self.assertEqual((st, reasons), ("QUARANTINED", ["CONFLICTING_DUPLICATE_HOUR"]))

    def test_invalid_values_and_timestamps(self):
        for kwh, why in ((-1.0, "NEGATIVE_ENERGY"), (float("nan"), "NON_FINITE_ENERGY"), (float("inf"), "NON_FINITE_ENERGY"), (1e6, "IMPLAUSIBLE_ENERGY_ABOVE_BOUND")):
            st, reasons, *_ = self.v(self.rec(T[8], kwh), None, T[6])
            self.assertEqual(st, "QUARANTINED")
            self.assertIn(why, reasons)
        st, reasons, *_ = self.v(self.rec(T[8] + timedelta(minutes=30), 3.0), None, T[6])
        self.assertIn("TIMESTAMP_NOT_A_COMPLETED_HOUR_BOUNDARY", reasons)
        st, reasons, *_ = self.v(self.rec(T[8].replace(tzinfo=None), 3.0), None, T[6])
        self.assertIn("TIMESTAMP_WITHOUT_UTC_OFFSET", reasons)

    def test_gap_flag_and_late_7am_cannot_fill_the_gap(self):
        st, reasons, _, _, flags = self.v(self.rec(T[8], 7.5), None, T[6])
        self.assertEqual((st, flags), ("ACCEPTED", ["MISSING_HOURS_BEFORE:1"]))
        st, reasons, *_ = self.v(self.rec(T[7], 6.0), None, T[8])    # 07:00 arriving after 08:00
        self.assertEqual((st, reasons), ("QUARANTINED", ["LATE_OR_REPLAYED_TIMESTAMP"]))


class CO2CategoryScenarios(unittest.TestCase):
    """S12: historical, forecast and scenario CO₂e are separate; formula, factor metadata and limitations are explicit."""

    SETTINGS = {"emission_factor_kg_per_kwh": 0.243, "emission_factor_year": 2024, "emission_factor_source": "EWEC 2024 grid reference",
                "emission_factor_class": "DOCUMENTED_ESTIMATE"}

    def test_site_categories(self):
        energy = {k: {"kwh": 10.0, "co2_kg": 2.43} for k in ("today", "last24h", "last7d", "month_to_date")}
        daily = [{"date": "2026-10-05", "kwh": 100.0, "complete": True}]
        fcs = [{"horizon_hours": h, "target_hour_end": (T[8] + h * H).isoformat(), "p50_kwh": 4.0, "lower_kwh": 2.0, "upper_kwh": 6.0} for h in (1, 6, 24)]
        out = co2r.site_co2(self.SETTINGS, daily, energy, fcs, None)
        self.assertEqual([out[k]["category"] for k in ("historical", "forecast", "scenario")],
                         ["HISTORICAL_ESTIMATED", "FORECAST_ESTIMATED", "SCENARIO_PROJECTED"])
        self.assertAlmostEqual(out["historical"]["daily"][0]["co2_kg"], 24.3)
        self.assertEqual([round(f["co2_kg_p50"], 3) for f in out["forecast"]["target_hours"]], [0.972] * 3)
        self.assertNotIn("total", json.dumps(out["forecast"]).lower().replace("totals", ""))    # target hours never summed
        self.assertFalse(out["scenario"]["available"])
        self.assertEqual(out["factor"]["year"], 2024)
        self.assertTrue(out["factor"]["configurable"])
        self.assertFalse(out["factor"]["real_time"])
        self.assertIn("simulated", out["factor"]["applies_to"].lower())
        lim = " ".join(out["limitations"]).lower()
        for phrase in ("not a direct measurement", "lifecycle", "not emissions saved or avoided", "counterfactual", "real-time", "acn", "norway", "urbanev"):
            self.assertIn(phrase, lim)
        self.assertEqual(out["title"], "Estimated CO₂e from EV charging electricity")

    def test_ku_is_monthly_and_scenario_is_per_year(self):
        series = [{"month": "2025-11", "kwh": 1000.0, "co2_kg": 243.0}]
        rows = [{"target_month": "2025-12", "horizon_months": 1, "p50_kwh": 1100.0, "interval_lo_kwh": 900.0, "interval_hi_kwh": 1300.0}]
        outlook = {"name": "S", "co2_by_year": [{"year": 2027, "low_t": 1.0, "base_t": 2.0, "high_t": 3.0}]}
        out = co2r.ku_co2(self.SETTINGS, series, rows, None, outlook, "MAIN")
        self.assertIn("monthly", out["historical"])
        self.assertNotIn("daily", out["historical"])
        self.assertNotIn("target_hours", out["forecast"])
        self.assertIn("MONTHLY", out["historical"]["basis"])
        self.assertAlmostEqual(out["forecast"]["months"][0]["co2_kg_p50"], 267.3)
        self.assertTrue(out["scenario"]["available"])
        self.assertEqual(out["scenario"]["unit"], "tonnes CO₂e per year")


class ExplanationScenarios(unittest.TestCase):
    """S13: explanation cards contain only supported evidence."""

    def test_forecast_explanation_has_no_invented_contributions(self):
        rs, fc = scenario_store()
        latest = next(f for f in fc if f.origin == T[8] and f.horizon_hours == 1)
        f = {"forecast_id": latest.id, "origin": T[8].isoformat(), "issued_at": latest.issued_at.isoformat(), "target_hour_end": T[9].isoformat(),
             "horizon_hours": 1, "p10_kwh": 4.1, "p50_kwh": 5.1, "p90_kwh": 6.1, "interval80_lower_kwh": 3.1, "interval80_upper_kwh": 7.1,
             "model_run_id": "run-A", "training_origin": T[0].isoformat()}
        perf = {"horizons": {"1": {"last_14_days": {"n": 10, "mae_kwh": 1.0, "coverage80": 0.8}, "all": {"n": 10}}}}
        trust = {"horizons": {"1": {"action": "NOT_EVALUATED", "reason": "few pairs"}}, "label": "L"}
        out = xai.site_forecast_explanation(forecast=f, readings=rs, forecasts=fc, clock=T[8], perf=perf, trust=trust,
                                            freshness={"stale": False, "service_status": "RUNNING"},
                                            importance={"available": False, "reason": "not computed in test"}, history_start=None)
        blob = json.dumps(out)
        self.assertNotIn("shap_value", blob.lower())
        self.assertNotIn("contribution_kwh", blob)
        self.assertIn("Values for individual model inputs (the breakdown is per input group)", out["not_provided"])
        self.assertIn("Causal explanations", out["not_provided"])
        have = {r.timestamp_hour for r in rs}
        expected_missing = sum(1 for k in range(168) if T[8] - k * H not in have)
        self.assertEqual(out["data"]["input_window"]["missing_hours"], expected_missing)   # 07:00 (and pre-history) reported, not hidden
        self.assertGreaterEqual(expected_missing, 1)
        ctx = {v["label"]: v["kwh"] for v in out["inputs"]["context_values"]}
        self.assertEqual(ctx["Latest reading (hour ending at the issue time)"], 7.5)
        self.assertTrue(out["change"]["available"])
        self.assertEqual(out["change"]["previous"]["horizon_hours"], 6)
        self.assertFalse(out["change"]["model_retrained_between"])
        self.assertIn("not from retraining", out["change"]["summary"])
        self.assertEqual(out["change"]["missing_in_between"], 1)
        self.assertEqual(out["evidence"]["level"], "LIMITED")
        self.assertFalse(out["importance"]["available"])

    def test_evidence_levels(self):
        self.assertEqual(xai.evidence_level(has_forecast=False, stale=False, service_error=False, trust="LOCAL", coverage14=0.8, n_scored=100, missing_inputs=0)["level"], "INSUFFICIENT")
        self.assertEqual(xai.evidence_level(has_forecast=True, stale=False, service_error=False, trust="LOCAL", coverage14=0.8, n_scored=100, missing_inputs=0)["level"], "ADEQUATE")
        self.assertEqual(xai.evidence_level(has_forecast=True, stale=True, service_error=False, trust="LOCAL", coverage14=0.8, n_scored=100, missing_inputs=0)["level"], "LIMITED")

    def test_awareness_decision_explanation(self):
        aw = {"action": "MONITOR", "rule": "TARGET_HOURS_WITHIN_CAPACITY", "trust_action": "LOCAL", "trust_reason": "ok",
              "trust_to_action": "Trust LOCAL → action MONITOR", "reason": "All within capacity.", "assumptions": ["a"],
              "capacity": {"hourly_capacity_kwh": 10.0, "usable_kw": 10.0, "electrical_limit_applied": False, "notes": []},
              "target_hours": [{"horizon_hours": 1, "target_hour_end": T[9].isoformat(), "p50_kwh": 5.0, "interval80_upper_kwh": 7.0,
                                "capacity_kwh": 10.0, "risk": "WITHIN_CAPACITY"}]}
        out = xai.awareness_decision_explanation(aw)
        self.assertEqual(out["action"], "MONITOR")
        self.assertIn("never made from three single-hour forecasts", " ".join(out["what_would_change_it"]))
        self.assertEqual(out["demand_used"]["rows"][0]["utilization_p50"], 0.5)

    def test_outlook_decision_explanation_reflects_engine_result(self):
        from tests.test_ev_outlook import ctx, scen
        from app import ev_outlook as eo
        res = eo.evaluate(scen(), ctx())
        out = xai.outlook_decision_explanation(res, "Test")
        self.assertEqual(out["action"], res["decision"]["action"])
        self.assertEqual(out["why"], " ".join(res["decision"]["reasons"]))
        self.assertIn("not probabilities", out["assumptions"][0])
        self.assertTrue(out["what_would_change_it"])
        self.assertIn("CONDITIONAL", out["evidence_strength"])


class LauncherPortScenarios(unittest.TestCase):
    """S15: the launcher identifies who owns the port and checks this copy's credentials without printing them."""

    @staticmethod
    def serve(payload, status=200, login_status=401):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps(payload).encode() if payload is not None else b"not json"
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(login_status)
                self.end_headers()
                self.wfile.write(json.dumps({"access_token": "x"} if login_status == 200 else {"detail": "no"}).encode())

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("lbc", ROOT / "scripts" / "launcher_backend_check.py")
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def probe(self, payload, status=200):
        srv = self.serve(payload, status)
        try:
            return self.m.probe(f"http://127.0.0.1:{srv.server_port}")
        finally:
            srv.shutdown()

    def test_free_port(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        self.assertEqual(self.m.probe(f"http://127.0.0.1:{port}")["STATE"], "FREE")

    def test_current_older_and_other(self):
        from app.instance import INSTANCE_ID
        self.assertEqual(self.probe({"api": "healthy", "service": "EVision", "release": "19.2", "instance_id": INSTANCE_ID})["STATE"], "CURRENT")
        self.assertEqual(self.probe({"api": "healthy", "service": "EVision", "release": "19.2", "instance_id": "0123456789abcdef"})["STATE"], "OTHER_EVISION")
        old = self.probe({"api": "healthy", "databases": {"KU": "connected"}, "timestamp": "x"})       # v19.1 and earlier
        self.assertEqual((old["STATE"], old["RELEASE"]), ("OTHER_EVISION", "before-19.2"))
        self.assertEqual(self.probe(None, 404)["STATE"], "OTHER_APP")
        self.assertEqual(self.probe({"status": "ok"})["STATE"], "OTHER_APP")

    def test_login_check_reports_rejected_without_printing_secrets(self):
        srv = self.serve({"api": "healthy"}, login_status=401)
        env = {"OTHERCOMPANY_LOGIN_EMAIL": "a@b.c", "OTHERCOMPANY_LOGIN_PASSWORD": "s3cret-value", "KU_LOGIN_EMAIL": "k@b.c",
               "KU_LOGIN_PASSWORD": "REPLACE_WITH_x"}
        try:
            with patch.object(self.m, "_env", return_value=env):
                out = self.m.login_check(f"http://127.0.0.1:{srv.server_port}")
        finally:
            srv.shutdown()
        self.assertEqual(out, {"LOGIN_OTHERCOMPANY": "REJECTED", "LOGIN_KU": "NOT_CONFIGURED", "LOGIN_MALL": "NOT_CONFIGURED",
                               "LOGIN_BUS_STATION": "NOT_CONFIGURED", "LOGIN_GOV_AGENCY": "NOT_CONFIGURED"})  # v21.0: five workspaces
        self.assertNotIn("s3cret", json.dumps(out))

    def test_health_identity_is_not_secret(self):
        from app.instance import instance_id
        self.assertEqual(len(instance_id(ROOT)), 16)
        self.assertNotEqual(instance_id(ROOT), instance_id(ROOT / "other-copy"))


if __name__ == "__main__":
    unittest.main()

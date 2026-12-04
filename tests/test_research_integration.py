"""Team 2 acceptance tests for the External Research integration (SQLite, isolated).

Covers the handoff acceptance checklist: import/uniqueness, timing, display
semantics, trust behaviour, failure handling, optimization rules, emissions
and the simulator path. PostgreSQL runtime evidence is produced separately by
scripts/demo_*.py (see TEAM2_HANDOFF_ACCEPTANCE_REPORT.md).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_ROOT = Path(tempfile.mkdtemp(prefix="evision-research-test-"))
os.environ.setdefault("KU_DATABASE_URL", f"sqlite:///{TEST_ROOT / 'ku.sqlite'}")
os.environ.setdefault("OTHERCOMPANY_DATABASE_URL", f"sqlite:///{TEST_ROOT / 'other.sqlite'}")
os.environ.setdefault("EVISION_TOKEN_SECRET", "test-only-random-secret-0123456789abcdef")
os.environ.setdefault("KU_LOGIN_EMAIL", "ku-test@example.test")
os.environ.setdefault("KU_LOGIN_PASSWORD", "ku-test-password")
os.environ.setdefault("OTHERCOMPANY_LOGIN_EMAIL", "research-test@example.test")
os.environ.setdefault("OTHERCOMPANY_LOGIN_PASSWORD", "research-test-password")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, inspect  # noqa: E402

from app import research_logic as logic  # noqa: E402
from app import team2_planning  # noqa: E402
from app.database import engines  # noqa: E402
from app.main import ORGANIZATIONS, app  # noqa: E402
from app.team1_import import DOCUMENTED_COUNTS, run_import  # noqa: E402


def _login(client, organization):
    account = ORGANIZATIONS[organization]
    response = client.post("/api/v1/auth/login", json={
        "organization": organization, "email": account["email"], "password": account["password"],
    })
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


class ResearchIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context = TestClient(app)
        cls.client = cls.context.__enter__()
        cls.report = run_import(engines["OTHERCOMPANY"], PROJECT_ROOT, log=lambda _: None)
        cls.research = _login(cls.client, "OTHERCOMPANY")
        cls.ku = _login(cls.client, "KU")

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def get(self, path, headers=None, **params):
        return self.client.get(path, params=params, headers=headers or self.research)

    def post(self, path, payload, headers=None):
        return self.client.post(path, json=payload, headers=headers or self.research)

    def control(self, action, value=None, reconstruction="ACN_constrained"):
        response = self.post("/api/v1/research/acn/replay/control",
                             {"reconstruction": reconstruction, "action": action, "value": value})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    # ------------------------------------------------------------ import

    def test_import_counts_match_handoff_documentation(self):
        self.assertEqual(self.report["discrepancies"], [])
        self.assertEqual(self.report["actual_counts"], DOCUMENTED_COUNTS)
        self.assertTrue(self.report["checksum_verification"]["all_match"])
        for stream in ("acn_forecasts", "acn_outcomes", "urbanev_forecasts", "monitor_invest_events"):
            self.assertEqual(self.report["counts"][stream]["rejected"], 0, stream)
        self.assertEqual(self.report["counts"]["scenario_events_without_forecast_join"], 0)

    def test_reimport_is_idempotent(self):
        again = run_import(engines["OTHERCOMPANY"], PROJECT_ROOT, log=lambda _: None)
        for stream in ("acn_forecasts", "acn_outcomes", "urbanev_forecasts", "monitor_invest_events"):
            self.assertEqual(again["counts"][stream]["inserted"], 0, stream)
            self.assertEqual(again["counts"][stream]["skipped_identical"], DOCUMENTED_COUNTS[stream], stream)
        self.assertEqual(again["counts"]["passport"]["status"], "skipped_identical")

    def _package_copy(self):
        root = Path(tempfile.mkdtemp(prefix="evision-package-"))
        source = PROJECT_ROOT / "integrations" / "team1" / "historical" / "SDP_Team2"
        target = root / "integrations" / "team1" / "historical" / "SDP_Team2"
        shutil.copytree(source, target)
        return root, target

    def test_conflicting_and_invalid_rows_are_rejected_not_overwritten(self):
        root, package = self._package_copy()
        engine = create_engine(f"sqlite:///{root / 'iso.sqlite'}")
        first = run_import(engine, root, log=lambda _: None)
        self.assertEqual(first["counts"]["acn_forecasts"]["inserted"], 2016)
        path = package / "data" / "acn_forecasts.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        changed = json.loads(lines[0])
        changed["p50"] = (changed["p10"] + changed["p50"]) / 2.0  # valid but different content
        lines[0] = json.dumps(changed)
        reversed_row = json.loads(lines[1])
        reversed_row["record_id"] = "SYNTHETIC_TEST_REVERSED"
        reversed_row["interval80_lower"], reversed_row["interval80_upper"] = 10.0, 1.0
        naive_row = json.loads(lines[2])
        naive_row["record_id"] = "SYNTHETIC_TEST_NAIVE"
        naive_row["issued_at"] = "2018-12-16T03:00:00"
        lines.extend([json.dumps(reversed_row), json.dumps(naive_row), "{corrupt json"])
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        second = run_import(engine, root, log=lambda _: None)
        stats = second["counts"]["acn_forecasts"]
        self.assertEqual(stats["inserted"], 0)
        self.assertEqual(stats["rejected"], 4)
        reasons = " ".join(item["reason"] for item in stats["rejection_samples"])
        self.assertIn("CONFLICT", reasons)
        self.assertIn("reversed", reasons)
        self.assertIn("offset", reasons)
        self.assertIn("CORRUPT_JSON", reasons)
        self.assertEqual(second["status"], "COMPLETED_WITH_REJECTIONS")
        self.assertEqual([item["stream"] for item in second["discrepancies"]], ["acn_forecasts"])
        from sqlalchemy.orm import Session
        from app.research_models import AcnForecastDB
        with Session(engine) as session:
            stored = session.query(AcnForecastDB).filter_by(record_id=changed["record_id"]).one()
            self.assertNotEqual(stored.p50, changed["p50"], "conflicting row must not overwrite stored evidence")
        shutil.rmtree(root, ignore_errors=True)

    def test_import_cli_refuses_protected_and_wrong_databases(self):
        for url in ("postgresql+psycopg2://localhost:5432/evision_ku",
                    "postgresql+psycopg2://localhost:5432/evision_other2",
                    f"sqlite:///{TEST_ROOT / 'refuse.sqlite'}"):
            result = subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "scripts" / "import_team1_handoff.py"), "--database-url", url],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(result.returncode, 2, url + result.stderr)
            self.assertIn("REFUSED", result.stderr)

    def test_reset_script_refuses_protected_and_wrong_targets(self):
        env = dict(os.environ)
        env["EVISION_PYTHON"] = sys.executable
        for target, expected in (
            ("postgresql+psycopg2://localhost:5432/evision_ku", "protected KU database"),
            ("postgresql+psycopg2://localhost:5432/evision_scratch", "must be exactly"),
        ):
            env["OTHERCOMPANY_DATABASE_URL"] = target
            result = subprocess.run(["bash", str(PROJECT_ROOT / "scripts" / "reset_othercompany_for_team1.sh"), "--yes"],
                                    capture_output=True, text=True, env=env, timeout=60, cwd=PROJECT_ROOT)
            if "Missing .env" in result.stderr:
                self.skipTest("reset script needs a project .env (present on the Mac / runtime environment)")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(expected, result.stderr)
            self.assertIn("Nothing was changed", result.stderr)

    def test_research_tables_exist_only_in_external_research_database(self):
        ku_tables = set(inspect(engines["KU"]).get_table_names())
        other_tables = set(inspect(engines["OTHERCOMPANY"]).get_table_names())
        self.assertFalse({name for name in ku_tables if name.startswith("research_")})
        self.assertIn("research_acn_forecasts", other_tables)

    # ------------------------------------------------------------ tenant routing

    def test_ku_login_cannot_reach_research_or_write_simulator_data(self):
        self.assertEqual(self.get("/api/v1/research/context", headers=self.ku).status_code, 403)
        self.assertEqual(self.get("/api/v1/research/urbanev/options", headers=self.ku).status_code, 403)
        response = self.post("/api/v1/team1/simulator/hours", {
            "site_id": "KU_MAIN", "source_id": "ALIA_LOGGER_SIMULATOR",
            "record": {"timestamp_hour": "2026-09-28T11:00:00+00:00", "energy_kwh": 1.0,
                       "data_kind": "SIMULATED_LOGGER_SERVICE", "data_source": "test"},
        }, headers=self.ku)
        self.assertEqual(response.status_code, 403)
        context = self.get("/api/v1/research/context").json()
        self.assertEqual(context["tenant_display_name"], "External Research")
        self.assertEqual(context["not_included"][0]["integration_status"],
                         "NOT INCLUDED IN THE CURRENT RESEARCH DATA")
        self.assertNotIn("NORWAY", [d["dataset_id"] for d in context["datasets"]])

    # ------------------------------------------------------------ ACN timing

    def test_acn_outcome_hidden_until_available_at_then_released_with_error(self):
        self.control("reset")
        frame = self.get("/api/v1/research/acn/replay/frame", reconstruction="ACN_constrained").json()
        clock = datetime.fromisoformat(frame["state"]["replay_clock"])
        self.assertIsNone(frame["latest_known_observation"])
        for horizon in ("1", "6", "24"):
            current = frame["horizons"][horizon]["current"]
            self.assertLessEqual(datetime.fromisoformat(current["issued_at"]), clock)
            self.assertEqual(current["outcome"]["status"], "NOT_YET_AVAILABLE")
            self.assertNotIn("actual_kwh", current["outcome"])
            self.assertEqual(current["transfer_action"], "UNAVAILABLE")
        h24 = frame["horizons"]["24"]["current"]
        self.control("track", h24["record_id"])
        self.control("seek", 22)
        hidden = self.get("/api/v1/research/acn/replay/frame", reconstruction="ACN_constrained").json()["tracked_forecast"]
        self.assertEqual(hidden["outcome"]["status"], "NOT_YET_AVAILABLE")
        self.control("next")
        still_hidden = self.get("/api/v1/research/acn/replay/frame", reconstruction="ACN_constrained").json()["tracked_forecast"]
        self.assertEqual(still_hidden["outcome"]["status"], "NOT_YET_AVAILABLE")
        state = self.control("next")
        released = self.get("/api/v1/research/acn/replay/frame", reconstruction="ACN_constrained").json()["tracked_forecast"]
        self.assertEqual(released["outcome"]["status"], "RELEASED")
        self.assertEqual(state["replay_clock"], released["outcome"]["available_at"])
        self.assertAlmostEqual(released["outcome"]["error_kwh"], released["outcome"]["actual_kwh"] - released["p50_kwh"])
        self.control("track", None)
        self.control("reset")

    def test_no_forecast_visible_before_issued_at(self):
        self.control("reset")
        series = self.get("/api/v1/research/acn/series", reconstruction="ACN_uniform", horizon=1, lookback_hours=48).json()
        clock = datetime.fromisoformat(series["replay_clock"])
        self.assertTrue(series["forecast_points"])
        for point in series["forecast_points"]:
            self.assertLessEqual(datetime.fromisoformat(point["issued_at"]), clock)
            if point["actual_status"] != "RELEASED":
                self.assertIsNone(point["actual_kwh"])
                self.assertIsNone(point["error_kwh"])

    def test_replay_clock_rules(self):
        start = datetime(2018, 12, 16, 9, tzinfo=timezone.utc)
        end = start + timedelta(hours=10)
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        state = {"anchor_clock": start, "anchor_wall": now, "is_playing": True, "speed_hours_per_second": 5.0}
        clock, finished = logic.effective_replay_clock(start, now, True, 5.0, start, end, now + timedelta(seconds=1.5))
        self.assertEqual(clock, start + timedelta(hours=7))  # floored to whole replay hours
        clock, finished = logic.effective_replay_clock(start, now, True, 5.0, start, end, now + timedelta(seconds=60))
        self.assertTrue(finished)
        self.assertEqual(clock, end)
        paused = logic.apply_replay_control(state, "pause", start, end, now + timedelta(seconds=1))
        self.assertFalse(paused["is_playing"])
        self.assertEqual(paused["anchor_clock"], start + timedelta(hours=5))
        seek = logic.apply_replay_control(state, "seek", start, end, now, "2018-12-16T03:30:00-08:00")
        self.assertEqual(seek["anchor_clock"], start + timedelta(hours=2))
        with self.assertRaises(ValueError):
            logic.apply_replay_control(state, "seek", start, end, now, "2018-12-16T03:30:00")
        with self.assertRaises(ValueError):
            logic.apply_replay_control(state, "speed", start, end, now, 3)

    # ------------------------------------------------------------ semantics

    def test_h24_is_one_target_hour_not_next_day_total(self):
        frame = self.get("/api/v1/research/acn/replay/frame", reconstruction="ACN_uniform").json()
        current = frame["horizons"]["24"]["current"]
        issued = datetime.fromisoformat(current["issued_at"])
        start = datetime.fromisoformat(current["target_start"])
        end = datetime.fromisoformat(current["target_end"])
        self.assertEqual(end - start, timedelta(hours=1))
        self.assertEqual(end - issued, timedelta(hours=24))
        self.assertEqual(current["target_kind"], "single_hour_energy")
        self.assertIn("NOT next-day total", frame["semantics"]["h24"])
        legacy = self.client.get("/api/v1/integration/contracts").json()
        self.assertIn("h24 is not next-day total", legacy["team1_forecast"]["unit_assumption"])

    def test_legacy_route_rejects_single_hour_forecasts(self):
        response = self.post("/api/v1/forecasts", {
            "site_id": "KU_MAIN", "forecast_time": "2026-10-08T10:00:00+04:00", "horizon_hours": 24,
            "p10": 1, "p50": 2, "p90": 3, "model_name": "x", "transfer_decision": "LOCAL",
            "target_kind": "single_hour_energy",
        }, headers=self.ku)
        self.assertEqual(response.status_code, 422)

    def test_calibrated_interval_is_distinct_from_raw_quantiles(self):
        frame = self.get("/api/v1/research/acn/replay/frame", reconstruction="ACN_uniform").json()
        current = frame["horizons"]["1"]["current"]
        self.assertIn("interval80_lower_kwh", current)
        self.assertIn("raw_quantiles", current)
        self.assertNotEqual(current["interval80_lower_kwh"], current["raw_quantiles"]["p10_kwh"])

    # ------------------------------------------------------------ trust

    def _first(self, action, task="h1", history=14, zone="UrbanEV_zone_111"):
        for candidate_history in (history, 28, 14):
            series = self.get("/api/v1/research/urbanev/series", zone=zone, history_days=candidate_history, task=task).json()
            origin = next((p["origin_source_clock"] for p in series["points"] if p["gate_action"] == action), None)
            if origin is not None:
                self._first_history = candidate_history
                return self.get("/api/v1/research/urbanev/record", zone=zone, history_days=candidate_history,
                                task=task, origin=origin).json(), origin
        raise AssertionError(f"no {action} case for {zone}/{task}")

    def test_transfer_and_local_select_matching_columns(self):
        # Team 1's validation choice is per zone/history/task (e.g. zone 111: TRANSFER for h1, LOCAL for h24).
        for action, task in (("TRANSFER", "h1"), ("LOCAL", "h24")):
            record, _ = self._first(action, task=task)
            candidate = record["candidates"][action]
            gate = record["gate"]
            self.assertEqual(gate["selected_source"], action)
            self.assertEqual(gate["selected"]["p50_kwh"], candidate["p50_kwh"])
            self.assertEqual(gate["selected"]["interval_lower_kwh"], candidate["fixed_interval_lower_kwh"])
            self.assertEqual(gate["selected"]["interval_upper_kwh"], candidate["fixed_interval_upper_kwh"])
            self.assertEqual(record["outcome"]["status"], "NOT_IN_EXPORT")
            self.assertIn("not UTC", record["clock_note"])

    def test_abstain_blocks_invest_and_missing_decision_is_unavailable(self):
        record, origin = self._first("ABSTAIN")
        self.assertIsNone(record["gate"]["selected"])
        self.assertIn("INSUFFICIENT FORECAST CONFIDENCE", record["gate"]["status"])
        if record["gate"]["fallback"]:
            self.assertFalse(record["gate"]["fallback"]["trusted"])
            self.assertIsNone(record["gate"]["fallback"]["interval"])
        run = self.post("/api/v1/research/planning/runs", {
            "dataset_id": "URBANEV",
            "urbanev": {"zone": "UrbanEV_zone_111", "history_days": self._first_history, "task": "h1", "origin": origin},
            "custom_profile": {"current_chargers": 0, "charger_rated_kw": 1, "availability_factor": 1, "max_additional_chargers": 50},
            "cost_basis": "NORMALIZED", "capital_cost_per_added_charger": 0.0, "unserved_penalty_per_kwh": 100.0,
        }).json()
        self.assertEqual(run["infrastructure_action"], "MONITOR")
        self.assertEqual(run["action_rule_id"], "UPSTREAM_TRUST_ABSTAIN")
        self.assertEqual(run["method_results"], {})
        self.assertEqual(logic.urbanev_gate_selection({"gate_action": None})["trust_action"], "UNAVAILABLE")
        missing = team2_planning.plan(
            dataset_id="X", stream_type="X", data_mode="X", site_or_zone="X", history_days=None, task_or_horizon="h1",
            target_kind="single_hour_energy", forecast_reference={}, trust_action="UNAVAILABLE",
            selected_forecast_source=None, forecast_values={"p50_kwh": 1, "interval_lower_kwh": 0.5, "interval_upper_kwh": 2},
            profile=team2_planning.profile_by_id("RESEARCH_SCENARIO_2x11KW"),
            costs={"cost_basis": "NORMALIZED", "capital_cost_per_added_charger": 1, "unserved_penalty_per_kwh": 1},
            risk={}, primary_method="cvar")
        self.assertEqual(missing["infrastructure_action"], "ABSTAIN")
        self.assertEqual(missing["action_rule_id"], "MISSING_TRUST_DECISION")

    def test_scenario_events_join_correct_forecast_and_stay_separate(self):
        episodes = self.get("/api/v1/research/scenarios/episodes", zone="UrbanEV_zone_115", history_days=28).json()
        self.assertIn("HISTORICAL SCENARIO DEMONSTRATION", episodes["label"])
        episode = episodes["episodes"][0]["scenario_episode_id"]
        detail = self.get(f"/api/v1/research/scenarios/episodes/{episode}").json()
        self.assertEqual(len(detail["events"]), 7)
        for event in detail["events"]:
            joined = event["joined_forecast"]
            self.assertIsNotNone(joined)
            self.assertEqual(joined["task"], detail["parameters"]["forecast_task"])
            if event["historical_action"] == "INVEST":
                self.assertNotEqual(joined["gate_action"], "ABSTAIN")

    # ------------------------------------------------------------ simulator path

    def _hour(self, stamp, energy, kind="SIMULATED_LOGGER_SERVICE"):
        return self.post("/api/v1/team1/simulator/hours", {
            "site_id": "OTHERCOMPANY_MAIN", "source_id": "ALIA_LOGGER_SIMULATOR",
            "record": {"timestamp_hour": stamp, "energy_kwh": energy, "data_kind": kind, "data_source": "unit test"},
        })

    def _batch(self, origin, values, issued):
        forecasts = []
        for horizon, (p10, p50, p90, lo, hi) in values.items():
            forecasts.append({
                "horizon_hours": horizon,
                "target_hour_end": (origin + timedelta(hours=horizon)).isoformat(),
                "p10_kwh": p10, "p50_kwh": p50, "p90_kwh": p90,
                "interval80_lower_kwh": lo, "interval80_upper_kwh": hi,
                "training_rows": 200, "calibration_rows": 200,
                "last_fit_target": origin.isoformat(), "last_calibration_target": origin.isoformat(),
            })
        return self.post("/api/v1/team1/simulator/forecasts/batch", {
            "site_id": "OTHERCOMPANY_MAIN", "source_id": "ALIA_LOGGER_SIMULATOR",
            "origin": origin.isoformat(), "issued_at": issued.isoformat(),
            "model_run_id": "unit-test-run", "model_name": "unit", "model_version": "test",
            "calibration_method": "test", "training_origin": origin.isoformat(), "fitted_at": issued.isoformat(),
            "data_source": "unit test", "forecasts": forecasts,
        })

    def test_simulator_validation_joins_and_duplicates(self):
        base = datetime(2032, 1, 1, 0, tzinfo=timezone.utc)
        first = self._hour(base.isoformat(), 5.0).json()
        self.assertEqual(first["validation_result"], "ACCEPTED")
        issued = datetime.now(timezone.utc) - timedelta(seconds=5)
        values = {1: (4, 5, 6, 3, 7), 6: (14, 15, 16, 13, 17), 24: (24, 25, 26, 23, 27)}
        self.assertEqual(self._batch(base, values, issued).status_code, 200)
        # +1h observation arrives; +2h..+5h and +7h.. are distinct hours.
        for offset, energy in ((1, 5.5), (2, 9.0), (3, 9.5), (4, 9.6), (5, 9.7), (6, 15.4)):
            self.assertEqual(self._hour((base + timedelta(hours=offset)).isoformat(), energy).json()["validation_result"], "ACCEPTED")
        duplicate = self._hour((base + timedelta(hours=1)).isoformat(), 5.5).json()
        self.assertEqual(duplicate["validation_result"], "DUPLICATE_IGNORED")
        for horizon, expected_observed in ((1, 5.5), (6, 15.4)):
            series = self.get("/api/v1/research/simulator/series", horizon=horizon, lookback_hours=24).json()
            point = next(p for p in series["forecast_points"] if datetime.fromisoformat(p["target_hour_end"]) == base + timedelta(hours=horizon))
            self.assertTrue(point["matched"])
            self.assertEqual(point["observed"], expected_observed)  # same target, not the adjacent hour
            self.assertEqual((point["lower"], point["upper"]), (values[horizon][3], values[horizon][4]))
            self.assertAlmostEqual(point["error"], expected_observed - values[horizon][1])
            targets = [p["target_hour_end"] for p in series["forecast_points"]]
            self.assertEqual(len(targets), len(set(targets)), "duplicate chart points")
            observed_hours = [o["timestamp_hour"] for o in series["observed"]]
            self.assertEqual(len(observed_hours), len(set(observed_hours)))
            self.assertEqual(series["observed_label"], "Simulated observed")
        series24 = self.get("/api/v1/research/simulator/series", horizon=24, lookback_hours=24).json()
        point24 = next(p for p in series24["forecast_points"] if datetime.fromisoformat(p["target_hour_end"]) == base + timedelta(hours=24))
        self.assertFalse(point24["matched"])
        self.assertIsNone(point24["observed"])  # missing observation is never zero
        self.assertTrue(point24["is_future_target"])

    def test_simulator_invalid_readings_are_quarantined_with_alerts(self):
        base = datetime(2031, 1, 1, 0, tzinfo=timezone.utc)
        self.assertEqual(self._hour(base.isoformat(), 4.0).json()["validation_result"], "ACCEPTED")
        cases = {
            "NEGATIVE_ENERGY": ((base + timedelta(hours=1)).isoformat(), -1.0),
            "IMPLAUSIBLE_ENERGY_ABOVE_BOUND": ((base + timedelta(hours=1)).isoformat(), 999.0),
            "TIMESTAMP_WITHOUT_UTC_OFFSET": ("2031-01-01T01:00:00", 4.0),
            "TIMESTAMP_NOT_A_COMPLETED_HOUR_BOUNDARY": ((base + timedelta(minutes=90)).isoformat(), 4.0),
            "LATE_OR_REPLAYED_TIMESTAMP": ((base - timedelta(hours=3)).isoformat(), 4.0),
            "CONFLICTING_DUPLICATE_HOUR": (base.isoformat(), 4.5),
        }
        for reason, (stamp, energy) in cases.items():
            body = self._hour(stamp, energy).json()
            self.assertEqual(body["validation_result"], "QUARANTINED", reason)
            self.assertIn(reason, body["reasons"])
            self.assertIsNotNone(body["alert_id"])
        gap = self._hour((base + timedelta(hours=4)).isoformat(), 4.0).json()
        self.assertEqual(gap["validation_result"], "ACCEPTED")
        self.assertIn("MISSING_HOURS_BEFORE:3", gap["flags"])
        alerts = self.get("/api/v1/alerts", limit=200).json()
        self.assertTrue(any(a["alert_type"] == "SIMULATOR_MISSING_HOURS" for a in alerts))
        quarantine = self.get("/api/v1/research/simulator/quarantine").json()
        self.assertGreaterEqual(len(quarantine), len(cases))
        system = self.get("/api/v1/research/alerts/system").json()
        self.assertTrue(any(a["key"] == "sim:quarantine" for a in system["alerts"]))

    def test_simulator_summary_flags_stale_service_and_missing_forecast(self):
        summary = self.get("/api/v1/team1/simulator/summary").json()
        self.assertEqual(summary["display_label"], "SIMULATED DATA — UPDATING LIVE")
        self.assertTrue(summary["is_stale"])  # no service heartbeat in this test database
        self.assertIsNotNone(summary["warning"])
        system = self.get("/api/v1/research/alerts/system").json()
        self.assertTrue(any(a["key"] == "sim:stale" for a in system["alerts"]))

    # ------------------------------------------------------------ optimization

    def _plan(self, **overrides):
        values = {"p50_kwh": 20.0, "interval_lower_kwh": 16.0, "interval_upper_kwh": 26.0, "p10_kwh": 17.0, "p90_kwh": 24.0}
        kwargs = dict(
            dataset_id="URBANEV", stream_type="TRUST_STUDY", data_mode="TEST", site_or_zone="Z", history_days=14,
            task_or_horizon="h1", target_kind="single_hour_energy", forecast_reference={"k": 1},
            trust_action="TRANSFER", selected_forecast_source="TRANSFER", forecast_values=values,
            profile={"profile_id": "T", "infrastructure_evidence_type": "SCENARIO", "current_chargers": 1,
                     "charger_rated_kw": 10.0, "availability_factor": 1.0, "max_additional_chargers": 4, "feeder_limit_kw": None},
            costs={"cost_basis": "NORMALIZED", "capital_cost_per_added_charger": 1.0, "unserved_penalty_per_kwh": 1.0},
            risk={"cvar_alpha": 0.8, "risk_weight": 1.0, "monitor_width_ratio_threshold": 5.0},
            primary_method="cvar",
        )
        kwargs.update(overrides)
        return team2_planning.plan(**kwargs)

    def test_planning_capacity_conversion_and_cvar_math(self):
        record = self._plan()
        rows = {row["total_chargers"]: row for row in record["candidate_actions"]}
        # 1 charger x 10 kW x 1.0 x 1 h = 10 kWh servable in the target hour.
        self.assertEqual(rows[1]["hourly_capacity_kwh"], 10.0)
        # Scenarios [16, 20, 26] with weights [0.2, 0.6, 0.2]; shortfalls with 2 chargers (20 kWh): [0, 0, 6].
        two = rows[2]
        self.assertAlmostEqual(two["expected_recourse"], 1.2)
        # CVaR_0.8 = worst 20% mass = 6.0; objective = capital 1 + 1.2 + 1.0 * 6.0
        self.assertAlmostEqual(two["cvar_recourse"], 6.0)
        self.assertAlmostEqual(two["objective_cvar"], 8.2)
        self.assertEqual(record["method_results"]["cvar"]["selected_total_chargers"], 3)
        self.assertEqual(record["method_results"]["deterministic"]["selected_total_chargers"], 2)
        self.assertEqual(record["infrastructure_action"], "INVEST")
        self.assertTrue(record["planning_scenario_id"].startswith("T2-URBANEV-"))
        self.assertIn("CONDITIONAL RESEARCH RESULT", record["result_label"])
        classes = {item["parameter"]: item["classification"] for item in record["parameter_registry"]}
        self.assertEqual(classes["scenario_weights"], "ILLUSTRATIVE")
        self.assertEqual(classes["capital_cost_per_added_charger"], "SENSITIVITY")
        self.assertTrue(any("not a daily or annual" in warning for warning in record["warnings"]))

    def test_planning_infeasible_and_unknown_inputs_are_visible(self):
        infeasible = self._plan(profile={"profile_id": "T", "infrastructure_evidence_type": "SCENARIO", "current_chargers": 6,
                                         "charger_rated_kw": 10.0, "availability_factor": 1.0, "max_additional_chargers": 2,
                                         "feeder_limit_kw": 30.0})
        self.assertEqual(infeasible["status"], "INFEASIBLE")
        self.assertEqual(infeasible["infrastructure_action"], "ABSTAIN")
        unknown = self._plan(profile={"profile_id": "KU", "infrastructure_evidence_type": "VERIFIED"})
        self.assertEqual(unknown["action_rule_id"], "INFRASTRUCTURE_EVIDENCE_UNKNOWN")
        with self.assertRaises(team2_planning.PlanningInputError):
            self._plan(costs={"cost_basis": "AED", "capital_cost_per_added_charger": 1, "unserved_penalty_per_kwh": 1})
        response = self.post("/api/v1/research/planning/runs", {"dataset_id": "ACN", "infrastructure_profile_id": "RESEARCH_SCENARIO_2x11KW",
                                                                 "cost_basis": "NORMALIZED", "capital_cost_per_added_charger": 1,
                                                                 "unserved_penalty_per_kwh": 1})
        self.assertEqual(response.status_code, 422)
        response = self.post("/api/v1/research/planning/runs", {"dataset_id": "URBANEV", "cost_basis": "NORMALIZED"})
        self.assertEqual(response.status_code, 422)

    def test_realized_loss_and_regret(self):
        record = self._plan()
        realized = team2_planning.realized_outcome(record, observed_kwh=35.0)
        self.assertEqual(realized["status"], "EVALUATED")
        # chosen 3 chargers (30 kWh): capital 2 + shortfall 5 = 7; oracle 4 chargers: capital 3 + shortfall 0 = 3... (5 chargers: 4 + 0)
        self.assertAlmostEqual(realized["realized_loss"], 7.0)
        self.assertAlmostEqual(realized["oracle_loss"], 3.0)
        self.assertAlmostEqual(realized["regret"], 4.0)

    # ------------------------------------------------------------ emissions / export

    def test_emissions_factor_and_no_cross_horizon_totals(self):
        frame = self.get("/api/v1/research/acn/replay/frame", reconstruction="ACN_uniform").json()
        current = frame["horizons"]["1"]["current"]
        self.assertAlmostEqual(current["emissions_proxy"]["p50_kg_co2"], current["p50_kwh"] * 0.243, places=9)
        self.assertEqual(current["emissions_proxy"]["factor_year"], 2024)
        self.assertIn("SCENARIO PROXY", current["emissions_proxy"]["label"])
        with self.assertRaises(ValueError):
            logic.emissions_total_single_horizon(
                [{"horizon": 1, "target": datetime(2020, 1, 1, tzinfo=timezone.utc), "p50": 1},
                 {"horizon": 24, "target": datetime(2020, 1, 1, 1, tzinfo=timezone.utc), "p50": 1}], 0.243)
        total = logic.emissions_total_single_horizon(
            [{"horizon": 1, "target": datetime(2020, 1, 1, tzinfo=timezone.utc), "p50": 2},
             {"horizon": 1, "target": datetime(2020, 1, 1, tzinfo=timezone.utc), "p50": 2}], 0.243)
        self.assertEqual(total["unique_target_hours"], 1)
        self.assertAlmostEqual(total["p50_co2_proxy_kg"], 0.486)
        self.assertIsNone(total["interval"])

    def test_research_export_contains_assumptions_and_runs(self):
        record, origin = self._first("LOCAL", task="peak24")
        run = self.post("/api/v1/research/planning/runs", {
            "dataset_id": "URBANEV",
            "urbanev": {"zone": "UrbanEV_zone_111", "history_days": self._first_history, "task": "peak24", "origin": origin},
            "infrastructure_profile_id": "RESEARCH_SCENARIO_8x22KW", "cost_basis": "NORMALIZED",
            "capital_cost_per_added_charger": 2.0, "unserved_penalty_per_kwh": 1.0, "optimizer_method": "stochastic",
        })
        self.assertEqual(run.status_code, 200, run.text)
        csv_text = self.client.get("/api/v1/research/export/decision-runs.csv", headers=self.research).text
        header = csv_text.splitlines()[0].split(",")
        for column in ("decision_run_id", "planning_scenario_id", "trust_action", "local_p50_kwh", "transfer_p50_kwh",
                       "infrastructure_evidence_type", "cvar_alpha", "risk_weight", "infrastructure_action", "regret"):
            self.assertIn(column, header)
        self.assertIn(run.json()["decision_run_id"], csv_text)
        bundle = self.get("/api/v1/research/export/bundle").json()
        self.assertTrue(bundle["bundle_sha256"])
        self.assertTrue(bundle["decision_runs"])
        self.assertEqual(run.json()["target_kind"], "max_hourly_energy_in_window")


if __name__ == "__main__":
    unittest.main()

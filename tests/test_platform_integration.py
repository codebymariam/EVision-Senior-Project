"""Isolated SQLite API tests for auth, tenant scope, ingestion, forecasting, and CO2e."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


TEST_ROOT = Path(tempfile.mkdtemp(prefix="evision-api-test-"))
os.environ["KU_DATABASE_URL"] = f"sqlite:///{TEST_ROOT / 'ku.sqlite'}"
os.environ["OTHERCOMPANY_DATABASE_URL"] = f"sqlite:///{TEST_ROOT / 'other.sqlite'}"
os.environ["EVISION_TOKEN_SECRET"] = "test-only-random-secret-0123456789abcdef"
os.environ["KU_LOGIN_EMAIL"] = "ku-test@example.test"
os.environ["KU_LOGIN_PASSWORD"] = "ku-test-password"
os.environ["OTHERCOMPANY_LOGIN_EMAIL"] = "other-test@example.test"
os.environ["OTHERCOMPANY_LOGIN_PASSWORD"] = "other-test-password"
os.environ["EVISION_TIMEZONE"] = "UTC"

from fastapi.testclient import TestClient

from app.main import app


class PlatformIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_context = TestClient(app)
        cls.client = cls.client_context.__enter__()
        ku = cls.client.post("/api/v1/auth/login", json={
            "organization": "KU",
            "email": "ku-test@example.test",
            "password": "ku-test-password",
        })
        other = cls.client.post("/api/v1/auth/login", json={
            "organization": "OTHERCOMPANY",
            "email": "other-test@example.test",
            "password": "other-test-password",
        })
        if ku.status_code != 200 or other.status_code != 200:
            raise RuntimeError(f"test login setup failed: {ku.text} {other.text}")
        cls.ku_headers = {"Authorization": f"Bearer {ku.json()['access_token']}"}
        cls.other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
        cls.sequence = int(time.time()) % 1_000_000_000

    @classmethod
    def tearDownClass(cls):
        cls.client_context.__exit__(None, None, None)

    def _measurement(self, **updates):
        self.__class__.sequence += 1
        payload = {
            "device_id": "KU_TEST_CHARGER",
            "site_id": "KU_MAIN",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sequence_id": self.__class__.sequence,
            "energy_kwh": 1.0,
            "power_kw": 7.0,
            "voltage_v": 230.0,
            "current_a": 30.0,
            "session_id": "KU_API_TEST_SESSION",
            "energy_kind": "incremental",
            "data_mode": "SIMULATED",
            "data_source": "tests/test_platform_integration.py",
        }
        payload.update(updates)
        return payload

    def _install_test_mix(self):
        response = self.client.put(
            "/api/v1/sustainability/grid-mix",
            headers=self.ku_headers,
            json={
                "site_id": "KU_MAIN",
                "profile_name": "Integration test 0.4 factor",
                "sources": [{
                    "source_name": "Test mix",
                    "share_percent": 100,
                    "emission_factor_kgco2e_per_kwh": 0.4,
                }],
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_public_health_login_and_database_isolation(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200, health.text)
        self.assertEqual(health.json()["databases"]["KU"], "connected")

        me = self.client.get("/api/v1/auth/me", headers=self.other_headers)
        self.assertEqual(me.status_code, 200)
        # Live API data is never cached by the app (iOS URLCache replayed stale Decisions responses without this).
        self.assertEqual(me.headers.get("cache-control"), "no-store")
        self.assertEqual(me.json()["database_name"], "evision_othercompany")
        sites = self.client.get("/api/v1/sites", headers=self.other_headers)
        self.assertEqual(sites.json(), ["OTHERCOMPANY_MAIN"])
        denied = self.client.get(
            "/api/v1/measurements?site_id=KU_MAIN", headers=self.other_headers
        )
        self.assertEqual(denied.status_code, 403)

    def test_grid_mix_weighting_energy_and_real_time_emissions(self):
        self._install_test_mix()
        response = self.client.post(
            "/api/v1/measurements",
            headers=self.ku_headers,
            json=self._measurement(energy_kwh=10.0),
        )
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "accepted")
        self.assertAlmostEqual(result["energy_delta_kwh"], 10.0)
        self.assertAlmostEqual(result["co2e_kg"], 4.0)

        cumulative_session = f"CUMULATIVE-{self.__class__.sequence}"
        first_time = datetime.now(timezone.utc) + timedelta(seconds=1)
        first = self._measurement(
            session_id=cumulative_session,
            timestamp=first_time.isoformat(),
            energy_kind="cumulative",
            energy_kwh=20.0,
        )
        second = dict(first)
        second.update({
            "timestamp": (first_time + timedelta(seconds=1)).isoformat(),
            "sequence_id": first["sequence_id"] + 1,
            "energy_kwh": 25.0,
        })
        first_result = self.client.post("/api/v1/measurements", headers=self.ku_headers, json=first).json()
        second_result = self.client.post("/api/v1/measurements", headers=self.ku_headers, json=second).json()
        self.assertEqual(first_result["status"], "accepted")
        self.assertAlmostEqual(first_result["energy_delta_kwh"], 20.0)
        self.assertAlmostEqual(second_result["energy_delta_kwh"], 5.0)

        grid = self.client.get("/api/v1/sustainability/grid-mix?site_id=KU_MAIN", headers=self.ku_headers)
        self.assertAlmostEqual(grid.json()["weighted_emission_factor_kgco2e_per_kwh"], 0.4)
        summary = self.client.get("/api/v1/sustainability/summary?site_id=KU_MAIN", headers=self.ku_headers)
        self.assertEqual(summary.status_code, 200, summary.text)
        self.assertGreaterEqual(summary.json()["today"]["energy_kwh"], 35.0)
        self.assertEqual(summary.json()["active_grid"]["profile_id"], grid.json()["profile_id"])

    def test_attack_is_quarantined_and_exact_alert_is_deduplicated(self):
        attack = self._measurement(
            device_id="KU_TEST_ATTACKER",
            power_kw=999.0,
            energy_kwh=500.0,
            session_id="ATTACK-TEST",
        )
        first = self.client.post("/api/v1/measurements", headers=self.ku_headers, json=attack)
        self.assertEqual(first.status_code, 200, first.text)
        verdict = first.json()
        self.assertEqual(verdict["status"], "quarantined")
        self.assertIn("POWER_OUT_OF_RANGE", verdict["reason"])
        self.assertTrue(verdict["alert_created"])

        repeated = self.client.post("/api/v1/measurements", headers=self.ku_headers, json=attack)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(repeated.json()["status"], "quarantined")
        self.assertFalse(repeated.json()["alert_created"])
        self.assertEqual(repeated.json()["alert_id"], verdict["alert_id"])

        quarantined = self.client.get("/api/v1/quarantine?site_id=KU_MAIN", headers=self.ku_headers).json()
        self.assertTrue(any(row["id"] == verdict["database_id"] and row["power_kw"] == 999 for row in quarantined))
        alerts = self.client.get("/api/v1/alerts?site_id=KU_MAIN", headers=self.ku_headers).json()
        matched = [row for row in alerts if row["id"] == verdict["alert_id"]]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["severity"], "CRITICAL")
        measurements = self.client.get("/api/v1/measurements?site_id=KU_MAIN", headers=self.ku_headers).json()
        self.assertFalse(any(row["device_id"] == "KU_TEST_ATTACKER" for row in measurements))

    def test_realtime_forecast_xai_team_contract_and_emission_scenario(self):
        for index in range(5):
            payload = self._measurement(
                device_id="KU_REALTIME_TEST",
                session_id="REALTIME-TEST",
                timestamp=(datetime.now(timezone.utc) - timedelta(minutes=10 - index)).isoformat(),
                power_kw=5.0 + index,
                energy_kwh=0.25,
            )
            response = self.client.post("/api/v1/measurements", headers=self.ku_headers, json=payload)
            self.assertEqual(response.status_code, 200, response.text)

        realtime = self.client.post(
            "/api/v1/forecasts/realtime", headers=self.ku_headers,
            json={"site_id": "KU_MAIN"},
        )
        self.assertEqual(realtime.status_code, 200, realtime.text)
        forecasts = realtime.json()["forecasts"]
        self.assertEqual([row["horizon_hours"] for row in forecasts], [1, 6, 24])
        selected = forecasts[0]
        self.assertEqual(selected["data_mode"], "SIMULATED")
        self.assertTrue(selected["model_version"])
        self.assertGreater(selected["forecast_id"], 0)
        self.assertLessEqual(selected["p10"], selected["p50"])
        self.assertLessEqual(selected["p50"], selected["p90"])
        self.assertIn("not SHAP", selected["explanation_method"])
        explanation = self.client.get(
            f"/api/v1/forecasts/{selected['forecast_id']}/explanation",
            headers=self.ku_headers,
        )
        self.assertEqual(explanation.status_code, 200, explanation.text)
        self.assertEqual(explanation.json()["forecast_id"], selected["forecast_id"])
        self.assertTrue(explanation.json()["features"])

        repeated = self.client.post(
            "/api/v1/forecasts/realtime", headers=self.ku_headers,
            json={"site_id": "KU_MAIN"},
        ).json()
        self.assertEqual(
            [row["forecast_id"] for row in repeated["forecasts"]],
            [row["forecast_id"] for row in forecasts],
        )

        team1 = self.client.post("/api/v1/forecasts", headers=self.ku_headers, json={
            "site_id": "KU_MAIN",
            "forecast_time": (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(),
            "horizon_hours": 24,
            "p10": 80.0,
            "p50": 100.0,
            "p90": 125.0,
            "model_name": "Team1 Test Model",
            "model_version": "test-1",
            "transfer_decision": "ABSTAIN",
            "data_mode": "SIMULATED",
            "data_source": "integration test",
            "explanation_method": "contract test",
            "explanations": [{
                "feature": "Recent demand",
                "value": 7,
                "contribution": 10,
                "unit": "kWh",
                "direction": "UP",
                "human_text": "Test only.",
            }],
            "decision_explanation": {
                "method": "Team 1 test rule explanation",
                "decision": "ABSTAIN",
                "summary": "The model abstained because the test interval is too wide.",
                "confidence": 0.8,
                "expected_planning_gain_aed": 1250.0,
                "factors": [{
                    "feature": "Forecast spread",
                    "value": 45.0,
                    "contribution": 18.0,
                    "unit": "kWh",
                    "direction": "UP",
                    "human_text": "The wide interval caused the model to abstain.",
                }],
            },
        })
        self.assertEqual(team1.status_code, 200, team1.text)
        saved = self.client.get(
            "/api/v1/forecasts/latest?site_id=KU_MAIN&horizon_hours=24",
            headers=self.ku_headers,
        ).json()
        self.assertEqual(saved["model_version"], "test-1")
        self.assertEqual(saved["decision_explanation"]["decision"], "ABSTAIN")
        self.assertEqual(saved["decision_explanation"]["forecast_id"], saved["forecast_id"])

        mismatched_gate = self.client.post("/api/v1/forecasts", headers=self.ku_headers, json={
            "site_id": "KU_MAIN",
            "forecast_time": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            "horizon_hours": 1,
            "p10": 1.0,
            "p50": 2.0,
            "p90": 3.0,
            "model_name": "Mismatched test",
            "transfer_decision": "LOCAL",
            "decision_explanation": {
                "method": "contract test",
                "decision": "ABSTAIN",
                "summary": "Must match the top-level decision.",
            },
        })
        self.assertEqual(mismatched_gate.status_code, 422, mismatched_gate.text)

        optimized = self.client.post("/api/v1/optimize", headers=self.ku_headers, json={
            "site_id": "KU_MAIN",
            "current_chargers": 6,
            "max_additional_chargers": 10,
            "capacity_kwh_per_charger": 20,
            "charger_cost_aed": 15000,
            "unserved_penalty_aed_per_kwh": 500,
            "overload_penalty_aed": 2500,
            "risk_alpha": 0.9,
            "risk_weight": 0.25,
            "monitor_uncertainty_threshold": 0.6,
        })
        self.assertEqual(optimized.status_code, 200, optimized.text)
        self.assertEqual(optimized.json()["infrastructure_decision"], "ABSTAIN")
        self.assertTrue(optimized.json()["forecast_id"])
        self.assertEqual(optimized.json()["method"], "cvar")
        trace = optimized.json()["decision_explanation"]
        self.assertEqual(trace["forecast_id"], saved["forecast_id"])
        self.assertEqual(trace["upstream_transfer_gate"]["status"], "EXPLANATION_PROVIDED")
        self.assertEqual(trace["upstream_transfer_gate"]["method"], "Team 1 test rule explanation")
        self.assertIn("not SHAP", trace["method"])

        scenario = self.client.post("/api/v1/sustainability/scenarios", headers=self.ku_headers, json={
            "site_id": "KU_MAIN",
            "scenario_name": "Test lower factor",
            "scenario_factor_kgco2e_per_kwh": 0.2,
            "forecast_id": saved["forecast_id"],
            "scenario_basis": "Same forecast p50 compared with active test factor 0.4.",
        })
        self.assertEqual(scenario.status_code, 200, scenario.text)
        self.assertAlmostEqual(scenario.json()["avoided_co2e_kg"], 20.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

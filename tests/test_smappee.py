"""Offline tests: no cloud, campus logger, existing database or real credentials."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from app.smappee import (HOUR, STEP, CloudClient, LoggerError, LoggerService, Store,
                         build_smappee_router, fingerprint, hourly, load_config, normalize)

NOW = 1795903200.0
END = int(NOW * 1000) // HOUR * HOUR
SITE = {"service_location_id": 101, "coverage_confirmed": True, "timestamp_convention_confirmed": True,
        "circuits": [{"id": "ev-feed", "label": "Selected EV circuit", "measurement_id": 2,
                       "consumption_indices": [1, 2, 3], "max_average_kw": 100}]}


def payload(start=END - HOUR, count=12, loc=101):
    return {"serviceLocationId": loc, "consumptions": [
        {"timestamp": start + i * STEP, "active": [9999, 100, 200, 300]} for i in range(count)]}


def config_response(loc=101):
    return {"serviceLocationId": loc, "measurements": [
        {"id": 2, "type": "SUBCIRCUIT", "channels": [{"consumptionIndex": i} for i in [1, 2, 3]]}]}


class FakeCloud:
    def __init__(self):
        self.calls = []
        self.fail = None
        self.response = payload()
    def ready(self): return True
    def get(self, path, **params):
        self.calls.append((path, params))
        if self.fail: raise LoggerError(self.fail)
        return config_response() if path.endswith("meteringconfiguration") else copy.deepcopy(self.response)


class LoggerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "readings.sqlite3")
        self.cfg = self.root / "config.json"
        self.cfg.write_text(json.dumps({"enabled": True, "campuses": {"MAIN": SITE}}))
        self.cloud = FakeCloud()
        self.service = LoggerService(self.cfg, self.store, self.cloud, lambda: NOW)

    def test_three_phase_wh_to_kwh_and_average_power(self):
        rows, rejected = normalize(payload(), "MAIN", SITE, END)
        self.assertFalse(rejected)
        self.assertAlmostEqual(rows[0]["energy_kwh"], .6)
        self.assertAlmostEqual(rows[0]["average_kw"], 7.2)
        self.assertEqual(len(rows), 12)

    def test_null_phase_is_missing_not_zero(self):
        p = payload(count=1); p["consumptions"][0]["active"][2] = None
        rows, rejected = normalize(p, "MAIN", SITE, END)
        self.assertFalse(rows); self.assertEqual(rejected[0]["reason"], "MISSING_CHANNEL")

    def test_invalid_energy_is_rejected(self):
        for v in [-1, float("nan"), float("inf"), True, "100"]:
            with self.subTest(v=v):
                p = payload(count=1); p["consumptions"][0]["active"][1] = v
                self.assertFalse(normalize(p, "MAIN", SITE, END)[0])

    def test_wrong_location_fails_closed(self):
        with self.assertRaises(LoggerError): normalize(payload(loc=202), "MAIN", SITE, END)

    def test_incomplete_and_misaligned_intervals_excluded(self):
        for ts in [END, END - STEP + 1, "2026-11-29", True]:
            p = payload(count=1); p["consumptions"][0]["timestamp"] = ts
            self.assertFalse(normalize(p, "MAIN", SITE, END)[0])

    def test_explicit_zero_is_valid(self):
        p = payload(count=1); p["consumptions"][0]["active"] = [9999, 0, 0, 0]
        rows, rejected = normalize(p, "MAIN", SITE, END)
        self.assertEqual(rows[0]["energy_kwh"], 0); self.assertFalse(rejected)

    def test_configured_limit_is_enforced(self):
        site = copy.deepcopy(SITE); site["circuits"][0]["max_average_kw"] = 5
        self.assertEqual(normalize(payload(count=1), "MAIN", site, END)[1][0]["reason"], "ABOVE_CONFIGURED_LIMIT")

    def test_complete_hour_and_missing_hour(self):
        rows, _ = normalize(payload(), "MAIN", SITE, END)
        h = hourly(rows, SITE["circuits"], END-HOUR, END)[0]
        self.assertTrue(h["complete"]); self.assertAlmostEqual(h["energy_kwh"], 7.2)
        h = hourly(rows[:-1], SITE["circuits"], END-HOUR, END)[0]
        self.assertFalse(h["complete"]); self.assertIsNone(h["energy_kwh"])

    def test_dedup_and_conflict_exclusion(self):
        rows, _ = normalize(payload(), "MAIN", SITE, END)
        mapping = fingerprint(SITE)
        self.store.ingest("MAIN", mapping, rows, [], NOW)
        self.assertEqual(self.store.ingest("MAIN", mapping, rows, [], NOW)["duplicates"], 12)
        changed = copy.deepcopy(rows[:1]); changed[0]["energy_kwh"] = .7; changed[0]["source_hash"] = "different"
        self.assertEqual(self.store.ingest("MAIN", mapping, changed, [], NOW)["conflicts"], 1)
        self.assertEqual(len(self.store.rows("MAIN", mapping, 0)), 11)
        self.assertIsNone(self.service.status("MAIN")["hours"][-1]["energy_kwh"])

    def test_numeric_format_change_is_not_a_conflicting_revision(self):
        p = payload(count=1)
        first, _ = normalize(p, "MAIN", SITE, END)
        p["consumptions"][0]["active"] = [9999.0, 100.0, 200.0, 300.0]
        second, _ = normalize(p, "MAIN", SITE, END)
        self.assertEqual(first[0]["source_hash"], second[0]["source_hash"])

    def test_preview_never_persists_or_calls_cloud(self):
        s = self.service.status("MAIN", preview=True)
        self.assertEqual(s["state"], "TEST_DATA"); self.assertTrue(s["is_test_data"])
        self.assertEqual(s["complete_hours"], 23)
        self.assertEqual(s["missing_intervals"], 12)
        self.assertFalse(self.cloud.calls)
        self.assertFalse(self.store.rows("MAIN", fingerprint(SITE), 0))
        self.assertIsNone(self.service.status("MAIN")["energy_kwh"])

    def test_main_and_san_preview_values_differ(self):
        a = self.service.status("MAIN", True); b = self.service.status("SAN", True)
        self.assertNotEqual(a["energy_kwh"], b["energy_kwh"])
        self.assertEqual(b["campus"], "SAN")

    def test_default_is_awaiting_connection(self):
        self.cfg.unlink()
        s = self.service.status("MAIN")
        self.assertEqual(s["state"], "AWAITING_CONNECTION")
        self.assertFalse(s["configured"]); self.assertIsNone(s["energy_kwh"])
        with self.assertRaises(LoggerError): self.service.sync("MAIN")
        self.assertFalse(self.cloud.calls)

    def test_sync_and_throttle(self):
        self.assertEqual(self.service.sync("MAIN")["inserted"], 12)
        s = self.service.status("MAIN")
        self.assertEqual(s["state"], "RECEIVING"); self.assertAlmostEqual(s["energy_kwh"], 7.2)
        self.assertFalse(s["is_test_data"])
        self.service.sync("MAIN"); self.assertEqual(len(self.cloud.calls), 2)

    def test_failure_preserves_old_readings_but_marks_error(self):
        self.service.sync("MAIN")
        self.service.clock = lambda: NOW + 901
        self.cloud.fail = "Smappee could not be reached."
        with self.assertRaises(LoggerError): self.service.sync("MAIN")
        s = self.service.status("MAIN")
        self.assertEqual(s["state"], "CONNECTION_ERROR"); self.assertGreater(s["energy_kwh"], 0)

    def test_old_measurements_show_delayed(self):
        rows, _ = normalize(payload(start=END-2*HOUR), "MAIN", SITE, END)
        self.store.ingest("MAIN", fingerprint(SITE), rows, [], NOW)
        self.assertEqual(self.service.status("MAIN")["state"], "DATA_DELAYED")

    def test_last_reading_survives_outage_longer_than_a_day(self):
        rows, _ = normalize(payload(start=END-48*HOUR), "MAIN", SITE, END)
        self.store.ingest("MAIN", fingerprint(SITE), rows, [], NOW)
        status = self.service.status("MAIN")
        self.assertEqual(status["state"], "DATA_DELAYED")
        self.assertIsNotNone(status["last_reading"])
        self.assertIsNone(status["energy_kwh"])
        self.assertEqual(status["complete_hours"], 0)

    def test_current_hour_excluded_from_completed_hour_total(self):
        self.service.clock = lambda: NOW+1800
        rows, _ = normalize(payload(start=END, count=3), "MAIN", SITE, END+1800000)
        self.store.ingest("MAIN", fingerprint(SITE), rows, [], NOW)
        status = self.service.status("MAIN")
        self.assertIsNone(status["energy_kwh"])
        self.assertIsNotNone(status["last_reading"])

    def test_response_outside_requested_window_not_imported(self):
        self.cloud.response = payload(start=END-50*HOUR)
        result = self.service.sync("MAIN")
        self.assertEqual(result["inserted"], 0)
        self.assertEqual(result["rejected"], 12)

    def test_cloud_auth_failure_does_not_expose_response_body(self):
        class Response:
            status_code = 401
            text = "private-token-and-user-data"
        class Session:
            def request(self, *a, **k): return Response()
        client = CloudClient(self.store, Session(), lambda: NOW)
        with self.assertRaises(LoggerError) as e: client.request("GET", "/unused")
        self.assertNotIn("private-token", str(e.exception))

    def test_mixed_grid_and_subcircuit_mapping_rejected(self):
        site = copy.deepcopy(SITE)
        site["circuits"].append({"id": "grid", "label": "Whole supply", "measurement_id": 1, "consumption_indices": [0]})
        cfg = config_response()
        cfg["measurements"].append({"id": 1, "type": "GRID", "channels": [{"consumptionIndex": 0}]})
        with self.assertRaises(LoggerError): self.service.verify_mapping(cfg, site)

    def test_campus_and_mapping_isolation(self):
        self.service.sync("MAIN")
        self.assertIsNone(self.service.status("SAN")["energy_kwh"])
        cfg = json.loads(self.cfg.read_text()); cfg["campuses"]["MAIN"]["circuits"][0]["id"] = "new-feed"
        self.cfg.write_text(json.dumps(cfg))
        self.assertIsNone(self.service.status("MAIN")["energy_kwh"])

    def test_missing_or_changed_mapping_refuses_import(self):
        for indices in [[0, 1, 2], [1, 2]]:
            bad = copy.deepcopy(SITE); bad["circuits"][0]["consumption_indices"] = indices
            with self.assertRaises(LoggerError): self.service.verify_mapping(config_response(), bad)

    def test_config_rejects_duplicate_indices_and_locations(self):
        for c in [
            {"enabled": True, "campuses": {"MAIN": SITE, "SAN": SITE}},
            {"enabled": True, "campuses": {"MAIN": {**SITE, "circuits": SITE["circuits"] * 2}}},
            [], {"enabled": "true"}]:
            self.cfg.write_text(json.dumps(c))
            with self.assertRaises(LoggerError): load_config(self.cfg)

    def test_budget_persists_across_client_instances(self):
        for i in range(18): self.store.reserve_request(NOW)
        with self.assertRaises(LoggerError): Store(self.store.path).reserve_request(NOW)
        self.store.reserve_request(NOW + 3601)

    def test_retry_after_blocks_both_campuses(self):
        class Response:
            status_code = 429
            headers = {"Retry-After": "1800"}
        class Session:
            def request(self, *a, **k): return Response()
        client = CloudClient(self.store, Session(), lambda: NOW)
        with self.assertRaises(LoggerError): client.request("GET", "/unused")
        with self.assertRaises(LoggerError): self.store.reserve_request(NOW + 100)
        self.store.reserve_request(NOW + 1801)

    def test_token_cached_and_refreshed_without_leaking_secrets(self):
        class Response:
            status_code = 200
            def json(self): return {"access_token": "opaque-test-token", "expires_in": 120, "refresh_token": "opaque-refresh"}
        class Session:
            def __init__(self): self.calls = []
            def request(self, *a, **k): self.calls.append((a, k)); return Response()
        session = Session(); client = CloudClient(self.store, session, lambda: NOW)
        env = {"SMAPPEE_CLIENT_ID": "test-id", "SMAPPEE_CLIENT_SECRET": "test-secret",
               "SMAPPEE_USERNAME": "test-user", "SMAPPEE_PASSWORD": "test-password"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(client.token(), "opaque-test-token"); client.token()
            self.assertEqual(len(session.calls), 1)
            client.clock = lambda: NOW+121; client.token()
            self.assertEqual(session.calls[-1][1]["data"]["grant_type"], "refresh_token")
        self.assertNotIn("opaque-test-token", self.store.path.read_bytes().decode("utf-8", errors="ignore"))

    def test_unconfirmed_coverage_never_calls_cloud(self):
        c = json.loads(self.cfg.read_text()); c["campuses"]["MAIN"]["coverage_confirmed"] = False
        self.cfg.write_text(json.dumps(c))
        with self.assertRaises(LoggerError): self.service.sync("MAIN")
        self.assertFalse(self.cloud.calls)

    def test_api_requires_ku_and_valid_campus(self):
        def decode(token):
            if token == "invalid": raise HTTPException(401, "Invalid session")
            return {"organization": token}
        app = FastAPI(); app.include_router(build_smappee_router(decode, self.service))
        client = TestClient(app)
        route = "/api/v1/ku/logger/status"
        self.assertEqual(client.get(route).status_code, 401)
        for org in ["MALL", "OTHERCOMPANY", "BUS_STATION", "GOV_AGENCY"]:
            self.assertEqual(client.get(route, headers={"Authorization": "Bearer "+org}).status_code, 403)
        headers = {"Authorization": "Bearer KU"}
        self.assertEqual(client.get(route+"?campus=UNKNOWN", headers=headers).status_code, 422)
        r = client.get(route+"?campus=SAN&preview=true", headers=headers)
        self.assertEqual(r.status_code, 200); self.assertTrue(r.json()["is_test_data"])
        self.assertEqual(client.post("/api/v1/ku/logger/sync?campus=MAIN", headers={"Authorization": "Bearer MALL"}).status_code, 403)


if __name__ == "__main__": unittest.main(verbosity=2)

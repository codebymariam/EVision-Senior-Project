"""EVision v21.1 — Virtual Operations (automatic, interconnected, all five workspaces).

Runs on the same isolated databases as tests/test_v21_workspaces.py (temporary SQLite history + platform files filled by the
real importer, a pg_dump copy of evision_ku, the evision_security_test database). Real time is replaced by a controllable
clock so the virtual site can be advanced deterministically.
"""

from __future__ import annotations

import threading
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

import tests.test_v21_workspaces as base
from tests.test_v21_workspaces import ORDER, SESSION_WS, _client, h, hist_count

UTC = timezone.utc
WALL = [datetime(2026, 10, 28, 12, 0, tzinfo=UTC)]


def setUpModule():
    base.setUpModule()
    from app.platform import operations as O
    base._state["ops_wall"] = O._wall
    O._wall = lambda: WALL[0]


def tearDownModule():
    from app.platform import operations as O
    O._wall = base._state.pop("ops_wall", O._wall)
    base.tearDownModule()


def tick(seconds: float) -> None:
    WALL[0] += timedelta(seconds=seconds)


class VirtualOperations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = _client()
        cls.hist_before = {ws: hist_count(ws) for ws in SESSION_WS}
        cls.sec_before = {ws: cls.c.get("/api/v1/security/overview", params={"period": "all"}, headers=h(ws)).json() for ws in ORDER}

    def ops(self, ws):
        r = self.c.get("/api/v1/platform/operations", headers=h(ws))
        self.assertEqual(r.status_code, 200, r.text[:300])
        return r.json()

    def test_01_starts_automatically_in_every_workspace_with_its_own_chargers(self):
        expect = {"MALL": [str(p) for p in range(21, 29)], "BUS_STATION": [str(p) for p in range(53, 61)],
                  "GOV_AGENCY": [str(p) for p in range(61, 69)], "OTHERCOMPANY": [f"R-{i:02d}" for i in range(1, 9)]}
        for ws in ORDER:
            st = self.ops(ws)                                                  # no start button: the first read starts it
            self.assertEqual(st["status"], "RUNNING")
            gap = datetime.fromisoformat(st["clock"]) - datetime.fromisoformat(st["started_clock"])
            self.assertEqual(gap, timedelta(hours=6))                         # opens with 6 virtual hours already run
            ids = [c["charger_id"] for c in st["chargers"]]
            if ws in expect:
                self.assertEqual(ids, expect[ws])
            else:
                self.assertTrue(ids)  # Cardinality depends on authorized local inputs.
                self.assertTrue(all(i.startswith("KU-MAIN-") for i in ids))
            self.assertIn("not live charger telemetry", st["not_telemetry"])
            self.assertEqual(st["indicator"], "Virtual Operations · Based on historical data")
            if ws in SESSION_WS:
                self.assertTrue(all(c["rating_kw"] is None for c in st["chargers"]))   # no invented ratings

    def test_02_sessions_start_progress_and_finish_and_every_screen_agrees(self):
        for ws in ("MALL", "BUS_STATION"):
            seen_charging, seen_done = set(), 0
            energy = []
            for _ in range(24):
                tick(30)                                                       # one virtual hour
                st = self.ops(ws)
                charging = [c for c in st["chargers"] if c["status"] == "CHARGING"]
                self.assertEqual(st["counts"]["charging"], len(charging))
                for c in charging:
                    s = c["session"]
                    self.assertEqual(s["charger_id"], c["charger_id"])
                    self.assertTrue(0 <= s["progress"] <= 1)
                    seen_charging.add(s["session_id"])
                seen_done = max(seen_done, st["today"]["sessions_completed"])
                energy.append(st["today"]["energy_kwh"])
            self.assertGreater(len(seen_charging), 10, ws)                    # sessions started …
            done = self.c.get("/api/v1/platform/operations/sessions", params={"limit": 200}, headers=h(ws)).json()["sessions"]
            self.assertTrue(done and all(s["status"] == "COMPLETED" and s["charge"] is not None for s in done))   # … and finished
            self.assertTrue(any(s["session_id"] in seen_charging for s in done))
            # Home, Finance, Insights and Decisions read the same backend state
            st = self.ops(ws)
            home = self.c.get("/api/v1/platform/home", params={"mode": "operations", "record_visit": False}, headers=h(ws)).json()
            kp = {k["key"]: k["value"] for k in home["kpis"]}
            self.assertEqual(kp["active"], st["counts"]["charging"])
            self.assertEqual(kp["energy"], st["today"]["energy_kwh"])
            self.assertEqual(home["operations"]["counts"], st["counts"])
            fin = self.c.get("/api/v1/platform/finance", params={"mode": "operations", "period": "day"}, headers=h(ws)).json()
            self.assertEqual(fin["summary"]["sessions"], st["today"]["sessions_completed"])
            self.assertAlmostEqual(fin["summary"]["charging_revenue"], st["today"]["revenue_completed"], places=1)
            self.assertEqual(sum(c["sessions"] for c in fin["by_charger"]), fin["summary"]["sessions"])
            for ep in ("insights", "decisions", "alerts", "infrastructure", "sustainability", "forecast"):
                r = self.c.get(f"/api/v1/platform/{ep}", params={"mode": "operations"}, headers=h(ws))
                self.assertEqual(r.status_code, 200, (ep, r.text[:200]))
            self.assertEqual(home["mode_label"], "VIRTUAL OPERATIONS")
            self.assertEqual(home["source_indicator"], "Virtual Operations · Based on historical data")

    def test_03_navigation_and_repeated_reads_do_not_reset_or_duplicate(self):
        from app.platform.models import PlatOpsSession
        from app.platform import store
        a = self.ops("GOV_AGENCY")
        for ep in ("insights", "finance", "forecast", "infrastructure", "decisions"):
            for _ in range(3):
                self.c.get(f"/api/v1/platform/{ep}", params={"mode": "operations"}, headers=h("GOV_AGENCY"))
        b = self.ops("GOV_AGENCY")
        self.assertEqual(a["generation"], b["generation"])
        self.assertEqual(a["clock"], b["clock"])                               # no real time passed → nothing moved
        # concurrent clients: one advance, no duplicate sessions
        tick(120)
        errors = []

        def hit():
            try:
                self.ops("GOV_AGENCY")
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
        ts = [threading.Thread(target=hit) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertFalse(errors)
        with store.platform() as s:
            dup = s.execute(select(PlatOpsSession.session_key, func.count()).where(PlatOpsSession.workspace == "GOV_AGENCY")
                            .group_by(PlatOpsSession.generation, PlatOpsSession.session_key).having(func.count() > 1)).all()
        self.assertEqual(dup, [])
        c = self.ops("GOV_AGENCY")
        self.assertAlmostEqual((datetime.fromisoformat(c["clock"]) - datetime.fromisoformat(b["clock"])).total_seconds(), 4 * 3600, delta=1)

    def test_04_tariff_changes_apply_to_future_sessions_only(self):
        for _ in range(4):
            tick(30)
            self.ops("BUS_STATION")
        default = self.c.get("/api/v1/platform/tariffs", headers=h("BUS_STATION")).json()["active"]   # v21.3+: imported TOU scenario
        t = self.c.post("/api/v1/platform/tariffs", headers=h("BUS_STATION"), json={"mode": "FIXED", "definition": {"price_per_kwh": 2.0},
                                                                                    "name": "ops test"}).json()
        activated_at = datetime.fromisoformat(self.ops("BUS_STATION")["clock"])
        self.c.post(f"/api/v1/platform/tariffs/{t['id']}/activate", headers=h("BUS_STATION"))
        for _ in range(30):
            tick(30)
            self.ops("BUS_STATION")
        from app.platform.models import PlatOpsSession
        from app.platform import store
        with store.platform() as s:
            rows = s.execute(select(PlatOpsSession).where(PlatOpsSession.workspace == "BUS_STATION",
                                                          PlatOpsSession.status == "COMPLETED")).scalars().all()
            before = [r for r in rows if r.start_at <= activated_at]
            after = [r for r in rows if r.start_at > activated_at]
            self.assertTrue(before and after)
            if default is None:
                self.assertTrue(all(r.tariff_id is None and r.charge_basis == "RECORDED_PRICING" for r in before))
            else:
                self.assertTrue(all(r.tariff_id == default["id"] for r in before))
            self.assertTrue(all(r.tariff_id == t["id"] and r.charge_basis == "TARIFF_EXACT" for r in after))
            for r in after:
                self.assertAlmostEqual(r.total_charge, (r.energy_kwh or 0) * 2.0, places=3)
        fin = self.c.get("/api/v1/platform/finance", params={"mode": "operations", "period": "week"}, headers=h("BUS_STATION")).json()
        bases = {b["basis"] for b in fin["by_tariff"]}
        self.assertIn("TARIFF_EXACT", bases)
        self.assertTrue(bases & {"RECORDED_PRICING", "TARIFF_ESTIMATE"})
        hist = self.c.get("/api/v1/platform/finance", params={"mode": "historical"}, headers=h("BUS_STATION")).json()
        self.assertIn("actual_payments", hist["recorded"])                     # recorded payments untouched, separate

    def test_05_ku_is_free_and_electricity_cost_is_separate(self):
        for _ in range(30):
            tick(30)
            self.ops("KU")
        fin = self.c.get("/api/v1/platform/finance", params={"mode": "operations", "period": "week"}, headers=h("KU")).json()
        self.assertEqual(fin["summary"]["charging_revenue"], 0.0)
        self.assertIsNone(fin["summary"]["electricity_cost"])
        self.assertIn("not configured", fin["electricity_cost_note"])
        self.c.put("/api/v1/platform/settings", headers=h("KU"), json={"procurement_cost_per_kwh": 0.3, "procurement_cost_source": "test"})
        for _ in range(30):
            tick(30)
            self.ops("KU")
        fin = self.c.get("/api/v1/platform/finance", params={"mode": "operations", "period": "day"}, headers=h("KU")).json()
        if fin["summary"]["sessions"]:
            self.assertIsNotNone(fin["summary"]["electricity_cost"])
            self.assertLessEqual(fin["summary"]["net_operating_contribution"], 0)  # free charging: cost is borne by KU
        self.assertEqual(self.ops("KU")["pricing"].split(" · ")[0], "Active tariff v1")

    def test_06_forecasts_update_hourly_and_are_scored_when_outcomes_arrive(self):
        for _ in range(30):
            tick(30)
            self.ops("MALL")
        f = self.c.get("/api/v1/platform/forecast", params={"mode": "operations"}, headers=h("MALL")).json()
        self.assertEqual(sorted(x["horizon"] for x in f["forecasts"]), [1, 6, 24])
        self.assertEqual(f["origin"], f["forecasts"][0]["origin"])
        self.assertTrue(f["evaluation"] and all(e["origins"] > 0 for e in f["evaluation"] if e["horizon"] == 1))
        self.assertTrue(all(r["actual"] is not None for r in f["recent"]))
        clock = datetime.fromisoformat(f["clock"])
        self.assertTrue(all(datetime.fromisoformat(r["target"]) + timedelta(hours=1) <= clock for r in f["recent"]))
        self.assertIn("not validation on genuine observations", " ".join(f["explanation"]))
        hist = self.c.get("/api/v1/platform/forecast", params={"mode": "historical"}, headers=h("MALL")).json()
        self.assertEqual(hist["period"], "DAY")                                # historical forecasting still separate

    def test_07_restart_resumes_and_idle_time_is_not_fast_forwarded(self):
        from app.platform import operations as O
        a = self.ops("OTHERCOMPANY")
        O.clear_profiles()                                                     # a backend restart drops in-memory state
        tick(6 * 3600)                                                         # six real hours later
        b = self.ops("OTHERCOMPANY")
        self.assertEqual(a["generation"], b["generation"])
        gap = (datetime.fromisoformat(b["clock"]) - datetime.fromisoformat(a["clock"])).total_seconds()
        self.assertLessEqual(gap, O.MAX_CATCHUP_SECONDS * 3600 / a["seconds_per_hour"] + 1)
        self.assertGreater(gap, 0)
        self.assertEqual(self.c.get("/api/v1/platform/operations/verify", headers=h("OTHERCOMPANY")).json()["status"], "REPRODUCIBLE")

    def test_08_pure_engine_is_independent_of_polling_pattern(self):
        from app.platform import operations as O
        prof = O.profile("MALL")
        t0 = datetime(2026, 11, 2, 0, 0)
        one, a1 = {}, None
        s1, n1, c1 = O.run_window(prof, 7, 1, t0, t0 + timedelta(hours=30), one)
        many, s2, n2, c2 = {}, [], [], []
        t = t0
        while t < t0 + timedelta(hours=30):
            x, y, z = O.run_window(prof, 7, 1, t, t + timedelta(minutes=17), many)
            s2 += x; n2 += y; c2 += z
            t += timedelta(minutes=17)
        key = lambda s: (s["session_key"], s["charger_id"], s["start_at"], s["end_at"])
        self.assertEqual(sorted(map(key, s1)), sorted(map(key, [s for s in s2 if s["arrival_at"] <= t0 + timedelta(hours=30)])))

    def test_09_controls_pause_resume_speed(self):
        self.c.post("/api/v1/platform/operations/control", headers=h("GOV_AGENCY"), json={"action": "pause"})
        a = self.ops("GOV_AGENCY")
        tick(300)
        b = self.ops("GOV_AGENCY")
        self.assertEqual((a["status"], a["clock"]), ("PAUSED", b["clock"]))
        self.c.post("/api/v1/platform/operations/control", headers=h("GOV_AGENCY"), json={"action": "resume"})
        self.c.post("/api/v1/platform/operations/control", headers=h("GOV_AGENCY"), json={"action": "speed", "seconds_per_hour": 60})
        tick(60)
        c = self.ops("GOV_AGENCY")
        self.assertAlmostEqual((datetime.fromisoformat(c["clock"]) - datetime.fromisoformat(b["clock"])).total_seconds(), 3600, delta=1)
        self.assertEqual(self.c.post("/api/v1/platform/operations/control", headers=h("GOV_AGENCY"),
                                     json={"action": "explode"}).status_code, 422)

    def test_10_isolation_and_no_effect_on_history_ku_or_security(self):
        mall = self.c.get("/api/v1/platform/operations/sessions", params={"limit": 50}, headers=h("MALL")).json()["sessions"]
        bus = self.c.get("/api/v1/platform/operations/sessions", params={"limit": 50}, headers=h("BUS_STATION")).json()["sessions"]
        self.assertFalse({s["session_id"] for s in mall} & {s["session_id"] for s in bus})
        self.assertTrue(all(s["charger_id"] in [str(p) for p in range(21, 29)] for s in mall))
        for ws in SESSION_WS:
            self.assertEqual(hist_count(ws), self.hist_before[ws])
        from scripts.db_fingerprint import fingerprint
        from sqlalchemy.engine import make_url
        ku_now = fingerprint(make_url(base._pg_url("KU_DATABASE_URL", base.KU_TEST_DB)).render_as_string(hide_password=False))["tables"]
        self.assertEqual(ku_now, base._state["ku_fp_before"]["tables"])
        for ws in ORDER:
            after = self.c.get("/api/v1/security/overview", params={"period": "all"}, headers=h(ws)).json()
            m0 = {m["key"]: m["value"] for m in self.sec_before[ws]["metrics"]}
            m1 = {m["key"]: m["value"] for m in after["metrics"]}
            for k in ("processed", "rejected", "anomalies", "open"):
                self.assertEqual(m1[k], m0[k], (ws, k))
            self.assertEqual(after["test_counts"], self.sec_before[ws]["test_counts"])   # no Test Lab run was started either
        self.assertEqual(self.c.get("/api/v1/platform/operations", headers=h("MALL_LEGACY_SIM")).status_code, 403)

    def test_11_since_last_visit_and_alerts_follow_operations(self):
        for _ in range(48):
            tick(30)
            self.ops("MALL")
        home = self.c.get("/api/v1/platform/home", params={"mode": "operations", "record_visit": False}, headers=h("MALL")).json()
        kinds = {c["kind"] for c in home["since_last_visit"]["changes"]}
        self.assertIn("VIRTUAL_DAY", kinds)
        al = self.c.get("/api/v1/platform/alerts", params={"mode": "operations"}, headers=h("MALL")).json()
        self.assertTrue(all(a["label"] == "VIRTUAL OPERATIONS" for a in al["alerts"]))
        self.assertFalse(any(a["category"] == "DATA_FRESHNESS" for a in al["alerts"]))   # old-data warning stays in Historical
        hist = self.c.get("/api/v1/platform/alerts", params={"mode": "historical"}, headers=h("MALL")).json()
        self.assertTrue(any(a["category"] == "DATA_FRESHNESS" for a in hist["alerts"]))
        dec = self.c.get("/api/v1/platform/decisions", params={"mode": "operations"}, headers=h("MALL")).json()
        self.assertEqual(dec["action"], "MONITOR")
        self.assertIn("never justify building chargers", dec["safeguards"])
        self.assertTrue(dec["recommendations"])


if __name__ == "__main__":
    unittest.main()

"""v20.0 Mall Use Case (Simulated) — in-process tests.

Engine: determinism and resumability, session ↔ hourly reconciliation, charger ratings and the shared site limit,
chronology, energy delivered only while charging (not spread over the plugged-in time), demand shape, queue / lost
demand, faults and maintenance, missing meter readings, billing.
Storage (SQLite in memory, never a real database): ingest validation, idempotent duplicates, conflicts and late hours,
immutability of final sessions, missing readings kept missing (no false zeros), test-event marking.
Finance definitions, expansion appraisal maths and decision rule, settings validation, isolation guards.
Everything here is SIMULATED.
"""

import math
import unittest
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.mall import analytics as an
from app.mall import config as cfg
from app.mall import expansion as ex
from app.mall import ops, store
from app.mall.engine import STEP_MIN, EngineParams, MallEngine, Prices
from app.mall.models import MallBase, MallQuarantineDB, MallSessionDB

H = timedelta(hours=1)
_RUN: dict = {}


def week_run():
    """7 simulated days with default parameters (cached across tests)."""
    if "week" not in _RUN:
        e = MallEngine(EngineParams())
        _RUN["week"] = (e, e.run_hours(24 * 7))
    return _RUN["week"]


def all_sessions(packets, engine):
    final = {s["session_id"]: s for p in packets for s in p["sessions_ended"]}
    for s in packets[-1]["sessions_active"]:
        final.setdefault(s["session_id"], s)
    return list(final.values())


class EngineDeterminism(unittest.TestCase):
    def test_split_run_with_saved_state_equals_one_run(self):
        a = MallEngine(EngineParams()).run_hours(60)
        e1 = MallEngine(EngineParams())
        b = e1.run_hours(25)
        e2 = MallEngine.from_state(EngineParams(), e1.dump_state())
        b += e2.run_hours(35)
        self.assertEqual([p["readings"] for p in a], [p["readings"] for p in b])
        self.assertEqual([[s["session_id"] for s in p["sessions_ended"]] for p in a],
                         [[s["session_id"] for s in p["sessions_ended"]] for p in b])

    def test_same_seed_same_history_other_seed_differs(self):
        a = MallEngine(EngineParams()).run_hours(24)
        b = MallEngine(EngineParams()).run_hours(24)
        c = MallEngine(EngineParams(seed=7)).run_hours(24)
        self.assertEqual(sum(p["site"]["energy_kwh"] for p in a), sum(p["site"]["energy_kwh"] for p in b))
        self.assertNotEqual(sum(p["site"]["energy_kwh"] for p in a), sum(p["site"]["energy_kwh"] for p in c))

    def test_engine_refuses_to_start_mid_hour(self):
        e = MallEngine(EngineParams())
        e.state["step"] = 3
        with self.assertRaises(AssertionError):
            e.advance_hour()


class EnginePhysics(unittest.TestCase):
    def test_hourly_meter_readings_equal_session_energy(self):
        e, pk = week_run()
        sess = all_sessions(pk, e)
        by = defaultdict(float)
        for s in sess:
            for hour, kwh in s["hourly_kwh"].items():
                by[(s["charger_id"], hour)] += kwh
        worst = 0.0
        for p in pk:
            for r in p["readings"]:
                worst = max(worst, abs(by.get((r["charger_id"], p["hour_end"]), 0.0) - r["energy_kwh"]))
        self.assertLess(worst, 1e-9)
        for s in sess:
            self.assertAlmostEqual(sum(s["hourly_kwh"].values()), s["energy_kwh"], places=9)

    def test_charger_ratings_and_shared_site_limit_are_obeyed(self):
        _, pk = week_run()
        for p in pk:
            self.assertLessEqual(p["site"]["peak_kw"], cfg.SITE_LIMIT_KW + 1e-9)
            self.assertLessEqual(p["site"]["energy_kwh"], cfg.SITE_LIMIT_KW * 1.0 + 1e-9)
            for r in p["readings"]:
                rated = cfg.BY_ID[r["charger_id"]].rated_kw
                self.assertLessEqual(r["peak_kw"], rated + 1e-9)
                self.assertLessEqual(r["energy_kwh"], rated * 1.0 + 1e-9)

    def test_high_demand_binds_the_limit_and_scales_power_without_exceeding_it(self):
        e = MallEngine(EngineParams(demand_multiplier=3.0, faults=False))
        pk = e.run_hours(24 * 3)
        self.assertGreater(sum(p["site"]["limit_binding_minutes"] for p in pk), 0)
        self.assertGreater(sum(p["site"]["curtailed_kwh"] for p in pk), 0)
        self.assertLessEqual(max(p["site"]["peak_kw"] for p in pk), cfg.SITE_LIMIT_KW + 1e-9)
        self.assertGreater(sum(len(p["unserved"]) for p in pk), 0)

    def test_session_chronology(self):
        e, pk = week_run()
        for s in all_sessions(pk, e):
            ts = [s[k] for k in ("arrival_at", "connected_at", "charge_start_at", "charge_end_at", "departure_at") if s[k]]
            parsed = [datetime.fromisoformat(t) for t in ts]
            self.assertEqual(parsed, sorted(parsed), s["session_id"])
            self.assertGreaterEqual(s["queue_wait_minutes"], 0)

    def test_energy_is_not_spread_over_the_plugged_in_time(self):
        e, pk = week_run()
        done = [s for p in pk for s in p["sessions_ended"] if s["energy_kwh"] > 0]
        idle = [s for s in done if s["idle_minutes"] >= 15]
        self.assertGreater(len(idle), len(done) * 0.2, "many AC drivers stay plugged in after charging finishes")
        for s in done:
            ch_h = s["charging_minutes"] / 60.0
            self.assertLessEqual(s["energy_kwh"], s["max_feasible_kw"] * (ch_h + 0.0005 / 60) + 1e-6)   # minutes are rounded to 0.001
            self.assertLessEqual(s["avg_power_kw"], s["max_feasible_kw"] * 1.001 + 1e-6)
            self.assertLessEqual(s["charging_minutes"], s["connected_minutes"] + 1e-6)
            self.assertLessEqual(s["energy_kwh"], s["requested_kwh"] + 1e-6)
        # an idle-heavy session has an average power while charging far above energy / connected time
        s = max(idle, key=lambda x: x["idle_minutes"])
        self.assertGreater(s["avg_power_kw"], s["energy_kwh"] / (s["connected_minutes"] / 60.0) * 1.2)

    def test_demand_follows_shopping_hours_and_weekends(self):
        e = MallEngine(EngineParams(faults=False))
        pk = e.run_hours(24 * 28)
        by_hour = defaultdict(int)
        by_wd = defaultdict(list)
        for p in pk:
            t = datetime.fromisoformat(p["hour_end"]).astimezone(cfg.ZONE) - H
            by_hour[t.hour] += p["site"]["arrivals"]
            by_wd[t.weekday()].append(p["site"]["arrivals"])
        self.assertGreater(sum(by_hour[h] for h in (18, 19, 20)), 4 * sum(by_hour[h] for h in (3, 4, 5)))
        weekday = sum(sum(by_wd[d]) for d in range(4)) / 4
        weekend_ish = sum(sum(by_wd[d]) for d in (4, 5)) / 2
        self.assertGreater(weekend_ish, weekday)

    def test_ac_and_dc_sessions_differ(self):
        e, pk = week_run()
        done = [s for p in pk for s in p["sessions_ended"] if s["energy_kwh"] > 0]
        ac = [s for s in done if s["charger_kind"] == "AC"]
        dc = [s for s in done if s["charger_kind"] == "DC"]
        self.assertTrue(ac and dc)
        self.assertGreater(sum(s["avg_power_kw"] for s in dc) / len(dc), 2 * sum(s["avg_power_kw"] for s in ac) / len(ac))
        self.assertLess(sum(s["connected_minutes"] for s in dc) / len(dc), sum(s["connected_minutes"] for s in ac) / len(ac))
        for s in dc:
            self.assertLessEqual(s["connected_minutes"], 75 + STEP_MIN)

    def test_outages_stop_energy_and_interrupt_sessions(self):
        e = MallEngine(EngineParams())
        windows, pk = [], []
        for d in range(60):
            windows += e.windows_for_day(d)
        self.assertTrue(any(w["status"] == "OFFLINE" for w in windows))
        self.assertTrue(any(w["status"] == "UNAVAILABLE" for w in windows))
        pk = e.run_hours(24 * 60)
        read = {(r["charger_id"], p["hour_end"]): r["energy_kwh"] for p in pk for r in p["readings"]}
        checked = 0
        for w in windows:
            first_full = -(-w["start_step"] // 12)          # first hour index fully inside the window
            last_full = w["end_step"] // 12
            for h in range(first_full, last_full):
                hour_end = e.hour_end(h).isoformat()
                if (w["charger_id"], hour_end) in read:
                    self.assertEqual(read[(w["charger_id"], hour_end)], 0.0)
                    checked += 1
        self.assertGreater(checked, 0)
        statuses = {s["status"] for p in pk for s in p["sessions_ended"]}
        self.assertIn("INTERRUPTED", statuses)
        self.assertTrue({"COMPLETED", "ENDED_BY_DRIVER"} <= statuses)

    def test_lost_demand_is_recorded_with_a_reason(self):
        e = MallEngine(EngineParams(demand_multiplier=2.0))
        pk = e.run_hours(24 * 4)
        lost = [u for p in pk for u in p["unserved"]]
        self.assertTrue(lost)
        self.assertTrue({u["reason"] for u in lost} <= {"WAITED_TOO_LONG", "QUEUE_FULL"})
        self.assertTrue(all(u["data_kind"] == "SIMULATED" for u in lost))
        waited = [s for p in pk for s in p["sessions_ended"] if s["queue_wait_minutes"] > 0]
        self.assertTrue(waited, "some drivers queue and are then served")

    def test_missing_meter_reading_is_flagged_not_zeroed(self):
        from simulator.mall_simulator_service import wire
        e = MallEngine(EngineParams())
        found = None
        for _ in range(24 * 40):
            p = e.advance_hour()
            if any(r["missing"] for r in p["readings"]):
                found = p
                break
        self.assertIsNotNone(found)
        w = wire(found)
        self.assertLess(len(w["readings"]), 6)
        self.assertEqual(w["source"], cfg.SOURCE_ID)

    def test_billing_uses_energy_price_and_fee(self):
        e = MallEngine(EngineParams())
        pr = Prices(1.25, 0.40, 2.0, 9)
        done = [s for p in e.run_hours(24 * 2, pr) for s in p["sessions_ended"]]
        for s in done:
            fee = 2.0 if s["energy_kwh"] > 0 else 0.0
            self.assertAlmostEqual(s["billed_aed"], s["energy_kwh"] * 1.25 + fee, places=9)
            self.assertAlmostEqual(s["purchase_cost_aed"], s["energy_kwh"] * 0.40, places=9)
            self.assertEqual(s["settings_version"], 9)
            self.assertEqual(s["data_kind"], "SIMULATED")


# ---------------------------------------------------------------------------- storage (SQLite in memory)
class StoreCase(unittest.TestCase):
    def setUp(self):
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        MallBase.metadata.create_all(eng)
        self.eng = eng
        self.db = sessionmaker(bind=eng)()
        an._CACHE.update(key=None, data=None, at=0.0)

    def tearDown(self):
        self.db.close()
        self.eng.dispose()

    def packets(self, n):
        from simulator.mall_simulator_service import wire
        e = MallEngine(EngineParams())
        return [wire(p) for p in e.run_hours(n)]


class Ingest(StoreCase):
    def test_accepts_history_and_duplicates_are_idempotent(self):
        pk = self.packets(30)
        r = ops.ingest_batch(self.db, pk, is_bootstrap=True)
        self.assertEqual(r["accepted"], 30)
        again = ops.ingest_hour(self.db, pk[-1])
        self.assertEqual(again["status"], "DUPLICATE")

    def test_conflicting_late_and_implausible_hours_are_quarantined(self):
        pk = self.packets(4)
        ops.ingest_batch(self.db, pk[:3])
        bad = dict(pk[2], readings=[dict(r, energy_kwh=r["energy_kwh"] + 1.0) for r in pk[2]["readings"]])
        self.assertEqual(ops.ingest_hour(self.db, bad)["reasons"], ["CONFLICTING_DUPLICATE_HOUR"])
        nxt = dict(pk[3])
        too_much = dict(nxt, readings=[dict(r, energy_kwh=99.0) if r["charger_id"] == "MALL-01" else r for r in nxt["readings"]])
        res = ops.ingest_hour(self.db, too_much)
        self.assertEqual(res["status"], "REJECTED")
        self.assertIn("ENERGY_ABOVE_RATING_X_1H:MALL-01", res["reasons"])
        half = dict(nxt, hour_end=(datetime.fromisoformat(nxt["hour_end"]) + timedelta(minutes=30)).isoformat())
        self.assertEqual(ops.ingest_hour(self.db, half)["reasons"], ["NOT_A_COMPLETED_HOUR_BOUNDARY"])
        self.assertEqual(ops.ingest_hour(self.db, nxt)["status"], "ACCEPTED")
        early = dict(pk[0], hour_end=pk[0]["hour_end"], readings=[])
        self.assertIn(ops.ingest_hour(self.db, early)["status"], ("REJECTED",))
        self.assertGreaterEqual(self.db.query(MallQuarantineDB).count(), 3)

    def test_site_total_above_shared_limit_is_rejected(self):
        pk = self.packets(1)[0]
        huge = dict(pk, readings=[{"charger_id": c, "energy_kwh": cfg.BY_ID[c].rated_kw, "peak_kw": cfg.BY_ID[c].rated_kw} for c in cfg.CHARGER_IDS])
        res = ops.ingest_hour(self.db, huge)
        self.assertIn("SITE_ENERGY_ABOVE_LIMIT_X_1H", res["reasons"])

    def test_bad_session_records_are_quarantined_and_final_sessions_are_immutable(self):
        pk = self.packets(10)
        ops.ingest_batch(self.db, pk[:9])
        final = next(s for p in pk[:9] for s in p["sessions_ended"])
        stored = self.db.get(MallSessionDB, final["session_id"])
        self.assertIsNotNone(stored)
        p = dict(pk[9])
        changed = dict(final, energy_kwh=final["energy_kwh"] + 2.0, hourly_kwh={next(iter(final["hourly_kwh"]), p["hour_end"]): final["energy_kwh"] + 2.0})
        reversed_t = dict(final, session_id="MS-TEST-REVERSED", departure_at="2020-01-01T00:00:00+00:00")
        p["sessions_ended"] = list(p["sessions_ended"]) + [changed, reversed_t]
        res = ops.ingest_hour(self.db, p)
        self.assertEqual(res["status"], "ACCEPTED")
        self.assertEqual(res["sessions_rejected"], 2)
        self.assertAlmostEqual(self.db.get(MallSessionDB, final["session_id"]).energy_kwh, final["energy_kwh"])
        reasons = [q.reasons for q in self.db.query(MallQuarantineDB).all()]
        self.assertIn(["CONFLICTING_FINAL_SESSION"], reasons)
        self.assertTrue(any("TIMESTAMPS_OUT_OF_ORDER" in r for r in reasons))

    def test_missing_reading_stays_missing_and_site_total_is_unknown(self):
        pk = self.packets(3)
        p = dict(pk[2], readings=[r for r in pk[2]["readings"] if r["charger_id"] != "MALL-03"])
        ops.ingest_batch(self.db, pk[:2])
        res = ops.ingest_hour(self.db, p)
        self.assertIn("MISSING_METER_READINGS:MALL-03", res["flags"])
        ds = an.load(self.db)
        t = ops.utc(p["hour_end"])
        self.assertIsNone(ds.site_kwh(t))
        self.assertNotIn(t, ds.readings["MALL-03"])

    def test_acceptance_test_packets_are_marked_as_test_events(self):
        pk = self.packets(1)[0]
        bad = dict(pk, source="ACCEPTANCE_TEST", readings=[{"charger_id": "MALL-01", "energy_kwh": -1.0, "peak_kw": 0.0}])
        ops.ingest_hour(self.db, bad)
        q = self.db.query(MallQuarantineDB).one()
        self.assertTrue(q.is_test)


class Finance(StoreCase):
    def test_definitions_gross_margin_is_not_profit(self):
        ops.ingest_batch(self.db, self.packets(48))
        ds = an.load(self.db)
        m = an.money_block(ds, ds.first_hour - H, ds.clock)
        self.assertAlmostEqual(m["gross_margin_aed"], round(m["revenue_aed"] - m["electricity_cost_aed"], 2), places=1)
        self.assertIsNone(m["operating_result_aed"], "no operating result unless costs are configured")
        self.assertAlmostEqual(m["revenue_aed"], round(m["energy_sold_kwh"] * 1.25, 2), delta=0.05)
        ops.save_settings(self.db, {"om_cost_aed_per_charger_month": 300.0}, "test")
        an._CACHE.update(key=None)
        ds = an.load(self.db)
        m2 = an.money_block(ds, ds.first_hour - H, ds.clock)
        self.assertIsNotNone(m2["operating_result_aed"])
        self.assertLess(m2["operating_result_aed"], m2["gross_margin_aed"])
        f = an.finance(ds, "day")
        self.assertIn("NOT profit", f["definitions"]["gross_margin"])
        self.assertIn("not net profit", f["definitions"]["operating_result"])
        self.assertNotIn("net_profit", str(f.keys()) + str(f["totals"]["last_seven_days"].keys()))


class Expansion(unittest.TestCase):
    def test_capital_recovery_factor(self):
        self.assertAlmostEqual(ex.crf(0.0, 8), 1 / 8)
        self.assertAlmostEqual(ex.crf(0.06, 8), 0.06 * 1.06 ** 8 / (1.06 ** 8 - 1))

    def test_missing_cost_assumptions_mean_no_economic_result(self):
        s = cfg.validate_settings({"capex_dc_charger_aed": None})
        self.assertIsNone(ex.annual_cost(ex.CANDIDATES[1], s))
        c = ex.annual_cost(ex.CANDIDATES[2], cfg.validate_settings({}))
        self.assertEqual(c["capex_aed"], 2 * 25000 + 50 * 1200)

    def test_too_little_history_abstains(self):
        r = ex.evaluate(cfg.validate_settings({}), cfg.HISTORY_START + timedelta(days=3), 72)
        self.assertEqual(r["decision"]["action"], "ABSTAIN")

    def test_candidates_see_the_same_drivers_and_more_chargers_do_not_add_power(self):
        s = cfg.validate_settings({})
        end = cfg.HISTORY_START + timedelta(days=5)
        base = ex.simulate(ex.CANDIDATES[0], 1.5, end, s, days=3)
        more = ex.simulate(ex.CANDIDATES[1], 1.5, end, s, days=3)
        self.assertEqual(base["arrivals"], more["arrivals"])
        self.assertLessEqual(more["lost_drivers"], base["lost_drivers"])
        self.assertEqual(more["site_limit_kw"], base["site_limit_kw"])
        self.assertLessEqual(more["peak_kw"], 150 + 1e-6)
        self.assertEqual(more["chargers"], 8)
        ten = ex.simulate(ex.CANDIDATES[4], 1.0, end, s, days=3)
        self.assertEqual(ten["chargers"], 10)
        self.assertEqual(ten["site_limit_kw"], 250)


class SettingsAndIsolation(unittest.TestCase):
    def test_settings_validation(self):
        with self.assertRaises(cfg.SettingsError):
            cfg.validate_settings({"customer_price_aed_per_kwh": -1})
        with self.assertRaises(cfg.SettingsError):
            cfg.validate_settings({"unknown": 1})
        v = cfg.validate_settings({})
        self.assertEqual((v["customer_price_aed_per_kwh"], v["purchase_tariff_aed_per_kwh"], v["site_limit_kw"]), (1.25, 0.40, 150.0))
        self.assertIn("HYPOTHETICAL", v["emission_factor_source"])
        self.assertIsNone(v["demand_charge_aed_per_kw_month"])

    def test_fleet_definition(self):
        self.assertEqual([c.charger_id for c in cfg.CHARGERS], [f"MALL-0{i}" for i in range(1, 7)])
        self.assertEqual(sum(c.rated_kw for c in cfg.CHARGERS), 208.0)
        self.assertEqual([c.kind for c in cfg.CHARGERS], ["AC"] * 4 + ["DC"] * 2)
        self.assertTrue(all(len(c.connector_ids) == 1 for c in cfg.CHARGERS))
        self.assertIn("Simulated", cfg.WORKSPACE_NAME)

    def test_store_refuses_protected_databases(self):
        for name in ("evision_ku", "evision_othercompany"):
            with self.assertRaises(store.MallStoreError):
                store.check_url(f"postgresql+psycopg2://localhost:5432/{name}")
        self.assertTrue(store.check_url("postgresql+psycopg2://localhost:5432/evision_mall"))


if __name__ == "__main__":
    unittest.main()

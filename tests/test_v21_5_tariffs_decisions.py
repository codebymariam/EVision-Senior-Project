"""EVision v21.5 — prefilled tariff editor, tariff versions / scheduling / restore / comparison, separate electricity cost,
Finance currency integration, contextual + central decision support, virtual charger detail and session timeline.

Runs on the same isolated databases as tests/test_v21_workspaces.py (temporary SQLite history + platform files filled by the
real importer from Dataset.zip, a pg_dump copy of evision_ku, the evision_security_test database). Real time is replaced by a
controllable clock so the virtual site advances deterministically.
"""

from __future__ import annotations

import csv
import io
import unittest
import zipfile
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

import tests.test_v21_workspaces as base
from tests.test_v21_workspaces import ORDER, SESSION_WS, _client, h, hist_count

UTC = timezone.utc
WALL = [datetime(2026, 10, 29, 8, 0, tzinfo=UTC)]

EXPECTED_TOU = [("00:00", "08:00", 0.3784), ("08:00", "11:00", 0.9014), ("11:00", "13:00", 0.3784), ("13:00", "19:00", 0.9014),
                ("19:00", "21:00", 1.2064), ("21:00", "22:00", 0.9014), ("22:00", "24:00", 0.3784)]


def setUpModule():
    base.setUpModule()
    from app.platform import operations as O
    base._state["ops_wall_215"] = O._wall
    O._wall = lambda: WALL[0]


def tearDownModule():
    from app.platform import operations as O
    O._wall = base._state.pop("ops_wall_215", O._wall)
    base.tearDownModule()


def tick(seconds: float) -> None:
    WALL[0] += timedelta(seconds=seconds)


class TariffsAndDecisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = _client()
        cls.hist_before = {ws: hist_count(ws) for ws in SESSION_WS}

    # ---------------------------------------------------------------- helpers
    def get(self, ws, path, **params):
        r = self.c.get(path, headers=h(ws), params=params or None)
        self.assertEqual(r.status_code, 200, f"{ws} {path}: {r.text[:300]}")
        return r.json()

    def post(self, ws, path, body, status=200):
        r = self.c.post(path, headers=h(ws), json=body)
        self.assertEqual(r.status_code, status, f"{ws} {path}: {r.text[:300]}")
        return r.json()

    def put_settings(self, ws, body, status=200):
        r = self.c.put("/api/v1/platform/settings", headers=h(ws), json=body)
        self.assertEqual(r.status_code, status, r.text[:300])
        return r.json()

    def advance(self, ws, seconds=30, n=1):
        for _ in range(n):
            tick(seconds)
            st = self.get(ws, "/api/v1/platform/operations")
        return st

    # ---------------------------------------------------------------- 1. the source CSV
    def test_01_imported_schedule_matches_the_source_csv(self):
        from app.platform.importer import ARCHIVE
        with zipfile.ZipFile(ARCHIVE) as z:
            name = next(n for n in z.namelist() if n.endswith("Time-of-use_Price.csv"))
            rows = list(csv.reader(io.StringIO(z.read(name).decode("utf-8-sig"))))
        self.assertEqual(rows[0][1].strip(), "Electricity Price(Yuan/kWh)")       # an ELECTRICITY price in the source
        src = [(r[0].split("-")[0], "24:00" if r[0].split("-")[1] == "23:59" else r[0].split("-")[1], float(r[1])) for r in rows[1:]]
        self.assertEqual(src, EXPECTED_TOU)                                         # the seven periods requested, verified
        for ws in SESSION_WS:
            ref = self.get(ws, "/api/v1/platform/tariffs")["reference"]
            self.assertEqual([(p["start"], p["end"], p["price"]) for p in ref["periods"]], EXPECTED_TOU)
            self.assertEqual(ref["currency"], "CNY")
            self.assertIn("NOT a verified historical customer tariff", ref["adopted_note"])

    # ---------------------------------------------------------------- 2. prices are in the fields when Tariffs opens
    def test_02_editor_is_prefilled_in_every_workspace(self):
        for ws in SESSION_WS:
            t = self.get(ws, "/api/v1/platform/tariffs")
            self.assertEqual(t["currency_symbol"], "¥")
            ed = t["editor"]
            self.assertEqual(ed["schedule_type"], "SAME_EVERY_DAY")
            self.assertEqual([(p["start"], p["end"], p["price"]) for p in ed["periods"]], EXPECTED_TOU)
            self.assertTrue(t["active"]["is_reference_adopted"])
            self.assertIn("Adopted pricing SCENARIO", t["note"])
            self.assertTrue(t["active"]["effective_text"])
        for ws, cur, sym in (("KU", "AED", "د.إ"), ("OTHERCOMPANY", "USD", "$")):
            t = self.get(ws, "/api/v1/platform/tariffs")
            self.assertEqual((t["currency"], t["currency_symbol"], t["active"]["mode"]), (cur, sym, "FREE"))
            self.assertEqual(t["editor"]["periods"], [{"start": "00:00", "end": "24:00", "price": 0.0, "free": True}])
            self.assertIsNone(t["reference"])

    # ---------------------------------------------------------------- 3. unchanged schedule keeps its provenance
    def test_03_saving_the_unchanged_schedule_keeps_imported_provenance(self):
        periods = [{"start": a, "end": b, "price": p} for a, b, p in EXPECTED_TOU]
        t = self.post("GOV_AGENCY", "/api/v1/platform/tariffs", {"mode": "HOURLY", "definition": {"periods": periods}})
        self.assertEqual((t["mode"], t["status"]), ("IMPORTED_TOU", "DRAFT"))
        self.assertIn("adopted", t["name"].lower())

    # ---------------------------------------------------------------- 4. edit → save and activate → future sessions only
    def test_04_edited_rate_applies_to_later_virtual_sessions_and_finance(self):
        ws = "MALL"
        self.advance(ws, n=4)
        default = self.get(ws, "/api/v1/platform/tariffs")["active"]
        periods = [{"start": a, "end": b, "price": (1.5 if a == "19:00" else p)} for a, b, p in EXPECTED_TOU]
        cmp = self.post(ws, "/api/v1/platform/tariffs/compare-reference", {"mode": "HOURLY", "definition": {"periods": periods}})
        diff = [x["hour"] for x in cmp["hours"] if abs(x["difference_vs_reference"]) > 1e-9]
        self.assertEqual(diff, [19, 20])                                           # only the edited period differs
        self.assertIn("Imported reference", cmp["options"])
        clock_before = datetime.fromisoformat(self.get(ws, "/api/v1/platform/operations")["clock"])
        t = self.post(ws, "/api/v1/platform/tariffs", {"mode": "HOURLY", "definition": {"periods": periods}, "name": "Evening 1.5",
                                                       "activate": True})
        self.assertEqual(t["status"], "ACTIVE")
        self.assertEqual(datetime.fromisoformat(t["activated_virtual_at"]), clock_before)
        lst = self.get(ws, "/api/v1/platform/tariffs")
        self.assertEqual(lst["active"]["id"], t["id"])
        self.assertFalse(lst["active"]["is_reference_adopted"])
        self.assertEqual(next(p["price"] for p in lst["editor"]["periods"] if p["start"] == "19:00"), 1.5)
        self.assertEqual([v["status"] for v in lst["versions"] if v["id"] == default["id"]], ["ARCHIVED"])
        self.advance(ws, n=40)
        from app.platform import tariffs as T
        from app.platform import config_store as C
        from app.platform import operations as O
        from app.platform.models import PlatOpsSession
        rows = O._sessions(ws, O._st(ws)["generation"], PlatOpsSession.status == "COMPLETED")
        before = [r for r in rows if r["start_at"] <= clock_before]
        after = [r for r in rows if r["start_at"] > clock_before]
        self.assertTrue(before and after)
        self.assertTrue(all(r["tariff_id"] == default["id"] for r in before))
        new = C.get_tariff(ws, t["id"])
        for r in after:
            self.assertEqual(r["tariff_id"], t["id"])
            self.assertAlmostEqual(r["total_charge"], T.session_charge(new, r["start_at"], r["end_at"], r["energy_kwh"] or 0)[0], places=3)
        fin = self.get(ws, "/api/v1/platform/finance", mode="operations", period="week")
        self.assertEqual(fin["currency_symbol"], "¥")
        self.assertEqual(fin["customer_tariff"]["id"], t["id"])
        self.assertEqual(next(p["price"] for p in fin["customer_tariff"]["today"] if p["start"] == "19:00"), 1.5)
        self.assertEqual(fin["electricity_cost_schedule"]["basis"], "SOURCE TARIFF ESTIMATE")
        self.assertEqual([(p["start"], p["end"], p["price"]) for p in fin["electricity_cost_schedule"]["periods"]], EXPECTED_TOU)
        self.assertIn(t["id"], [b["tariff_id"] for b in fin["by_tariff"]])

    # ---------------------------------------------------------------- 5. a tariff scheduled for a date takes effect at 00:00
    def test_05_scheduled_tariff_takes_effect_at_its_virtual_date(self):
        ws = "BUS_STATION"
        self.advance(ws, n=2)
        vnow = datetime.fromisoformat(self.get(ws, "/api/v1/platform/operations")["clock"])
        eff = vnow.date() + timedelta(days=1)
        active_before = self.get(ws, "/api/v1/platform/tariffs")["active"]
        t = self.post(ws, "/api/v1/platform/tariffs", {"mode": "FIXED", "definition": {"price_per_kwh": 0.7},
                                                       "effective_from": eff.isoformat(), "activate": True, "name": "From tomorrow"})
        self.assertEqual(t["status"], "SCHEDULED")
        lst = self.get(ws, "/api/v1/platform/tariffs")
        self.assertEqual(lst["active"]["id"], active_before["id"])                  # nothing changes before the date
        self.assertEqual([x["id"] for x in lst["scheduled"]], [t["id"]])
        midnight = datetime.combine(eff, datetime.min.time())
        while datetime.fromisoformat(self.get(ws, "/api/v1/platform/operations")["clock"]) < midnight + timedelta(hours=3):
            tick(300)
        lst = self.get(ws, "/api/v1/platform/tariffs")
        self.assertEqual(lst["active"]["id"], t["id"])
        self.assertEqual(datetime.fromisoformat(lst["active"]["activated_virtual_at"]), midnight)
        from app.platform import operations as O
        from app.platform.models import PlatOpsSession
        rows = O._sessions(ws, O._st(ws)["generation"], PlatOpsSession.start_at.is_not(None))
        self.assertTrue(all(r["tariff_id"] == t["id"] for r in rows if r["start_at"] >= midnight))
        self.assertTrue(all(r["tariff_id"] != t["id"] for r in rows if r["start_at"] < midnight))
        self.assertTrue(any(r["start_at"] >= midnight for r in rows))

    # ---------------------------------------------------------------- 6. never overwrite an operator's tariff
    def test_06_defaults_never_overwrite_an_operator_tariff(self):
        from app.platform import config_store as C
        ws = "GOV_AGENCY"
        t = self.post(ws, "/api/v1/platform/tariffs", {"mode": "FIXED", "definition": {"price_per_kwh": 1.1}, "activate": True})
        for _ in range(3):
            C.ensure_default_tariff(ws)
        lst = self.get(ws, "/api/v1/platform/tariffs")
        self.assertEqual(lst["active"]["id"], t["id"])
        self.assertEqual(lst["editor"]["periods"], [{"start": "00:00", "end": "24:00", "price": 1.1, "free": False}])
        # restore the imported schedule = saving it again as a new version (the fields are filled from the reference)
        ref = lst["reference"]["periods"]
        r = self.post(ws, "/api/v1/platform/tariffs", {"mode": "HOURLY", "activate": True,
                                                       "definition": {"periods": [{k: p[k] for k in ("start", "end", "price")} for p in ref]}})
        self.assertEqual((r["mode"], r["status"]), ("IMPORTED_TOU", "ACTIVE"))
        self.assertEqual(len([v for v in self.get(ws, "/api/v1/platform/tariffs")["versions"] if v["status"] == "ACTIVE"]), 1)

    # ---------------------------------------------------------------- 7. electricity cost is separate from customer prices
    def test_07_electricity_cost_configuration_is_separate(self):
        ws = "MALL"
        tariff_before = self.get(ws, "/api/v1/platform/tariffs")["active"]
        ce = self.get(ws, "/api/v1/platform/finance/electricity-cost")
        self.assertEqual((ce["mode"], ce["currency_symbol"]), ("SOURCE_TOU", "¥"))
        self.assertEqual([(p["start"], p["end"], p["price"]) for p in ce["periods"]], EXPECTED_TOU)
        own = [{"start": "00:00", "end": "12:00", "price": 0.5}, {"start": "12:00", "end": "24:00", "price": 0.8}]
        self.put_settings(ws, {"electricity_cost_mode": "TOU_SCHEDULE", "electricity_cost_periods": own}, status=422)   # no source
        self.put_settings(ws, {"electricity_cost_mode": "TOU_SCHEDULE", "electricity_cost_periods": own[:1],
                               "procurement_cost_source": "test"}, status=422)                                         # gap
        self.put_settings(ws, {"electricity_cost_mode": "TOU_SCHEDULE", "electricity_cost_periods": own, "procurement_cost_source": "contract"})
        ce = self.get(ws, "/api/v1/platform/finance/electricity-cost")
        self.assertEqual((ce["mode"], ce["basis"], ce["periods"][1]["price"]), ("TOU_SCHEDULE", "OPERATOR ASSUMPTION", 0.8))
        self.advance(ws, n=5)
        fin = self.get(ws, "/api/v1/platform/finance", mode="operations", period="week")
        from app.platform import config_store as C, tariffs as T
        from app.platform.operations import _completed_between, _st
        st = _st(ws)
        rows = _completed_between(ws, st["generation"], st["clock"] - timedelta(days=7), st["clock"])
        cm = C.cost_model(ws)
        expect = sum(T.session_charge(cm["tariff"], r["start_at"], r["end_at"], r["energy_kwh"] or 0)[0] for r in rows)
        self.assertAlmostEqual(fin["summary"]["electricity_cost"], round(expect, 2), places=1)
        self.put_settings(ws, {"electricity_cost_mode": "FLAT", "procurement_cost_per_kwh": 0.6, "procurement_cost_source": "flat test"})
        fin = self.get(ws, "/api/v1/platform/finance", mode="operations", period="week")
        self.assertAlmostEqual(fin["summary"]["electricity_cost"], round(fin["summary"]["energy_kwh"] * 0.6, 2), delta=1.0)
        self.put_settings(ws, {"electricity_cost_mode": "SOURCE_TOU"})
        self.assertEqual(self.get(ws, "/api/v1/platform/finance/electricity-cost")["mode"], "SOURCE_TOU")
        self.assertEqual(self.get(ws, "/api/v1/platform/tariffs")["active"]["id"], tariff_before["id"])   # customer prices untouched
        # KU: free customer charging + an electricity cost; Research has no imported schedule to choose
        self.assertEqual(self.get("KU", "/api/v1/platform/finance/electricity-cost")["mode"], "NONE")
        self.put_settings("OTHERCOMPANY", {"electricity_cost_mode": "SOURCE_TOU"}, status=422)
        self.put_settings("KU", {"electricity_cost_mode": "FLAT", "procurement_cost_per_kwh": 0.3, "procurement_cost_source": "test"})
        self.advance("KU", n=10)
        fk = self.get("KU", "/api/v1/platform/finance", mode="operations", period="week")
        self.assertEqual((fk["currency_symbol"], fk["customer_tariff"]["mode"]), ("د.إ", "FREE"))
        self.assertEqual(fk["electricity_cost_schedule"]["basis"], "OPERATOR ASSUMPTION")
        self.assertEqual(fk["summary"]["charging_revenue"] or 0, 0)
        self.put_settings("KU", {"electricity_cost_mode": "NONE"})

    # ---------------------------------------------------------------- 8. recorded payments untouched
    def test_08_recorded_payments_and_history_unchanged(self):
        for ws in SESSION_WS:
            self.assertEqual(hist_count(ws), self.hist_before[ws])
        from app.platform.providers import provider
        before = float(provider("MALL").payment.sum())
        self.post("MALL", "/api/v1/platform/tariffs", {"mode": "FIXED", "definition": {"price_per_kwh": 3.0}})
        from app.platform import providers
        providers.clear_cache()
        self.assertAlmostEqual(float(provider("MALL").payment.sum()), before, places=4)

    # ---------------------------------------------------------------- 9. two connected levels of decision support
    def test_09_recommendations_share_ids_and_evidence_with_the_hub(self):
        for ws in ORDER:
            self.advance(ws, n=2)
            hub = self.get(ws, "/api/v1/platform/decisions/hub")
            self.assertIn(hub["investment"]["action"], ("MONITOR", "ABSTAIN"))         # never INVEST
            self.assertEqual(hub["operations"]["action"], "MONITOR")
            ids = {r["id"]: r for r in hub["recommendations"]}
            for r in hub["recommendations"]:
                self.assertTrue(r["evidence"])
                self.assertTrue(r["uncertainty"])
                self.assertIn(r["priority"], ("HIGH", "MEDIUM", "LOW"))
                self.assertNotIn("INVEST", r["title"].upper().split())
            for module in ("activity", "insights", "forecasting", "infrastructure", "tariffs", "finance", "sustainability", "security"):
                for r in self.get(ws, "/api/v1/platform/recommendations", module=module)["recommendations"]:
                    self.assertIn(r["id"], ids)
                    self.assertEqual(r["evidence"], ids[r["id"]]["evidence"])
            home = self.get(ws, "/api/v1/platform/home", mode="operations", record_visit="false")
            self.assertLessEqual(len(home["recommendations"]), 3)
            self.assertTrue(all(r["id"] in ids for r in home["recommendations"]))
            self.assertIn(home["investment"]["action"], ("MONITOR", "ABSTAIN"))
            self.assertEqual(len(hub["chargers"]), len(self.get(ws, "/api/v1/platform/operations")["chargers"]))
        for ws in SESSION_WS:
            adopted = self.get(ws, "/api/v1/platform/tariffs")["active"]["is_reference_adopted"]
            ids = [r["id"] for r in self.get(ws, "/api/v1/platform/decisions/hub")["recommendations"]]
            self.assertEqual("tariffs.confirm_adopted" in ids, adopted)

    def test_10_recommendation_status_and_history(self):
        ws = "KU"
        rec = self.get(ws, "/api/v1/platform/recommendations", module="sustainability")["recommendations"][0]
        self.post(ws, f"/api/v1/platform/recommendations/{rec['id']}/status", {"status": "ACKNOWLEDGED", "note": "checking"})
        hub = self.get(ws, "/api/v1/platform/decisions/hub")
        self.assertEqual(next(r for r in hub["recommendations"] if r["id"] == rec["id"])["status"], "ACKNOWLEDGED")
        self.assertTrue(any(h_.get("rec_id") == rec["id"] for h_ in hub["history"]))
        self.post(ws, f"/api/v1/platform/recommendations/{rec['id']}/status", {"status": "MAYBE"}, status=422)
        self.post(ws, "/api/v1/platform/recommendations/finance.not_a_rule/status", {"status": "DONE"}, status=404)
        # isolation: another workspace cannot see or change KU's status rows
        other = self.get("MALL", "/api/v1/platform/decisions/hub")
        self.assertFalse(any(h_.get("rec_id") == rec["id"] and h_.get("note") == "checking" for h_ in other["history"]))

    # ---------------------------------------------------------------- 11. charger detail, timeline, demand vs capacity
    def test_11_charger_detail_timeline_and_capacity(self):
        for ws in ORDER:
            self.advance(ws, n=3)
            tl = self.get(ws, "/api/v1/platform/operations/timeline", hours=12)
            st = self.get(ws, "/api/v1/platform/operations")
            self.assertEqual(tl["chargers"], [c["charger_id"] for c in st["chargers"]])
            a, b = datetime.fromisoformat(tl["from"]), datetime.fromisoformat(tl["to"])
            for s in tl["sessions"]:
                self.assertTrue(a <= datetime.fromisoformat(s["bar_start"]) <= datetime.fromisoformat(s["bar_end"]) <= b)
            cid = st["chargers"][0]["charger_id"]
            d = self.get(ws, f"/api/v1/platform/operations/chargers/{cid}")
            self.assertEqual(d["charger_id"], cid)
            self.assertEqual(len(d["hourly_energy_day"]), 24)
            self.assertEqual([f["horizon"] for f in d["forecast"]], [1, 6, 24])
            r = self.c.get("/api/v1/platform/operations/chargers/NOPE", headers=h(ws))
            self.assertEqual(r.status_code, 404)
            inf = self.get(ws, "/api/v1/platform/infrastructure", mode="operations")
            dvc = inf["demand_vs_capacity"]
            self.assertEqual(dvc["chargers"], len(st["chargers"]))
            self.assertEqual(len(dvc["hours"]), 24)
            self.assertTrue(all((x["peak_in_use"] or 0) <= dvc["chargers"] for x in dvc["hours"]))
            su = self.get(ws, "/api/v1/platform/sustainability", mode="operations")
            self.assertTrue(su["comparison"]["rows"])
        # a Mall charger id is not a KU charger
        self.assertEqual(self.c.get("/api/v1/platform/operations/chargers/21", headers=h("KU")).status_code, 404)

    # ---------------------------------------------------------------- 12. isolation of tariffs and settings
    def test_12_workspace_isolation(self):
        mall = self.get("MALL", "/api/v1/platform/tariffs")["active"]
        self.assertEqual(self.c.get(f"/api/v1/platform/tariffs/{mall['id']}", headers=h("KU")).status_code, 404)
        self.assertEqual(self.c.post(f"/api/v1/platform/tariffs/{mall['id']}/activate", headers=h("BUS_STATION")).status_code, 404)
        r = self.c.post("/api/v1/platform/tariffs", headers=h("KU"), json={"mode": "FIXED", "currency": "CNY", "definition": {"price_per_kwh": 1}})
        self.assertEqual(r.status_code, 422)                                       # no currency conversion / foreign currency
        self.put_settings("BUS_STATION", {"emission_factor_kg_per_kwh": 0.5}, status=422)   # a source is required
        self.put_settings("BUS_STATION", {"emission_factor_kg_per_kwh": 0.5, "emission_factor_source": "test factor"})
        self.assertNotEqual(self.get("MALL", "/api/v1/platform/settings")["values"]["emission_factor_kg_per_kwh"], 0.5)


if __name__ == "__main__":
    unittest.main()

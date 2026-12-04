"""v21.0 — five workspaces, historical datasets, replay / simulation / forecasting, tariffs, executive Home and a Security Test
Lab in every workspace. Everything runs on ISOLATED databases:

* Mall / Bus Station / Government Agency history and the platform database: temporary SQLite files, filled by the real
  importer from the preserved archive (data/historical/jiaxing_ev_charging/Dataset.zip — read only);
* security: the PostgreSQL test database evision_security_test (never evision_security);
* KU: a temporary PostgreSQL copy ``evision_ku_v21test`` made with pg_dump (read-only on evision_ku) and pg_restore;
  evision_ku itself is never opened by these tests.

    .venv/bin/python -m unittest tests.test_v21_workspaces -v

Numbers in test names refer to the brief's mandatory validation list (§6.7) and test catalogue (§18).
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
os.environ["EVISION_PLATFORM_BACKGROUND"] = "0"

from app.platform import (changes, config_store as C, forecasting as F, importer, integrity, providers, replay as R,  # noqa: E402
                          services as S, simulation as SIM, store as pstore, tariffs as T)
from app.platform.models import HistBase, HistSession, PlatBase, PlatForecast, PlatSimSession  # noqa: E402
from app.platform.workspaces import ORDER, WORKSPACES  # noqa: E402
from app.security import config as sconfig, registry, service, store as sstore  # noqa: E402
from app.security.models import SecAudit, SecDemoRun, SecQuarantine, SecurityBase  # noqa: E402

SESSION_WS = ("MALL", "BUS_STATION", "GOV_AGENCY")
SEC_TEST_DB = "evision_security_test"
KU_TEST_DB = "evision_ku_v21test"
_state: dict = {}


def _env_url(key: str) -> str:
    """The PostgreSQL URL configured for `key`, passed on by tests/conftest.py only with EVISION_TESTS_USE_POSTGRES=1.
    It is used to reach the server (test databases are created next to it) and, for KU, as the read-only pg_dump source."""
    val = os.getenv(f"EVISION_TEST_SERVER_{key.removesuffix('_DATABASE_URL')}") or ""
    if not val.startswith("postgresql"):
        raise unittest.SkipTest("PostgreSQL integration tests are off (run with EVISION_TESTS_USE_POSTGRES=1)")
    return val


def _pg_url(base_key: str, dbname: str) -> str:
    return make_url(_env_url(base_key)).set(database=dbname).render_as_string(hide_password=False)


def _admin(base_key: str):
    return create_engine(make_url(_env_url(base_key)).set(database="postgres"), isolation_level="AUTOCOMMIT")


def _source_counts() -> dict:
    """Expected per-category counts / posts / payments straight from the archive (independent of the importer)."""
    out = {}
    with zipfile.ZipFile(importer.ARCHIVE) as zf:
        name = next(n for n in zf.namelist() if n.endswith("Charging_Data.csv"))
        with zf.open(name) as fh:
            rd = csv.reader(io.TextIOWrapper(fh, encoding="latin-1"))
            next(rd)
            for row in rd:
                cat = row[2].strip()
                d = out.setdefault(cat, {"n": 0, "posts": set(), "pay": 0.0, "kwh": 0.0, "first": row})
                d["n"] += 1
                d["posts"].add(int(row[1]))
                d["pay"] += float(row[9])
                d["kwh"] += float(row[5])
    return out


def setUpModule():
    # ---- security test database (never evision_security)
    surl = _pg_url("SECURITY_DATABASE_URL", SEC_TEST_DB)
    try:
        e = create_engine(surl)
        with e.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        try:
            with _admin("SECURITY_DATABASE_URL").connect() as c:
                c.execute(text(f'CREATE DATABASE "{SEC_TEST_DB}"'))
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"PostgreSQL not reachable ({type(exc).__name__})")
        e = create_engine(surl)
    assert make_url(surl).database == SEC_TEST_DB
    SecurityBase.metadata.drop_all(e)
    SecurityBase.metadata.create_all(e)
    _state["sec_old"] = (sstore._engine, sstore._factory)
    sstore.use_engine(e)
    _state["tmp"] = Path(tempfile.mkdtemp(prefix="ev21-"))
    _state["secrets_old"] = sconfig.SECRETS_PATH
    sconfig.SECRETS_PATH = _state["tmp"] / "device_secrets.json"
    service._engines.clear()
    # ---- KU: temporary PostgreSQL copy (pg_dump is read-only on evision_ku)
    ku_src = _env_url("KU_DATABASE_URL").replace("postgresql+psycopg2", "postgresql")
    with _admin("KU_DATABASE_URL").connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{KU_TEST_DB}"'))
        c.execute(text(f'CREATE DATABASE "{KU_TEST_DB}"'))
    ku_url = _pg_url("KU_DATABASE_URL", KU_TEST_DB)
    dump = _state["tmp"] / "ku.dump"
    subprocess.run(["pg_dump", "-Fc", "-f", str(dump), ku_src], check=True)
    subprocess.run(["pg_restore", "--no-owner", "-d", ku_url.replace("postgresql+psycopg2", "postgresql"), str(dump)], check=True)
    from app import database
    _state["ku_old"] = (database.engines["KU"], database.session_factories["KU"])
    ke = create_engine(ku_url, pool_pre_ping=True)
    database.engines["KU"] = ke
    database.session_factories["KU"] = sessionmaker(autocommit=False, autoflush=False, bind=ke)
    _state["ku_engine"] = ke
    from scripts.db_fingerprint import fingerprint
    _state["ku_fp_before"] = fingerprint(ku_url)
    # ---- history + platform: temporary SQLite files filled by the real importer
    for ws in SESSION_WS:
        pstore.use_engine(ws, create_engine(f"sqlite:///{_state['tmp'] / (ws + '.sqlite')}", connect_args={"check_same_thread": False}))
    pe = create_engine(f"sqlite:///{_state['tmp'] / 'platform.sqlite'}", connect_args={"check_same_thread": False})
    pstore.use_engine("PLATFORM", pe)
    pstore.ensure_platform_schema()
    providers.clear_cache()
    _state["import"] = {ws: importer.import_workspace(ws) for ws in SESSION_WS}
    _state["source"] = _source_counts()
    with sstore.session_scope() as db:
        registry.sync_registry(db)


def tearDownModule():
    if "sec_old" not in _state:
        return
    sstore._engine, sstore._factory = _state["sec_old"]
    sconfig.SECRETS_PATH = _state["secrets_old"]
    service._engines.clear()
    from app import database
    database.engines["KU"], database.session_factories["KU"] = _state["ku_old"]
    _state["ku_engine"].dispose()
    with _admin("KU_DATABASE_URL").connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{KU_TEST_DB}"'))
    pstore.reset_engines()
    providers.clear_cache()
    shutil.rmtree(_state["tmp"], ignore_errors=True)


def _client():
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from app.platform.api import build_router as plat
    from app.security.api import build_device_router, build_router as sec

    def decode(tok):
        if not tok.startswith("tok-"):
            raise HTTPException(401, "bad")
        org = tok[4:].split(":")[0]
        return {"organization": org, "email": f"user-{tok[4:].replace(':', '-').lower()}@evision.test"}
    app = FastAPI()
    app.include_router(plat(decode))
    app.include_router(sec(decode))
    app.include_router(build_device_router())
    return TestClient(app)


def h(org, user=""):
    return {"Authorization": f"Bearer tok-{org}{':' + user if user else ''}"}


def hist_count(ws) -> int:
    with pstore.history(ws) as s:
        return int(s.execute(select(func.count()).select_from(HistSession)).scalar())


# ============================================================================ dataset (§18 Dataset tests, §6.7 #1–3)
class DatasetImport(unittest.TestCase):
    def test_counts_categories_posts_and_payments_match_the_source(self):     # §6.7 #2
        expect = {"MALL": ("Shopping Mall", list(range(21, 29))), "BUS_STATION": ("Bus Station", list(range(53, 61))),
                  "GOV_AGENCY": ("Government Agency", list(range(61, 69)))}
        for ws, (cat, posts) in expect.items():
            src = _state["source"][cat]
            rep = _state["import"][ws]
            self.assertEqual(rep["source_rows_category"], src["n"])
            self.assertEqual(hist_count(ws), src["n"] - sum(rep["rejected"].values()) - rep["duplicates"])
            self.assertEqual(rep["posts"], posts)
            self.assertEqual(sorted(src["posts"]), posts)
            self.assertTrue(rep["counts_match_source"])
            self.assertAlmostEqual(rep["actual_payment_cny_total"], round(src["pay"], 2), places=1)
            self.assertAlmostEqual(rep["energy_kwh_total"], round(src["kwh"], 3), places=1)
        self.assertEqual({ws: _state["source"][c]["n"] for ws, c in (("MALL", "Shopping Mall"), ("BUS_STATION", "Bus Station"),
                                                                       ("GOV_AGENCY", "Government Agency"))},
                         {"MALL": 56605, "BUS_STATION": 60809, "GOV_AGENCY": 36551})

    def test_reimport_is_idempotent_and_records_are_immutable(self):          # §6.7 #1
        rep = importer.import_workspace("MALL")
        self.assertTrue(rep.get("already_imported"))
        n = hist_count("MALL")
        with self.assertRaises(Exception):
            with pstore.history("MALL") as s:
                s.execute(text("UPDATE hist_sessions SET energy_kwh = energy_kwh + 1 WHERE id = 1"))
        with self.assertRaises(Exception):
            with pstore.history("MALL") as s:
                s.execute(text("DELETE FROM hist_sessions WHERE id = 1"))
        self.assertEqual(hist_count("MALL"), n)
        v = importer.verify_integrity("GOV_AGENCY")
        self.assertEqual((v["status"], v["mismatched"], v["checked"]), ("VERIFIED", 0, hist_count("GOV_AGENCY")))

    def test_timestamps_and_values_stored_exactly_as_recorded(self):
        with pstore.history("MALL") as s:
            r = s.execute(select(HistSession).order_by(HistSession.source_line).limit(1)).scalar_one()
            line = r.source_line
            stored = (r.start_at, r.end_at, r.energy_kwh, r.actual_payment_cny, r.post_id, r.validation_status)
        raw = integrity.archive_lines({line})[line]
        f = next(csv.reader(io.StringIO(raw.decode("latin-1"))))
        self.assertEqual(stored[0], datetime.strptime(f[10].strip(), "%Y-%m-%d %H:%M:%S"))   # no time-zone conversion
        self.assertEqual(stored[1], datetime.strptime(f[11].strip(), "%Y-%m-%d %H:%M:%S"))
        self.assertEqual((stored[2], stored[3], stored[4]), (float(f[5]), float(f[9]), int(f[1])))

    def test_zero_energy_rows_are_flagged_not_rejected(self):
        rep = _state["import"]["MALL"]
        self.assertEqual(rep["rejected"], {})
        self.assertEqual(rep["flags"].get("ZERO_ENERGY"), rep["flagged"])
        with pstore.history("MALL") as s:
            z = s.execute(select(func.count()).where(HistSession.energy_kwh == 0)).scalar()
        self.assertEqual(z, rep["flags"]["ZERO_ENERGY"])

    def test_daily_aggregation_is_reproducible_and_complete(self):            # §6.7 #3
        pv = providers.provider("BUS_STATION")
        a = [(p.start, p.energy_kwh, p.sessions) for p in pv.periods()]
        providers.clear_cache()
        b = [(p.start, p.energy_kwh, p.sessions) for p in providers.provider("BUS_STATION").periods()]
        self.assertEqual(a, b)
        self.assertAlmostEqual(sum(x[1] for x in a), _state["import"]["BUS_STATION"]["energy_kwh_total"], places=1)
        self.assertEqual(sum(x[2] for x in a), hist_count("BUS_STATION"))

    def test_data_source_panel_is_accurate(self):
        c = _client()
        for ws in SESSION_WS:
            d = c.get("/api/v1/platform/data-source", headers=h(ws)).json()
            self.assertEqual((d["flag"], d["country"], d["currency"], d["classification"]), ("🇨🇳", "China", "CNY", "HISTORICAL RECORDED SESSION"))
            self.assertEqual(d["charging_posts"], 8)
            self.assertEqual(d["records"], hist_count(ws))
            self.assertIn("10.1038/s41597-025-04982-1", d["citation_doi"])
            self.assertTrue(any("not HMAC-signed" in x for x in d["limitations"]))     # §6.7 #10
        ku = c.get("/api/v1/platform/data-source", headers=h("KU")).json()
        self.assertEqual((ku["flag"], ku["currency"], ku["classification"]), ("🇦🇪", "AED", "HISTORICAL MEASURED"))
        ext = c.get("/api/v1/platform/data-source", headers=h("OTHERCOMPANY")).json()
        self.assertEqual(ext["flag"], "🌐")
        self.assertEqual({x["id"] for x in ext["datasets"]}, {"ACN", "URBANEV", "SIMULATOR"})


# ============================================================================ login / workspace registry (§18)
class WorkspaceRegistry(unittest.TestCase):
    def test_exactly_five_workspaces_with_origin_labels_and_identical_modules(self):
        c = _client()
        cards = c.get("/api/v1/platform/workspaces/public").json()["workspaces"]
        self.assertEqual([x["display_name"] for x in cards], ["Khalifa University", "External Research", "Mall", "Bus Station",
                                                              "Government Agency"])
        self.assertEqual([x["flag"] for x in cards], ["🇦🇪", "🌐", "🇨🇳", "🇨🇳", "🇨🇳"])
        mods = {ws: c.get("/api/v1/platform/workspace", headers=h(ws)).json()["modules"] for ws in ORDER}
        self.assertEqual(len({tuple(v) for v in mods.values()}), 1)
        self.assertEqual(len(mods["KU"]), 13)
        from app.main import ORGANIZATIONS
        self.assertEqual(list(ORGANIZATIONS), ORDER)

    def test_unknown_workspace_and_missing_login_refused(self):
        c = _client()
        self.assertEqual(c.get("/api/v1/platform/home").status_code, 401)
        self.assertEqual(c.get("/api/v1/platform/home", headers=h("MALL_LEGACY_SIM")).status_code, 403)
        self.assertEqual(c.get("/api/v1/security/overview", headers=h("MALL_LEGACY_SIM")).status_code, 403)


# ============================================================================ replay and forecasting (§6.7 #4, #5, #14)
class ReplayAndForecasting(unittest.TestCase):
    def test_replay_reveals_only_what_was_recorded_by_the_clock(self):        # §6.7 #4
        pv = providers.provider("MALL")
        v = R.start("MALL", datetime(2020, 6, 1), "t@x")
        self.assertEqual(v["label"], "HISTORICAL REPLAY — NOT LIVE")
        v = R.step("MALL", 60 * 14 + 30)                       # 14:30 on 1 June 2020
        clock = datetime.fromisoformat(v["clock"])
        act = v["activity"]
        import numpy as np
        c64 = np.datetime64(clock)
        for s in act["recent_sessions"]:
            st = datetime.fromisoformat(s["start"])
            self.assertLessEqual(st, clock)
            if s["state"] == "IN PROGRESS":
                self.assertIsNone(s["energy_kwh"])            # energy hidden until the recorded end
            else:
                self.assertLessEqual(datetime.fromisoformat(s["end"]), clock)
            if s["payment_cny"] is not None:
                i = int(np.where((pv.start == np.datetime64(st)) & (pv.post == s["post_id"]))[0][0])
                self.assertLessEqual(pv.paid[i], c64)
        self.assertEqual(act["connected_now"], int(((pv.start <= c64) & (pv.end > c64)).sum()))
        for row in v["series"]:
            self.assertLessEqual(datetime.fromisoformat(row["period_start"]) + timedelta(days=1), clock)
        R.step_period("MALL", 10)
        v = R.view("MALL")
        clock = datetime.fromisoformat(v["clock"])
        for e in v["evaluation"]["recent"]:
            self.assertLessEqual(datetime.fromisoformat(e["revealed_at"]), clock)
        with pstore.platform() as s:
            rows = s.execute(select(PlatForecast).where(PlatForecast.workspace == "MALL", PlatForecast.context == "REPLAY")).scalars().all()
            self.assertTrue(rows)
            for f in rows:
                self.assertLessEqual(f.input_through, f.origin)                       # inputs end before the origin
                if f.actual is not None:
                    self.assertEqual(f.actual_kind, "HISTORICAL ACTUAL")         # §6.7 #7
                    self.assertLessEqual(f.actual_known_at, clock)

    def test_forecasts_never_use_future_information(self):                     # §6.7 #5
        per = providers.provider("GOV_AGENCY").periods()
        origin = datetime(2021, 3, 1)
        base = F.forecast(per, origin, "DAY", "energy_kwh")
        from dataclasses import replace
        poisoned = [replace(p, energy_kwh=p.energy_kwh * 100 + 999) if p.available_at > origin else p for p in per]
        self.assertEqual([(f.target, f.p50, f.p10, f.p90) for f in F.forecast(poisoned, origin, "DAY", "energy_kwh")],
                         [(f.target, f.p50, f.p10, f.p90) for f in base])
        bt = F.backtest(per, "DAY", through=origin)
        self.assertTrue(all(date.fromisoformat(r["target"]) < origin.date() for r in bt["rows"]))

    def test_replay_survives_a_restart(self):                                  # §6.7 #14
        R.start("BUS_STATION", datetime(2020, 9, 1), "t@x")
        R.step_period("BUS_STATION", 3)
        before = R.view("BUS_STATION")["clock"]
        providers.clear_cache()                                # in-memory state gone, as after a backend restart
        self.assertEqual(R.view("BUS_STATION")["clock"], before)
        self.assertIsNotNone(R.active("BUS_STATION"))


# ============================================================================ simulation (§6.7 #6, #7, #13, #14)
class FutureSimulation(unittest.TestCase):
    def test_simulation_is_reproducible_separate_and_labelled(self):
        n = hist_count("MALL")
        a = SIM.run("MALL", {"seed": 7, "days": 5}, "t@x")
        b = SIM.run("MALL", {"seed": 7, "days": 5}, "t@x")
        c = SIM.run("MALL", {"seed": 8, "days": 5}, "t@x")
        strip = lambda r: {k: v for k, v in r["summary"].items()}
        self.assertEqual(strip(a), strip(b))                                   # same seed → identical
        self.assertNotEqual(strip(a)["daily"], strip(c)["daily"])
        self.assertEqual(hist_count("MALL"), n)                                # §6.7 #6 never touches history
        self.assertEqual(a["label"], "SIMULATED")
        with pstore.platform() as s:
            labels = set(s.execute(select(PlatSimSession.label).where(PlatSimSession.run_id == a["run_id"])).scalars())
            self.assertEqual(labels, {"SIMULATED"})
            sim_fc = s.execute(select(PlatForecast).where(PlatForecast.context == "SIMULATION",
                                                          PlatForecast.run_ref == str(a["run_id"]))).scalars().all()
            self.assertTrue(all(f.actual_kind in (None, "SIMULATED OUTCOME") for f in sim_fc))   # §6.7 #7
        self.assertIn("not real-world validation", a["simulation_evaluation"]["label"])
        providers.clear_cache()                                                # §6.7 #14 stored runs survive a restart
        self.assertEqual(SIM.get("MALL", a["run_id"])["summary"], a["summary"])

    def test_peak_concurrent_counts_sessions_at_the_same_time(self):
        # It used to count every session that touched an hour, so back-to-back sessions on one post added up and the
        # baseline of 8 posts (no queueing) reported a "peak concurrent" of 14.
        posts = len(providers.provider("MALL").post_ids)
        base = SIM.run("MALL", {"seed": 7, "days": 7}, "t@x")["summary"]
        more = SIM.run("MALL", {"seed": 7, "days": 7, "extra_posts": 2}, "t@x")["summary"]
        self.assertLessEqual(base["peak_concurrent"], posts)
        self.assertLessEqual(more["peak_concurrent"], posts + 2)
        self.assertGreater(base["peak_concurrent"], 0)

    def test_infrastructure_scenario_assumptions_are_stored_and_disclosed(self):   # §6.7 #13
        r = S.infrastructure_scenario("GOV_AGENCY", {"seed": 3, "days": 3, "extra_posts": 2, "assumed_post_rating_kw": 60,
                                                     "assumed_site_capacity_kw": 240}, "t@x")
        text_ = " ".join(r["assumptions"])
        self.assertIn("HYPOTHETICAL post", text_)
        self.assertIn("Assumed post rating 60 kW (scenario input, not a verified rating)", text_)
        self.assertIn("Assumed site capacity 240 kW", text_)
        stored = SIM.get("GOV_AGENCY", r["scenario_run"])
        self.assertEqual(stored["params"]["assumed_post_rating_kw"], 60)
        self.assertEqual(stored["assumptions"], r["assumptions"])
        inf = S.infrastructure("GOV_AGENCY")
        self.assertEqual(len(inf["assets"]), 8)                                 # hypothetical posts are never inventory
        self.assertTrue(all(a["rated_power_kw"] is None for a in inf["assets"]))

    def test_ku_simulation_is_monthly_and_never_presented_as_measured(self):
        r = SIM.run("KU", {"seed": 1, "months": 3}, "t@x")
        self.assertEqual((r["label"], r["summary"]["period"], len(r["summary"]["values"])), ("SIMULATED", "MONTH", 3))
        self.assertTrue(any("monthly totals only" in a for a in r["assumptions"]))
        # after a run exists, simulation-mode decisions and Home work and stay non-investing
        for ws in ("KU", "MALL"):
            if ws == "MALL":
                SIM.run("MALL", {"seed": 4, "days": 2}, "t@x")
            d = S.decision(ws, "simulation")
            self.assertEqual((d["action"], d["label"]), ("MONITOR", "SIMULATED"))
            hm = S.home(ws, "simulation", "sim@x", record_visit=False)
            self.assertEqual(hm["mode_label"], "SIMULATED")
            self.assertTrue(hm["kpis"])


# ============================================================================ tariffs (§18 Tariff tests, §6.7 #8)
class Tariffs(unittest.TestCase):
    def test_ku_defaults_to_free_customer_charging(self):
        t = C.list_tariffs("KU")
        self.assertEqual((t["active"]["mode"], t["active"]["currency"], t["active"]["definition"]["price_per_kwh"]), ("FREE", "AED", 0.0))
        fin = S.finance("KU")
        self.assertEqual(fin["scenario"]["revenue"], 0.0)
        self.assertEqual(fin["procurement"]["label"], "NOT CONFIGURED")         # electricity cost is NOT assumed zero
        self.assertIn("not assumed to be zero", fin["free_charging_note"])
        # v21.3+: External Research defaults to FREE (USD); the China workspaces to the imported time-of-use schedule as an
        # adopted pricing scenario (never a verified customer tariff).
        self.assertEqual(C.list_tariffs("OTHERCOMPANY")["active"]["mode"], "FREE")
        for ws in ("MALL", "BUS_STATION", "GOV_AGENCY"):
            a = C.list_tariffs(ws)["active"]
            self.assertIn(a["mode"], ("IMPORTED_TOU", "HOURLY", "FIXED", "WEEKLY", "FREE"))

    def test_hourly_schedule_validation_midnight_and_free_periods(self):
        ok = T.normalize("HOURLY", {"periods": [{"start": "00:00", "end": "08:00", "price": 0.40}, {"start": "08:00", "end": "17:00", "price": 0.75},
                                                {"start": "17:00", "end": "21:00", "price": 1.10}, {"start": "21:00", "end": "24:00", "free": True}]}, "CNY")
        self.assertEqual(ok["periods"][-1], {"start": "21:00", "end": "24:00", "price": 0.0})
        for bad in ([{"start": "00:00", "end": "08:00", "price": 1}, {"start": "09:00", "end": "24:00", "price": 1}],      # gap
                    [{"start": "00:00", "end": "12:00", "price": 1}, {"start": "11:00", "end": "24:00", "price": 1}],      # overlap
                    [{"start": "00:00", "end": "23:00", "price": 1}],                                                     # short
                    [{"start": "22:00", "end": "02:00", "price": 1}]):                                                    # reversed
            with self.assertRaises(T.TariffError):
                T.normalize("HOURLY", {"periods": bad}, "CNY")
        tar = {"mode": "HOURLY", "currency": "CNY", "definition": ok}
        self.assertEqual(T.price_at(tar, datetime(2021, 5, 3, 23, 59)), 0.0)
        self.assertEqual(T.price_at(tar, datetime(2021, 5, 4, 0, 0)), 0.40)
        # a session across midnight is priced with each day's schedule (ESTIMATE): 23:00–01:00, 10 kWh → 5 × 0 + 5 × 0.40
        c, exact = T.session_charge(tar, datetime(2021, 5, 3, 23), datetime(2021, 5, 4, 1), 10.0)
        self.assertAlmostEqual(c, 2.0)
        self.assertFalse(exact)

    def test_weekly_calendar_special_dates_and_effective_dates(self):
        d = T.normalize("WEEKLY", {"days": {"weekday": [{"start": "00:00", "end": "24:00", "price": 1.0}], "weekend": "FREE"},
                                   "special_dates": [{"date": "2021-05-05", "free": True, "label": "holiday"}]}, "CNY")
        tar = {"mode": "WEEKLY", "currency": "CNY", "definition": d}
        self.assertEqual(T.price_at(tar, datetime(2021, 5, 4, 12)), 1.0)       # Tuesday
        self.assertEqual(T.price_at(tar, datetime(2021, 5, 5, 12)), 0.0)       # special free date
        self.assertEqual(T.price_at(tar, datetime(2021, 5, 8, 12)), 0.0)       # Saturday
        with self.assertRaises(T.TariffError):
            T.normalize("WEEKLY", {"days": {"weekday": [{"start": "00:00", "end": "24:00", "price": 1}]}}, "CNY")   # no weekend
        with self.assertRaises(T.TariffError):
            C.create_tariff("MALL", {"mode": "FIXED", "definition": {"price_per_kwh": 1}, "effective_from": "2021-06-01",
                                     "effective_to": "2021-05-01"}, "t@x")

    def test_currency_is_never_converted(self):
        with self.assertRaises(T.TariffError):
            C.create_tariff("MALL", {"mode": "FIXED", "currency": "AED", "definition": {"price_per_kwh": 1}}, "t@x")
        with self.assertRaises(T.TariffError):
            C.create_tariff("KU", {"mode": "IMPORTED_TOU", "currency": "AED", "definition": {}}, "t@x")
        tou = C.create_tariff("MALL", {"mode": "IMPORTED_TOU", "definition": {}}, "t@x")
        self.assertEqual((tou["currency"], len(tou["definition"]["periods"]), tou["definition"]["periods"][-1]["end"]), ("CNY", 7, "24:00"))
        self.assertIn("not assumed to be the historical selling price", tou["definition"]["reference_note"])

    def test_tariff_scenarios_never_change_recorded_payments(self):            # §6.7 #8
        before = S.finance("BUS_STATION")["recorded"]
        n_pay = sum(providers.provider("BUS_STATION").payment)
        t = C.create_tariff("BUS_STATION", {"mode": "FIXED", "definition": {"price_per_kwh": 2.0}, "name": "test"}, "t@x")
        C.activate_tariff("BUS_STATION", t["id"], "t@x")
        after = S.finance("BUS_STATION")
        self.assertEqual(after["recorded"], before)
        self.assertEqual(sum(providers.provider("BUS_STATION").payment), n_pay)
        self.assertEqual(after["scenario"]["label"], "FINANCIAL SCENARIO")
        self.assertAlmostEqual(after["scenario"]["revenue"], after["window"]["energy_kwh"] * 2.0, delta=1.0)
        self.assertEqual(C.list_tariffs("BUS_STATION")["active"]["id"], t["id"])
        versions = C.list_tariffs("BUS_STATION")["versions"]
        self.assertTrue(all(v["workspace"] == "BUS_STATION" for v in versions))

    def test_tariffs_are_isolated_per_workspace(self):
        c = _client()
        t = c.post("/api/v1/platform/tariffs", headers=h("MALL"), json={"mode": "FIXED", "definition": {"price_per_kwh": 1.5}}).json()
        self.assertEqual(c.get(f"/api/v1/platform/tariffs/{t['id']}", headers=h("GOV_AGENCY")).status_code, 404)
        self.assertEqual(c.post(f"/api/v1/platform/tariffs/{t['id']}/activate", headers=h("KU")).status_code, 404)
        self.assertNotIn(t["id"], [v["id"] for v in c.get("/api/v1/platform/tariffs", headers=h("BUS_STATION")).json()["versions"]])
        p = c.post("/api/v1/platform/tariffs/preview", headers=h("MALL"), json={"mode": "HOURLY", "definition": {"periods": [
            {"start": "00:00", "end": "24:00", "price": 1.0}]}}).json()
        self.assertTrue(p["valid"])
        self.assertEqual(len(p["hourly_prices"]), 7)                            # Monday … Sunday
        self.assertEqual(len(p["hourly_prices"][0]["prices"]), 24)


# ============================================================================ Home (§18 Home tests, §6.7 #12)
class ExecutiveHome(unittest.TestCase):
    def test_no_personal_names_in_ui_responses(self):                          # no personal names on any screen
        c = _client()
        blob = c.get("/api/v1/platform/workspaces/public").text
        for ws in ORDER:
            for ep in ("/api/v1/platform/workspace", "/api/v1/platform/data-source"):
                blob += c.get(ep, headers=h(ws)).text
            for mode in ("historical", "replay", "simulation", "security_test"):
                blob += c.get("/api/v1/platform/home", params={"mode": mode, "record_visit": False}, headers=h(ws)).text
        for name in ("Zhang Y.", "et al.", "Xu T.", "Jiang Z."):
            self.assertNotIn(name, blob)

    def test_labels_and_wording_match_the_selected_mode(self):                 # §6.7 #12
        c = _client()
        hist = c.get("/api/v1/platform/home", params={"mode": "historical", "record_visit": False}, headers=h("MALL")).json()
        self.assertEqual(hist["mode_label"], "HISTORICAL RECORDED SESSION")
        self.assertEqual(hist["mode_text"], "Showing recorded Shopping Mall charging activity from the historical dataset.")
        self.assertIn("Mall · 🇨🇳 China", hist["source_indicator"])
        R.start("MALL", datetime(2021, 2, 1), "t@x")
        rep = c.get("/api/v1/platform/home", params={"mode": "replay", "record_visit": False}, headers=h("MALL")).json()
        self.assertEqual(rep["mode_label"], "HISTORICAL REPLAY — NOT LIVE")
        self.assertTrue(rep["mode_text"].startswith("Replaying recorded Mall charging sessions. Current replay time: 01 Feb 2021 00:00."))   # dates as the app writes them
        self.assertTrue(all(k["evidence"] in ("HISTORICAL REPLAY", "FORECAST", "DERIVED HISTORICAL") for k in rep["kpis"]))
        sim = c.get("/api/v1/platform/home", params={"mode": "simulation", "record_visit": False}, headers=h("MALL")).json()
        self.assertEqual(sim["mode_label"], "SIMULATED")
        self.assertEqual(sim["mode_text"], "Showing hypothetical Mall charging activity generated from historical patterns.")
        if sim["chart"]:
            self.assertEqual(sim["chart"]["actual"], [])                        # no recorded data mixed into the simulation chart
        sec = c.get("/api/v1/platform/home", params={"mode": "security_test", "record_visit": False}, headers=h("MALL")).json()
        self.assertEqual(sec["mode_label"], "SECURITY TEST")
        self.assertEqual(sec["mode_text"], "Showing isolated cybersecurity-test results. No actual historical records were modified.")
        ku = c.get("/api/v1/platform/home", params={"mode": "historical", "record_visit": False}, headers=h("KU")).json()
        self.assertEqual(ku["mode_label"], "HISTORICAL MEASURED")
        self.assertEqual(len({tuple(sorted(x)) for x in (hist, ku, sim)}), 1)   # same layout keys in every workspace / mode

    def test_kpis_come_from_the_records(self):
        import numpy as np
        pv = providers.provider("GOV_AGENCY")
        home = S.home("GOV_AGENCY", "historical", "kpi@x", record_visit=False)
        t = pv.last
        a = t - timedelta(days=30)
        cur = (pv.end > np.datetime64(a)) & (pv.end <= np.datetime64(t))
        k = {x["key"]: x for x in home["kpis"]}
        self.assertEqual(k["energy"]["value"], round(float(pv.energy[cur].sum()), 0))
        self.assertEqual(k["payments"]["unit"], "CNY")
        self.assertIn("Power utilisation unavailable", k["occupancy"]["note"])
        kuh = S.home("KU", "historical", "kpi@x", record_visit=False)
        kk = {x["key"]: x for x in kuh["kpis"]}
        self.assertIsNone(kk["sessions"]["value"])                              # not fabricated: explained instead
        self.assertIn("no session records", kk["sessions"]["note"])
        self.assertEqual(kk["revenue"]["value"], 0.0)

    def test_decisions_keep_monitor_and_abstain_safeguards(self):
        for ws in SESSION_WS:
            d = S.decision(ws, "historical")
            self.assertEqual(d["action"], "ABSTAIN")                            # 2019–2021 evidence is too old for investment now
        self.assertEqual(S.decision("OTHERCOMPANY", "historical")["action"], "ABSTAIN")
        self.assertIn(S.decision("KU", "historical")["action"], ("MONITOR", "ABSTAIN"))
        self.assertEqual(S.decision("MALL", "simulation")["action"] in ("MONITOR", "ABSTAIN"), True)

    def test_since_last_visit_is_persistent_per_user_and_workspace(self):
        first = changes.visit("GOV_AGENCY", "visitor@x")
        self.assertTrue(first["first_visit"])
        changes.log("GOV_AGENCY", "TARIFF_ACTIVATED", "test change")
        second = changes.visit("GOV_AGENCY", "visitor@x")
        self.assertFalse(second["first_visit"])
        self.assertIn("test change", [x["summary"] for x in second["changes"]])
        third = changes.visit("GOV_AGENCY", "visitor@x")
        self.assertNotIn("test change", [x["summary"] for x in third["changes"]])
        self.assertTrue(changes.visit("MALL", "visitor@x")["first_visit"])      # separate per workspace
        self.assertTrue(changes.visit("GOV_AGENCY", "other@x")["first_visit"])  # separate per user


# ============================================================================ Security Test Lab in EVERY workspace (§18 Cybersecurity 1–20)
ALLOWED = {"PREVENTED", "DETECTED — ADVISORY", "MISSED", "VALID — accepted", "VALID — duplicate not stored twice",
           "FALSE ALARM (legitimate value flagged)"}


class SecurityTestLabs(unittest.TestCase):
    runs: dict = {}

    @classmethod
    def setUpClass(cls):
        from app.security import demo
        c = _client()
        cls.before_hist = {ws: hist_count(ws) for ws in SESSION_WS}
        cls.before_ops = {ws: c.get("/api/v1/security/overview", params={"period": "all"}, headers=h(ws)).json() for ws in ORDER}
        for ws in ORDER:
            r = c.post("/api/v1/security/demo/run", headers=h(ws))
            assert r.status_code == 200, (ws, r.text[:300])
            cls.runs[ws] = r.json()
        cls.second = {"MALL": demo.run("MALL", "again@x")}

    def test_every_workspace_runs_its_own_lab(self):                          # §18 #1–5
        expect = {"KU": "KU_SYNTHETIC", "OTHERCOMPANY": "ACN_RESEARCH", "MALL": "SESSION_MALL", "BUS_STATION": "SESSION_BUS_STATION",
                  "GOV_AGENCY": "SESSION_GOV_AGENCY"}
        for ws, d in self.runs.items():
            self.assertEqual((d["status"], d["lab"], d["tenant"]), ("COMPLETED", expect[ws], ws))
            self.assertTrue(set(s["category"] for s in d["steps"]) <= ALLOWED, ws)
            self.assertEqual(d["summary"]["forecast"]["verification"]["status"], "VERIFIED")
            self.assertEqual(d["summary"]["forecast"]["quarantined_values_used"], 0)        # §18 #12
        for ws in SESSION_WS:
            d = self.runs[ws]
            post = d["summary"]["post_id"]
            self.assertIn(post, WORKSPACES[ws]["post_ids"])                     # the workspace's own charging posts
            self.assertNotIn("ACN", json.dumps(d["steps"]))                     # never ACN data
            self.assertIn("REPLAY-DERIVED TEST COPY", d["summary"]["data"])
            self.assertIn("configured TEST-device rating", d["summary"]["limit"])  # no invented real charger rating
        self.assertIn("SYNTHETIC", self.runs["KU"]["summary"]["data"])

    def test_every_step_shows_the_ten_items(self):                             # §11: ten items per scenario
        items = ("manipulated", "input", "expected", "actual", "rule", "decision", "quarantined", "could_influence_forecasts",
                 "proves", "limitations")
        for ws, d in self.runs.items():
            for st in d["steps"]:
                for k in items:
                    self.assertIn(k, st, (ws, st["title"], k))
                self.assertTrue(st["proves"] and st["limitations"], (ws, st["title"]))
                self.assertEqual(st["quarantined"], st["verdict"] == "QUARANTINED")
            self.assertEqual(d["summary"]["scope"], "GUIDED_SEQUENCE")
            self.assertNotIn("Mall Security Test Lab: synthetic", d["label"])      # v20.2 label never used for v21 labs

    def test_individual_scenarios_run_on_their_own(self):                     # §11: individual scenario or guided sequence
        from app.security import demo
        c = _client()
        cases = {"MALL": ["hmac", "record_tamper"], "KU": ["ku_import", "over_limit"], "OTHERCOMPANY": ["credentials"],
                 "BUS_STATION": ["record_duplicate"], "GOV_AGENCY": ["negative"]}
        for ws, keys in cases.items():
            opts = {o["key"] for o in c.get("/api/v1/security/lab", headers=h(ws)).json()["scenario_options"]}
            for key in keys:
                self.assertIn(key, opts)
                r = c.post("/api/v1/security/demo/run", json={"scenario": key}, headers=h(ws))
                self.assertEqual(r.status_code, 200, r.text[:300])
                d = r.json()
                self.assertEqual((d["status"], d["summary"]["scope"], d["summary"]["scenario"]), ("COMPLETED", "SINGLE_SCENARIO", key))
                self.assertTrue(d["steps"])
                self.assertTrue(all(st["scenario_key"] in (key, "record_unchanged") for st in d["steps"]), (ws, key))
                self.assertEqual(d["summary"]["forecast"]["verification"]["status"], "VERIFIED")
        self.assertEqual(c.post("/api/v1/security/demo/run", json={"scenario": "ku_import"}, headers=h("MALL")).status_code, 409)
        with self.assertRaises(demo.DemoRefused):
            demo.run("OTHERCOMPANY", "x@x", "record_tamper")              # no session records in External Research
        for ws in SESSION_WS:
            self.assertEqual(hist_count(ws), self.before_hist[ws])           # historical records untouched

    def test_same_controls_and_result_categories_in_every_workspace(self):   # §18 #6
        c = _client()
        common = {"Normal signed measurement", "Invalid HMAC signature (value changed after signing)", "Unauthorized virtual device",
                  "Conflicting replay", "Reused sequence number", "Invalid timestamp", "Negative energy", "Energy above the device limit"}
        for ws in ("KU", "MALL", "BUS_STATION", "GOV_AGENCY"):
            info = c.get("/api/v1/security/lab", headers=h(ws)).json()
            self.assertTrue(common <= set(info["scenarios"]), ws)
            self.assertIn("SECURITY TEST", info["label"])
        for ws in ORDER:
            runs = c.get("/api/v1/security/demo/runs", headers=h(ws)).json()
            self.assertTrue(runs["available"])
            self.assertTrue(all(r["lab"] for r in runs["runs"]))

    def test_tampering_replay_and_quarantine_use_the_real_verification_code(self):   # §18 #8–11
        for ws in ("KU", "MALL", "BUS_STATION", "GOV_AGENCY"):
            st = {s["title"].split(" (")[0]: s for s in self.runs[ws]["steps"]}
            self.assertEqual(st["Invalid HMAC signature"]["reason_codes"], ["INTEGRITY_FAILED"])
            self.assertEqual(st["Conflicting replay"]["reason_codes"], ["MESSAGE_ID_REUSE"])
            self.assertEqual(st["Reused sequence number"]["reason_codes"], ["STALE_SEQUENCE"])
            with sstore.session_scope() as db:
                q = db.execute(select(SecQuarantine).where(SecQuarantine.demo_run_id == self.runs[ws]["run_id"])).scalars().all()
                self.assertTrue(q)
                self.assertTrue(all(x.tenant == ws and x.is_test for x in q))
                logs = db.execute(select(SecAudit).where(SecAudit.demo_run_id == self.runs[ws]["run_id"])).scalars().all()
                self.assertTrue(logs and all(a.tenant == ws and a.is_test for a in logs))

    def test_record_integrity_checks_on_historical_copies(self):
        for ws in SESSION_WS:
            st = {s["title"]: s for s in self.runs[ws]["steps"]}
            self.assertEqual(st["Tampered transaction energy (copy of a historical session record)"]["reason_codes"], ["RECORD_DOES_NOT_MATCH_SOURCE"])
            self.assertEqual(st["Duplicate session record submitted for import"]["reason_codes"], ["DUPLICATE_SESSION_RECORD"])
            self.assertEqual(st["Unchanged copy of the same historical record"]["category"], "VALID — accepted")
        ku = {s["title"].split(" (")[0]: s for s in self.runs["KU"]["steps"]}
        self.assertIn("IMPORT_VALUE_MISMATCH", ku["Manipulated imported monthly energy value"]["reason_codes"])
        # every record-check step left its audit event (Security Audit Trail evidence is never silently lost)
        for ws in ("KU",) + SESSION_WS:
            for s in self.runs[ws]["steps"]:
                if s["detection_method"] and ("integrity" in s["detection_method"].lower() or "Import validation" in s["detection_method"]):
                    self.assertIsNotNone(s["audit_id"], (ws, s["title"]))

    def test_advisory_and_missed_are_reported_honestly(self):                  # §18 #13
        for ws, d in self.runs.items():
            for s in d["steps"]:
                if s["category"] == "PREVENTED":
                    self.assertEqual(s["verdict"], "QUARANTINED")
                    self.assertFalse(s["could_influence_forecasts"])
                if s["category"] in ("DETECTED — ADVISORY", "MISSED"):
                    self.assertNotEqual(s["verdict"], "QUARANTINED")
                    self.assertTrue(s["could_influence_forecasts"])
            sm = d["summary"]
            mal = [s for s in d["steps"] if s["malicious"]]
            self.assertEqual(sm["prevented"] + sm["flagged"] + len(sm["missed"]), len(mal))

    def test_results_are_reproducible(self):                                   # §18 #7
        a = [(s["title"], s["category"], s["reason_codes"]) for s in self.runs["MALL"]["steps"]]
        b = [(s["title"], s["category"], s["reason_codes"]) for s in self.second["MALL"]["steps"]]
        self.assertEqual(a, b)

    def test_tests_never_modify_trusted_data_or_operational_counters(self):   # §6.7 #9, §18 #14–15
        for ws in SESSION_WS:
            self.assertEqual(hist_count(ws), self.before_hist[ws])
            v = importer.verify_integrity(ws, sample=3000)
            self.assertEqual(v["mismatched"], 0)
        from scripts.db_fingerprint import fingerprint
        self.assertEqual(fingerprint(make_url(_pg_url("KU_DATABASE_URL", KU_TEST_DB)).render_as_string(hide_password=False))["tables"],
                         _state["ku_fp_before"]["tables"])
        c = _client()
        for ws in ORDER:
            after = c.get("/api/v1/security/overview", params={"period": "all"}, headers=h(ws)).json()
            m0 = {m["key"]: m["value"] for m in self.before_ops[ws]["metrics"]}
            m1 = {m["key"]: m["value"] for m in after["metrics"]}
            for k in ("processed", "rejected", "anomalies", "open", "authfail"):
                self.assertEqual(m1[k], m0[k], (ws, k))
            self.assertEqual(after["badge"]["count"], self.before_ops[ws]["badge"]["count"])
            self.assertGreater(after["test_counts"]["events"], self.before_ops[ws]["test_counts"]["events"])

    def test_no_workspace_reads_another_workspaces_lab_or_events(self):      # §18 #16, #18
        c = _client()
        for ws, d in self.runs.items():
            for other in ORDER:
                if other == ws:
                    continue
                self.assertEqual(c.get(f"/api/v1/security/demo/runs/{d['run_id']}", headers=h(other)).status_code, 404)
                ids = {r["run_id"] for r in c.get("/api/v1/security/demo/runs", headers=h(other)).json()["runs"]}
                self.assertNotIn(d["run_id"], ids)
            ev = c.get("/api/v1/security/events", params={"scope": "all", "limit": 1000}, headers=h(ws)).json()["events"]
            self.assertTrue(ev and all(e["workspace"] == ws for e in ev))
            q = c.get("/api/v1/security/quarantine", params={"scope": "all"}, headers=h(ws)).json()["items"]
            self.assertTrue(all(i["is_test"] for i in q))

    def test_research_is_never_presented_as_another_workspaces_evidence(self):   # §18 #17
        c = _client()
        for ws in ("KU", "MALL", "BUS_STATION", "GOV_AGENCY"):
            r = c.get("/api/v1/security/research", headers=h(ws)).json()
            blob = json.dumps(r)
            self.assertNotIn("ACN", blob.replace("ACN experiments", ""))
            self.assertTrue(r["validation"]["lab_runs"])
            self.assertTrue(all(x["lab"] != "ACN_RESEARCH" for x in r["validation"]["lab_runs"]))
            self.assertIn("not shown here", r["validation"]["external_research_note"])

    def test_unsigned_history_is_never_labelled_authenticated(self):          # §6.7 #10
        c = _client()
        for ws in SESSION_WS:
            ov = c.get("/api/v1/security/overview", headers=h(ws)).json()
            auth = next(a for a in ov["answers"] if a["key"] == "authenticated")
            self.assertTrue(auth["answer"].startswith("Not per reading"))
            self.assertIn("Historical charging sessions (unsigned source records)", ov["data_nature"])


# ============================================================================ isolation of platform records (§6.7 #11, §18)
class PlatformIsolation(unittest.TestCase):
    def test_every_platform_record_is_scoped_to_the_signed_in_workspace(self):
        c = _client()
        run = c.post("/api/v1/platform/simulation/run", headers=h("MALL"), json={"seed": 2, "days": 2}).json()
        self.assertEqual(c.get(f"/api/v1/platform/simulation/runs/{run['run_id']}", headers=h("BUS_STATION")).status_code, 404)
        self.assertNotIn(run["run_id"], [r["run_id"] for r in c.get("/api/v1/platform/simulation/runs", headers=h("GOV_AGENCY")).json()["runs"]])
        c.post("/api/v1/platform/replay/start", headers=h("GOV_AGENCY"), json={"start": "2020-05-01T00:00:00"})
        self.assertNotEqual(c.get("/api/v1/platform/replay", headers=h("GOV_AGENCY")).json().get("clock"),
                            c.get("/api/v1/platform/replay", headers=h("MALL")).json().get("clock"))
        c.put("/api/v1/platform/settings", headers=h("BUS_STATION"), json={"procurement_cost_per_kwh": 0.6, "procurement_cost_source": "test"})
        self.assertIsNone(c.get("/api/v1/platform/settings", headers=h("MALL")).json()["values"]["procurement_cost_per_kwh"])
        for ws in ORDER:
            body = c.get("/api/v1/platform/workspace", params={"workspace": "KU"}, headers=h(ws)).json()
            self.assertEqual(body["workspace"], ws)                             # a client-supplied workspace is ignored
        fin = c.get("/api/v1/platform/finance", headers=h("GOV_AGENCY")).json()
        self.assertEqual(fin["workspace"], "GOV_AGENCY")
        self.assertEqual(c.get("/api/v1/platform/insights", headers=h("MALL")).json()["workspace"], "MALL")

    def test_security_exports_contain_only_the_workspaces_own_records(self):   # §13: exports
        c = _client()
        for ws in ORDER:
            r = c.get("/api/v1/security/audit/export", params={"format": "json", "scope": "all"}, headers=h(ws))
            self.assertEqual(r.status_code, 200)
            recs = r.json()["records"]
            self.assertTrue(all(x["workspace"] == ws for x in recs), ws)
            self.assertNotIn("packet_json", r.text)
            self.assertNotIn('"signature":', r.text)


# ============================================================================ forecast integrity of operational forecasts
class ForecastIntegrity(unittest.TestCase):
    def test_operational_forecast_fingerprint_verifies_and_layers_are_explained(self):
        c = _client()
        fv = c.get("/api/v1/platform/forecast", headers=h("BUS_STATION")).json()
        self.assertTrue(fv["forecasts"])
        self.assertIn("never_stitched", fv)
        fi = c.get("/api/v1/security/forecast-integrity", headers=h("BUS_STATION")).json()
        self.assertEqual(fi["operational"]["verification_status"], "VERIFIED")
        self.assertEqual(fi["operational"]["sessions_excluded"], 0)
        self.assertEqual([l["key"] for l in fi["layers"]], ["packet", "identity", "physical", "statistical", "provenance", "accuracy"])
        self.assertIn("does not prove", fi["statement"])
        v = c.post("/api/v1/security/forecast-integrity/verify", headers=h("BUS_STATION")).json()
        self.assertEqual(v["verification_status"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()

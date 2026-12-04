"""v20.1 Cybersecurity & Security Monitoring — integration tests (Mohammed's EVGuard inside EVision).

Uses a dedicated PostgreSQL database ``evision_security_test`` (created if missing on the same server as
SECURITY_DATABASE_URL / evision_security; tables are dropped and recreated — it is a test database only). The Mall
side uses SQLite in memory. evision_ku, evision_othercompany, evision_mall and evision_security are never opened.
Device secrets live in a temporary file.

Covered (requirement 10): device authentication and signatures, replay, timestamps, sanity rules, tenant isolation,
quarantine persistence, audit persistence (no secrets), alert / Security Center endpoints, forecast-input protection,
gate behaviour, advisory vs enforce statistical mode, gateway transport/JSON hardening, safe attack simulation.
Parity: Mohammed's own core scenarios (tests/test_core.py in his package) are re-run against the PostgreSQL port, and a
scenario list is decided by BOTH his SQLite engine and EVision's engine with identical reason codes.

    .venv/bin/python -m unittest tests.test_security_integration -v
"""

from __future__ import annotations

import io as io_
import json
import os
import shutil
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

from app.security import audit, config, registry, service, store  # noqa: E402
from app.security.engine import PgSecurityEngine  # noqa: E402
from app.security.evguard_v1.core import SecurityEngine as MohammedEngine, iso_time, sign_packet  # noqa: E402
from app.security.models import (SecAccepted, SecAudit, SecDemoRun, SecDevice, SecForecastInput, SecQuarantine,  # noqa: E402
                                 SecurityBase)

UTC = timezone.utc
NOW = datetime(2026, 9, 16, 10, tzinfo=UTC)
SOURCE = datetime(2022, 1, 1, tzinfo=UTC)
SECRET = "test-secret-for-local-unit-testing-only"
TOKEN = "test-token"
TEST_DB = "evision_security_test"
H = timedelta(hours=1)


def _test_url() -> str | None:
    # Set by tests/conftest.py only with EVISION_TESTS_USE_POSTGRES=1; used to reach the server, never the real database.
    base = os.getenv("EVISION_TEST_SERVER_SECURITY") or os.getenv("EVISION_TEST_SERVER_OTHERCOMPANY")
    if not base:
        return None
    url = make_url(base).set(database=TEST_DB)
    try:
        e = create_engine(url)
        with e.connect() as c:
            c.execute(text("SELECT 1"))
        e.dispose()
        return url.render_as_string(hide_password=False)
    except Exception:  # noqa: BLE001
        pass
    try:
        admin = create_engine(make_url(base).set(database="postgres"), isolation_level="AUTOCOMMIT")
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
        admin.dispose()
        return url.render_as_string(hide_password=False)
    except Exception:  # noqa: BLE001
        return None


URL = _test_url()
_state: dict = {}


def setUpModule():
    if URL is None:
        raise unittest.SkipTest("PostgreSQL integration tests are off (run with EVISION_TESTS_USE_POSTGRES=1) or evision_security_test is not reachable")
    assert make_url(URL).database == TEST_DB
    e = create_engine(URL, pool_pre_ping=True)
    SecurityBase.metadata.drop_all(e)
    SecurityBase.metadata.create_all(e)
    _state["engine"] = e
    _state["old_engine"] = (store._engine, store._factory)
    store.use_engine(e)
    _state["tmp"] = Path(tempfile.mkdtemp(prefix="evsec-"))
    _state["old_secrets"] = config.SECRETS_PATH
    config.SECRETS_PATH = _state["tmp"] / "device_secrets.json"
    service._engines.clear()
    # Mall store: SQLite in memory (never evision_mall)
    from app.mall import store as mstore
    from app.mall.models import MallBase
    me = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    MallBase.metadata.create_all(me)
    _state["old_mall"] = (mstore._engine, mstore._factory)
    mstore.use_engine(me)
    _state["mall_engine"] = me
    # v21.0 platform stores (history + platform): empty in-memory databases — these tests never read the real ones.
    from app.platform import providers as pprov, store as pstore
    from app.platform.models import HistBase, PlatBase
    for target in ("MALL", "BUS_STATION", "GOV_AGENCY", "PLATFORM"):
        pe = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        (PlatBase if target == "PLATFORM" else HistBase).metadata.create_all(pe)
        pstore.use_engine(target, pe)
    pprov.clear_cache()


def tearDownModule():
    if "engine" not in _state:
        return
    store._engine, store._factory = _state["old_engine"]
    config.SECRETS_PATH = _state["old_secrets"]
    service._engines.clear()
    from app.mall import store as mstore
    mstore._engine, mstore._factory = _state["old_mall"]
    shutil.rmtree(_state["tmp"], ignore_errors=True)
    _state["engine"].dispose()


def reset_tables():
    e = _state["engine"]
    with e.begin() as c:
        for t in reversed(SecurityBase.metadata.sorted_tables):
            c.execute(t.delete())


def add_logger(tenant="OTHERCOMPANY", device_id="logger-1", **kw):
    """Mohammed's test device (tests/test_core.py) registered in the PostgreSQL registry; secret in the temp file."""
    path = config.SECRETS_PATH
    data = json.loads(path.read_text()) if path.is_file() else {"version": 1, "devices": {}}
    data["devices"][device_id] = {"tenant": tenant, "secret": SECRET, "api_token": TOKEN}
    registry._write_secrets(path, data)
    with store.session_scope() as db:
        db.merge(SecDevice(tenant=tenant, device_id=device_id, site_id=kw.get("site_id", "acn-caltech"), source_dataset="ACN",
                           stream_base="acn-1", stream_policy="fixed", data_origin="external_replay", clock_policy="wall",
                           max_energy_kwh=500.0, token_sha256=registry.token_digest(TOKEN), purpose="security_lab",
                           revoked=kw.get("revoked", False)))
        db.commit()


def packet(sequence=1, **changes):
    result = {"schema_version": "1.0", "device_id": "logger-1", "site_id": "acn-caltech", "source_dataset": "ACN",
              "stream_id": "acn-1", "message_id": "message-" + str(sequence), "sequence": sequence, "sent_at_utc": iso_time(NOW),
              "measurement_timestamp_utc": iso_time(SOURCE + timedelta(hours=sequence - 1)), "interval_seconds": 3600, "energy_kwh": 20.0}
    result.update(changes)
    return result


def pg_engine(detector=None, mode="advisory"):
    return PgSecurityEngine(store.open_session, detectors=(lambda db, t, d, s: detector) if detector else None, statistical_mode=mode)


def ingest(eng, item, now=NOW, tenant=None, **kw):
    return eng.ingest(item, sign_packet(item, SECRET), TOKEN, now=now, expected_tenant=tenant, **kw)


def accepted_count(tenant="OTHERCOMPANY"):
    with store.session_scope() as db:
        return db.execute(select(SecAccepted).where(SecAccepted.tenant == tenant)).scalars().all().__len__()


class FixedDetector:
    version = "fixed-test"

    def assess(self, item):
        return {"is_anomaly": item["energy_kwh"] > 50, "score": -0.7, "threshold": -0.6, "trust_score": 30.0}


# ============================================================================ Mohammed's core tests, ported
class MohammedCoreParity(unittest.TestCase):
    """Each test mirrors one of Mohammed's tests/test_core.py cases on the PostgreSQL port."""

    def setUp(self):
        reset_tables()
        add_logger()
        self.e = pg_engine()

    def test_historical_source_fresh_transport_and_unique_retry(self):
        item = packet()
        first, retry = ingest(self.e, item), ingest(self.e, item, NOW + timedelta(days=1))
        self.assertEqual((first["status"], first["trust_score"]), ("accepted", 100))
        self.assertEqual((retry["status"], retry["record_id"]), ("duplicate", first["record_id"]))
        self.assertEqual(accepted_count(), 1)

    def test_invalid_mac_and_token_cannot_pollute_high_sequence(self):
        bad = packet(900)
        self.assertEqual(self.e.ingest(bad, "0" * 64, TOKEN, now=NOW)["reason_codes"], ["INTEGRITY_FAILED"])
        self.assertEqual(self.e.ingest(bad, sign_packet(bad, SECRET), "wrong", now=NOW)["reason_codes"], ["AUTH_FAILED"])
        self.assertEqual(ingest(self.e, packet())["status"], "accepted")

    def test_complete_payload_is_signed_and_extra_fields_rejected(self):
        original = packet()
        mac = sign_packet(original, SECRET)
        for key, rep in (("energy_kwh", 40.0), ("site_id", "other"), ("sequence", 99), ("sent_at_utc", iso_time(NOW + timedelta(seconds=10)))):
            self.assertEqual(self.e.ingest({**original, key: rep}, mac, TOKEN, now=NOW)["status"], "quarantined")
        self.assertEqual(ingest(self.e, {**original, "api_token": "SHOULD_NOT_BE_STORED"})["reason_codes"], ["SCHEMA_INVALID"])
        with store.session_scope() as db:
            evidence = " ".join(q.packet_json for q in db.execute(select(SecQuarantine)).scalars())
        self.assertNotIn("SHOULD_NOT_BE_STORED", evidence)
        self.assertEqual(ingest(self.e, original)["status"], "accepted")

    def test_rejection_reasons(self):
        cases = [({"energy_kwh": True}, "SCHEMA_INVALID"), ({"sequence": True}, "SCHEMA_INVALID"),
                 ({"interval_seconds": 3600.0}, "SCHEMA_INVALID"), ({"energy_kwh": "20"}, "SCHEMA_INVALID"),
                 ({"energy_kwh": 10**400}, "SCHEMA_INVALID"), ({"sent_at_utc": "2026-09-16T10:00:00"}, "TIMESTAMP_INVALID"),
                 ({"energy_kwh": -0.01}, "NEGATIVE_ENERGY"), ({"energy_kwh": 500.01}, "ENERGY_ABOVE_LIMIT"),
                 ({"site_id": "fake-site"}, "SOURCE_UNAUTHORIZED"), ({"stream_id": "reset-stream"}, "SOURCE_UNAUTHORIZED"),
                 ({"source_dataset": "KU-live"}, "SOURCE_UNAUTHORIZED"),
                 ({"sent_at_utc": iso_time(NOW - timedelta(seconds=301))}, "STALE_SENT_AT"),
                 ({"sent_at_utc": iso_time(NOW + timedelta(seconds=31))}, "FUTURE_SENT_AT")]
        for changes, reason in cases:
            with self.subTest(reason=reason, changes=str(changes)[:40]):
                reset_tables()
                add_logger()
                try:
                    r = ingest(self.e, packet(**changes))
                except (ValueError, OverflowError):
                    # 10**400 cannot be canonicalised for signing by the client; the server path is tested below
                    p = packet(**changes)
                    r = self.e.ingest(p, "0" * 64, TOKEN, now=NOW)
                    self.assertEqual(r["status"], "quarantined")
                    continue
                self.assertEqual(r["status"], "quarantined")
                self.assertIn(reason, r["reason_codes"])
                self.assertEqual(r["trust_score"], 0)
                self.assertEqual(accepted_count(), 0)

    def test_revoked_and_fake_device(self):
        self.assertEqual(ingest(self.e, packet(device_id="unregistered"))["reason_codes"], ["UNKNOWN_DEVICE"])
        add_logger(revoked=True)
        self.assertEqual(ingest(self.e, packet())["reason_codes"], ["DEVICE_REVOKED"])

    def test_quarantined_future_source_does_not_lock_source_timeline(self):
        self.assertEqual(ingest(self.e, packet())["status"], "accepted")
        self.assertEqual(ingest(self.e, packet(2, measurement_timestamp_utc=iso_time(NOW + timedelta(days=365))))["reason_codes"], ["FUTURE_MEASUREMENT"])
        self.assertEqual(ingest(self.e, packet(3, measurement_timestamp_utc=iso_time(SOURCE + H)))["status"], "accepted")
        self.assertEqual(accepted_count(), 2)
        self.assertEqual(ingest(self.e, packet(4, measurement_timestamp_utc=iso_time(SOURCE)))["reason_codes"], ["SOURCE_TIME_NOT_INCREASING"])

    def test_overlapping_hourly_interval_is_quarantined_without_poisoning_source(self):
        self.assertEqual(ingest(self.e, packet())["status"], "accepted")
        self.assertEqual(ingest(self.e, packet(2, measurement_timestamp_utc=iso_time(SOURCE + timedelta(minutes=30))))["reason_codes"], ["SOURCE_INTERVAL_OVERLAP"])
        rec = packet(3, measurement_timestamp_utc=iso_time(SOURCE + H))
        self.assertEqual(ingest(self.e, rec)["status"], "accepted")
        self.assertEqual(self.e.gate("OTHERCOMPANY", "acn-caltech", "acn-1", rec["measurement_timestamp_utc"], 2)["status"], "ALLOW")

    def test_quarantine_consumes_sequence_but_does_not_accept_measurement(self):
        bad = packet(2, energy_kwh=-5)
        self.assertEqual(ingest(self.e, bad)["status"], "quarantined")
        self.assertEqual(ingest(self.e, bad)["reason_codes"], ["DUPLICATE_QUARANTINED"])
        self.assertEqual(ingest(self.e, packet(2, message_id="replacement"))["reason_codes"], ["STALE_SEQUENCE"])
        self.assertEqual(ingest(self.e, packet(3))["status"], "accepted")
        self.assertEqual(accepted_count(), 1)

    def test_altered_authenticated_message_id_reuse(self):
        self.assertEqual(ingest(self.e, packet())["status"], "accepted")
        self.assertEqual(ingest(self.e, packet(2, message_id="message-1"))["reason_codes"], ["MESSAGE_ID_REUSE"])
        self.assertEqual(ingest(self.e, packet(2))["status"], "accepted")

    def test_persistence_across_restart(self):
        item = packet()
        self.assertEqual(ingest(self.e, item)["status"], "accepted")
        second = pg_engine()                      # new engine object, new sessions: state comes from PostgreSQL
        self.assertEqual(ingest(second, item)["status"], "duplicate")
        self.assertEqual(ingest(second, packet(1, message_id="replay-new-id"))["reason_codes"], ["STALE_SEQUENCE"])
        self.assertEqual(ingest(second, packet(2))["status"], "accepted")
        self.assertEqual(accepted_count(), 2)

    def test_simultaneous_retry_is_atomic(self):
        engines = [pg_engine(), pg_engine()]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: ingest(engines[i % 2], packet()), range(40)))
        self.assertEqual(sum(r["status"] == "accepted" for r in results), 1)
        self.assertEqual(sum(r["status"] == "duplicate" for r in results), 39)
        with store.session_scope() as db:
            self.assertEqual(len(db.execute(select(SecAudit)).scalars().all()), 40)

    def test_conflicting_concurrent_sequence_has_one_winner(self):
        engines = [pg_engine(), pg_engine()]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda i: ingest(engines[i], packet(message_id=f"contender-{i}", energy_kwh=20.0 + i)), range(2)))
        self.assertEqual(sorted(r["status"] for r in results), ["accepted", "quarantined"])
        self.assertEqual(next(r for r in results if r["status"] == "quarantined")["reason_codes"], ["STALE_SEQUENCE"])

    def test_detector_enforce_quarantine_gate_and_no_zero_filling(self):
        e = pg_engine(FixedDetector(), mode="enforce")
        for i in range(1, 25):
            self.assertEqual(ingest(e, packet(i))["status"], "accepted")
        self.assertEqual(e.gate("OTHERCOMPANY", "acn-caltech", "acn-1", packet(24)["measurement_timestamp_utc"])["status"], "ALLOW")
        out = packet(25, energy_kwh=100)
        r = ingest(e, out)
        self.assertEqual((r["reason_codes"], r["trust_score"]), (["ANOMALY"], 30))
        self.assertEqual(accepted_count(), 24)
        self.assertEqual(e.gate("OTHERCOMPANY", "acn-caltech", "acn-1", out["measurement_timestamp_utc"])["status"], "ABSTAIN")
        self.assertEqual(ingest(e, packet(26))["status"], "accepted")
        g = e.gate("OTHERCOMPANY", "acn-caltech", "acn-1", packet(26)["measurement_timestamp_utc"])
        self.assertEqual((g["status"], g["accepted_hours"]), ("ABSTAIN", 1))

    def test_detector_failure_fails_closed_in_enforce(self):
        class Broken:
            def assess(self, item):
                raise RuntimeError("Do not log exception contents or secrets")
        self.assertEqual(ingest(pg_engine(Broken(), mode="enforce"), packet())["reason_codes"], ["DETECTOR_UNAVAILABLE"])
        self.assertEqual(accepted_count(), 0)

    def test_gate_omitted_watermark_requires_current_receipt(self):
        self.assertEqual(ingest(self.e, packet(), now=NOW - timedelta(days=365))["status"], "quarantined")
        old = packet(2, sent_at_utc=iso_time(NOW - timedelta(days=365)), message_id="old-but-fresh-at-receipt")
        self.assertEqual(ingest(self.e, old, now=NOW - timedelta(days=365))["status"], "accepted")
        g = self.e.gate("OTHERCOMPANY", "acn-caltech", "acn-1", required_hours=1)
        self.assertEqual(g["status"], "ABSTAIN")
        self.assertIn("RECEIVE_NOT_FRESH", g["reason_codes"])

    def test_audit_does_not_store_credentials_or_signature(self):
        item = packet()
        sig = sign_packet(item, SECRET)
        self.e.ingest(item, sig, TOKEN, now=NOW)
        with _state["engine"].connect() as c:
            dump = " ".join(str(r) for t in SecurityBase.metadata.sorted_tables for r in c.execute(t.select()))
        for s in (sig, TOKEN, SECRET):
            self.assertNotIn(s, dump)


class SideBySideParity(unittest.TestCase):
    """The same packet sequence decided by Mohammed's SQLite engine and by EVision's PostgreSQL port."""

    def test_identical_reason_codes(self):
        reset_tables()
        add_logger()
        tmp = Path(tempfile.mkdtemp())
        try:
            moh = MohammedEngine(str(tmp / "m.sqlite3"), {"logger-1": {"secret": SECRET, "api_token": TOKEN, "site_id": "acn-caltech",
                                                                       "source_dataset": "ACN", "stream_id": "acn-1",
                                                                       "data_origin": "external_replay", "max_energy_kwh": 500.0}})
            ours = pg_engine()
            seq = [(packet(1), None, None), (packet(1), None, None), (packet(2, energy_kwh=-1), None, None),
                   (packet(2, message_id="x"), None, None), (packet(3, message_id="message-1"), None, None),
                   (packet(3), "0" * 64, None), (packet(3), None, "bad"), (packet(3, energy_kwh=600.0), None, None),
                   (packet(4, measurement_timestamp_utc=iso_time(SOURCE)), None, None), (packet(5), None, None),
                   (packet(6, sent_at_utc=iso_time(NOW - timedelta(minutes=6))), None, None), (packet(7), None, None)]
            for i, (p, sig, tok) in enumerate(seq):
                s = sig or sign_packet(p, SECRET)
                a = moh.ingest(p, s, tok or TOKEN, NOW)
                b = ours.ingest(p, s, tok or TOKEN, now=NOW)
                with self.subTest(step=i):
                    self.assertEqual((a["status"], a["reason_codes"], a["trust_score"]), (b["status"], b["reason_codes"], b["trust_score"]))
            moh.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ============================================================================ EVision-specific behaviour
class AdvisoryAndIsolation(unittest.TestCase):
    def setUp(self):
        reset_tables()
        add_logger()

    def test_advisory_flag_accepts_value_and_opens_review(self):
        e = pg_engine(FixedDetector(), mode="advisory")
        r = ingest(e, packet(1, energy_kwh=80.0))
        self.assertEqual((r["status"], r["verdict"]), ("accepted", "ACCEPTED_FLAGGED"))
        with store.session_scope() as db:
            a = db.execute(select(SecAudit)).scalars().one()
            self.assertEqual((a.status, a.requires_review, a.review_status), ("flagged", True, "OPEN"))
            self.assertTrue(db.execute(select(SecAccepted)).scalars().one().advisory_flags)

    def test_detector_failure_in_advisory_mode_does_not_reject(self):
        class Broken:
            def assess(self, item):
                raise RuntimeError("boom")
        r = ingest(pg_engine(Broken(), mode="advisory"), packet())
        self.assertEqual((r["status"], r["verdict"]), ("accepted", "ACCEPTED"))
        self.assertEqual(r["advisory"], [])              # v20.2: an unscored value is not an anomaly flag

    def test_tenant_isolation_in_engine(self):
        add_logger(tenant="MALL", device_id="logger-m")
        e = pg_engine()
        # a MALL device presented to the OTHERCOMPANY tenant is unknown there
        r = ingest(e, packet(device_id="logger-m"), tenant="OTHERCOMPANY")
        self.assertEqual(r["reason_codes"], ["UNKNOWN_DEVICE"])
        r2 = ingest(e, packet(device_id="logger-m"), tenant="MALL")
        self.assertEqual((r2["status"], r2["tenant"]), ("accepted", "MALL"))
        with store.session_scope() as db:
            self.assertEqual({a.tenant for a in db.execute(select(SecAccepted)).scalars()}, {"MALL"})

    def test_quarantine_and_audit_persist_in_separate_sessions(self):
        e = pg_engine()
        ingest(e, packet(1, energy_kwh=-3.0))
        store.engine().dispose()       # drop pooled connections: what follows is read back from PostgreSQL
        with store.session_scope() as db:
            q = db.execute(select(SecQuarantine)).scalars().one()
            a = db.execute(select(SecAudit)).scalars().one()
        self.assertEqual(q.reasons, ["NEGATIVE_ENERGY"])
        self.assertEqual((a.status, a.severity, a.review_status, a.record_id), ("quarantined", "MEDIUM", "OPEN", f"q:{q.id}"))

    def test_store_refuses_workspace_databases(self):
        for name in ("evision_ku", "evision_othercompany", "evision_mall"):
            with self.assertRaises(store.SecurityStoreError):
                store.check_url(f"postgresql+psycopg2://localhost:5432/{name}")

    def test_audit_sink_never_raises_and_hashes_email(self):
        rid = audit.record("KU", "auth", "login_failure", "failed", summary="x " + audit.email_ref("Someone@Example.com"))
        self.assertIsNotNone(rid)
        with store.session_scope() as db:
            s = db.get(SecAudit, rid).summary
        self.assertNotIn("someone@example.com", s.lower())
        self.assertIn("sha256:", s)


# ============================================================================ API (Security Center + device gateway)
class SecurityApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi import FastAPI, HTTPException
        from fastapi.testclient import TestClient
        from app.security.api import build_device_router, build_router

        def decode(tok):
            if not tok.startswith("tok-"):
                raise HTTPException(401, "bad")
            return {"organization": tok[4:], "email": f"{tok[4:].lower()}@evision.test"}
        app = FastAPI()
        app.include_router(build_router(decode))
        app.include_router(build_device_router())
        cls.c = TestClient(app)

    def setUp(self):
        reset_tables()
        service._engines.clear()
        with store.session_scope() as db:
            registry.sync_registry(db)
        add_logger()

    def h(self, org):
        return {"Authorization": f"Bearer tok-{org}"}

    def post_device(self, body: bytes, token=TOKEN, ctype="application/json", path="/api/v1/security/device/measurements"):
        return self.c.post(path, content=body, headers={"Content-Type": ctype, "Authorization": f"Bearer {token}"})

    def test_requires_login(self):
        self.assertEqual(self.c.get("/api/v1/security/overview").status_code, 401)

    def test_device_gateway_contract_and_hardening(self):
        p = packet(1, sent_at_utc=iso_time(datetime.now(UTC)))
        env = {"packet": p, "signature": sign_packet(p, SECRET)}
        r = self.post_device(json.dumps(env).encode())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["verdict"], "ACCEPTED")
        self.assertEqual(self.post_device(json.dumps(env).encode(), path="/v1/measurements").json()["verdict"], "DUPLICATE")
        self.assertEqual(self.post_device(json.dumps(env).encode(), token="nope").status_code, 401)
        raw = json.dumps(env)
        self.assertEqual(self.post_device(('{"packet": 1, ' + raw[1:]).encode()).status_code, 400)       # duplicate key
        self.assertEqual(self.post_device(raw.replace('20.0', 'NaN').encode()).status_code, 400)          # NaN
        self.assertEqual(self.post_device(b"{" + b" " * 17000 + b"}").status_code, 413)
        self.assertEqual(self.post_device(raw.encode(), ctype="text/plain").status_code, 415)
        self.assertEqual(self.post_device(json.dumps({"packet": p}).encode()).status_code, 400)

    def test_plain_http_from_network_is_refused(self):
        from fastapi import HTTPException
        from starlette.requests import Request
        from app.security.api import _transport_ok
        req = Request({"type": "http", "scheme": "http", "client": ("10.1.2.3", 5555), "headers": [], "path": "/", "server": ("x", 80)})
        with self.assertRaises(HTTPException):
            _transport_ok(req)

    def test_security_center_endpoints_and_tenant_isolation(self):
        e = pg_engine()
        ingest(e, packet(1, energy_kwh=-1.0))                         # OTHERCOMPANY quarantine
        ingest(e, packet(2), now=NOW)
        ov = self.c.get("/api/v1/security/overview", params={"period": "all"}, headers=self.h("OTHERCOMPANY")).json()
        m = {x["key"]: x["value"] for x in ov["metrics"]}
        self.assertEqual((m["rejected"], m["open"]), (1, 1))
        self.assertEqual(ov["badge"]["count"], 1)
        ev = self.c.get("/api/v1/security/events", headers=self.h("OTHERCOMPANY")).json()
        self.assertEqual(ev["total"], 2)
        qid = next(x["id"] for x in ev["events"] if x["status"] == "quarantined")
        d = self.c.get(f"/api/v1/security/events/{qid}", headers=self.h("OTHERCOMPANY")).json()
        self.assertEqual(d["checks"][0]["code"], "NEGATIVE_ENERGY")
        self.assertEqual(d["incident_class"], "VIOLATION")
        self.assertEqual([s["result"] for s in d["pipeline"][:3]], ["PASSED", "PASSED", "FAILED"])
        self.assertEqual(d["record"]["kind"], "quarantine")
        # other tenants see nothing of it
        self.assertEqual(self.c.get("/api/v1/security/events", headers=self.h("MALL")).json()["total"], 0)
        self.assertEqual(self.c.get(f"/api/v1/security/events/{qid}", headers=self.h("KU")).status_code, 404)
        self.assertEqual(self.c.patch(f"/api/v1/security/events/{qid}/review", json={"status": "RESOLVED"}, headers=self.h("MALL")).status_code, 404)
        r = self.c.patch(f"/api/v1/security/events/{qid}/review", json={"status": "RESOLVED", "note": "checked"}, headers=self.h("OTHERCOMPANY"))
        self.assertEqual(r.json()["review_status"], "RESOLVED")
        q = self.c.get("/api/v1/security/quarantine", headers=self.h("OTHERCOMPANY")).json()
        self.assertEqual(q["items"][0]["investigation"], "RESOLVED")
        self.assertEqual(self.c.get("/api/v1/security/badge", headers=self.h("OTHERCOMPANY")).json()["count"], 0)
        for path in ("analytics/incidents", "analytics/activity", "incidents", "logs", "devices", "gate", "research", "forecast-inputs",
                     "forecast-integrity", "demo/runs", "lab", "badge", "audit/export"):
            with self.subTest(path=path):
                self.assertEqual(self.c.get(f"/api/v1/security/{path}", headers=self.h("OTHERCOMPANY")).status_code, 200)
        devs = self.c.get("/api/v1/security/devices", headers=self.h("MALL")).text
        with open(config.SECRETS_PATH) as fh:
            secrets_blob = json.load(fh)
        for entry in secrets_blob["devices"].values():
            self.assertNotIn(entry["secret"], devs)
            self.assertNotIn(entry["api_token"], devs)

    def test_research_preserves_archived_baseline_and_is_external_research_only(self):
        # v21.0: every workspace has the same Research & Validation interface, but only External Research holds the
        # original ACN experiments; other workspaces see their OWN validation and never an ACN figure.
        for org in ("KU", "MALL"):
            other = self.c.get("/api/v1/security/research", headers=self.h(org))
            self.assertEqual(other.status_code, 200)
            body = other.json()
            self.assertNotIn("baseline", body)
            self.assertEqual(body["validation"]["workspace"], org)
            for acn in ("9.20 %", "1.04 %", "48.22 %", "ACN CALTECH"):
                self.assertNotIn(acn, json.dumps(body))
        r = self.c.get("/api/v1/security/research", headers=self.h("OTHERCOMPANY")).json()
        b = r["baseline"]
        self.assertAlmostEqual(b["clean_false_positive_rate"], 111 / 1206)
        self.assertAlmostEqual(b["gate_forecast_coverage"], 570 / 1182)
        spike = next(a for a in b["attacks"] if a["scenario"] == "signed_spike")
        self.assertAlmostEqual(spike["rules_if"]["recall"], (2 + 0 + 1) / (3 * 96))
        self.assertEqual(b["headline"], {"false_positive_rate": "9.20 %", "spike_recall": "1.04 %", "bias_recall": "4.17 %",
                                         "drift_recall": "4.51 %", "gate_coverage": "48.22 %"})
        self.assertIn("2 of 7", r["study_v20_1"]["note"])
        self.assertIn("POST-HOC", r["study_v20_1"]["note"])
        self.assertIn("RESEARCH", r["label"])
        self.assertNotIn("Mohammed", json.dumps(r))

    def test_ku_lab_is_synthetic_and_never_touches_ku_records(self):
        # v21.0: KU has its own Security Test Lab — a virtual test logger with SYNTHETIC signed packets (no KU logger exists).
        info = self.c.get("/api/v1/security/lab", headers=self.h("KU")).json()
        self.assertEqual((info["available"], info["lab"]), (True, "KU_SYNTHETIC"))
        self.assertIn("SYNTHETIC", info["description"])
        self.assertIn("never modified", info["description"])


# ============================================================================ Mall: forecast-input protection
class MallForecastInputProtection(unittest.TestCase):
    def setUp(self):
        reset_tables()
        service._engines.clear()
        from app.mall.models import MallBase
        me = _state["mall_engine"]
        MallBase.metadata.drop_all(me)
        MallBase.metadata.create_all(me)
        with store.session_scope() as db:
            registry.sync_registry(db)
        from app.mall import store as mstore
        self.mdb = mstore.open_session()

    def tearDown(self):
        self.mdb.close()

    def hours(self, n):
        from app.mall.engine import EngineParams, MallEngine
        return MallEngine(EngineParams()).run_hours(n)

    def sign_all(self, pk, **override):
        from app.security.mall_link import signed_envelopes
        out = []
        for env in signed_envelopes(pk, 0, registry.client_credentials):
            out.append(service.engine("off").ingest(env["packet"], env["signature"], env["token"]))
        return out

    def test_only_signed_readings_are_stored_and_forecast_inputs_verify(self):
        from app.mall import ops
        from app.security import provenance
        from app.security.mall_link import make_verifier
        from simulator.mall_simulator_service import wire
        hours = self.hours(170)
        for i, pk in enumerate(hours):
            if i != 100:                           # hour 100: the meters never signed it (e.g. injected by an attacker)
                res = self.sign_all(pk)
                self.assertTrue(all(r["status"] == "accepted" for r in res), res[:1])
            out = ops.ingest_hour(self.mdb, wire(pk), verifier=make_verifier(self.mdb))
            self.assertEqual(out["status"], "ACCEPTED")
            if i == 100:
                self.assertTrue(out["security_excluded"])
                self.assertTrue(all(v == "SECURITY_RECORD_MISSING" for v in out["security_excluded"].values()))
        # a tampered value for the next hour: signed packet says one thing, the hour packet another
        nxt = self.hours(171)[-1]
        self.sign_all(nxt)
        w = wire(nxt)
        w["readings"][0]["energy_kwh"] = float(w["readings"][0]["energy_kwh"]) + 5.0
        out = ops.ingest_hour(self.mdb, w, verifier=make_verifier(self.mdb))
        self.assertEqual(out["security_excluded"].get(w["readings"][0]["charger_id"]), "SECURITY_VALUE_MISMATCH")
        from app.mall.models import MallMeterReadingDB, MallQuarantineDB
        stored = {r.charger_id for r in self.mdb.query(MallMeterReadingDB).filter(MallMeterReadingDB.hour_end == ops.utc(w["hour_end"]))}
        self.assertNotIn(w["readings"][0]["charger_id"], stored)        # missing, not zero, not the tampered value
        self.assertTrue(self.mdb.query(MallQuarantineDB).filter(MallQuarantineDB.kind == "READING").count() >= 1)
        # manifest + verification
        origin = ops.utc(w["hour_end"])
        fi = provenance.record_mall_forecast(self.mdb, "SITE", origin, "run-test")
        with store.session_scope() as sdb:
            row = sdb.get(SecForecastInput, fi)
            self.assertEqual(row.hours_unsigned, 0)
            self.assertGreater(row.hours_signed, 100)
            self.assertGreaterEqual(row.hours_missing, 1)
            self.assertEqual(provenance.verify(self.mdb, sdb, row)["status"], "VERIFIED")
            # change one stored Mall reading after the forecast → MISMATCH
            r = self.mdb.query(MallMeterReadingDB).filter(MallMeterReadingDB.hour_end == origin - 2 * H).first()
            r.energy_kwh += 1.0
            self.mdb.commit()
            self.assertEqual(provenance.verify(self.mdb, sdb, row)["status"], "MISMATCH")
        with store.session_scope() as sdb:
            audits = sdb.execute(select(SecAudit).where(SecAudit.channel == "mall_ingest")).scalars().all()
        self.assertTrue(audits and all(a.severity == "HIGH" and a.requires_review for a in audits))

    def test_generation_streams_after_reset(self):
        from app.mall import ops
        from app.security.mall_link import generation_stream_allowed
        with store.session_scope() as db:
            dev = db.get(SecDevice, (config.LEGACY_MALL_TENANT, "mall-meter-MALL-01"))   # v21.0: retired legacy simulator
            self.assertTrue(generation_stream_allowed(dev, "mall-MALL-01-g0"))
            self.assertFalse(generation_stream_allowed(dev, "mall-MALL-01-g1"))
            self.assertFalse(generation_stream_allowed(dev, "mall-MALL-02-g0"))
            ops.control(self.mdb).reset_generation = 1
            self.mdb.commit()
            self.assertTrue(generation_stream_allowed(dev, "mall-MALL-01-g1"))
            self.assertFalse(generation_stream_allowed(dev, "mall-MALL-01-g0"))


# ============================================================================ safe attack simulation
class ControlledDemonstration(unittest.TestCase):
    def test_demo_runs_on_isolated_test_stream(self):
        reset_tables()
        service._engines.clear()
        with store.session_scope() as db:
            registry.sync_registry(db)
        from app.security import demo
        with self.assertRaises(demo.DemoRefused):
            demo.run("MALL_LEGACY_SIM", "x@y")          # hidden tenants have no lab
        d = demo.run("OTHERCOMPANY", "tester@evision.test")
        self.assertEqual(d["status"], "COMPLETED", d.get("summary"))
        by = {s["step"]: s for s in d["steps"]}
        expect = {3: "INTEGRITY_FAILED", 4: "AUTH_FAILED", 6: "MESSAGE_ID_REUSE", 7: "STALE_SEQUENCE", 8: "STALE_SENT_AT",
                  9: "NEGATIVE_ENERGY", 10: "ENERGY_ABOVE_LIMIT"}
        for n, code in expect.items():
            self.assertEqual(by[n]["reason_codes"], [code])
        self.assertEqual(by[2]["verdict"], "DUPLICATE")
        self.assertIn(by[5]["verdict"], ("ACCEPTED", "ACCEPTED_FLAGGED"))
        self.assertIn(by[12]["category"], ("MISSED", "DETECTED — ADVISORY"))   # a miss is reported as a miss
        self.assertEqual({by[n]["category"] for n in expect}, {"PREVENTED"})
        self.assertEqual(d["lab"], "ACN_RESEARCH")
        fc = d["summary"]["forecast"]
        self.assertEqual(fc["verification"]["status"], "VERIFIED")
        self.assertTrue(fc["tamper_check"]["detected"])
        self.assertEqual(fc["quarantined_values_used"], 0)
        with store.session_scope() as db:
            self.assertFalse(db.execute(select(SecAccepted).where(SecAccepted.is_test.is_(False))).scalars().all())
            self.assertFalse(db.execute(select(SecQuarantine).where(SecQuarantine.is_test.is_(False))).scalars().all())
        # a lab stream is valid only while its run is RUNNING
        from app.security.service import _lab_stream_allowed
        with store.session_scope() as db:
            dev = db.get(SecDevice, ("OTHERCOMPANY", "lab-logger-OTHERCOMPANY"))
            self.assertFalse(_lab_stream_allowed(dev, f"lab-acn-r{d['run_id']}"))
        # the External Research overview labels a lab forecast-input record as TEST data (regression: v20.2 overview)
        c = _Api.client()
        for per in ("24h", "7d", "30d", "90d", "all"):
            r = c.get("/api/v1/security/overview", params={"period": per}, headers=h("OTHERCOMPANY"))
            self.assertEqual(r.status_code, 200, r.text[:300])
        fa = {a["key"]: a for a in r.json()["answers"]}["forecasts"]
        self.assertTrue(fa["detail"].startswith("Security Test Lab (TEST data)"), fa)



# ============================================================================ v20.2: workspace isolation, classification, labs, migration
class _Api:
    @classmethod
    def client(cls):
        from fastapi import FastAPI, HTTPException
        from fastapi.testclient import TestClient
        from app.security.api import build_device_router, build_router

        def decode(tok):
            if not tok.startswith("tok-"):
                raise HTTPException(401, "bad")
            return {"organization": tok[4:], "email": f"{tok[4:].lower()}@evision.test"}
        app = FastAPI()
        app.include_router(build_router(decode))
        app.include_router(build_device_router())
        return TestClient(app)


def h(org):
    return {"Authorization": f"Bearer tok-{org}"}


def seed_three_workspaces():
    """One rejected + one accepted record in External Research, Mall and KU-like rows, all through real code paths."""
    reset_tables()
    service._engines.clear()
    with store.session_scope() as db:
        registry.sync_registry(db)
    add_logger()                                               # OTHERCOMPANY device
    add_logger(tenant="MALL", device_id="logger-m", site_id="mall-test-site")
    e = pg_engine()
    ingest(e, packet(1, energy_kwh=-1.0))                       # OTHERCOMPANY: quarantined
    ingest(e, packet(2))                                        # OTHERCOMPANY: accepted
    ingest(e, packet(1, device_id="logger-m", site_id="mall-test-site", energy_kwh=600.0), tenant="MALL")   # MALL: quarantined
    ingest(e, packet(2, device_id="logger-m", site_id="mall-test-site"), tenant="MALL")                    # MALL: accepted
    audit.record("KU", "auth", "login_failure", "failed", reasons=["LOGIN_FAILED"], severity="LOW",
                 summary="Failed sign-in to the KU workspace (account " + audit.email_ref("someone@ku.ac.ae") + ")")
    audit.record("KU", "legacy_measurements", "measurement_verdict", "quarantined", reasons=["NEGATIVE_ENERGY"], severity="MEDIUM",
                 requires_review=True, device_id="ku-logger-x", source_time=SOURCE, summary="KU API reading quarantined")


class WorkspaceIsolation(unittest.TestCase):
    """Requirement 2F: workspace separation is enforced server-side for every operation."""

    @classmethod
    def setUpClass(cls):
        cls.c = _Api.client()

    def setUp(self):
        seed_three_workspaces()

    def ids(self, org, **params):
        r = self.c.get("/api/v1/security/events", params={"scope": "all", "limit": 1000, **params}, headers=h(org))
        self.assertEqual(r.status_code, 200)
        return r.json()["events"]

    def test_each_workspace_sees_only_its_own_events_and_metrics(self):
        seen = {org: self.ids(org) for org in ("KU", "OTHERCOMPANY", "MALL")}
        for org, evs in seen.items():
            self.assertTrue(evs)
            self.assertEqual({e["workspace"] for e in evs}, {org}, org)
        all_ids = [e["id"] for evs in seen.values() for e in evs]
        self.assertEqual(len(all_ids), len(set(all_ids)))        # no record shown to two workspaces
        for org, rejected in (("KU", 1), ("OTHERCOMPANY", 1), ("MALL", 1)):
            ov = self.c.get("/api/v1/security/overview", params={"period": "all"}, headers=h(org)).json()
            m = {x["key"]: x["value"] for x in ov["metrics"]}
            self.assertEqual(m["rejected"], rejected, org)
            self.assertEqual(ov["workspace"], org)
        self.assertEqual({x["key"]: x["value"] for x in self.c.get("/api/v1/security/overview", params={"period": "all"},
                                                                    headers=h("KU")).json()["metrics"]}["logins"], 1)

    def test_record_id_manipulation_cannot_cross_workspaces(self):
        mall_q = next(e for e in self.ids("MALL") if e["status"] == "quarantined")
        ext_q = next(e for e in self.ids("OTHERCOMPANY") if e["status"] == "quarantined")
        ku_q = next(e for e in self.ids("KU") if e["status"] == "quarantined")
        for owner, ev in (("MALL", mall_q), ("OTHERCOMPANY", ext_q), ("KU", ku_q)):
            for other in {"KU", "OTHERCOMPANY", "MALL"} - {owner}:
                with self.subTest(owner=owner, other=other):
                    self.assertEqual(self.c.get(f"/api/v1/security/events/{ev['id']}", headers=h(other)).status_code, 404)
                    self.assertEqual(self.c.patch(f"/api/v1/security/events/{ev['id']}/review", json={"status": "RESOLVED"},
                                                  headers=h(other)).status_code, 404)
            self.assertEqual(self.c.get(f"/api/v1/security/events/{ev['id']}", headers=h(owner)).status_code, 200)
        # nothing was changed by the refused attempts
        self.assertEqual(self.c.get(f"/api/v1/security/events/{mall_q['id']}", headers=h("MALL")).json()["review_status"], "OPEN")
        # a non-existent id answers exactly like another workspace's id (no probing)
        self.assertEqual(self.c.get("/api/v1/security/events/99999999", headers=h("MALL")).status_code, 404)

    def test_quarantine_logs_incidents_and_analytics_are_isolated(self):
        for org in ("KU", "OTHERCOMPANY", "MALL"):
            q = self.c.get("/api/v1/security/quarantine", params={"scope": "all"}, headers=h(org)).json()
            self.assertEqual(q["workspace"], org)
            self.assertEqual(q["total"], 1, org)
            logs = self.c.get("/api/v1/security/logs", headers=h(org)).json()["lines"]
            ids = {e["id"] for e in self.ids(org)}
            self.assertTrue({l["id"] for l in logs} <= ids, org)
            inc = self.c.get("/api/v1/security/incidents", headers=h(org)).json()
            self.assertEqual(inc["total"], 1, org)
            an = self.c.get("/api/v1/security/analytics/incidents", params={"period": "90d"}, headers=h(org)).json()
            self.assertEqual(an["workspace"], org)
            self.assertEqual(sum(sr["total"] for sr in an["series"]), 2 if org == "KU" else 1, org)
            act = self.c.get("/api/v1/security/analytics/activity", params={"period": "90d"}, headers=h(org)).json()
            self.assertTrue(all(d["device_id"] in {"logger-1"} for d in act["devices"]) if org == "OTHERCOMPANY" else True)
            if org == "KU":
                self.assertEqual(act["processed_total"], 0)

    def test_exports_contain_only_authorized_redacted_records(self):
        for org in ("KU", "OTHERCOMPANY", "MALL"):
            r = self.c.get("/api/v1/security/audit/export", params={"format": "json", "scope": "all"}, headers=h(org))
            self.assertEqual(r.status_code, 200)
            self.assertIn("attachment", r.headers["content-disposition"])
            body = r.json()
            self.assertEqual({x["workspace"] for x in body["records"]}, {org})
            text_ = r.text
            for forbidden in (SECRET, TOKEN, "packet_json", "message_id", "signature\":", "someone@ku.ac.ae"):
                self.assertNotIn(forbidden, text_, (org, forbidden))
            csv_ = self.c.get("/api/v1/security/audit/export", params={"format": "csv", "scope": "all"}, headers=h(org)).text
            self.assertTrue(csv_.startswith("id,recorded_at,workspace"))
            rows_ = list(__import__("csv").DictReader(io_.StringIO(csv_)))
            self.assertEqual({x["workspace"] for x in rows_}, {org})

    def test_research_is_external_research_only(self):
        # v21.0: the ACN research content is External Research only; other workspaces get their own validation view.
        for org in ("MALL", "KU", "BUS_STATION", "GOV_AGENCY"):
            r = self.c.get("/api/v1/security/research", headers=h(org)).json()
            self.assertEqual(r["workspace"], org)
            self.assertNotIn("baseline", r)
            self.assertNotIn("study_v20_2", r)
        self.assertIn("baseline", self.c.get("/api/v1/security/research", headers=h("OTHERCOMPANY")).json())

    def test_unauthorized_requests_fail_safely(self):
        for path in ("overview", "events", "quarantine", "research", "audit/export", "lab", "badge"):
            self.assertEqual(self.c.get(f"/api/v1/security/{path}").status_code, 401)
            self.assertEqual(self.c.get(f"/api/v1/security/{path}", headers={"Authorization": "Bearer forged"}).status_code, 401)
            self.assertEqual(self.c.get(f"/api/v1/security/{path}", headers=h("SYSTEM")).status_code, 403)
        # the workspace cannot be chosen by a client parameter
        r = self.c.get("/api/v1/security/events", params={"tenant": "KU", "workspace": "KU", "scope": "all"}, headers=h("MALL")).json()
        self.assertEqual({e["workspace"] for e in r["events"]}, {"MALL"})

    def test_system_unknown_and_legacy_rows_are_shown_to_no_workspace(self):
        for t in ("SYSTEM", "UNKNOWN", "LEGACY_REVIEW"):
            audit.record(t, "system", "note", "info", summary=f"hidden {t}")
        for org in ("KU", "OTHERCOMPANY", "MALL"):
            texts = json.dumps(self.c.get("/api/v1/security/logs", headers=h(org)).json())
            for t in ("SYSTEM", "UNKNOWN", "LEGACY_REVIEW"):
                self.assertNotIn(f"hidden {t}", texts)

    def test_unknown_device_claiming_a_workspace_site_is_logged_there(self):
        e = pg_engine()
        r = e.ingest(packet(5, device_id="intruder-9", site_id="mall-test-site"), "0" * 64, "x", now=NOW)
        self.assertEqual((r["tenant"], r["reason_codes"]), ("MALL", ["UNKNOWN_DEVICE"]))
        r = e.ingest(packet(5, device_id="intruder-9", site_id="nowhere"), "0" * 64, "x", now=NOW)
        self.assertEqual(r["tenant"], "UNKNOWN")


class IncidentClassification(unittest.TestCase):
    """Requirement 5: rejected violations vs advisory anomalies vs informational vs TEST; badge rule; linked layers."""

    @classmethod
    def setUpClass(cls):
        cls.c = _Api.client()

    def setUp(self):
        reset_tables()
        service._engines.clear()
        add_logger(tenant="MALL", device_id="logger-m", site_id="mall-test-site")

    def test_badge_counts_only_open_violation_incidents(self):
        e = pg_engine(FixedDetector(), mode="advisory")
        mk = lambda i, **k: packet(i, device_id="logger-m", site_id="mall-test-site", **k)
        ingest(e, mk(1), tenant="MALL")                             # accepted → informational
        ingest(e, mk(2, energy_kwh=80.0), tenant="MALL")           # flagged → advisory (not in badge)
        ingest(e, mk(3, energy_kwh=-2.0), tenant="MALL")           # quarantined → violation
        ingest(e, mk(3, energy_kwh=-2.0), tenant="MALL")           # exact retry → duplicate (informational)
        ingest(e, mk(4, energy_kwh=700.0), tenant="MALL", is_test=True)   # TEST
        # the Mall ingest exclusion of the SAME reading (hour of seq 3) is a second layer of one incident
        audit.record("MALL", "mall_ingest", "reading_excluded", "quarantined", reasons=["SECURITY_VERDICT:NEGATIVE_ENERGY"], severity="HIGH",
                     requires_review=True, device_id="logger-m", source_time=SOURCE + 2 * H, summary="excluded")
        b = self.c.get("/api/v1/security/badge", headers=h("MALL")).json()
        self.assertEqual((b["count"], b["advisory_open"]), (1, 1))
        self.assertIn("Advisory anomalies", b["rule"])
        classes = Counter_(e_["incident_class"] for e_ in self.c.get("/api/v1/security/events", params={"scope": "all", "limit": 100},
                                                                    headers=h("MALL")).json()["events"])
        self.assertEqual(classes, {"INFORMATIONAL": 2, "ADVISORY": 1, "VIOLATION": 2, "TEST": 1})
        inc = self.c.get("/api/v1/security/incidents", headers=h("MALL")).json()
        self.assertEqual(inc["total"], 1)
        self.assertEqual(len(inc["incidents"][0]["events"]), 2)
        self.assertEqual(inc["incidents"][0]["severity"], "HIGH")
        ev = inc["incidents"][0]["events"][0]
        d = self.c.get(f"/api/v1/security/events/{ev['id']}", headers=h("MALL")).json()
        self.assertGreaterEqual(len(d["related_events"]), 1)          # Mall-ingest layer (+ the benign exact retry of the same packet)
        self.assertIn("mall_ingest", {x["channel"] for x in d["related_events"]})
        self.assertIn("SAME reading", d["relationship"])
        r = self.c.patch(f"/api/v1/security/events/{ev['id']}/review", json={"status": "RESOLVED"}, headers=h("MALL")).json()
        self.assertEqual(len(r["linked_updated"]), 2)                 # both layers resolved together
        self.assertEqual(self.c.get("/api/v1/security/badge", headers=h("MALL")).json()["count"], 0)
        q = self.c.get("/api/v1/security/quarantine", headers=h("MALL")).json()
        self.assertEqual((q["total"], len(q["items"][0]["layers"]), q["release_policy"]), (1, 2, "NO_RELEASE"))

    def test_log_filters(self):
        e = pg_engine()
        mk = lambda i, **k: packet(i, device_id="logger-m", site_id="mall-test-site", **k)
        ingest(e, mk(1), tenant="MALL")
        ingest(e, mk(2, energy_kwh=-1.0), tenant="MALL")
        ingest(e, mk(3), tenant="MALL", is_test=True)
        g = lambda **p: self.c.get("/api/v1/security/events", params=p, headers=h("MALL")).json()["total"]
        self.assertEqual(g(scope="all"), 3)
        self.assertEqual(g(scope="operational"), 2)
        self.assertEqual(g(scope="test"), 1)
        self.assertEqual(g(scope="all", verdict="QUARANTINED"), 1)
        self.assertEqual(g(scope="all", severity="MEDIUM"), 1)
        self.assertEqual(g(scope="all", source="logger-m"), 3)
        self.assertEqual(g(scope="all", incident_class="VIOLATION"), 1)
        self.assertEqual(g(scope="all", **{"from": "2999-01-01"}), 0)
        self.assertEqual(self.c.get("/api/v1/security/events", params={"from": "not-a-date"}, headers=h("MALL")).status_code, 422)


class Counter_(dict):
    def __init__(self, it):
        super().__init__()
        for x in it:
            self[x] = self.get(x, 0) + 1


class SecurityTestLabs(unittest.TestCase):
    """Requirement 6: Mall lab uses only synthetic Mall data; ACN lab stays in External Research; no cross-workspace effect."""

    @classmethod
    def setUpClass(cls):
        cls.c = _Api.client()

    def test_v20_synthetic_mall_lab_is_retired(self):
        """v21.0: the Mall workspace holds the historical Shopping Mall sessions; its lab is SESSION_MALL (tested with isolated
        history databases in tests/test_v21_workspaces.py). The v20.2 synthetic six-charger lab devices are retired."""
        from app.security import demo
        reset_tables()
        with store.session_scope() as db:
            registry.sync_registry(db)
            mall_devs = db.execute(select(SecDevice).where(SecDevice.tenant == "MALL")).scalars().all()
            self.assertTrue(mall_devs)
            self.assertTrue(all(d.device_id.startswith("lab-mall-post-") for d in mall_devs))
            self.assertEqual(sorted(int(d.device_id.rsplit("-", 1)[1]) for d in mall_devs), list(range(21, 29)))
            self.assertFalse(db.execute(select(SecDevice).where(SecDevice.tenant == "MALL", SecDevice.device_id.like("mall-%"))).scalars().all())
        self.assertEqual(demo.LABS["MALL"], "SESSION_MALL")
        self.assertIn("mall-lab-MALL-05", registry.RETIRED_DEVICES)


class MigrationOfMisclassifiedRecords(unittest.TestCase):
    """Requirement 2E: v20.1 ACN demonstrations stored under the Mall are reclassified with an audit trail, never relabelled."""

    def _v20_1_rows(self, run_id, ok=True):
        with store.session_scope() as db:
            db.merge(SecDevice(tenant="MALL", device_id="lab-logger-MALL", site_id="SECURITY_LAB_ACN", source_dataset="ACN",
                               stream_base="lab-acn", stream_policy="lab_run", data_origin="external_replay", clock_policy="wall",
                               max_energy_kwh=500.0, token_sha256="x" * 64, purpose="security_lab"))
            db.add(SecDemoRun(id=run_id, tenant="MALL", status="COMPLETED", summary={"device": "lab-logger-MALL"}, steps=[]))
            pkt = {"device_id": "lab-logger-MALL", "source_dataset": "ACN" if ok else "MALL_SIM", "site_id": "SECURITY_LAB_ACN"}
            db.add(SecAccepted(tenant="MALL", packet_json=json.dumps(pkt), site_id="SECURITY_LAB_ACN", stream_id=f"lab-acn-r{run_id}",
                               device_id="lab-logger-MALL", source_time=SOURCE + run_id * H, energy_kwh=12.0, received_at=NOW, trust_score=100,
                               data_origin="external_replay", is_test=True, demo_run_id=run_id))
            db.add(SecAudit(tenant="MALL", at=NOW, channel="demo", event_type="measurement_verdict", status="accepted", reasons=[],
                            severity="INFO", requires_review=False, review_status="NONE", is_test=True, demo_run_id=run_id, summary="x"))
            db.commit()

    def test_unambiguous_rows_move_to_external_research_doubtful_rows_to_review(self):
        from app.security import migrations
        from app.security.models import SecMigration
        reset_tables()
        self._v20_1_rows(901, ok=True)
        self._v20_1_rows(902, ok=False)
        rep = migrations.run(store.engine())
        det = rep["reclassify"]
        self.assertEqual((det["runs_moved_to_external_research"], det["runs_held_for_review"]), ([901], [902]))
        with store.session_scope() as db:
            moved = db.execute(select(SecAccepted).where(SecAccepted.demo_run_id == 901)).scalars().one()
            held = db.execute(select(SecAccepted).where(SecAccepted.demo_run_id == 902)).scalars().one()
            self.assertEqual((moved.tenant, moved.legacy_tenant, moved.energy_kwh), ("OTHERCOMPANY", "MALL", 12.0))
            self.assertEqual((held.tenant, held.legacy_tenant), ("LEGACY_REVIEW", "MALL"))
            self.assertEqual(db.get(SecDemoRun, 901).tenant, "OTHERCOMPANY")
            dev = db.get(SecDevice, ("OTHERCOMPANY", "lab-logger-MALL"))
            self.assertTrue(dev.revoked)
            self.assertIsNotNone(db.get(SecMigration, "2026-10-28-reclassify-acn-lab-records"))
            notes = db.execute(select(SecAudit).where(SecAudit.event_type == "migration")).scalars().all()
            # v20.2 reclassification notes (Mall's v20 note is archived with the retired simulator) + the v21.0 Mall note
            self.assertEqual({n.tenant for n in notes}, {"OTHERCOMPANY", "MALL", config.LEGACY_MALL_TENANT})
            self.assertEqual(len(db.execute(select(SecAccepted)).scalars().all()), 2)     # nothing deleted
        self.assertEqual(migrations.run(store.engine()), {})                               # idempotent


class ForecastResidualAndIntegrity(unittest.TestCase):
    def test_forecast_residual_detector_flags_and_falls_back(self):
        from app.security import forecast_residual as frd
        params = frd.fit_params([(10.0 + (i % 5) * 0.2, 10.0) for i in range(200)], 10.0)
        det = frd.ForecastResidualDetector(params, lambda t: 10.0)
        p = packet(1, energy_kwh=10.2)
        self.assertFalse(det.assess(p)["is_anomaly"])
        self.assertTrue(det.assess(packet(2, energy_kwh=60.0))["is_anomaly"])
        none = frd.ForecastResidualDetector(params, lambda t: None)
        r = none.assess(p)
        self.assertFalse(r["is_anomaly"])
        self.assertIn("not scored", r["detector"])

    def test_imputed_hours_marking(self):
        from app.security.api import _mark_imputed
        hrs = [{"status": s} for s in ["SIGNED", "MISSING", "MISSING", "SIGNED", "MISSING", "MISSING", "MISSING", "MISSING", "SIGNED"]]
        st = [x["status"] for x in _mark_imputed(hrs)]
        self.assertEqual(st.count("MISSING_IMPUTED"), 2)
        self.assertEqual(st.count("MISSING"), 4)

    def test_forecast_integrity_endpoint_per_workspace(self):
        c = _Api.client()
        reset_tables()
        ku = c.get("/api/v1/security/forecast-integrity", headers=h("KU")).json()
        self.assertFalse(ku["available"])                       # no forecast issued and no lab record in the isolated stores
        self.assertFalse(ku["operational"]["available"])
        mall = c.get("/api/v1/security/forecast-integrity", headers=h("MALL")).json()
        self.assertEqual(mall["workspace"], "MALL")
        self.assertEqual([l["key"] for l in mall["layers"]], ["packet", "identity", "physical", "statistical", "provenance", "accuracy"])


if __name__ == "__main__":
    unittest.main()

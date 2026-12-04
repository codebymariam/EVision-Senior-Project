import copy
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from evguard.core import SecurityEngine, iso_time, sign_packet

NOW = datetime(2026, 9, 16, 10, tzinfo=timezone.utc)
SOURCE = datetime(2022, 1, 1, tzinfo=timezone.utc)
DEVICES = {"logger-1": {"secret": "test-secret-for-local-unit-testing-only", "api_token": "test-token",
    "site_id": "acn-caltech", "source_dataset": "ACN", "stream_id": "acn-1",
    "data_origin": "external_replay", "max_energy_kwh": 500.0}}


def packet(sequence=1, **changes):
    result = {"schema_version": "1.0", "device_id": "logger-1", "site_id": "acn-caltech",
              "source_dataset": "ACN", "stream_id": "acn-1", "message_id": "message-" + str(sequence),
              "sequence": sequence, "sent_at_utc": iso_time(NOW),
              "measurement_timestamp_utc": iso_time(SOURCE + timedelta(hours=sequence-1)),
              "interval_seconds": 3600, "energy_kwh": 20.0}
    result.update(changes)
    return result


def ingest(engine, item, now=NOW):
    return engine.ingest(item, sign_packet(item, DEVICES["logger-1"]["secret"]), "test-token", now)


@pytest.fixture
def engine(tmp_path):
    result = SecurityEngine(str(tmp_path / "db.sqlite3"), DEVICES)
    yield result
    result.close()


def test_historical_source_fresh_transport_and_unique_retry(engine):
    item = packet()
    first = ingest(engine, item)
    retry = ingest(engine, item, NOW + timedelta(days=1))
    assert first["status"] == "accepted" and first["trust_score"] == 100
    assert retry["status"] == "duplicate" and retry["record_id"] == first["record_id"]
    assert len(engine.accepted()) == 1
    assert [e["status"] for e in engine.events()] == ["duplicate", "accepted"]


def test_invalid_mac_and_token_cannot_pollute_high_sequence(engine):
    bad = packet(900)
    result = engine.ingest(bad, "0" * 64, "test-token", NOW)
    assert result["reason_codes"] == ["INTEGRITY_FAILED"]
    result = engine.ingest(bad, sign_packet(bad, DEVICES["logger-1"]["secret"]), "wrong", NOW)
    assert result["reason_codes"] == ["AUTH_FAILED"]
    assert ingest(engine, packet())["status"] == "accepted"


def test_complete_payload_is_signed_and_extra_fields_rejected(engine):
    original = packet()
    mac = sign_packet(original, DEVICES["logger-1"]["secret"])
    for key, replacement in (("energy_kwh", 40.0), ("site_id", "other"), ("sequence", 99),
                             ("sent_at_utc", iso_time(NOW + timedelta(seconds=10)))):
        changed = {**original, key: replacement}
        assert engine.ingest(changed, mac, "test-token", NOW)["status"] == "quarantined"
    assert ingest(engine, {**original, "api_token": "SHOULD_NOT_BE_STORED"})["reason_codes"] == ["SCHEMA_INVALID"]
    evidence = " ".join(r[0] for r in engine.store.connection.execute("SELECT packet_json FROM quarantine"))
    assert "SHOULD_NOT_BE_STORED" not in evidence
    assert ingest(engine, original)["status"] == "accepted"


@pytest.mark.parametrize("changes,reason", [
    ({"energy_kwh": True}, "SCHEMA_INVALID"), ({"sequence": True}, "SCHEMA_INVALID"),
    ({"interval_seconds": 3600.0}, "SCHEMA_INVALID"), ({"energy_kwh": "20"}, "SCHEMA_INVALID"),
    ({"energy_kwh": 10**400}, "SCHEMA_INVALID"),
    ({"sent_at_utc": "2026-09-16T10:00:00"}, "TIMESTAMP_INVALID"),
    ({"energy_kwh": -0.01}, "NEGATIVE_ENERGY"), ({"energy_kwh": 500.01}, "ENERGY_ABOVE_LIMIT"),
    ({"site_id": "fake-site"}, "SOURCE_UNAUTHORIZED"), ({"stream_id": "reset-stream"}, "SOURCE_UNAUTHORIZED"),
    ({"source_dataset": "KU-live"}, "SOURCE_UNAUTHORIZED"),
    ({"sent_at_utc": iso_time(NOW - timedelta(seconds=301))}, "STALE_SENT_AT"),
    ({"sent_at_utc": iso_time(NOW + timedelta(seconds=31))}, "FUTURE_SENT_AT"),
])
def test_rejection_reasons(engine, changes, reason):
    result = ingest(engine, packet(**changes))
    assert result["status"] == "quarantined"
    assert reason in result["reason_codes"] and result["trust_score"] == 0
    assert engine.accepted() == []


def test_revoked_and_fake_device(engine):
    assert ingest(engine, packet(device_id="unregistered"))["reason_codes"] == ["UNKNOWN_DEVICE"]
    engine.devices["logger-1"]["revoked"] = True
    assert ingest(engine, packet())["reason_codes"] == ["DEVICE_REVOKED"]


def test_quarantined_future_source_does_not_lock_source_timeline(engine):
    assert ingest(engine, packet())["status"] == "accepted"
    future = packet(2, measurement_timestamp_utc=iso_time(NOW + timedelta(days=365)))
    assert ingest(engine, future)["reason_codes"] == ["FUTURE_MEASUREMENT"]
    recovered = packet(3, measurement_timestamp_utc=iso_time(SOURCE + timedelta(hours=1)))
    assert ingest(engine, recovered)["status"] == "accepted"
    assert len(engine.accepted()) == 2
    assert ingest(engine, packet(4, measurement_timestamp_utc=iso_time(SOURCE)))["reason_codes"] == ["SOURCE_TIME_NOT_INCREASING"]


def test_overlapping_hourly_interval_is_quarantined_without_poisoning_source(engine):
    assert ingest(engine, packet())["status"] == "accepted"
    overlapping = packet(2, measurement_timestamp_utc=iso_time(SOURCE + timedelta(minutes=30)))
    assert ingest(engine, overlapping)["reason_codes"] == ["SOURCE_INTERVAL_OVERLAP"]
    recovery = packet(3, measurement_timestamp_utc=iso_time(SOURCE + timedelta(hours=1)))
    assert ingest(engine, recovery)["status"] == "accepted"
    assert engine.gate("acn-caltech", recovery["measurement_timestamp_utc"], 2)["status"] == "ALLOW"


def test_quarantine_consumes_sequence_but_does_not_accept_measurement(engine):
    bad = packet(2, energy_kwh=-5)
    first = ingest(engine, bad)
    assert first["status"] == "quarantined"
    assert ingest(engine, bad)["reason_codes"] == ["DUPLICATE_QUARANTINED"]
    assert ingest(engine, packet(2, message_id="replacement"))["reason_codes"] == ["STALE_SEQUENCE"]
    assert ingest(engine, packet(3))["status"] == "accepted"
    assert len(engine.accepted()) == 1


def test_altered_authenticated_message_id_reuse(engine):
    assert ingest(engine, packet())["status"] == "accepted"
    assert ingest(engine, packet(2, message_id="message-1"))["reason_codes"] == ["MESSAGE_ID_REUSE"]
    assert ingest(engine, packet(2))["status"] == "accepted"


def test_persistence_across_restart(tmp_path):
    path = str(tmp_path / "persistent.sqlite3")
    first = SecurityEngine(path, DEVICES)
    item = packet()
    assert ingest(first, item)["status"] == "accepted"
    first.close()
    second = SecurityEngine(path, DEVICES)
    try:
        assert ingest(second, item)["status"] == "duplicate"
        assert ingest(second, packet(1, message_id="replay-new-id"))["reason_codes"] == ["STALE_SEQUENCE"]
        assert ingest(second, packet(2))["status"] == "accepted"
        assert len(second.accepted()) == 2
    finally:
        second.close()


def test_simultaneous_retry_across_two_connections_is_atomic(tmp_path):
    path = str(tmp_path / "race.sqlite3")
    engines = [SecurityEngine(path, DEVICES), SecurityEngine(path, DEVICES)]
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: ingest(engines[i % 2], packet()), range(40)))
        assert sum(r["status"] == "accepted" for r in results) == 1
        assert sum(r["status"] == "duplicate" for r in results) == 39
        assert len(engines[0].accepted()) == 1
        assert len(engines[0].events()) == 40
    finally:
        for instance in engines:
            instance.close()


def test_conflicting_concurrent_sequence_has_one_winner(tmp_path):
    path = str(tmp_path / "conflict.sqlite3")
    engines = [SecurityEngine(path, DEVICES), SecurityEngine(path, DEVICES)]
    try:
        def submit(index):
            return ingest(engines[index], packet(message_id="contender-" + str(index),
                energy_kwh=20.0 + index))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, range(2)))
        assert sorted(r["status"] for r in results) == ["accepted", "quarantined"]
        assert next(r for r in results if r["status"] == "quarantined")["reason_codes"] == ["STALE_SEQUENCE"]
        assert len(engines[0].accepted()) == 1
    finally:
        for instance in engines:
            instance.close()


class FixedDetector:
    def assess(self, item):
        return {"is_anomaly": item["energy_kwh"] > 50, "score": -0.7,
                "threshold": -0.6, "trust_score": 30.0}


def test_detector_quarantine_gate_and_no_zero_filling(tmp_path):
    engine = SecurityEngine(str(tmp_path / "detector.sqlite3"), DEVICES, detector=FixedDetector())
    try:
        for i in range(1, 25):
            assert ingest(engine, packet(i))["status"] == "accepted"
        latest = packet(24)["measurement_timestamp_utc"]
        assert engine.gate("acn-caltech", latest)["status"] == "ALLOW"
        outlier = packet(25, energy_kwh=100)
        result = ingest(engine, outlier)
        assert result["reason_codes"] == ["ANOMALY"] and result["trust_score"] == 30
        assert len(engine.accepted()) == 24
        assert engine.gate("acn-caltech", outlier["measurement_timestamp_utc"])["status"] == "ABSTAIN"
        assert ingest(engine, packet(26))["status"] == "accepted"
        gate = engine.gate("acn-caltech", packet(26)["measurement_timestamp_utc"])
        assert gate["status"] == "ABSTAIN" and gate["accepted_hours"] == 1
    finally:
        engine.close()


def test_detector_failure_fails_closed(engine):
    class Broken:
        def assess(self, item):
            raise RuntimeError("Do not log exception contents or secrets")
    engine.detector = Broken()
    assert ingest(engine, packet())["reason_codes"] == ["DETECTOR_UNAVAILABLE"]
    assert engine.accepted() == []


def test_gate_omitted_watermark_requires_current_receipt(engine):
    assert ingest(engine, packet(), now=NOW - timedelta(days=365))["status"] == "quarantined"
    old_sent = packet(sent_at_utc=iso_time(NOW - timedelta(days=365)))
    old_sent["sequence"] = 2
    old_sent["message_id"] = "old-but-fresh-at-receipt"
    assert ingest(engine, old_sent, now=NOW - timedelta(days=365))["status"] == "accepted"
    assert engine.gate("acn-caltech", required_hours=1)["status"] == "ABSTAIN"
    assert "RECEIVE_NOT_FRESH" in engine.gate("acn-caltech", required_hours=1)["reason_codes"]


def test_audit_does_not_store_credentials_or_signature(engine):
    item = packet()
    signature = sign_packet(item, DEVICES["logger-1"]["secret"])
    engine.ingest(item, signature, "test-token", NOW)
    evidence = json.dumps(engine.events())
    assert signature not in evidence and "test-token" not in evidence and DEVICES["logger-1"]["secret"] not in evidence

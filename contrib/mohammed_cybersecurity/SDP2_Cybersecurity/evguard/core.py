"""Transport-independent authentication, persistent checks and accepted-data gate.

The 0–100 trust value is a versioned, uncalibrated project policy, not a probability.
All SQL writes for one disposition are committed together. No credentials or MACs
are written to evidence tables. Packet signing is custom, not RFC 9421 compliant.
"""
import copy
import hashlib
import hmac
import json
import math
import re
import time
from datetime import datetime, timezone

from .store import Store

UTC = timezone.utc
DOMAIN = b"POST\n/v1/measurements\n"
FIELDS = frozenset({"schema_version", "device_id", "stream_id", "message_id", "sequence",
                    "sent_at_utc", "measurement_timestamp_utc", "site_id", "source_dataset",
                    "interval_seconds", "energy_kwh"})
IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:/-]{1,128}$")
ISO_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$")


def canonical_packet(packet):
    return json.dumps(packet, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def sign_packet(packet: dict, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), DOMAIN + canonical_packet(packet),
                    hashlib.sha256).hexdigest()


def parse_time(value):
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str) and ISO_TIME.fullmatch(value):
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ValueError("An aware RFC3339 timestamp is required")
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Naive timestamps are not permitted")
    return result.astimezone(UTC)


def iso_time(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def constant_equal(supplied, expected):
    if not isinstance(supplied, str) or len(supplied) > 1024:
        return False
    try:
        return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))
    except UnicodeEncodeError:
        return False


def finite_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _safe_packet(packet):
    """Evidence-only whitelist; discard unknown keys and non-scalar/oversized values."""
    if not isinstance(packet, dict):
        return {}
    result = {}
    for key in FIELDS:
        value = packet.get(key)
        if isinstance(value, str):
            result[key] = value[:160]
        elif finite_number(value):
            result[key] = value
    return result


class SecurityEngine:
    def __init__(self, db_path: str, devices: dict, detector=None, policy=None):
        self.devices = copy.deepcopy(devices)
        self.detector = detector
        self.policy = {"freshness_seconds": 300, "future_skew_seconds": 30,
                       "gate_receive_freshness_seconds": 300, "version": "evguard-policy-1"}
        if policy:
            if set(policy) - set(self.policy):
                raise ValueError("Unknown policy field")
            self.policy.update(policy)
        for name in ("freshness_seconds", "future_skew_seconds", "gate_receive_freshness_seconds"):
            if type(self.policy[name]) not in (int, float) or not 0 <= self.policy[name] <= 86400:
                raise ValueError("Invalid policy time window")
        for identity, config in self.devices.items():
            if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity):
                raise ValueError("Invalid registered device identity")
            for field in ("secret", "api_token", "site_id", "source_dataset", "stream_id"):
                if not isinstance(config.get(field), str) or not config[field]:
                    raise ValueError("Missing registered device field: " + field)
            if config.get("data_origin") != "external_replay":
                raise ValueError("This demonstration supports external_replay only")
            if type(config.get("max_energy_kwh")) not in (int, float) or not (
                    0 < config["max_energy_kwh"] < float("inf")):
                raise ValueError("A positive illustrative aggregate limit is required")
        self.store = Store(db_path)

    def _schema_reasons(self, packet):
        if type(packet) is not dict or set(packet) != FIELDS:
            return ["SCHEMA_INVALID"]
        for key in ("device_id", "stream_id", "message_id", "site_id", "source_dataset"):
            if type(packet[key]) is not str or not IDENTIFIER.fullmatch(packet[key]):
                return ["SCHEMA_INVALID"]
        if packet["schema_version"] != "1.0" or type(packet["schema_version"]) is not str:
            return ["SCHEMA_INVALID"]
        if type(packet["sequence"]) is not int or not 1 <= packet["sequence"] <= 2**63 - 1:
            return ["SCHEMA_INVALID"]
        if type(packet["interval_seconds"]) is not int or packet["interval_seconds"] != 3600:
            return ["SCHEMA_INVALID"]
        if not finite_number(packet["energy_kwh"]):
            return ["SCHEMA_INVALID"]
        try:
            for field in ("sent_at_utc", "measurement_timestamp_utc"):
                if not isinstance(packet[field], str):
                    raise ValueError("Wire timestamp must be a string")
                parse_time(packet[field])
        except (ValueError, OverflowError):
            return ["TIMESTAMP_INVALID"]
        return []

    def _record(self, conn, packet, now, status, reasons, trust, score, origin, start,
                existing_record=None):
        safe = _safe_packet(packet)
        received = iso_time(now)
        if status == "accepted":
            row = conn.execute(
                "INSERT INTO accepted(packet_json,site_id,stream_id,source_epoch,received_epoch,"
                "received_at_utc,trust_score,anomaly_score,data_origin) VALUES(?,?,?,?,?,?,?,?,?)",
                (canonical_packet(packet).decode(), packet["site_id"], packet["stream_id"],
                 parse_time(packet["measurement_timestamp_utc"]).timestamp(), now.timestamp(),
                 received, trust, score, origin))
            record_id = "a:" + str(row.lastrowid)
        elif status == "quarantined":
            row = conn.execute(
                "INSERT INTO quarantine(packet_json,received_at_utc,reasons_json,trust_score,"
                "anomaly_score,data_origin) VALUES(?,?,?,?,?,?)",
                (json.dumps(safe, ensure_ascii=True), received, json.dumps(reasons), trust, score, origin))
            record_id = "q:" + str(row.lastrowid)
        else:
            record_id = existing_record
        conn.execute(
            "INSERT INTO audit(received_at_utc,status,reasons_json,device_id,stream_id,message_id,"
            "record_id,trust_score,anomaly_score,data_origin) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (received, status, json.dumps(reasons), safe.get("device_id"), safe.get("stream_id"),
             safe.get("message_id"), record_id, trust, score, origin))
        return {"status": status, "reason_codes": reasons, "trust_score": float(trust),
                "anomaly_score": score, "data_origin": origin, "record_id": record_id,
                "processing_ms": round((time.perf_counter() - start) * 1000, 6),
                "policy_version": self.policy["version"]}

    def ingest(self, packet, signature, api_token, now=None):
        started = time.perf_counter()
        result = self._ingest(packet, signature, api_token, now)
        # Include durable transaction COMMIT and envelope insertion in disposition
        # latency, rather than reporting just the precommit validation interval.
        result["processing_ms"] = round((time.perf_counter() - started) * 1000, 6)
        return result

    def _ingest(self, packet, signature, api_token, now=None):
        start = time.perf_counter()
        now = parse_time(now) if now is not None else datetime.now(UTC)
        reasons = []
        origin = None
        config = None
        encoded = None
        if type(packet) is dict and type(packet.get("device_id")) is str:
            config = self.devices.get(packet["device_id"])
        if config is None:
            reasons.append("UNKNOWN_DEVICE")
        elif config.get("revoked", False):
            reasons.append("DEVICE_REVOKED")
        else:
            token_ok = constant_equal(api_token, config["api_token"])
            try:
                encoded = canonical_packet(packet)
                if len(encoded) > 16384:
                    raise ValueError("Packet too large")
                wanted = hmac.new(config["secret"].encode("utf-8"), DOMAIN + encoded,
                                  hashlib.sha256).hexdigest()
                mac_ok = type(signature) is str and bool(re.fullmatch(r"[0-9a-f]{64}", signature))
                mac_ok = mac_ok and hmac.compare_digest(signature, wanted)
            except (ValueError, TypeError, OverflowError, RecursionError):
                mac_ok = False
            if not token_ok:
                reasons.append("AUTH_FAILED")
            if not mac_ok:
                reasons.append("INTEGRITY_FAILED")
            if token_ok and mac_ok:
                origin = config["data_origin"]
                reasons.extend(self._schema_reasons(packet))
                if not reasons:
                    for field in ("site_id", "source_dataset", "stream_id"):
                        if packet[field] != config[field]:
                            reasons.append("SOURCE_UNAUTHORIZED")
                            break
        with self.store.transaction() as conn:
            if reasons:
                return self._record(conn, packet, now, "quarantined", reasons, 0, None, origin, start)
            identity, stream = packet["device_id"], packet["stream_id"]
            digest = hashlib.sha256(encoded).hexdigest()
            previous = conn.execute(
                "SELECT * FROM envelopes WHERE device_id=? AND stream_id=? AND message_id=?",
                (identity, stream, packet["message_id"])).fetchone()
            if previous:
                if hmac.compare_digest(previous["digest"], digest):
                    return self._record(conn, packet, now, "duplicate",
                        ["DUPLICATE_" + previous["disposition"].upper()], previous["trust_score"],
                        previous["anomaly_score"], previous["data_origin"], start, previous["record_id"])
                return self._record(conn, packet, now, "quarantined", ["MESSAGE_ID_REUSE"],
                                    0, None, origin, start)
            state = conn.execute("SELECT last_sequence FROM state WHERE device_id=? AND stream_id=?",
                                 (identity, stream)).fetchone()
            if state and packet["sequence"] <= state["last_sequence"]:
                return self._record(conn, packet, now, "quarantined", ["STALE_SEQUENCE"],
                                    0, None, origin, start)
            # Reserve authenticated, structurally valid and authorized envelopes. A bad
            # measurement consumes its sequence but cannot alter accepted source time.
            conn.execute("INSERT INTO state VALUES(?,?,?) ON CONFLICT(device_id,stream_id) "
                         "DO UPDATE SET last_sequence=excluded.last_sequence",
                         (identity, stream, packet["sequence"]))
            sent = parse_time(packet["sent_at_utc"])
            source = parse_time(packet["measurement_timestamp_utc"])
            age = (now - sent).total_seconds()
            if age > self.policy["freshness_seconds"]:
                reasons.append("STALE_SENT_AT")
            if age < -self.policy["future_skew_seconds"]:
                reasons.append("FUTURE_SENT_AT")
            if source > sent:
                reasons.append("FUTURE_MEASUREMENT")
            last = conn.execute("SELECT MAX(source_epoch) AS latest FROM accepted WHERE site_id=? "
                                "AND stream_id=?", (packet["site_id"], stream)).fetchone()["latest"]
            if last is not None and source.timestamp() <= last:
                reasons.append("SOURCE_TIME_NOT_INCREASING")
            elif last is not None and source.timestamp() - last < 3600 - 0.000001:
                reasons.append("SOURCE_INTERVAL_OVERLAP")
            if packet["energy_kwh"] < 0:
                reasons.append("NEGATIVE_ENERGY")
            if packet["energy_kwh"] > config["max_energy_kwh"]:
                reasons.append("ENERGY_ABOVE_LIMIT")
            score, trust = None, 100.0
            if not reasons and self.detector is not None:
                try:
                    assessment = self.detector.assess(copy.deepcopy(packet))
                    if type(assessment["is_anomaly"]) is not bool:
                        raise ValueError("Invalid anomaly flag")
                    score = float(assessment["score"])
                    threshold = float(assessment["threshold"])
                    detector_trust = float(assessment["trust_score"])
                    if not all(math.isfinite(x) for x in (score, threshold, detector_trust)):
                        raise ValueError("Nonfinite detector output")
                    if assessment["is_anomaly"]:
                        reasons.append("ANOMALY")
                        trust = max(0.0, min(40.0, detector_trust))
                except Exception:
                    # Detector failure must close the gate, never silently disable it.
                    reasons.append("DETECTOR_UNAVAILABLE")
                    score, trust = None, 0.0
            if reasons and reasons != ["ANOMALY"]:
                trust = 0.0
            status = "quarantined" if reasons else "accepted"
            result = self._record(conn, packet, now, status, reasons, trust, score, origin, start)
            conn.execute("INSERT INTO envelopes VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (identity, stream, packet["message_id"], packet["sequence"], digest, status,
                          result["record_id"], trust, score, origin))
            return result

    def accepted(self, site_id=None):
        with self.store.lock:
            query = "SELECT * FROM accepted"
            args = ()
            if site_id is not None:
                query += " WHERE site_id=?"
                args = (site_id,)
            rows = self.store.connection.execute(query + " ORDER BY source_epoch,id", args).fetchall()
            return [{**json.loads(row["packet_json"]), "record_id": "a:" + str(row["id"]),
                     "trust_score": row["trust_score"], "anomaly_score": row["anomaly_score"],
                     "data_origin": row["data_origin"], "received_at_utc": row["received_at_utc"]}
                    for row in rows]

    def events(self, limit=100):
        if type(limit) is not int or not 1 <= limit <= 10000:
            raise ValueError("limit must be an integer between 1 and 10000")
        with self.store.lock:
            rows = self.store.connection.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?",
                                                  (limit,)).fetchall()
            return [{**{key: row[key] for key in row.keys() if key != "reasons_json"},
                     "reason_codes": json.loads(row["reasons_json"])} for row in rows]

    def gate(self, site_id, expected_latest=None, required_hours=24):
        if type(required_hours) is not int or not 1 <= required_hours <= 8760:
            raise ValueError("required_hours must be an integer from 1 to 8760")
        expected = parse_time(expected_latest) if expected_latest is not None else None
        streams = {cfg["stream_id"] for cfg in self.devices.values() if cfg["site_id"] == site_id}
        reasons = []
        if len(streams) != 1:
            reasons.append("UNKNOWN_SITE" if not streams else "AMBIGUOUS_STREAM")
            rows = []
        else:
            with self.store.lock:
                rows = self.store.connection.execute(
                    "SELECT * FROM accepted WHERE site_id=? AND stream_id=? ORDER BY source_epoch DESC LIMIT ?",
                    (site_id, next(iter(streams)), required_hours)).fetchall()
        contiguous = 0
        if rows:
            contiguous = 1
            for newer, older in zip(rows, rows[1:]):
                if abs(newer["source_epoch"] - older["source_epoch"] - 3600) > 0.000001:
                    break
                contiguous += 1
            if expected is not None:
                if abs(rows[0]["source_epoch"] - expected.timestamp()) > 0.000001:
                    reasons.append("LATEST_MEASUREMENT_MISSING")
            elif (datetime.now(UTC).timestamp() - rows[0]["received_epoch"] >
                  self.policy["gate_receive_freshness_seconds"]):
                reasons.append("RECEIVE_NOT_FRESH")
        if contiguous < required_hours:
            reasons.append("INSUFFICIENT_CONTIGUOUS_HISTORY")
        return {"status": "ABSTAIN" if reasons else "ALLOW", "reason_codes": reasons,
                "accepted_hours": contiguous, "required_hours": required_hours,
                "trust_score": 0.0 if reasons else min(row["trust_score"] for row in rows),
                "freshness_basis": "source_watermark" if expected else "server_receive_time",
                "policy_version": self.policy["version"]}

    def close(self):
        self.store.close()

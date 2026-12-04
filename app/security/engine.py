"""PostgreSQL port of Mohammed's ``SecurityEngine`` (evguard_v1/core.py) for EVision v20.1.

The decision sequence is Mohammed's, in the same order and with the same reason codes:

  device lookup → revocation → API token (constant time) → HMAC-SHA256 over DOMAIN + canonical packet
  → schema 1.0 → source authorization (site / dataset / stream bound to the device)
  → [one atomic transaction per stream]
     message-id identity: exact retry → DUPLICATE_<prior disposition>; altered reuse → MESSAGE_ID_REUSE
     sequence must increase (STALE_SEQUENCE); authenticated, valid envelopes reserve their sequence
     sent-time freshness (STALE_SENT_AT / FUTURE_SENT_AT), FUTURE_MEASUREMENT,
     source time increasing (SOURCE_TIME_NOT_INCREASING) and no overlap (SOURCE_INTERVAL_OVERLAP),
     NEGATIVE_ENERGY, ENERGY_ABOVE_LIMIT, then the optional statistical detector
  → accepted or quarantined, audit row, envelope row (all in one commit).

EVision adaptations (each marked ``# EVision adaptation (An)`` below; full list in CYBERSECURITY_IMPLEMENTATION_LOG.md):
  A1 tenant-scoped rows in the separate evision_security database; the device's tenant comes from the registry.
  A2 the stored token is a SHA-256 digest, compared in constant time (Mohammed kept the token in a private config file).
  A3 HMAC secrets are read from the backend-only secrets file.
  A4 stream policies: fixed, Mall reset generation (``<base>-g<n>``) and security-lab runs (``<base>-r<n>``).
  A5 ``clock_policy = simulation`` devices skip FUTURE_MEASUREMENT only (a simulated clock may run ahead of the wall
     clock); every other time check still applies.
  A6 data origins ``external_replay`` and ``simulated`` (never LIVE).
  A7 statistical detection is ADVISORY by default: a flag accepts the value and opens a review event; ``enforce`` keeps
     Mohammed's quarantine behaviour (trust ≤ 40). Detector failure in enforce mode fails closed (his rule).
  A8 PostgreSQL transaction-scoped advisory lock per (tenant, device, stream) replaces SQLite ``BEGIN IMMEDIATE``.
  A9 every decision also records channel, severity, detection method, action taken and review status.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import math
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.security import config, registry
from app.security.evguard_v1 import core as evcore
from app.security.models import SecAccepted, SecAudit, SecDevice, SecEnvelope, SecQuarantine, SecState

UTC = timezone.utc
AUTH_FAILURES = {"UNKNOWN_DEVICE", "DEVICE_REVOKED", "AUTH_FAILED", "INTEGRITY_FAILED"}

# Which security check produced each reason code (shown in the Security Center).
CHECKS = {
    "UNKNOWN_DEVICE": ("Device registration", "HIGH"),
    "DEVICE_REVOKED": ("Device registration", "HIGH"),
    "AUTH_FAILED": ("Device API token (constant-time)", "HIGH"),
    "INTEGRITY_FAILED": ("HMAC-SHA256 packet integrity", "HIGH"),
    "SCHEMA_INVALID": ("Schema 1.0 validation", "MEDIUM"),
    "TIMESTAMP_INVALID": ("Timestamp validation", "MEDIUM"),
    "SOURCE_UNAUTHORIZED": ("Device / source authorization", "HIGH"),
    "MESSAGE_ID_REUSE": ("Replay protection (message identity)", "HIGH"),
    "STALE_SEQUENCE": ("Replay protection (sequence number)", "HIGH"),
    "STALE_SENT_AT": ("Timestamp validation (send freshness)", "MEDIUM"),
    "FUTURE_SENT_AT": ("Timestamp validation (send time in future)", "MEDIUM"),
    "FUTURE_MEASUREMENT": ("Timestamp validation (measurement after send)", "MEDIUM"),
    "SOURCE_TIME_NOT_INCREASING": ("Timestamp validation (source order)", "MEDIUM"),
    "SOURCE_INTERVAL_OVERLAP": ("Timestamp validation (hourly overlap)", "MEDIUM"),
    "NEGATIVE_ENERGY": ("Measurement sanity rule", "MEDIUM"),
    "ENERGY_ABOVE_LIMIT": ("Measurement sanity rule (physical / declared limit)", "MEDIUM"),
    "ANOMALY": ("Statistical detector", "LOW"),
    "DETECTOR_UNAVAILABLE": ("Statistical detector (fail-closed)", "MEDIUM"),
}
SEVERITY_ORDER = ["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"]


def describe(reasons: list[str]) -> tuple[str, str]:
    """(detection method, severity) for a list of reason codes."""
    if not reasons:
        return "All checks passed", "INFO"
    if all(r.startswith("DUPLICATE_") for r in reasons):
        return "Replay protection (exact retry suppressed)", "INFO"
    methods, sev = [], "INFO"
    for r in reasons:
        m, s = CHECKS.get(r, ("Security policy", "MEDIUM"))
        if m not in methods:
            methods.append(m)
        if SEVERITY_ORDER.index(s) > SEVERITY_ORDER.index(sev):
            sev = s
    return " · ".join(methods), sev


def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return (dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt).astimezone(UTC)


def lock_key(*parts: str) -> int:
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


class PgSecurityEngine:
    """Tenant-scoped port of Mohammed's engine. ``session_factory`` returns a SQLAlchemy Session on evision_security."""

    def __init__(self, session_factory: Callable[[], Session], *, detectors: Optional[Callable[..., Any]] = None,
                 stream_resolver: Optional[Callable[[SecDevice], set[str] | Callable[[str], bool]]] = None,
                 secrets_path=None, statistical_mode: Optional[str] = None):
        self.session_factory = session_factory
        self.detectors = detectors                 # callable(tenant, device_row, stream_id) -> detector | None
        self.stream_resolver = stream_resolver     # callable(device_row) -> predicate(stream_id) -> bool
        self.secrets_path = secrets_path
        self._mode = statistical_mode
        self.policy = {"freshness_seconds": config.FRESHNESS_SECONDS, "future_skew_seconds": config.FUTURE_SKEW_SECONDS,
                       "gate_receive_freshness_seconds": config.GATE_RECEIVE_FRESHNESS_SECONDS,
                       "version": config.POLICY_VERSION}

    @property
    def statistical_mode(self) -> str:
        return self._mode or config.statistical_mode()

    # ------------------------------------------------------------------ public API
    def ingest(self, packet: Any, signature: Any, api_token: Any, *, now=None, channel: str = "device_gateway",
               is_test: bool = False, demo_run_id: Optional[int] = None, expected_tenant: Optional[str] = None) -> dict[str, Any]:
        started = time.perf_counter()
        db = self.session_factory()
        try:
            result = self._ingest(db, packet, signature, api_token, now, channel, is_test, demo_run_id, expected_tenant)
        finally:
            db.close()
        result["processing_ms"] = round((time.perf_counter() - started) * 1000, 6)
        return result

    # ------------------------------------------------------------------ authentication (outside the lock, as in v1)
    def _authenticate(self, db: Session, packet, signature, api_token, expected_tenant):
        reasons: list[str] = []
        device = None
        encoded = None
        if type(packet) is dict and type(packet.get("device_id")) is str:
            q = select(SecDevice).where(SecDevice.device_id == packet["device_id"])
            if expected_tenant:
                q = q.where(SecDevice.tenant == expected_tenant)
            device = db.execute(q).scalars().first()
        if device is None:
            reasons.append("UNKNOWN_DEVICE")
        elif device.revoked:
            reasons.append("DEVICE_REVOKED")
        else:
            # EVision adaptation (A2): compare token digests in constant time; the raw token is never stored.
            token_ok = evcore.constant_equal(registry.token_digest(api_token), device.token_sha256)
            secret = registry.device_secret(device.device_id, self.secrets_path)       # EVision adaptation (A3)
            try:
                encoded = evcore.canonical_packet(packet)
                if len(encoded) > 16384:
                    raise ValueError("Packet too large")
                if secret is None:
                    raise ValueError("No registered secret")
                wanted = hmac.new(secret.encode("utf-8"), evcore.DOMAIN + encoded, hashlib.sha256).hexdigest()
                mac_ok = type(signature) is str and bool(re.fullmatch(r"[0-9a-f]{64}", signature))
                mac_ok = mac_ok and hmac.compare_digest(signature, wanted)
            except (ValueError, TypeError, OverflowError, RecursionError):
                mac_ok = False
            if not token_ok:
                reasons.append("AUTH_FAILED")
            if not mac_ok:
                reasons.append("INTEGRITY_FAILED")
            if token_ok and mac_ok:
                reasons.extend(evcore.SecurityEngine._schema_reasons(None, packet))   # Mohammed's schema 1.0 check
                if not reasons:
                    if packet["site_id"] != device.site_id or packet["source_dataset"] != device.source_dataset \
                            or not self._stream_allowed(device, packet["stream_id"]):
                        reasons.append("SOURCE_UNAUTHORIZED")
        return device, encoded, reasons

    @staticmethod
    def _claimed_site_owner(db: Session, packet) -> Optional[str]:
        """v20.2: an unregistered device that claims a site of exactly one workspace is logged in that workspace (the claim is
        unauthenticated and the event says so); otherwise the event stays UNKNOWN and is shown to no workspace."""
        site = packet.get("site_id") if isinstance(packet, dict) else None
        if not isinstance(site, str):
            return None
        owners = {t for (t,) in db.execute(select(SecDevice.tenant).where(SecDevice.site_id == site, SecDevice.revoked.is_(False)))}
        return owners.pop() if len(owners) == 1 else None

    def _stream_allowed(self, device: SecDevice, stream_id: str) -> bool:
        # EVision adaptation (A4): stream identity bound to the device's registered stream policy.
        if device.stream_policy == "fixed":
            return stream_id == device.stream_base
        if self.stream_resolver is not None:
            check = self.stream_resolver(device)
            return bool(check(stream_id)) if callable(check) else stream_id in check
        return False

    # ------------------------------------------------------------------ main decision
    def _ingest(self, db, packet, signature, api_token, now, channel, is_test, demo_run_id, expected_tenant):
        start = time.perf_counter()
        now = evcore.parse_time(now) if now is not None else datetime.now(UTC)
        device, encoded, reasons = self._authenticate(db, packet, signature, api_token, expected_tenant)
        tenant = device.tenant if device is not None else (expected_tenant or self._claimed_site_owner(db, packet) or "UNKNOWN")
        origin = device.data_origin if (device is not None and not ({"AUTH_FAILED", "INTEGRITY_FAILED"} & set(reasons))
                                        and "DEVICE_REVOKED" not in reasons) else None
        if reasons:
            res = self._record(db, tenant, packet, now, "quarantined", reasons, 0.0, None, origin, start, channel, is_test, demo_run_id)
            db.commit()
            return res
        identity, stream = packet["device_id"], packet["stream_id"]
        digest = hashlib.sha256(encoded).hexdigest()
        try:
            # EVision adaptation (A8): serialise all writers of this stream for the whole decision.
            db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": lock_key(tenant, identity, stream)})
            previous = db.get(SecEnvelope, (tenant, identity, stream, packet["message_id"]))
            if previous is not None:
                if hmac.compare_digest(previous.digest, digest):
                    res = self._record(db, tenant, packet, now, "duplicate", ["DUPLICATE_" + previous.disposition.upper()],
                                       previous.trust_score, previous.anomaly_score, previous.data_origin, start, channel,
                                       is_test, demo_run_id, previous.record_id)
                    db.commit()
                    return res
                res = self._record(db, tenant, packet, now, "quarantined", ["MESSAGE_ID_REUSE"], 0.0, None, origin, start,
                                   channel, is_test, demo_run_id)
                db.commit()
                return res
            state = db.get(SecState, (tenant, identity, stream))
            if state is not None and packet["sequence"] <= state.last_sequence:
                res = self._record(db, tenant, packet, now, "quarantined", ["STALE_SEQUENCE"], 0.0, None, origin, start,
                                   channel, is_test, demo_run_id)
                db.commit()
                return res
            # Reserve the sequence (Mohammed: a bad but authenticated measurement consumes its sequence).
            if state is None:
                db.add(SecState(tenant=tenant, device_id=identity, stream_id=stream, last_sequence=packet["sequence"]))
            else:
                state.last_sequence = packet["sequence"]
            sent = evcore.parse_time(packet["sent_at_utc"])
            source = evcore.parse_time(packet["measurement_timestamp_utc"])
            age = (now - sent).total_seconds()
            if age > self.policy["freshness_seconds"]:
                reasons.append("STALE_SENT_AT")
            if age < -self.policy["future_skew_seconds"]:
                reasons.append("FUTURE_SENT_AT")
            if source > sent and device.clock_policy != "simulation":          # EVision adaptation (A5)
                reasons.append("FUTURE_MEASUREMENT")
            last = db.execute(select(func.max(SecAccepted.source_time)).where(
                SecAccepted.tenant == tenant, SecAccepted.site_id == packet["site_id"], SecAccepted.stream_id == stream)).scalar()
            last = _utc(last)
            if last is not None and source <= last:
                reasons.append("SOURCE_TIME_NOT_INCREASING")
            elif last is not None and (source - last).total_seconds() < 3600 - 0.000001:
                reasons.append("SOURCE_INTERVAL_OVERLAP")
            if packet["energy_kwh"] < 0:
                reasons.append("NEGATIVE_ENERGY")
            if packet["energy_kwh"] > device.max_energy_kwh:
                reasons.append("ENERGY_ABOVE_LIMIT")
            score, trust, advisory = None, 100.0, []
            mode = self.statistical_mode
            detector = None
            if not reasons and mode != "off" and self.detectors is not None:
                try:
                    detector = self.detectors(db, tenant, device, stream)
                except Exception:   # noqa: BLE001 — treated like an unavailable detector below
                    detector = "unavailable"
            if not reasons and detector is not None:
                try:
                    if detector == "unavailable":
                        raise RuntimeError("detector unavailable")
                    assessment = detector.assess(copy.deepcopy(packet))
                    if type(assessment["is_anomaly"]) is not bool:
                        raise ValueError("Invalid anomaly flag")
                    score = float(assessment["score"])
                    threshold = float(assessment["threshold"])
                    detector_trust = float(assessment["trust_score"])
                    if not all(math.isfinite(x) for x in (score, threshold, detector_trust)):
                        raise ValueError("Nonfinite detector output")
                    if assessment["is_anomaly"]:
                        if mode == "enforce":
                            reasons.append("ANOMALY")
                            trust = max(0.0, min(40.0, detector_trust))
                        else:                                                # EVision adaptation (A7)
                            advisory.append({"code": "ANOMALY", "detector": assessment.get("detector", "unknown"),
                                             "score": score, "threshold": threshold, "detail": assessment.get("detail")})
                except Exception:   # noqa: BLE001
                    if mode == "enforce":
                        reasons.append("DETECTOR_UNAVAILABLE")
                        score, trust = None, 0.0
                    else:
                        # v20.2: an unscored value is NOT an anomaly flag; the record notes that it was not scored
                        detector = "unavailable"
            if reasons and reasons != ["ANOMALY"]:
                trust = 0.0
            status = "quarantined" if reasons else "accepted"
            res = self._record(db, tenant, packet, now, status, reasons, trust, score, device.data_origin, start, channel,
                               is_test, demo_run_id, advisory=advisory,
                               detector_version=(getattr(detector, "version", None) if detector not in (None, "unavailable") else
                                                 ("not scored (detector unavailable)" if detector == "unavailable" else None)))
            db.add(SecEnvelope(tenant=tenant, device_id=identity, stream_id=stream, message_id=packet["message_id"],
                               sequence=packet["sequence"], digest=digest, disposition=status, record_id=res["record_id"],
                               trust_score=trust, anomaly_score=score, data_origin=device.data_origin))
            db.commit()
            return res
        except IntegrityError:
            # A concurrent writer won the race (should not happen under the advisory lock); report it as a replay.
            db.rollback()
            res = self._record(db, tenant, packet, now, "quarantined", ["STALE_SEQUENCE"], 0.0, None, origin, start, channel,
                               is_test, demo_run_id)
            db.commit()
            return res

    # ------------------------------------------------------------------ persistence of one disposition
    def _record(self, db, tenant, packet, now, status, reasons, trust, score, origin, start, channel, is_test, demo_run_id,
                existing_record=None, advisory=None, detector_version=None):
        safe = evcore._safe_packet(packet)           # Mohammed's evidence whitelist (no unknown keys, no secrets)
        source_time = None
        try:
            if isinstance(safe.get("measurement_timestamp_utc"), str):
                source_time = evcore.parse_time(safe["measurement_timestamp_utc"])
        except (ValueError, OverflowError):
            source_time = None
        energy = safe.get("energy_kwh") if evcore.finite_number(safe.get("energy_kwh")) else None
        record_id = existing_record
        if status == "accepted":
            row = SecAccepted(tenant=tenant, packet_json=evcore.canonical_packet(packet).decode(), site_id=packet["site_id"],
                              stream_id=packet["stream_id"], device_id=packet["device_id"], source_time=source_time,
                              energy_kwh=float(packet["energy_kwh"]), received_at=now, trust_score=trust, anomaly_score=score,
                              data_origin=origin, advisory_flags=advisory or None,
                              detector_versions=({"statistical": detector_version, "mode": self.statistical_mode} if detector_version else None),
                              is_test=is_test, demo_run_id=demo_run_id)
            db.add(row)
            db.flush()
            record_id = "a:" + str(row.id)
        elif status == "quarantined":
            row = SecQuarantine(tenant=tenant, packet_json=json.dumps(safe, ensure_ascii=True), received_at=now, reasons=reasons,
                                trust_score=trust, anomaly_score=score, data_origin=origin, device_id=safe.get("device_id"),
                                stream_id=safe.get("stream_id"), site_id=safe.get("site_id"), source_time=source_time,
                                energy_kwh=energy, is_test=is_test, demo_run_id=demo_run_id,
                                review_status="TEST" if is_test else "OPEN")
            db.add(row)
            db.flush()
            record_id = "q:" + str(row.id)
        method, severity = describe(reasons)
        flagged = bool(advisory) and status == "accepted"
        if flagged:
            method = "Statistical detector (advisory — value accepted, review requested)"
            severity = "LOW"
        action = {"accepted": "Stored as accepted measurement" + (" · flagged for review" if flagged else ""),
                  "duplicate": "Exact retry acknowledged; nothing inserted again",
                  "quarantined": "Quarantined — excluded from forecasting and planning"}[status]
        requires_review = (status == "quarantined") or flagged
        review = ("TEST" if is_test else "OPEN") if requires_review else "NONE"
        summary = self._summary(status, reasons, safe, flagged)
        audit = SecAudit(tenant=tenant, at=now, channel=channel, event_type=("advisory_flag" if flagged else
                         "duplicate" if status == "duplicate" else "measurement_verdict"),
                         status=("flagged" if flagged else status), reasons=reasons + [a["code"] for a in (advisory or [])
                                                                                      if flagged],
                         severity=severity, detection_method=method, action_taken=action, requires_review=requires_review,
                         review_status=review, device_id=safe.get("device_id"), stream_id=safe.get("stream_id"),
                         message_id=safe.get("message_id"), record_id=record_id, site_id=safe.get("site_id"),
                         source_time=source_time, energy_kwh=energy, trust_score=float(trust), anomaly_score=score,
                         data_origin=origin, summary=summary,
                         details={"policy_version": self.policy["version"], "statistical_mode": self.statistical_mode,
                                  "advisory": advisory or [], "sequence": safe.get("sequence"),
                                  "auth_failure": bool(AUTH_FAILURES & set(reasons)),
                                  **({"attribution": "workspace inferred from the site the unregistered device claimed (unauthenticated)"}
                                     if "UNKNOWN_DEVICE" in reasons else {})},
                         is_test=is_test, demo_run_id=demo_run_id)
        db.add(audit)
        db.flush()
        return {"status": status, "verdict": ("ACCEPTED_FLAGGED" if flagged else status.upper()), "reason_codes": reasons,
                "advisory": advisory or [], "trust_score": float(trust), "anomaly_score": score, "data_origin": origin,
                "record_id": record_id, "audit_id": audit.id, "tenant": tenant, "detection_method": method, "severity": severity,
                "action_taken": action, "processing_ms": round((time.perf_counter() - start) * 1000, 6),
                "policy_version": self.policy["version"]}

    @staticmethod
    def _summary(status, reasons, safe, flagged):
        who = safe.get("device_id") or "unknown device"
        when = safe.get("measurement_timestamp_utc") or "unknown time"
        e = safe.get("energy_kwh")
        val = f"{e:g} kWh" if isinstance(e, (int, float)) and math.isfinite(e) else "an unreadable value"
        if status == "accepted":
            return f"{who}: {val} for {when} accepted" + (" and flagged by the advisory statistical detector" if flagged else "")
        if status == "duplicate":
            return f"{who}: exact retransmission of an earlier message — acknowledged, not stored twice"
        return f"{who}: {val} for {when} quarantined ({', '.join(reasons)})"

    # ------------------------------------------------------------------ Mohammed's gate, tenant-scoped
    def gate(self, tenant: str, site_id: str, stream_id: str, expected_latest=None, required_hours: int = 24) -> dict[str, Any]:
        if type(required_hours) is not int or not 1 <= required_hours <= 8760:
            raise ValueError("required_hours must be an integer from 1 to 8760")
        expected = evcore.parse_time(expected_latest) if expected_latest is not None else None
        db = self.session_factory()
        try:
            rows = db.execute(select(SecAccepted).where(SecAccepted.tenant == tenant, SecAccepted.site_id == site_id,
                                                        SecAccepted.stream_id == stream_id)
                              .order_by(SecAccepted.source_time.desc()).limit(required_hours)).scalars().all()
        finally:
            db.close()
        reasons = []
        contiguous = 0
        if rows:
            contiguous = 1
            for newer, older in zip(rows, rows[1:]):
                if abs((_utc(newer.source_time) - _utc(older.source_time)).total_seconds() - 3600) > 0.000001:
                    break
                contiguous += 1
            if expected is not None:
                if abs((_utc(rows[0].source_time) - expected).total_seconds()) > 0.000001:
                    reasons.append("LATEST_MEASUREMENT_MISSING")
            elif (datetime.now(UTC) - _utc(rows[0].received_at)).total_seconds() > self.policy["gate_receive_freshness_seconds"]:
                reasons.append("RECEIVE_NOT_FRESH")
        if contiguous < required_hours:
            reasons.append("INSUFFICIENT_CONTIGUOUS_HISTORY")
        return {"status": "ABSTAIN" if reasons else "ALLOW", "reason_codes": reasons, "accepted_hours": contiguous,
                "required_hours": required_hours, "trust_score": 0.0 if reasons else min(r.trust_score for r in rows),
                "freshness_basis": "source_watermark" if expected else "server_receive_time",
                "policy_version": self.policy["version"], "mode": config.gate_mode()}

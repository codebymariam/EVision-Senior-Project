"""evision_security tables (v20.1). Every row carries ``tenant``; every query in the API filters by it.

Mapping to Mohammed's SQLite schema (evguard_v1/store.py):
  state      -> sec_state       (+ tenant)
  envelopes  -> sec_envelopes   (+ tenant)
  accepted   -> sec_accepted    (+ tenant, device_id, typed source_time / energy, advisory flags, is_test, demo_run_id)
  quarantine -> sec_quarantine  (+ tenant, device/stream/source time when parseable, review status)
  audit      -> sec_audit       (+ tenant, channel, event type, severity, detection method, review status; it is also
                                 EVision's runtime security log for the other ingestion paths)
New: sec_devices (registry metadata, token digests only), sec_forecast_inputs (forecast-input provenance),
sec_detector_models (JSON parameters, no pickles), sec_detector_state (CUSUM state), sec_demo_runs.
No table stores a password, HMAC secret, device token, user token or signature.
"""

from __future__ import annotations

from sqlalchemy import (JSON, BigInteger, Boolean, Column, DateTime, Float, Integer, String, Text, UniqueConstraint,
                        Index, func)
from sqlalchemy.orm import declarative_base

SecurityBase = declarative_base()


class SecDevice(SecurityBase):
    __tablename__ = "sec_devices"
    tenant = Column(String(32), primary_key=True)
    device_id = Column(String(128), primary_key=True)
    site_id = Column(String(128), nullable=False)
    source_dataset = Column(String(128), nullable=False)
    stream_base = Column(String(128), nullable=False)
    stream_policy = Column(String(32), nullable=False, default="fixed")      # fixed | mall_generation | lab_run
    data_origin = Column(String(32), nullable=False)                         # external_replay | simulated
    clock_policy = Column(String(32), nullable=False, default="wall")        # wall | simulation
    max_energy_kwh = Column(Float, nullable=False)
    max_energy_basis = Column(Text)
    token_sha256 = Column(String(64), nullable=False)
    purpose = Column(String(32), nullable=False)                             # production_simulated | security_lab
    revoked = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    note = Column(Text)


class SecState(SecurityBase):
    __tablename__ = "sec_state"
    tenant = Column(String(32), primary_key=True)
    device_id = Column(String(128), primary_key=True)
    stream_id = Column(String(160), primary_key=True)
    last_sequence = Column(BigInteger, nullable=False)


class SecEnvelope(SecurityBase):
    __tablename__ = "sec_envelopes"
    tenant = Column(String(32), primary_key=True)
    device_id = Column(String(128), primary_key=True)
    stream_id = Column(String(160), primary_key=True)
    message_id = Column(String(160), primary_key=True)
    sequence = Column(BigInteger, nullable=False)
    digest = Column(String(64), nullable=False)
    disposition = Column(String(16), nullable=False)
    record_id = Column(String(40), nullable=False)
    trust_score = Column(Float, nullable=False)
    anomaly_score = Column(Float)
    data_origin = Column(String(32))
    __table_args__ = (UniqueConstraint("tenant", "device_id", "stream_id", "sequence", name="uq_sec_env_sequence"),)


class SecAccepted(SecurityBase):
    __tablename__ = "sec_accepted"
    id = Column(Integer, primary_key=True)
    tenant = Column(String(32), nullable=False)
    packet_json = Column(Text, nullable=False)
    site_id = Column(String(128), nullable=False)
    stream_id = Column(String(160), nullable=False)
    device_id = Column(String(128), nullable=False)
    source_time = Column(DateTime(timezone=True), nullable=False)
    energy_kwh = Column(Float, nullable=False)
    received_at = Column(DateTime(timezone=True), nullable=False)
    trust_score = Column(Float, nullable=False)
    anomaly_score = Column(Float)
    data_origin = Column(String(32), nullable=False)
    advisory_flags = Column(JSON)            # statistical flags in ADVISORY mode (value accepted, review requested)
    detector_versions = Column(JSON)
    is_test = Column(Boolean, nullable=False, default=False)
    demo_run_id = Column(Integer)
    legacy_tenant = Column(String(32))       # v20.2: set when a record was reclassified (auditable, see sec_migrations)
    __table_args__ = (UniqueConstraint("tenant", "site_id", "stream_id", "source_time", name="uq_sec_acc_time"),
                      Index("ix_sec_acc_timeline", "tenant", "site_id", "stream_id", "source_time"))


class SecQuarantine(SecurityBase):
    __tablename__ = "sec_quarantine"
    id = Column(Integer, primary_key=True)
    tenant = Column(String(32), nullable=False)
    packet_json = Column(Text, nullable=False)       # whitelisted evidence fields only (Mohammed's _safe_packet)
    received_at = Column(DateTime(timezone=True), nullable=False)
    reasons = Column(JSON, nullable=False)
    trust_score = Column(Float, nullable=False)
    anomaly_score = Column(Float)
    data_origin = Column(String(32))
    device_id = Column(String(160))
    stream_id = Column(String(160))
    site_id = Column(String(160))
    source_time = Column(DateTime(timezone=True))
    energy_kwh = Column(Float)
    is_test = Column(Boolean, nullable=False, default=False)
    demo_run_id = Column(Integer)
    review_status = Column(String(16), nullable=False, default="OPEN")    # OPEN | REVIEWED | RESOLVED | TEST
    review_note = Column(Text)
    reviewed_by = Column(String(160))
    reviewed_at = Column(DateTime(timezone=True))
    legacy_tenant = Column(String(32))
    __table_args__ = (Index("ix_sec_q_tenant", "tenant", "id"),)


class SecAudit(SecurityBase):
    """Runtime security log: one row per security-relevant decision or action."""
    __tablename__ = "sec_audit"
    id = Column(Integer, primary_key=True)
    tenant = Column(String(32), nullable=False)
    at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    channel = Column(String(32), nullable=False)       # device_gateway | mall_ingest | legacy_measurements | site_simulator | auth | forecast_integrity | demo | review | system
    event_type = Column(String(40), nullable=False)    # measurement_verdict | duplicate | advisory_flag | login_failure | forecast_input_recorded | ...
    status = Column(String(16), nullable=False)        # accepted | duplicate | quarantined | flagged | failed | passed | info
    reasons = Column(JSON, nullable=False, default=list)
    severity = Column(String(10), nullable=False, default="INFO")    # INFO | LOW | MEDIUM | HIGH | CRITICAL
    detection_method = Column(String(80))
    action_taken = Column(String(120))
    requires_review = Column(Boolean, nullable=False, default=False)
    review_status = Column(String(16), nullable=False, default="NONE")  # NONE | OPEN | REVIEWED | RESOLVED | TEST
    device_id = Column(String(160))
    stream_id = Column(String(160))
    message_id = Column(String(160))
    record_id = Column(String(40))
    site_id = Column(String(160))
    source_time = Column(DateTime(timezone=True))
    energy_kwh = Column(Float)
    trust_score = Column(Float)
    anomaly_score = Column(Float)
    data_origin = Column(String(32))
    summary = Column(Text)
    details = Column(JSON)
    is_test = Column(Boolean, nullable=False, default=False)
    demo_run_id = Column(Integer)
    legacy_tenant = Column(String(32))
    __table_args__ = (Index("ix_sec_audit_tenant", "tenant", "id"), Index("ix_sec_audit_review", "tenant", "requires_review", "review_status"))


class SecForecastInput(SecurityBase):
    __tablename__ = "sec_forecast_inputs"
    id = Column(Integer, primary_key=True)
    tenant = Column(String(32), nullable=False)
    target = Column(String(64), nullable=False)
    origin = Column(DateTime(timezone=True), nullable=False)
    model_run_id = Column(String(80))
    window_hours = Column(Integer, nullable=False)
    window_start = Column(DateTime(timezone=True), nullable=False)
    hours_present = Column(Integer, nullable=False)
    hours_signed = Column(Integer, nullable=False)
    hours_unsigned = Column(Integer, nullable=False)
    hours_missing = Column(Integer, nullable=False)
    hours_quarantined = Column(Integer, nullable=False)
    hours_flagged = Column(Integer, nullable=False, default=0)
    series_sha256 = Column(String(64), nullable=False)
    accepted_record_ids = Column(JSON)
    quarantined_record_ids = Column(JSON)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    verified_at = Column(DateTime(timezone=True))
    verification_status = Column(String(16))
    legacy_tenant = Column(String(32))
    __table_args__ = (UniqueConstraint("tenant", "target", "origin", "model_run_id", name="uq_sec_fi"),)


class SecDetectorModel(SecurityBase):
    __tablename__ = "sec_detector_models"
    id = Column(Integer, primary_key=True)
    tenant = Column(String(32), nullable=False)
    stream_key = Column(String(200), nullable=False)
    detector = Column(String(40), nullable=False)
    version = Column(String(40), nullable=False)
    params = Column(JSON, nullable=False)
    fitted_at = Column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("tenant", "stream_key", "detector", name="uq_sec_det_model"),)


class SecDetectorState(SecurityBase):
    __tablename__ = "sec_detector_state"
    tenant = Column(String(32), primary_key=True)
    stream_key = Column(String(200), primary_key=True)
    detector = Column(String(40), primary_key=True)
    state = Column(JSON, nullable=False)


class SecDemoRun(SecurityBase):
    __tablename__ = "sec_demo_runs"
    id = Column(Integer, primary_key=True)
    tenant = Column(String(32), nullable=False)
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    finished_at = Column(DateTime(timezone=True))
    status = Column(String(16), nullable=False, default="RUNNING")
    requested_by = Column(String(160))
    steps = Column(JSON)
    summary = Column(JSON)
    lab = Column(String(32))                  # v20.2: ACN_RESEARCH (External Research) | MALL_SYNTHETIC (Mall)
    legacy_tenant = Column(String(32))


class SecMigration(SecurityBase):
    """v20.2: auditable record of every data migration / reclassification applied to evision_security."""
    __tablename__ = "sec_migrations"
    name = Column(String(80), primary_key=True)
    applied_at = Column(DateTime(timezone=True), server_default=func.now())
    details = Column(JSON)

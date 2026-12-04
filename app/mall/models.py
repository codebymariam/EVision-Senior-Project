"""Mall Use Case (Simulated) tables — created ONLY in the separate evision_mall database (own metadata)."""

from __future__ import annotations

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import declarative_base

MallBase = declarative_base()


class MallSettingsDB(MallBase):
    __tablename__ = "mall_settings"
    id = Column(Integer, primary_key=True)
    version = Column(Integer, nullable=False, unique=True)
    values = Column(JSON, nullable=False)
    created_by = Column(String(160))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MallControlDB(MallBase):
    __tablename__ = "mall_control"
    id = Column(Integer, primary_key=True)
    status = Column(String(20), nullable=False, default="PLAYING")
    seconds_per_hour = Column(Float, nullable=False, default=3.0)
    pending_steps = Column(Integer, nullable=False, default=0)
    reset_generation = Column(Integer, nullable=False, default=0)
    last_reset_at = Column(DateTime(timezone=True))
    last_reset_removed = Column(JSON)
    updated_by = Column(String(160))
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MallServiceStateDB(MallBase):
    __tablename__ = "mall_service_state"
    id = Column(Integer, primary_key=True)
    status = Column(String(20), nullable=False, default="NOT_STARTED")
    last_error = Column(Text)
    last_success_at = Column(DateTime(timezone=True))
    latest_hour = Column(DateTime(timezone=True))
    engine_version = Column(String(60))
    models = Column(JSON)                     # target -> {run_id, trained_at, training_origin}
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MallEngineCheckpointDB(MallBase):
    __tablename__ = "mall_engine_checkpoints"
    kind = Column(String(20), primary_key=True)        # LATEST | BOOTSTRAP_END
    hour_end = Column(DateTime(timezone=True), nullable=False)
    state = Column(Text, nullable=False)
    params = Column(JSON)
    engine_version = Column(String(60))
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MallHourDB(MallBase):
    """One accepted completed hour (site-level telemetry of the simulated charging-management system)."""
    __tablename__ = "mall_hours"
    hour_end = Column(DateTime(timezone=True), primary_key=True)
    received_at = Column(DateTime(timezone=True), server_default=func.now())
    is_bootstrap = Column(Boolean, nullable=False, default=False)
    peak_kw = Column(Float)
    limit_kw = Column(Float)
    limit_binding_minutes = Column(Float)
    curtailed_kwh = Column(Float)
    max_charging_sessions = Column(Integer)
    max_connected_sessions = Column(Integer)
    max_queue = Column(Integer)
    arrivals = Column(Integer)
    reported_chargers = Column(Integer)
    missing_chargers = Column(JSON)
    engine_version = Column(String(60))
    data_kind = Column(String(20), nullable=False, default="SIMULATED")


class MallMeterReadingDB(MallBase):
    __tablename__ = "mall_meter_readings"
    id = Column(Integer, primary_key=True)
    charger_id = Column(String(20), nullable=False, index=True)
    hour_end = Column(DateTime(timezone=True), nullable=False, index=True)
    energy_kwh = Column(Float, nullable=False)
    peak_kw = Column(Float)
    is_bootstrap = Column(Boolean, nullable=False, default=False)
    received_at = Column(DateTime(timezone=True), server_default=func.now())
    data_kind = Column(String(20), nullable=False, default="SIMULATED")
    __table_args__ = (UniqueConstraint("charger_id", "hour_end", name="uq_mall_meter_hour"),)


class MallSessionDB(MallBase):
    __tablename__ = "mall_sessions"
    session_id = Column(String(40), primary_key=True)
    charger_id = Column(String(20), nullable=False, index=True)
    connector_id = Column(String(30), nullable=False)
    charger_kind = Column(String(4), nullable=False)
    wanted_kind = Column(String(4))
    arrival_at = Column(DateTime(timezone=True), nullable=False, index=True)
    connected_at = Column(DateTime(timezone=True), nullable=False)
    charge_start_at = Column(DateTime(timezone=True))
    charge_end_at = Column(DateTime(timezone=True))
    departure_at = Column(DateTime(timezone=True), index=True)
    energy_kwh = Column(Float, nullable=False)
    requested_kwh = Column(Float)
    charging_minutes = Column(Float)
    connected_minutes = Column(Float)
    idle_minutes = Column(Float)
    queue_wait_minutes = Column(Float)
    avg_power_kw = Column(Float)
    peak_power_kw = Column(Float)
    max_feasible_kw = Column(Float)
    vehicle_limit_kw = Column(Float)
    status = Column(String(20), nullable=False, index=True)       # ACTIVE | COMPLETED | ENDED_BY_DRIVER | INTERRUPTED
    interruption_reason = Column(Text)
    hourly_kwh = Column(JSON)
    customer_price_aed_per_kwh = Column(Float)
    purchase_tariff_aed_per_kwh = Column(Float)
    session_fee_aed = Column(Float)
    billed_aed = Column(Float)
    purchase_cost_aed = Column(Float)
    settings_version = Column(Integer)
    is_bootstrap = Column(Boolean, nullable=False, default=False)
    first_seen_at = Column(DateTime(timezone=True), server_default=func.now())
    final_at = Column(DateTime(timezone=True))
    data_kind = Column(String(20), nullable=False, default="SIMULATED")


class MallUnservedDB(MallBase):
    __tablename__ = "mall_unserved"
    event_id = Column(String(40), primary_key=True)
    arrival_at = Column(DateTime(timezone=True), nullable=False, index=True)
    left_at = Column(DateTime(timezone=True))
    wanted_kind = Column(String(4))
    requested_kwh = Column(Float)
    waited_minutes = Column(Float)
    reason = Column(String(40))
    is_bootstrap = Column(Boolean, nullable=False, default=False)
    data_kind = Column(String(20), nullable=False, default="SIMULATED")


class MallStatusEventDB(MallBase):
    __tablename__ = "mall_status_events"
    id = Column(Integer, primary_key=True)
    charger_id = Column(String(20), nullable=False, index=True)
    status = Column(String(20), nullable=False)                  # OFFLINE | UNAVAILABLE
    start_at = Column(DateTime(timezone=True), nullable=False)
    end_at = Column(DateTime(timezone=True))
    reason = Column(Text)
    is_bootstrap = Column(Boolean, nullable=False, default=False)
    __table_args__ = (UniqueConstraint("charger_id", "start_at", "status", name="uq_mall_status_event"),)


class MallForecastDB(MallBase):
    """Immutable forecast rows (one per target, origin and horizon). Column names follow the v19.2 virtual-site rows."""
    __tablename__ = "mall_forecasts"
    id = Column(Integer, primary_key=True)
    target = Column(String(20), nullable=False, index=True)       # SITE | MALL-01 … MALL-06
    origin = Column(DateTime(timezone=True), nullable=False, index=True)
    issued_at = Column(DateTime(timezone=True), nullable=False)
    target_hour_end = Column(DateTime(timezone=True), nullable=False, index=True)
    horizon_hours = Column(Integer, nullable=False)
    p10_kwh = Column(Float, nullable=False)
    p50_kwh = Column(Float, nullable=False)
    p90_kwh = Column(Float, nullable=False)
    interval80_lower_kwh = Column(Float, nullable=False)
    interval80_upper_kwh = Column(Float, nullable=False)
    model_name = Column(String(160), nullable=False)
    model_version = Column(String(100), nullable=False)
    model_run_id = Column(String(100), nullable=False)
    calibration_method = Column(Text)
    training_origin = Column(DateTime(timezone=True))
    fitted_at = Column(DateTime(timezone=True))
    training_rows = Column(Integer)
    calibration_rows = Column(Integer)
    data_kind = Column(String(20), nullable=False, default="SIMULATED")
    __table_args__ = (UniqueConstraint("target", "origin", "horizon_hours", name="uq_mall_forecast"),)


class MallQuarantineDB(MallBase):
    __tablename__ = "mall_quarantine"
    id = Column(Integer, primary_key=True)
    received_at = Column(DateTime(timezone=True), server_default=func.now())
    kind = Column(String(30), nullable=False)          # HOUR | READING | SESSION
    ref = Column(String(120))
    reasons = Column(JSON, nullable=False)
    payload = Column(JSON)
    is_test = Column(Boolean, nullable=False, default=False)

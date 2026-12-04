from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from app.database import Base


class MeasurementDB(Base):
    __tablename__ = "measurements"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(100), nullable=False)
    site_id = Column(String(100), nullable=False)
    timestamp = Column(DateTime(timezone=True), nullable=False)
    sequence_id = Column(Integer, nullable=False)

    energy_kwh = Column(Float)
    power_kw = Column(Float)
    voltage_v = Column(Float)
    current_a = Column(Float)

    session_id = Column(String(100))

    received_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )


class QuarantinedMeasurementDB(Base):
    __tablename__ = "quarantined_measurements"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(100))
    site_id = Column(String(100))
    timestamp = Column(DateTime(timezone=True))
    sequence_id = Column(Integer)

    energy_kwh = Column(Float)
    power_kw = Column(Float)
    voltage_v = Column(Float)
    current_a = Column(Float)

    session_id = Column(String(100))
    reason = Column(String(255))
    trust_score = Column(Float)

    received_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )


class SecurityAlertDB(Base):
    __tablename__ = "security_alerts"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(100))
    site_id = Column(String(100))

    timestamp = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    alert_type = Column(String(100))
    severity = Column(String(20))
    description = Column(String(255))
    status = Column(String(30), default="OPEN")


class ForecastDB(Base):
    __tablename__ = "forecasts"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(String(100), nullable=False)

    generated_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    forecast_time = Column(DateTime(timezone=True), nullable=False)
    horizon_hours = Column(Integer, nullable=False)

    p10 = Column(Float, nullable=False)
    p50 = Column(Float, nullable=False)
    p90 = Column(Float, nullable=False)

    model_name = Column(String(100))
    transfer_decision = Column(String(20), nullable=False)


class OptimizationResultDB(Base):
    __tablename__ = "optimization_results"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(String(100), nullable=False)
    forecast_id = Column(Integer, ForeignKey("forecasts.id"), nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    current_chargers = Column(Integer, nullable=False)
    recommended_chargers = Column(Integer, nullable=False)
    added_chargers = Column(Integer, nullable=False)

    capacity_kwh_per_charger = Column(Float, nullable=False)
    charger_cost_aed = Column(Float, nullable=False)

    expected_cost_aed = Column(Float, nullable=False)
    expected_unserved_kwh = Column(Float, nullable=False)
    overload_probability = Column(Float, nullable=False)
    cvar_aed = Column(Float, nullable=False)

    uncertainty_ratio = Column(Float, nullable=False)
    infrastructure_decision = Column(String(20), nullable=False)
    reason = Column(String(500), nullable=False)


class DecisionProvenanceDB(Base):
    __tablename__ = "decision_provenance"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(String(100), nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    forecast_id = Column(Integer, ForeignKey("forecasts.id"), nullable=False)
    optimization_id = Column(
        Integer,
        ForeignKey("optimization_results.id"),
        nullable=False
    )

    measurement_count = Column(Integer, nullable=False)
    data_trust_score = Column(Float)

    p10 = Column(Float, nullable=False)
    p50 = Column(Float, nullable=False)
    p90 = Column(Float, nullable=False)

    model_name = Column(String(100))
    transfer_decision = Column(String(20), nullable=False)

    current_chargers = Column(Integer, nullable=False)
    recommended_chargers = Column(Integer, nullable=False)

    expected_cost_aed = Column(Float, nullable=False)
    expected_unserved_kwh = Column(Float, nullable=False)
    overload_probability = Column(Float, nullable=False)
    cvar_aed = Column(Float, nullable=False)

    final_decision = Column(String(20), nullable=False)
    reason = Column(String(500), nullable=False)


class MeasurementEvidenceDB(Base):
    """Ingestion provenance and point-in-time emissions for every reading."""

    __tablename__ = "measurement_evidence"
    __table_args__ = (
        UniqueConstraint("measurement_id", name="uq_evidence_measurement"),
        UniqueConstraint("quarantine_id", name="uq_evidence_quarantine"),
    )

    id = Column(Integer, primary_key=True, index=True)
    measurement_id = Column(Integer, ForeignKey("measurements.id"))
    quarantine_id = Column(Integer, ForeignKey("quarantined_measurements.id"))
    site_id = Column(String(100), nullable=False, index=True)
    timestamp = Column(DateTime(timezone=True), nullable=False, index=True)
    data_mode = Column(String(30), nullable=False)
    data_source = Column(String(255), nullable=False)
    energy_kind = Column(String(20), nullable=False)
    energy_delta_kwh = Column(Float, nullable=False, default=0.0)
    energy_note = Column(String(255))
    grid_profile_id = Column(Integer, ForeignKey("energy_mix_profiles.id"))
    emission_factor_kgco2e_per_kwh = Column(Float)
    co2e_kg = Column(Float)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ForecastEvidenceDB(Base):
    """Model/source/explanation metadata attached to a stored forecast."""

    __tablename__ = "forecast_evidence"

    id = Column(Integer, primary_key=True, index=True)
    forecast_id = Column(Integer, ForeignKey("forecasts.id"), nullable=False, unique=True)
    model_version = Column(String(100), nullable=False, default="unspecified")
    data_mode = Column(String(30), nullable=False, default="SIMULATED")
    data_source = Column(String(255), nullable=False, default="Unspecified source")
    is_realtime = Column(Boolean, nullable=False, default=False)
    source_measurement_id = Column(Integer, ForeignKey("measurements.id"))
    explanation_method = Column(String(100))
    explanations = Column(JSON)
    explanation_text = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ForecastDecisionExplanationDB(Base):
    """Optional upstream explanation for TRANSFER / LOCAL / ABSTAIN."""

    __tablename__ = "forecast_decision_explanations"

    id = Column(Integer, primary_key=True, index=True)
    forecast_id = Column(Integer, ForeignKey("forecasts.id"), nullable=False, unique=True)
    method = Column(String(100), nullable=False)
    decision = Column(String(20), nullable=False)
    summary = Column(Text, nullable=False)
    confidence = Column(Float)
    expected_planning_gain_aed = Column(Float)
    factors = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class EnergyMixProfileDB(Base):
    """Versioned site grid mix. Historical measurement evidence keeps its factor."""

    __tablename__ = "energy_mix_profiles"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(String(100), nullable=False, index=True)
    profile_name = Column(String(150), nullable=False)
    version = Column(Integer, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    is_demo = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class EnergyMixSourceDB(Base):
    __tablename__ = "energy_mix_sources"

    id = Column(Integer, primary_key=True, index=True)
    profile_id = Column(Integer, ForeignKey("energy_mix_profiles.id"), nullable=False, index=True)
    source_name = Column(String(120), nullable=False)
    share_percent = Column(Float, nullable=False)
    emission_factor_kgco2e_per_kwh = Column(Float, nullable=False)


class EmissionScenarioDB(Base):
    __tablename__ = "emission_scenarios"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(String(100), nullable=False, index=True)
    forecast_id = Column(Integer, ForeignKey("forecasts.id"))
    profile_id = Column(Integer, ForeignKey("energy_mix_profiles.id"), nullable=False)
    scenario_name = Column(String(150), nullable=False)
    scenario_basis = Column(String(255), nullable=False)
    energy_kwh = Column(Float, nullable=False)
    baseline_factor_kgco2e_per_kwh = Column(Float, nullable=False)
    scenario_factor_kgco2e_per_kwh = Column(Float, nullable=False)
    baseline_co2e_kg = Column(Float, nullable=False)
    scenario_co2e_kg = Column(Float, nullable=False)
    avoided_co2e_kg = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SecurityEventDB(Base):
    """Deduplicates repeated alerts for the same quarantined input event."""

    __tablename__ = "security_events"

    id = Column(Integer, primary_key=True, index=True)
    event_key = Column(String(64), nullable=False, unique=True, index=True)
    alert_id = Column(Integer, ForeignKey("security_alerts.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class OptimizationEvidenceDB(Base):
    """Persist planning assumptions alongside each risk-aware result."""

    __tablename__ = "optimization_evidence"

    id = Column(Integer, primary_key=True, index=True)
    optimization_id = Column(Integer, ForeignKey("optimization_results.id"), nullable=False, unique=True)
    method = Column(String(30), nullable=False)
    risk_alpha = Column(Float, nullable=False)
    risk_weight = Column(Float, nullable=False)
    scenario_probabilities = Column(JSON)
    assumptions = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Team1SimulatorHourDB(Base):
    """Completed simulated energy hours, separate from KU logger telemetry."""

    __tablename__ = "team1_simulator_hours"
    __table_args__ = (
        UniqueConstraint(
            "site_id", "source_id", "timestamp_hour",
            name="uq_team1_simulator_hour",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(String(100), nullable=False, index=True)
    source_id = Column(String(100), nullable=False, index=True)
    timestamp_hour = Column(DateTime(timezone=True), nullable=False, index=True)
    timestamp_iso = Column(String(48), nullable=False)
    energy_kwh = Column(Float, nullable=False)
    drift_offset = Column(Float)
    data_mode = Column(String(30), nullable=False, default="SIMULATED")
    data_kind = Column(String(80), nullable=False)
    data_source = Column(String(255), nullable=False)
    is_bootstrap = Column(Boolean, nullable=False, default=False)
    received_at = Column(DateTime(timezone=True), server_default=func.now())


class Team1SimulatorForecastDB(Base):
    """Team 1 simulated hourly forecasts and their calibrated interval evidence."""

    __tablename__ = "team1_simulator_forecasts"
    __table_args__ = (
        UniqueConstraint(
            "site_id", "source_id", "origin", "horizon_hours",
            name="uq_team1_simulator_forecast_origin_horizon",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(String(100), nullable=False, index=True)
    source_id = Column(String(100), nullable=False, index=True)
    origin = Column(DateTime(timezone=True), nullable=False, index=True)
    origin_iso = Column(String(48), nullable=False)
    issued_at = Column(DateTime(timezone=True), nullable=False)
    issued_at_iso = Column(String(48), nullable=False)
    target_hour_end = Column(DateTime(timezone=True), nullable=False, index=True)
    target_hour_end_iso = Column(String(48), nullable=False)
    horizon_hours = Column(Integer, nullable=False)
    p10_kwh = Column(Float, nullable=False)
    p50_kwh = Column(Float, nullable=False)
    p90_kwh = Column(Float, nullable=False)
    interval80_lower_kwh = Column(Float, nullable=False)
    interval80_upper_kwh = Column(Float, nullable=False)
    emissions_factor_kg_per_kwh = Column(Float, nullable=False)
    emissions_factor_year = Column(Integer, nullable=False)
    model_name = Column(String(160), nullable=False)
    model_version = Column(String(100), nullable=False)
    model_run_id = Column(String(100), nullable=False, index=True)
    calibration_method = Column(Text, nullable=False)
    training_origin = Column(DateTime(timezone=True), nullable=False)
    training_origin_iso = Column(String(48), nullable=False)
    fitted_at = Column(DateTime(timezone=True), nullable=False)
    fitted_at_iso = Column(String(48), nullable=False)
    training_rows = Column(Integer, nullable=False)
    calibration_rows = Column(Integer, nullable=False)
    last_fit_target_iso = Column(String(48), nullable=False)
    last_calibration_target_iso = Column(String(48), nullable=False)
    data_mode = Column(String(30), nullable=False, default="SIMULATED")
    data_kind = Column(String(80), nullable=False)
    data_source = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Team1SimulatorStateDB(Base):
    """Restart/freshness status for the separate Team 1 simulator worker."""

    __tablename__ = "team1_simulator_state"
    __table_args__ = (
        UniqueConstraint("site_id", "source_id", name="uq_team1_simulator_state"),
    )

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(String(100), nullable=False, index=True)
    source_id = Column(String(100), nullable=False, index=True)
    service_status = Column(String(20), nullable=False, default="NOT_STARTED")
    last_error = Column(Text)
    last_successful_update_at = Column(DateTime(timezone=True))
    last_successful_update_iso = Column(String(48))
    latest_origin = Column(DateTime(timezone=True))
    latest_origin_iso = Column(String(48))
    model_name = Column(String(160))
    model_version = Column(String(100))
    model_run_id = Column(String(100))
    last_trained_at = Column(DateTime(timezone=True))
    last_trained_at_iso = Column(String(48))
    tick_seconds = Column(Integer, nullable=False, default=60)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

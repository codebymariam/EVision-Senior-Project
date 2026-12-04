"""External Research (evision_othercompany) tables.

These tables use a SEPARATE SQLAlchemy metadata (``ResearchBase``) so they are
created only on the External Research database. The protected KU database
(evision_ku) never receives these tables, and nothing in this module writes to
KU.

Hierarchy (documented in TEAM1_INTEGRATION_GUIDE.md):

    Tenant (External Research / OTHERCOMPANY)
      -> Dataset (ACN, URBANEV, SIMULATOR)
        -> Site / Zone (Caltech_2 reconstruction, UrbanEV_zone_111, ...)
          -> Evidence mode (REPLAYED EXTERNAL, HISTORICAL SOURCE CLOCK, SIMULATED)
            -> Forecast -> Infrastructure scenario -> Team 2 decision run

Team 1 imported rows are append-only evidence. A re-import with an identical
row checksum is skipped; a row with the same key but a different checksum is
REJECTED (never silently overwritten).
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import declarative_base


ResearchBase = declarative_base()


class ResearchImportRunDB(ResearchBase):
    __tablename__ = "research_import_runs"

    id = Column(Integer, primary_key=True)
    import_run_id = Column(String(64), nullable=False, unique=True, index=True)
    started_at = Column(DateTime(timezone=True), nullable=False)
    finished_at = Column(DateTime(timezone=True))
    status = Column(String(30), nullable=False)  # RUNNING / COMPLETED / COMPLETED_WITH_REJECTIONS / FAILED
    package_root = Column(Text, nullable=False)
    importer_version = Column(String(40), nullable=False)
    file_checksums = Column(JSON, nullable=False, default=dict)
    checksum_verification = Column(JSON, nullable=False, default=dict)
    counts = Column(JSON, nullable=False, default=dict)
    documented_counts = Column(JSON, nullable=False, default=dict)
    discrepancies = Column(JSON, nullable=False, default=list)
    errors = Column(JSON, nullable=False, default=list)


class ResearchDatasetDB(ResearchBase):
    """Dataset registry. A dataset is NOT a tenant/customer organization."""

    __tablename__ = "research_datasets"

    id = Column(Integer, primary_key=True)
    dataset_id = Column(String(40), nullable=False, unique=True)
    display_name = Column(String(120), nullable=False)
    stream_type = Column(String(60), nullable=False)
    data_mode = Column(String(60), nullable=False)
    description = Column(Text, nullable=False)
    integration_status = Column(String(80), nullable=False)
    import_run_id = Column(String(64))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AcnForecastDB(ResearchBase):
    __tablename__ = "research_acn_forecasts"
    __table_args__ = (UniqueConstraint("record_id", name="uq_acn_forecast_record"),)

    id = Column(Integer, primary_key=True)
    record_id = Column(String(120), nullable=False, index=True)
    passport_id = Column(String(60), nullable=False)
    reconstruction = Column(String(60), nullable=False, index=True)  # source field "dataset"
    site = Column(String(60), nullable=False, index=True)
    source_mode = Column(String(60), nullable=False)
    issued_at = Column(DateTime(timezone=True), nullable=False, index=True)
    issued_at_text = Column(String(40), nullable=False)
    target_start = Column(DateTime(timezone=True), nullable=False)
    target_start_text = Column(String(40), nullable=False)
    target_end = Column(DateTime(timezone=True), nullable=False, index=True)
    target_end_text = Column(String(40), nullable=False)
    source_timezone = Column(String(60), nullable=False)
    horizon_hours = Column(Integer, nullable=False, index=True)
    target_kind = Column(String(40), nullable=False)
    energy_unit = Column(String(10), nullable=False)
    p10 = Column(Float, nullable=False)
    p50 = Column(Float, nullable=False)
    p90 = Column(Float, nullable=False)
    interval80_lower = Column(Float, nullable=False)
    interval80_upper = Column(Float, nullable=False)
    transfer_action = Column(String(20))  # null in source: UNAVAILABLE, not ABSTAIN
    monitor_invest_action = Column(String(20))
    decision_status = Column(Text)
    emissions_p50_kg = Column(Float)
    emissions_lower80_kg = Column(Float)
    emissions_upper80_kg = Column(Float)
    emissions_factor_kg_per_kwh = Column(Float)
    emissions_factor_year = Column(Integer)
    emissions_factor_scope = Column(Text)
    source_filename = Column(String(200), nullable=False)
    source_line = Column(Integer, nullable=False)
    row_checksum = Column(String(64), nullable=False)
    import_run_id = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AcnOutcomeDB(ResearchBase):
    __tablename__ = "research_acn_outcomes"
    __table_args__ = (UniqueConstraint("record_id", name="uq_acn_outcome_record"),)

    id = Column(Integer, primary_key=True)
    record_id = Column(String(120), nullable=False, index=True)
    available_at = Column(DateTime(timezone=True), nullable=False, index=True)
    available_at_text = Column(String(40), nullable=False)
    recorded_kwh = Column(Float, nullable=False)
    kind = Column(String(80), nullable=False)
    source_filename = Column(String(200), nullable=False)
    source_line = Column(Integer, nullable=False)
    row_checksum = Column(String(64), nullable=False)
    import_run_id = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class UrbanEvForecastDB(ResearchBase):
    """UrbanEV trust-study export. Source clock is NAIVE and UNVERIFIED (never UTC)."""

    __tablename__ = "research_urbanev_forecasts"
    __table_args__ = (
        UniqueConstraint("zone", "history_days", "task", "origin_source_clock", name="uq_urbanev_forecast_key"),
    )

    id = Column(Integer, primary_key=True)
    passport_id = Column(String(60), nullable=False)
    source_mode = Column(String(60), nullable=False)
    zone = Column(String(60), nullable=False, index=True)
    history_days = Column(Integer, nullable=False, index=True)
    task = Column(String(20), nullable=False, index=True)
    origin_source_clock = Column(String(32), nullable=False, index=True)  # e.g. "2023-01-30 00:00:00"
    target_end_source_clock = Column(String(32), nullable=False)
    scale_kwh = Column(Float)
    anomaly_flag = Column(Boolean)
    validation_choice = Column(String(20))
    seasonal24 = Column(Float)
    seasonal168 = Column(Float)
    local_unblended_d3 = Column(Float)
    transfer_unblended_d3 = Column(Float)
    local_p10 = Column(Float)
    local_p50 = Column(Float)
    local_p90 = Column(Float)
    local_fixed_lo = Column(Float)
    local_fixed_hi = Column(Float)
    local_rolling168_lo = Column(Float)
    local_rolling168_hi = Column(Float)
    local_rolling336_lo = Column(Float)
    local_rolling336_hi = Column(Float)
    transfer_p10 = Column(Float)
    transfer_p50 = Column(Float)
    transfer_p90 = Column(Float)
    transfer_fixed_lo = Column(Float)
    transfer_fixed_hi = Column(Float)
    transfer_rolling168_lo = Column(Float)
    transfer_rolling168_hi = Column(Float)
    transfer_rolling336_lo = Column(Float)
    transfer_rolling336_hi = Column(Float)
    gate_action = Column(String(20), nullable=False, index=True)
    source_filename = Column(String(200), nullable=False)
    source_line = Column(Integer, nullable=False)
    row_checksum = Column(String(64), nullable=False)
    import_run_id = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ScenarioEventDB(ResearchBase):
    """Team 1 HISTORICAL SCENARIO DEMONSTRATION events (not Team 2 output)."""

    __tablename__ = "research_team1_scenario_events"
    __table_args__ = (
        UniqueConstraint("scenario_episode_id", "source_clock_time", name="uq_team1_scenario_event"),
    )

    id = Column(Integer, primary_key=True)
    scenario_episode_id = Column(String(40), nullable=False, index=True)
    passport_id = Column(String(60), nullable=False)
    zone = Column(String(60), nullable=False, index=True)
    history_days = Column(Integer, nullable=False, index=True)
    source_clock_time = Column(String(32), nullable=False)
    source_timezone = Column(String(60))
    source_mode = Column(String(60), nullable=False)
    action = Column(String(30), nullable=False)
    capacity_percentile = Column(Integer)
    capacity_proxy_kwh = Column(Float)
    upgrade_fraction = Column(Float)
    installation_cost_normalized_units = Column(Float)
    lead_days = Column(Integer)
    forecast_risk = Column(String(20))
    upgrade_active = Column(Boolean)
    forecast_task = Column(String(20), nullable=False)
    instruction = Column(Text)
    source_filename = Column(String(200), nullable=False)
    source_line = Column(Integer, nullable=False)
    row_checksum = Column(String(64), nullable=False)
    import_run_id = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class EvidencePassportDB(ResearchBase):
    __tablename__ = "research_evidence_passports"
    __table_args__ = (UniqueConstraint("sha256", name="uq_evidence_passport_sha"),)

    id = Column(Integer, primary_key=True)
    version = Column(String(20))
    created_label = Column(String(40))
    status = Column(String(120))
    sha256 = Column(String(64), nullable=False)
    content = Column(JSON, nullable=False)
    source_filename = Column(String(200), nullable=False)
    import_run_id = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ReplayStateDB(ResearchBase):
    """Persisted ACN replay clock (server is the availability authority)."""

    __tablename__ = "research_replay_state"
    __table_args__ = (UniqueConstraint("state_key", name="uq_replay_state_key"),)

    id = Column(Integer, primary_key=True)
    state_key = Column(String(120), nullable=False)
    dataset_id = Column(String(40), nullable=False)
    reconstruction = Column(String(60), nullable=False)
    anchor_clock = Column(DateTime(timezone=True), nullable=False)
    anchor_wall = Column(DateTime(timezone=True), nullable=False)
    is_playing = Column(Boolean, nullable=False, default=False)
    speed_hours_per_second = Column(Float, nullable=False, default=1.0)
    selected_horizon = Column(Integer, nullable=False, default=1)
    selected_record_id = Column(String(120))
    latest_revealed_record_id = Column(String(120))
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SimulatorQuarantineDB(ResearchBase):
    """Simulated completed hours that failed validation. Never used downstream."""

    __tablename__ = "research_simulator_quarantine"

    id = Column(Integer, primary_key=True)
    site_id = Column(String(100), nullable=False, index=True)
    source_id = Column(String(100), nullable=False, index=True)
    timestamp_text = Column(String(48))
    energy_kwh = Column(Float)
    reasons = Column(JSON, nullable=False)
    raw_payload = Column(JSON, nullable=False)
    alert_id = Column(Integer)
    received_at = Column(DateTime(timezone=True), server_default=func.now())


class Team2DecisionRunDB(ResearchBase):
    """Append-only Team 2 infrastructure planning runs (new research output)."""

    __tablename__ = "research_team2_decision_runs"
    __table_args__ = (UniqueConstraint("decision_run_id", name="uq_team2_decision_run"),)

    id = Column(Integer, primary_key=True)
    decision_run_id = Column(String(64), nullable=False, index=True)
    planning_scenario_id = Column(String(120), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False)
    tenant_id = Column(String(40), nullable=False)
    dataset_id = Column(String(40), nullable=False, index=True)
    stream_type = Column(String(60), nullable=False)
    data_mode = Column(String(60), nullable=False)
    site_or_zone = Column(String(80), nullable=False)
    history_days = Column(Integer)
    task_or_horizon = Column(String(20), nullable=False)
    target_kind = Column(String(60), nullable=False)
    forecast_reference = Column(JSON, nullable=False)
    trust_action = Column(String(30), nullable=False)  # TRANSFER/LOCAL/ABSTAIN/UNAVAILABLE/NOT_EVALUATED
    selected_forecast_source = Column(String(30))
    forecast_values_used = Column(JSON, nullable=False)
    infrastructure_profile_id = Column(String(80), nullable=False)
    infrastructure_profile = Column(JSON, nullable=False)
    infrastructure_evidence_type = Column(String(30), nullable=False)
    cost_assumptions = Column(JSON, nullable=False)
    capacity_assumptions = Column(JSON, nullable=False)
    risk_parameters = Column(JSON, nullable=False)
    parameter_registry = Column(JSON, nullable=False)
    optimizer_method = Column(String(30), nullable=False)
    method_results = Column(JSON, nullable=False)
    candidate_actions = Column(JSON, nullable=False)
    status = Column(String(30), nullable=False)  # COMPLETED / INFEASIBLE
    infrastructure_action = Column(String(20), nullable=False)  # INVEST / MONITOR / ABSTAIN
    action_rule_id = Column(String(80), nullable=False)
    action_reason = Column(Text, nullable=False)
    result_label = Column(String(80), nullable=False)
    objective_value = Column(Float)
    expected_shortfall_kwh = Column(Float)
    tail_metric = Column(Float)
    warnings = Column(JSON, nullable=False)
    input_checksum = Column(String(64), nullable=False)
    app_version = Column(String(40), nullable=False)


# ----------------------------------------------------------------------------- v18.4 virtual charging site
class SimSiteControlDB(ResearchBase):
    """Persisted simulation clock for Alia's virtual charging site (play / pause / step / speed / reset)."""

    __tablename__ = "sim_site_control"
    __table_args__ = (UniqueConstraint("site_id", "source_id", name="uq_sim_site_control"),)

    id = Column(Integer, primary_key=True)
    site_id = Column(String(100), nullable=False)
    source_id = Column(String(100), nullable=False)
    status = Column(String(16), nullable=False, default="PLAYING")        # PLAYING | PAUSED
    seconds_per_hour = Column(Float, nullable=False, default=60.0)      # real seconds per simulated hour
    pending_steps = Column(Integer, nullable=False, default=0)
    reset_generation = Column(Integer, nullable=False, default=0)
    last_reset_at = Column(DateTime(timezone=True))
    last_reset_removed = Column(JSON)
    updated_by = Column(String(255))
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SimSiteConfigDB(ResearchBase):
    """Versioned virtual-site configuration. Every saved version is kept; the newest is active."""

    __tablename__ = "sim_site_config"

    id = Column(Integer, primary_key=True)
    config_id = Column(String(64), nullable=False, unique=True)
    site_id = Column(String(100), nullable=False, index=True)
    values = Column(JSON, nullable=False)
    created_by = Column(String(255))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SimSiteDecisionDB(ResearchBase):
    """Optimization audit record for the virtual site (one row per recorded optimizer run)."""

    __tablename__ = "sim_site_decisions"

    id = Column(Integer, primary_key=True)
    decision_run_id = Column(String(64), nullable=False, unique=True)
    scenario_id = Column(String(120), nullable=False, index=True)
    site_id = Column(String(100), nullable=False, index=True)
    config_id = Column(String(64), nullable=False)
    simulated_clock_iso = Column(String(48), nullable=False)
    reset_generation = Column(Integer, nullable=False, default=0)
    action = Column(String(16), nullable=False)
    trust_action = Column(String(24), nullable=False)
    input_checksum = Column(String(64), nullable=False)
    record = Column(JSON, nullable=False)
    created_by = Column(String(255))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

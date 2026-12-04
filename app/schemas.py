from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class Measurement(BaseModel):
    device_id: str
    site_id: str
    timestamp: datetime
    # INTEGER column in PostgreSQL: values outside int32 previously caused HTTP 500.
    sequence_id: int = Field(ge=0, le=2_147_483_647)
    energy_kwh: float
    power_kw: float
    voltage_v: float
    current_a: float
    session_id: str
    energy_kind: Literal["incremental", "cumulative"] = "incremental"
    data_mode: Literal[
        "LIVE KU",
        "REPLAYED EXTERNAL",
        "SIMULATED",
        "HISTORICAL",
        "KU INFERRED",
        "UNKNOWN (not specified)",
    ] = "UNKNOWN (not specified)"
    data_source: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str
    organization: Literal["KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY"]


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    organization: Literal["KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY"]
    organization_name: str
    site_id: str
    email: str


class FeatureContribution(BaseModel):
    feature: str
    value: Any = None
    contribution: float = Field(allow_inf_nan=False)
    unit: Optional[str] = None
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    human_text: Optional[str] = None


class ForecastDecisionExplanation(BaseModel):
    """Optional, model supplied explanation for the transfer gate output."""

    method: str = Field(min_length=1, max_length=100)
    decision: Literal["TRANSFER", "LOCAL", "ABSTAIN"]
    summary: str = Field(min_length=1, max_length=2000)
    confidence: Optional[float] = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    expected_planning_gain_aed: Optional[float] = Field(default=None, allow_inf_nan=False)
    factors: list[FeatureContribution] = Field(default_factory=list, max_length=40)


class Forecast(BaseModel):
    """
    Team 1 integration contract.

    IMPORTANT:
    p10/p50/p90 are assumed to represent ENERGY DEMAND (kWh)
    over the same horizon used by capacity_kwh_per_charger.
    """
    site_id: str
    forecast_time: datetime
    horizon_hours: int = Field(gt=0)

    p10: float = Field(ge=0, allow_inf_nan=False)
    p50: float = Field(ge=0, allow_inf_nan=False)
    p90: float = Field(ge=0, allow_inf_nan=False)

    model_name: str
    transfer_decision: Literal["TRANSFER", "LOCAL", "ABSTAIN"]
    # Legacy route semantics. Team 1 single-hour forecasts are rejected here.
    target_kind: Literal["horizon_total_energy", "single_hour_energy"] = "horizon_total_energy"
    model_version: str = "unspecified"
    data_mode: Literal[
        "LIVE KU",
        "REPLAYED EXTERNAL",
        "SIMULATED",
        "HISTORICAL",
        "KU INFERRED",
        "MIXED INPUTS",
        "UNKNOWN (not specified)",
    ] = "UNKNOWN (not specified)"
    data_source: Optional[str] = None
    explanation_method: Optional[str] = None
    explanations: Optional[list[FeatureContribution]] = None
    explanation_text: Optional[str] = None
    decision_explanation: Optional[ForecastDecisionExplanation] = None


class RealtimeForecastRequest(BaseModel):
    site_id: str


class OptimizationRequest(BaseModel):
    """LEGACY EVision planner (KU + legacy forecasts). Defaults are ILLUSTRATIVE.

    External Research planning uses /api/v1/research/planning/runs, which
    requires explicit assumptions and records their evidence class.
    """
    site_id: str = "KU_MAIN"
    current_chargers: int = Field(default=6, ge=0)
    max_additional_chargers: int = Field(default=10, ge=0)

    # These are planning assumptions. Replace with justified/client values.
    # Capacity must refer to the SAME forecast horizon as P10/P50/P90.
    capacity_kwh_per_charger: float = Field(default=120.0, gt=0, allow_inf_nan=False)
    charger_cost_aed: float = Field(default=15000.0, ge=0, allow_inf_nan=False)
    unserved_penalty_aed_per_kwh: float = Field(default=500.0, ge=0, allow_inf_nan=False)
    overload_penalty_aed: float = Field(default=2500.0, ge=0, allow_inf_nan=False)

    risk_alpha: float = Field(default=0.90, gt=0, lt=1, allow_inf_nan=False)
    risk_weight: float = Field(default=0.25, ge=0, allow_inf_nan=False)

    monitor_uncertainty_threshold: float = Field(default=0.60, gt=0, allow_inf_nan=False)


class AlertStatusUpdate(BaseModel):
    status: Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"]


class EnergyMixSourceInput(BaseModel):
    source_name: str = Field(min_length=1, max_length=120)
    share_percent: float = Field(ge=0, le=100, allow_inf_nan=False)
    emission_factor_kgco2e_per_kwh: float = Field(ge=0, allow_inf_nan=False)


class EnergyMixUpdate(BaseModel):
    site_id: str
    profile_name: str = Field(min_length=1, max_length=150)
    sources: list[EnergyMixSourceInput] = Field(min_length=1)


class EmissionScenarioRequest(BaseModel):
    site_id: str
    scenario_name: str = Field(min_length=1, max_length=150)
    scenario_factor_kgco2e_per_kwh: float = Field(ge=0, allow_inf_nan=False)
    forecast_id: Optional[int] = None
    energy_kwh: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    scenario_basis: str = Field(min_length=1, max_length=255)


class Team1SimulatorHour(BaseModel):
    timestamp_hour: datetime
    # Range/finiteness are checked by the ingestion validator so that bad
    # values are QUARANTINED with an alert instead of silently rejected.
    energy_kwh: float
    drift_offset: Optional[float] = Field(default=None, allow_inf_nan=False)
    data_kind: Literal[
        "SYNTHETIC_LOGGER_SOFTWARE_CHECK",
        "SIMULATED_LOGGER_SERVICE",
    ]
    data_source: str = Field(min_length=1, max_length=255)


class Team1SimulatorHourRequest(BaseModel):
    site_id: str
    source_id: str = Field(default="ALIA_LOGGER_SIMULATOR", min_length=1, max_length=100)
    record: Team1SimulatorHour


class Team1SimulatorHoursBootstrapRequest(BaseModel):
    site_id: str
    source_id: str = Field(default="ALIA_LOGGER_SIMULATOR", min_length=1, max_length=100)
    rows: list[Team1SimulatorHour] = Field(min_length=1, max_length=5000)


class Team1SimulatorForecastPoint(BaseModel):
    horizon_hours: Literal[1, 6, 24]
    target_hour_end: datetime
    p10_kwh: float = Field(ge=0, allow_inf_nan=False)
    p50_kwh: float = Field(ge=0, allow_inf_nan=False)
    p90_kwh: float = Field(ge=0, allow_inf_nan=False)
    interval80_lower_kwh: float = Field(ge=0, allow_inf_nan=False)
    interval80_upper_kwh: float = Field(ge=0, allow_inf_nan=False)
    training_rows: int = Field(ge=1)
    calibration_rows: int = Field(ge=1)
    last_fit_target: datetime
    last_calibration_target: datetime


class Team1SimulatorForecastBatch(BaseModel):
    site_id: str
    source_id: str = Field(default="ALIA_LOGGER_SIMULATOR", min_length=1, max_length=100)
    origin: datetime
    issued_at: datetime
    model_run_id: str = Field(min_length=1, max_length=100)
    model_name: str = Field(min_length=1, max_length=160)
    model_version: str = Field(min_length=1, max_length=100)
    calibration_method: str = Field(min_length=1, max_length=1000)
    training_origin: datetime
    fitted_at: datetime
    data_source: str = Field(min_length=1, max_length=255)
    expected_update_interval_seconds: int = Field(default=60, ge=1, le=86400)
    forecasts: list[Team1SimulatorForecastPoint] = Field(min_length=3, max_length=3)


class Team1SimulatorStateUpdate(BaseModel):
    site_id: str
    source_id: str = Field(default="ALIA_LOGGER_SIMULATOR", min_length=1, max_length=100)
    service_status: Literal["STARTING", "RUNNING", "STOPPED", "ERROR"]
    last_error: Optional[str] = Field(default=None, max_length=2000)
    last_successful_update_at: Optional[datetime] = None
    latest_origin: Optional[datetime] = None
    model_name: Optional[str] = Field(default=None, max_length=160)
    model_version: Optional[str] = Field(default=None, max_length=100)
    model_run_id: Optional[str] = Field(default=None, max_length=100)
    last_trained_at: Optional[datetime] = None
    tick_seconds: int = Field(default=60, ge=1, le=86400)


class SecurityVerdict(BaseModel):
    """
    Security teammate integration contract.

    This does NOT implement their detector. It only defines the output
    the platform expects to consume when the final security module is ready.
    """
    device_id: str
    site_id: str
    timestamp: datetime
    sequence_id: int
    accepted: bool
    attack_type: Optional[str] = None
    trust_score: float = Field(ge=0, le=1)
    reason: Optional[str] = None

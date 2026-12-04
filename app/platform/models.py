"""v21.0 platform tables.

Two separate declarative bases:

* ``HistBase`` — the per-workspace HISTORY databases (evision_mall_history, evision_bus_station, evision_government_agency).
  Category A/B evidence: source files, import runs, immutable normalized historical sessions, charging posts, weather and the
  time-of-use reference. Rows are insert-only; on PostgreSQL a trigger refuses UPDATE / DELETE / TRUNCATE (see store.py).
* ``PlatBase`` — the PLATFORM database (evision_platform), every row scoped by ``workspace``. Categories D–G: replay state,
  forecasts (current, backtest, replay, simulation), simulation runs and simulated sessions, tariff versions, settings,
  infrastructure scenarios, visit tracking and the change log. Nothing here is ever written back to a history database.

Security records (categories H/I) stay in evision_security (app/security).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, SmallInteger, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.orm import declarative_base

HistBase = declarative_base()
PlatBase = declarative_base()


# ============================================================================ history databases (immutable evidence)
class HistSourceFile(HistBase):
    __tablename__ = "hist_source_files"
    id = Column(Integer, primary_key=True)
    file_name = Column(String(120), nullable=False)
    sha256 = Column(String(64), nullable=False, unique=True)
    size_bytes = Column(Integer, nullable=False)
    data_rows = Column(Integer, nullable=False)
    archive_name = Column(String(200))
    archive_sha256 = Column(String(64))
    encoding = Column(String(40))
    registered_at = Column(DateTime(timezone=True), server_default=func.now())


class HistImportRun(HistBase):
    __tablename__ = "hist_import_runs"
    id = Column(Integer, primary_key=True)
    run_key = Column(String(160), nullable=False, unique=True)     # archive sha + category + importer version
    workspace = Column(String(30), nullable=False)
    category = Column(String(80), nullable=False)
    importer_version = Column(String(40), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False)
    finished_at = Column(DateTime(timezone=True))
    status = Column(String(30), nullable=False)
    source_rows_total = Column(Integer)
    source_rows_category = Column(Integer)
    imported = Column(Integer)
    flagged = Column(Integer)
    rejected = Column(Integer)
    duplicates = Column(Integer)
    report = Column(JSON)


class HistPost(HistBase):
    __tablename__ = "hist_posts"
    post_id = Column(Integer, primary_key=True)
    category = Column(String(80), nullable=False)
    district = Column(String(60), nullable=False)
    first_start_at = Column(DateTime)
    last_end_at = Column(DateTime)
    sessions = Column(Integer, nullable=False)
    source = Column(String(120), nullable=False)


class HistSession(HistBase):
    """One historical charging session exactly as recorded (timestamps are naive source local time, never converted)."""
    __tablename__ = "hist_sessions"
    __table_args__ = (Index("ix_hist_sessions_post_start", "post_id", "start_at"),)
    id = Column(Integer, primary_key=True)
    source_line = Column(Integer, nullable=False, unique=True)            # 1-based line number in Charging_Data.csv
    source_row_sha256 = Column(String(64), nullable=False, unique=True)   # SHA-256 of the raw CSV line bytes
    user_id = Column(String(40), nullable=False)
    post_id = Column(Integer, nullable=False, index=True)
    location_category = Column(String(80), nullable=False)
    district = Column(String(60), nullable=False)
    order_created_at = Column(DateTime, nullable=False)
    start_at = Column(DateTime, nullable=False, index=True)
    end_at = Column(DateTime, nullable=False, index=True)
    paid_at = Column(DateTime, nullable=False)
    energy_kwh = Column(Float, nullable=False)
    electricity_cost_cny = Column(Float, nullable=False)
    service_charge_cny = Column(Float, nullable=False)
    transaction_amount_cny = Column(Float, nullable=False)
    actual_payment_cny = Column(Float, nullable=False)
    temperature_c = Column(Float)
    humidity_pct = Column(Float)
    precipitation_mm = Column(Float)
    end_cause = Column(String(120))
    is_full_charge = Column(SmallInteger)
    is_user_stop = Column(SmallInteger)
    is_nonsystem_fault = Column(SmallInteger)
    is_system_issue = Column(SmallInteger)
    is_ev_fault = Column(SmallInteger)
    is_other_fault = Column(SmallInteger)
    is_abnormal = Column(SmallInteger)
    validation_status = Column(String(20), nullable=False)               # VALID | FLAGGED
    validation_flags = Column(JSON, nullable=False, default=list)
    import_run_id = Column(Integer, nullable=False)


class HistWeather(HistBase):
    __tablename__ = "hist_weather"
    district = Column(String(60), primary_key=True)
    date = Column(Date, primary_key=True)
    humidity_pct = Column(Float)
    precipitation_mm = Column(Float)
    temperature_c = Column(Float)
    source_line = Column(Integer, nullable=False)
    source_row_sha256 = Column(String(64), nullable=False)


class HistTouReference(HistBase):
    __tablename__ = "hist_tou_reference"
    id = Column(Integer, primary_key=True)
    period_text = Column(String(20), nullable=False)
    start_minute = Column(Integer, nullable=False)
    end_minute = Column(Integer, nullable=False)          # 23:59 in the source is stored as 1440 (end of day), noted
    price_cny_per_kwh = Column(Float, nullable=False)
    source_line = Column(Integer, nullable=False)
    source_row_sha256 = Column(String(64), nullable=False)


IMMUTABLE_TABLES = ("hist_source_files", "hist_sessions", "hist_weather", "hist_tou_reference", "hist_posts")


# ============================================================================ platform database (workspace-scoped)
class PlatReplay(PlatBase):
    __tablename__ = "plat_replay"
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    status = Column(String(20), nullable=False)          # ACTIVE | ENDED | RESET
    start_at = Column(DateTime, nullable=False)          # source-local (sessions) / UTC-naive (research) / month start (KU)
    end_at = Column(DateTime, nullable=False)
    clock = Column(DateTime, nullable=False)
    last_checkpoint = Column(DateTime)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    created_by = Column(String(80))


class PlatForecast(PlatBase):
    """Every forecast EVision issues on the platform, with its vintage (origin) and the outcome when it becomes known."""
    __tablename__ = "plat_forecasts"
    __table_args__ = (UniqueConstraint("workspace", "context", "run_ref", "origin", "target", "horizon", "measure", "model",
                                       name="uq_plat_forecast"),
                      Index("ix_plat_forecast_ws_ctx", "workspace", "context"))
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False)
    context = Column(String(20), nullable=False)          # CURRENT | REPLAY | SIMULATION
    run_ref = Column(String(40), nullable=False, default="")   # replay id / simulation run id
    origin = Column(DateTime, nullable=False)              # forecast issued at (data cutoff)
    target = Column(Date, nullable=False)                  # target period start (day or month)
    period = Column(String(10), nullable=False)            # DAY | MONTH
    horizon = Column(Integer, nullable=False)
    measure = Column(String(30), nullable=False)           # energy_kwh | sessions
    model = Column(String(60), nullable=False)
    p10 = Column(Float)
    p50 = Column(Float)
    p90 = Column(Float)
    input_through = Column(DateTime)                       # last observation available to the model
    input_count = Column(Integer)
    input_sha256 = Column(String(64))
    actual = Column(Float)
    actual_kind = Column(String(30))                       # HISTORICAL ACTUAL | SIMULATED OUTCOME
    actual_known_at = Column(DateTime)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class PlatSimRun(PlatBase):
    __tablename__ = "plat_sim_runs"
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    kind = Column(String(30), nullable=False)               # FUTURE | INFRASTRUCTURE
    params = Column(JSON, nullable=False)
    assumptions = Column(JSON, nullable=False, default=list)
    model_version = Column(String(40), nullable=False)
    status = Column(String(20), nullable=False)
    summary = Column(JSON)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    created_by = Column(String(80))


class PlatSimSession(PlatBase):
    """A SIMULATED session (never a historical record)."""
    __tablename__ = "plat_sim_sessions"
    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("plat_sim_runs.id"), nullable=False, index=True)
    workspace = Column(String(30), nullable=False)
    post_ref = Column(String(30), nullable=False)          # real post id or HYPOTHETICAL-n
    hypothetical_post = Column(Boolean, nullable=False, default=False)
    arrival_at = Column(DateTime, nullable=False)
    start_at = Column(DateTime)                            # None = not served (all posts busy)
    end_at = Column(DateTime)
    energy_kwh = Column(Float)
    scenario_payment = Column(Float)
    served = Column(Boolean, nullable=False, default=True)
    label = Column(String(20), nullable=False, default="SIMULATED")


class PlatSimPeriod(PlatBase):
    """SIMULATED period values for workspaces without session data (KU months, research days)."""
    __tablename__ = "plat_sim_periods"
    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("plat_sim_runs.id"), nullable=False, index=True)
    workspace = Column(String(30), nullable=False)
    period_start = Column(Date, nullable=False)
    period = Column(String(10), nullable=False)
    energy_kwh = Column(Float, nullable=False)
    label = Column(String(20), nullable=False, default="SIMULATED")


class PlatTariff(PlatBase):
    __tablename__ = "plat_tariffs"
    __table_args__ = (UniqueConstraint("workspace", "version", name="uq_plat_tariff_version"),)
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    name = Column(String(120), nullable=False)
    mode = Column(String(30), nullable=False)              # FREE | FIXED | HOURLY | WEEKLY | IMPORTED_TOU
    currency = Column(String(3), nullable=False)
    definition = Column(JSON, nullable=False)
    effective_from = Column(Date)
    effective_to = Column(Date)
    status = Column(String(20), nullable=False)            # DRAFT | ACTIVE | ARCHIVED
    notes = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    created_by = Column(String(80))
    activated_at = Column(DateTime(timezone=True))
    # v21.5 (additive column): the workspace's VIRTUAL clock (virtual local time, no offset) when this version took effect —
    # virtual sessions that start after it are priced with this version.
    activated_virtual_at = Column(DateTime)


class PlatSettings(PlatBase):
    __tablename__ = "plat_settings"
    __table_args__ = (UniqueConstraint("workspace", "version", name="uq_plat_settings_version"),)
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    values = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    created_by = Column(String(80))


class PlatVisit(PlatBase):
    __tablename__ = "plat_visits"
    workspace = Column(String(30), primary_key=True)
    user_ref = Column(String(40), primary_key=True)        # sha256 prefix of the account email (never the email)
    last_visit_at = Column(DateTime(timezone=True))
    previous_visit_at = Column(DateTime(timezone=True))


class PlatChange(PlatBase):
    """Change log used by "Since your last visit" (real application events with real timestamps)."""
    __tablename__ = "plat_changes"
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    kind = Column(String(40), nullable=False)              # DATA_IMPORTED | FORECAST_ISSUED | TARIFF_ACTIVATED | DECISION_CHANGED | ...
    summary = Column(Text, nullable=False)
    details = Column(JSON)


class PlatDecision(PlatBase):
    __tablename__ = "plat_decisions"
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    mode = Column(String(20), nullable=False)
    action = Column(String(20), nullable=False)
    title = Column(Text, nullable=False)
    evidence_fingerprint = Column(String(64), nullable=False)
    at = Column(DateTime(timezone=True), server_default=func.now())


# ============================================================================ v21.1 VIRTUAL OPERATIONS (category E — virtual records)
class PlatOpsState(PlatBase):
    """Backend-managed virtual operating state of one workspace (one row per workspace; persists across restarts)."""
    __tablename__ = "plat_ops_state"
    workspace = Column(String(30), primary_key=True)
    generation = Column(Integer, nullable=False, default=1)     # bumped by a reset; older rows stay, hidden
    seed = Column(Integer, nullable=False)
    status = Column(String(12), nullable=False, default="RUNNING")   # RUNNING | PAUSED
    seconds_per_hour = Column(Float, nullable=False, default=30.0)   # real seconds per virtual hour
    clock = Column(DateTime, nullable=False)                    # virtual clock, workspace local time (naive)
    started_clock = Column(DateTime, nullable=False)
    last_wall = Column(DateTime(timezone=True), nullable=False)  # real time of the last advance
    last_day_logged = Column(Date)
    profile_version = Column(String(40), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class PlatOpsSession(PlatBase):
    """A VIRTUAL charging session (never a historical record, never device telemetry)."""
    __tablename__ = "plat_ops_sessions"
    __table_args__ = (UniqueConstraint("workspace", "generation", "session_key", name="uq_plat_ops_session"),
                      Index("ix_plat_ops_ws_gen_status", "workspace", "generation", "status"),
                      Index("ix_plat_ops_ws_gen_end", "workspace", "generation", "end_at"))
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False)
    generation = Column(Integer, nullable=False)
    session_key = Column(String(40), nullable=False)          # "<virtual hour index>-<n>" — deterministic, prevents duplicates
    charger_id = Column(String(40))                           # None when not served
    preferred_charger = Column(String(40), nullable=False)
    arrival_at = Column(DateTime, nullable=False)
    start_at = Column(DateTime)
    end_at = Column(DateTime)                                 # planned end (= recorded duration of the drawn pattern)
    energy_kwh = Column(Float)                                # planned total energy
    status = Column(String(12), nullable=False)               # ACTIVE | COMPLETED | NOT_SERVED
    ended_abnormally = Column(Boolean, nullable=False, default=False)
    end_cause = Column(String(60))
    source_ref = Column(String(60))                           # e.g. "source line 1234" for session workspaces
    recorded_payment = Column(Float)                          # payment of the drawn historical session (pricing reference)
    recorded_service = Column(Float)
    tariff_id = Column(Integer)                               # tariff active when the session started (None = recorded pricing / none)
    charge_basis = Column(String(30))                         # TARIFF_EXACT | TARIFF_ESTIMATE | RECORDED_PRICING | FREE | NO_TARIFF
    energy_charge = Column(Float)
    service_charge = Column(Float)
    total_charge = Column(Float)
    electricity_cost = Column(Float)
    completed_at = Column(DateTime)


class PlatOpsForecast(PlatBase):
    """Hourly energy forecasts issued at virtual hour boundaries; actual filled when the target hour has passed."""
    __tablename__ = "plat_ops_forecasts"
    __table_args__ = (UniqueConstraint("workspace", "generation", "origin", "horizon", name="uq_plat_ops_forecast"),)
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    generation = Column(Integer, nullable=False)
    origin = Column(DateTime, nullable=False)
    target = Column(DateTime, nullable=False)                 # start of the target virtual hour
    horizon = Column(Integer, nullable=False)                 # hours ahead: 1, 6, 24
    p10 = Column(Float)
    p50 = Column(Float)
    p90 = Column(Float)
    level_ratio = Column(Float)
    model = Column(String(40), nullable=False)
    actual = Column(Float)


class PlatRecommendationStatus(PlatBase):
    """v21.5 (new, additive table): operator status of a recommendation (OPEN | ACKNOWLEDGED | DONE | DISMISSED).

    Recommendations themselves are recomputed from the evidence on every read and carry a stable identifier
    (e.g. ``infrastructure.rebalance.26``); this table only records what the operator decided about one, with time and
    author, so Decisions can show a status and a history. Insert-only: each change is a new row."""
    __tablename__ = "plat_recommendation_status"
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    rec_id = Column(String(120), nullable=False, index=True)
    status = Column(String(20), nullable=False)
    note = Column(Text)
    title = Column(String(200))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    created_by = Column(String(80))


class PlatForecastJournal(PlatBase):
    """Immutable forecast payloads; scoring is derived from fresh workspace evidence."""
    __tablename__ = "plat_forecast_journal"
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    scope = Column(String(100), nullable=False)
    issued_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    payload = Column(JSON, nullable=False)


class PlatForecastScore(PlatBase):
    __tablename__ = "plat_forecast_scores"
    __table_args__ = (UniqueConstraint("workspace", "journal_id", "target", "model", name="uq_forecast_score"),)
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    journal_id = Column(Integer, ForeignKey("plat_forecast_journal.id"), nullable=False)
    target = Column(String(40), nullable=False)
    model = Column(String(60), nullable=False)
    actual = Column(Float, nullable=False)
    absolute_error = Column(Float, nullable=False)
    covered = Column(Boolean)
    actual_available_at = Column(DateTime, nullable=False)
    scored_at = Column(DateTime, nullable=False)


class PlatForecastWorkerState(PlatBase):
    __tablename__ = "plat_forecast_worker_state"
    key = Column(String(100), primary_key=True)
    lease_until = Column(DateTime)
    payload = Column(JSON, nullable=False, default=dict)


class PlatForecastEvidence(PlatBase):
    __tablename__ = "plat_forecast_evidence"
    id = Column(Integer, primary_key=True)
    workspace = Column(String(30), nullable=False, index=True)
    scope = Column(String(100), nullable=False)
    kind = Column(String(20), nullable=False)
    title = Column(String(200), nullable=False)
    details = Column(Text, nullable=False)
    source_ref = Column(String(500), nullable=False)
    starts_at = Column(DateTime, nullable=False)
    ends_at = Column(DateTime, nullable=False)
    known_at = Column(DateTime, nullable=False)
    verified = Column(Boolean, nullable=False, default=False)
    created_by = Column(String(100), nullable=False)
    created_at = Column(DateTime, nullable=False)


class PlatForecastIssueKey(PlatBase):
    __tablename__ = "plat_forecast_issue_keys"
    key = Column(String(64), primary_key=True)
    journal_id = Column(Integer, ForeignKey("plat_forecast_journal.id"), nullable=False)

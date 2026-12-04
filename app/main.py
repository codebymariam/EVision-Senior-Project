import base64
import hashlib
import hmac
import json
import math
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import create_all_databases, engines, open_tenant_session
from app.forecast_evaluation import is_aligned_measurement_window
from app.forecasting import infer_forecast
from app.models import (
    DecisionProvenanceDB,
    EmissionScenarioDB,
    EnergyMixProfileDB,
    EnergyMixSourceDB,
    ForecastDecisionExplanationDB,
    ForecastEvidenceDB,
    ForecastDB,
    MeasurementEvidenceDB,
    MeasurementDB,
    OptimizationEvidenceDB,
    OptimizationResultDB,
    QuarantinedMeasurementDB,
    SecurityEventDB,
    SecurityAlertDB,
    Team1SimulatorForecastDB,
    Team1SimulatorHourDB,
    Team1SimulatorStateDB,
)
from app.measurement_validation import validate_measurement
from app.optimizer import (
    compare_methods,
    optimize_infrastructure,
    sensitivity_analysis,
)
from app.schemas import (
    AlertStatusUpdate,
    EmissionScenarioRequest,
    EnergyMixUpdate,
    Forecast,
    ForecastDecisionExplanation,
    LoginRequest,
    LoginResponse,
    Measurement,
    OptimizationRequest,
    RealtimeForecastRequest,
    SecurityVerdict,
    Team1SimulatorForecastBatch,
    Team1SimulatorHourRequest,
    Team1SimulatorHoursBootstrapRequest,
    Team1SimulatorStateUpdate,
)
from app.sustainability import (
    DEFAULT_DEMO_GRID_SOURCES,
    calculate_emissions,
    energy_increment,
    validate_grid_mix,
    weighted_emission_factor,
)
from app.team1_metrics import emissions_kg, evaluate_aligned_simulator_forecasts
from app.research_models import SimulatorQuarantineDB
from app.http_cache import NoStoreAPIResponses
from app.wording import by_n, n_of


app = FastAPI(
    title="EV Decision Intelligence Platform",
    version="2.0.0",
    description=(
        "EV monitoring, forecast integration, risk-aware infrastructure "
        "optimization, decision provenance and operator dashboard backend."
    ),
)
# Live, signed-in data must never be served from a client's HTTP cache (see app/http_cache.py).
app.add_middleware(NoStoreAPIResponses)


ORGANIZATIONS = {
    "KU": {
        "name": "Khalifa University",
        "site_id": "KU_MAIN",
        "email": os.getenv("KU_LOGIN_EMAIL", "ku@evision.ae"),
        "password": os.getenv("KU_LOGIN_PASSWORD", ""),
    },
    # Internal tenant ID OTHERCOMPANY is kept for routing/auth compatibility.
    # The user-facing name is "External Research" (database evision_othercompany).
    "OTHERCOMPANY": {
        "name": "External Research",
        "site_id": "OTHERCOMPANY_MAIN",
        "email": os.getenv("OTHERCOMPANY_LOGIN_EMAIL", "research@evision.ae"),
        "password": os.getenv("OTHERCOMPANY_LOGIN_PASSWORD", ""),
    },
    # v21.0: Mall, Bus Station and Government Agency hold historical charging sessions (Jiaxing, China dataset), each in its
    # own history database, served by the unified platform API (/api/v1/platform/*) and the Security Center. The v20
    # fictional Mall simulator is a retired, isolated legacy utility (EVISION_LEGACY_MALL_SIM=1).
    "MALL": {
        "name": "Mall",
        "site_id": "MALL_HIST_SITE",
        "email": os.getenv("MALL_LOGIN_EMAIL", "mall@evision.ae"),
        "password": os.getenv("MALL_LOGIN_PASSWORD", ""),
    },
    "BUS_STATION": {
        "name": "Bus Station",
        "site_id": "BUS_HIST_SITE",
        "email": os.getenv("BUS_STATION_LOGIN_EMAIL", "bus@evision.ae"),
        "password": os.getenv("BUS_STATION_LOGIN_PASSWORD", ""),
    },
    "GOV_AGENCY": {
        "name": "Government Agency",
        "site_id": "GOV_HIST_SITE",
        "email": os.getenv("GOV_AGENCY_LOGIN_EMAIL", "gov@evision.ae"),
        "password": os.getenv("GOV_AGENCY_LOGIN_PASSWORD", ""),
    },
}
SESSION_ORGANIZATIONS = ("MALL", "BUS_STATION", "GOV_AGENCY")
DATABASE_NAMES = {"KU": "evision_ku", "OTHERCOMPANY": "evision_othercompany", "MALL": "evision_mall_history",
                  "BUS_STATION": "evision_bus_station", "GOV_AGENCY": "evision_government_agency"}
TOKEN_SECRET = os.getenv("EVISION_TOKEN_SECRET", "")
TOKEN_TTL_SECONDS = int(os.getenv("EVISION_TOKEN_TTL_SECONDS", "28800"))


def _site_for_organization(organization: str) -> str:
    return ORGANIZATIONS[organization]["site_id"]


def assert_site_access(db: Session, site_id: str) -> None:
    allowed_site = _site_for_organization(db.info["organization"])
    if site_id != allowed_site:
        raise HTTPException(403, f"This login can only access site {allowed_site}")


def requested_site(db: Session, site_id: Optional[str]) -> str:
    selected = site_id or _site_for_organization(db.info["organization"])
    assert_site_access(db, selected)
    return selected


def ensure_default_energy_mix(db: Session, site_id: str) -> EnergyMixProfileDB:
    profile = (
        db.query(EnergyMixProfileDB)
        .filter(EnergyMixProfileDB.site_id == site_id, EnergyMixProfileDB.is_active.is_(True))
        .order_by(EnergyMixProfileDB.version.desc())
        .first()
    )
    if profile is not None:
        return profile
    profile = EnergyMixProfileDB(
        site_id=site_id,
        profile_name="DEMO ONLY — replace with measured site grid mix",
        version=1,
        is_active=True,
        is_demo=True,
    )
    db.add(profile)
    db.flush()
    for source in DEFAULT_DEMO_GRID_SOURCES:
        db.add(EnergyMixSourceDB(profile_id=profile.id, **source))
    db.flush()
    return profile


def active_energy_mix(db: Session, site_id: str):
    profile = ensure_default_energy_mix(db, site_id)
    sources = (
        db.query(EnergyMixSourceDB)
        .filter(EnergyMixSourceDB.profile_id == profile.id)
        .order_by(EnergyMixSourceDB.id.asc())
        .all()
    )
    rows = [
        {
            "source_name": row.source_name,
            "share_percent": row.share_percent,
            "emission_factor_kgco2e_per_kwh": row.emission_factor_kgco2e_per_kwh,
        }
        for row in sources
    ]
    return profile, rows, weighted_emission_factor(rows)


@app.on_event("startup")
def initialize_databases():
    create_all_databases()
    from app.security import config as _sec_config
    if _sec_config.legacy_mall_enabled():
        try:
            from app.mall import store as mall_store
            mall_store.ensure_schema()
        except Exception as exc:  # noqa: BLE001 — the legacy simulator must never stop the workspaces from starting
            print(f"WARNING: legacy Mall simulator database unavailable ({type(exc).__name__}: {exc}).")
    from app.security import service as _sec_service   # v20.1: evision_security schema + device registry (never raises)
    _sec_service.startup()
    from app.platform import startup as _platform_startup   # v21.0: history + platform databases, KU free tariff (never raises)
    _platform_startup.startup(run_background=os.getenv("EVISION_PLATFORM_BACKGROUND", "1") == "1")
    for organization, account in ORGANIZATIONS.items():
        if organization in SESSION_ORGANIZATIONS:
            continue
        if organization == "OTHERCOMPANY":
            # External Research must not be silently seeded with demo
            # configuration. Team 1 streams carry their own 0.243 kg/kWh
            # scenario-proxy factor; the legacy grid-mix profile is created
            # lazily (and labelled DEMO ONLY) only if a legacy route needs it.
            continue
        db = open_tenant_session(organization)
        try:
            ensure_default_energy_mix(db, account["site_id"])
            db.commit()
        finally:
            db.close()


@app.on_event("startup")
def start_forecast_journal_worker():
    if os.getenv("EVISION_FORECAST_BACKGROUND", "1") == "1":
        from app.platform.forecast_worker import worker
        worker.start()


@app.on_event("shutdown")
def stop_forecast_journal_worker():
    from app.platform.forecast_worker import worker
    worker.stop()


def _encode_token(organization: str, email: str) -> str:
    payload = {
        "organization": organization,
        "email": email,
        "expires_at": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(
        TOKEN_SECRET.encode(), body.encode(), hashlib.sha256
    ).hexdigest()
    return f"{body}.{signature}"


def _token_secret_ready() -> bool:
    """A missing, short or placeholder secret would let anyone sign a valid token."""
    return len(TOKEN_SECRET) >= 32 and not TOKEN_SECRET.startswith("REPLACE_WITH_")


def _decode_token(token: str) -> dict:
    if not _token_secret_ready():
        raise HTTPException(503, "Set EVISION_TOKEN_SECRET in .env (at least 32 characters) and restart the backend.")
    try:
        body, signature = token.split(".", 1)
        expected = hmac.new(
            TOKEN_SECRET.encode(), body.encode(), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Invalid signature")
        padded = body + "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        if int(payload["expires_at"]) < int(time.time()):
            raise ValueError("Expired token")
        if payload["organization"] not in ORGANIZATIONS:
            raise ValueError("Unknown organization")
        return payload
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(401, "Invalid or expired login session")


def get_db(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Login required")
    identity = _decode_token(authorization.removeprefix("Bearer ").strip())
    if identity["organization"] in SESSION_ORGANIZATIONS:
        # Mall / Bus Station / Government Agency have their own history databases and use /api/v1/platform/* and
        # /api/v1/security/*; they never reach KU or External Research data.
        raise HTTPException(403, f"The {ORGANIZATIONS[identity['organization']]['name']} workspace uses the EVision platform API (/api/v1/platform).")
    db = open_tenant_session(identity["organization"])
    db.info["organization"] = identity["organization"]
    db.info["email"] = identity["email"]
    try:
        yield db
    finally:
        db.close()


def measurement_to_dict(row, evidence=None):
    def safe_number(value):
        if value is None:
            return None
        value = float(value)
        return value if math.isfinite(value) else None

    return {
        "id": row.id,
        "device_id": row.device_id,
        "site_id": row.site_id,
        "timestamp": row.timestamp,
        "sequence_id": row.sequence_id,
        "energy_kwh": safe_number(row.energy_kwh),
        "power_kw": safe_number(row.power_kw),
        "voltage_v": safe_number(row.voltage_v),
        "current_a": safe_number(row.current_a),
        "session_id": row.session_id,
        "received_at": row.received_at,
        "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
        "data_source": evidence.data_source if evidence else "Unrecorded in this project version",
        "energy_kind": evidence.energy_kind if evidence else "unknown",
        "energy_delta_kwh": safe_number(evidence.energy_delta_kwh) if evidence else None,
        "energy_note": evidence.energy_note if evidence else None,
        "emission_factor_kgco2e_per_kwh": safe_number(evidence.emission_factor_kgco2e_per_kwh) if evidence else None,
        "co2e_kg": safe_number(evidence.co2e_kg) if evidence else None,
    }


def quarantine_to_dict(row, evidence=None):
    def safe_number(value):
        if value is None:
            return None
        value = float(value)
        return value if math.isfinite(value) else None

    return {
        "id": row.id,
        "device_id": row.device_id,
        "site_id": row.site_id,
        "timestamp": row.timestamp,
        "sequence_id": row.sequence_id,
        "energy_kwh": safe_number(row.energy_kwh),
        "power_kw": safe_number(row.power_kw),
        "voltage_v": safe_number(row.voltage_v),
        "current_a": safe_number(row.current_a),
        "session_id": row.session_id,
        "reason": row.reason,
        "trust_score": safe_number(row.trust_score),
        "received_at": row.received_at,
        "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
        "data_source": evidence.data_source if evidence else "Unrecorded in this project version",
        "validation_result": "QUARANTINED",
    }


def forecast_gate_explanation_to_dict(row):
    if row is None:
        return None
    return {
        "method": row.method,
        "decision": row.decision,
        "summary": row.summary,
        "confidence": row.confidence,
        "expected_planning_gain_aed": row.expected_planning_gain_aed,
        "factors": row.factors or [],
    }


def forecast_to_dict(row, evidence=None, decision_evidence=None):
    gate_explanation = forecast_gate_explanation_to_dict(decision_evidence)
    if gate_explanation is not None:
        gate_explanation.update({
            "forecast_id": row.id,
            "explanation_timestamp": row.generated_at,
            "forecast_time": row.forecast_time,
            "horizon_hours": row.horizon_hours,
            "model_name": row.model_name,
            "model_version": evidence.model_version if evidence else "unknown (legacy record)",
            "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
            "data_source": evidence.data_source if evidence else "Unrecorded in this project version",
        })
    return {
        "id": row.id,
        "forecast_id": row.id,
        "site_id": row.site_id,
        "generated_at": row.generated_at,
        "forecast_time": row.forecast_time,
        "horizon_hours": row.horizon_hours,
        "p10": row.p10,
        "p50": row.p50,
        "p90": row.p90,
        "model_name": row.model_name,
        "transfer_decision": row.transfer_decision,
        "target_kind": "horizon_total_energy",
        "target_kind_label": (
            f"Legacy EVision aggregate: energy over the next {row.horizon_hours} h "
            "(not a single-target-hour forecast)"
        ),
        "model_version": evidence.model_version if evidence else "unknown (legacy record)",
        "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
        "data_source": evidence.data_source if evidence else "Unrecorded in this project version",
        "is_realtime": evidence.is_realtime if evidence else False,
        "source_measurement_id": evidence.source_measurement_id if evidence else None,
        "explanation_method": evidence.explanation_method if evidence else None,
        "explanations": evidence.explanations if evidence else None,
        "explanation_text": evidence.explanation_text if evidence else None,
        "decision_explanation": gate_explanation,
    }


def optimization_to_dict(row, evidence=None):
    result = {
        "id": row.id,
        "site_id": row.site_id,
        "forecast_id": row.forecast_id,
        "created_at": row.created_at,
        "current_chargers": row.current_chargers,
        "recommended_chargers": row.recommended_chargers,
        "added_chargers": row.added_chargers,
        "capacity_kwh_per_charger": row.capacity_kwh_per_charger,
        "charger_cost_aed": row.charger_cost_aed,
        "expected_cost_aed": row.expected_cost_aed,
        "expected_unserved_kwh": row.expected_unserved_kwh,
        "overload_probability": row.overload_probability,
        "cvar_aed": row.cvar_aed,
        "uncertainty_ratio": row.uncertainty_ratio,
        "infrastructure_decision": row.infrastructure_decision,
        "reason": row.reason,
    }
    result["assumptions"] = evidence.assumptions if evidence else None
    result["method"] = evidence.method if evidence else "unknown (legacy record)"
    result["risk_alpha"] = evidence.risk_alpha if evidence else None
    result["risk_weight"] = evidence.risk_weight if evidence else None
    result["scenario_probabilities"] = evidence.scenario_probabilities if evidence else None
    assumptions = evidence.assumptions if evidence else None
    result["decision_explanation"] = assumptions.get("decision_explanation") if isinstance(assumptions, dict) else None
    return result


@app.get("/")
def root():
    return {
        "status": "running",
        "system": "EV Decision Intelligence Platform",
        "version": "2.0.0",
    }


@app.get("/health")
def public_health():
    statuses = {}
    for organization, engine in engines.items():
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            statuses[organization] = "connected"
        except Exception as exc:
            statuses[organization] = f"unavailable: {type(exc).__name__}"
    from app.instance import EVISION_RELEASE, INSTANCE_ID
    try:
        from app.platform import store as plat_store
        st = plat_store.status()
        statuses["MALL"], statuses["BUS_STATION"], statuses["GOV_AGENCY"] = st["MALL"], st["BUS_STATION"], st["GOV_AGENCY"]
        statuses["PLATFORM"] = st["PLATFORM"]
    except Exception as exc:  # noqa: BLE001
        for k in ("MALL", "BUS_STATION", "GOV_AGENCY", "PLATFORM"):
            statuses[k] = f"unavailable: {type(exc).__name__}"
    try:
        from app.security import store as sec_store
        with sec_store.engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        statuses["SECURITY"] = "connected"
    except Exception as exc:  # noqa: BLE001
        statuses["SECURITY"] = f"unavailable: {type(exc).__name__}"
    return {
        "api": "healthy",
        "service": "EVision",
        "release": EVISION_RELEASE,
        # Hash of this copy's project folder (not secret): lets EVision.command tell this backend apart from
        # an older EVision copy that is still running on the same port.
        "instance_id": INSTANCE_ID,
        "databases": statuses,
        "timestamp": datetime.now(timezone.utc),
    }


@app.post("/api/v1/auth/login", response_model=LoginResponse)
def login(request: LoginRequest):
    account = ORGANIZATIONS[request.organization]
    if (
        not account["password"]
        or account["password"].startswith("REPLACE_WITH_")
        or not _token_secret_ready()
    ):
        raise HTTPException(
            503,
            "Set organization login passwords and EVISION_TOKEN_SECRET in .env.",
        )
    email_matches = hmac.compare_digest(
        request.email.strip().lower(), account["email"].lower()
    )
    password_matches = hmac.compare_digest(
        request.password, account["password"]
    )
    if not (email_matches and password_matches):
        from app.security import audit as _sec_audit  # v20.1: failed sign-ins (email hashed, password never logged)
        _sec_audit.record(request.organization, "auth", "login_failure", "failed", reasons=["LOGIN_FAILED"], severity="LOW",
                          detection_method="Workspace sign-in", action_taken="Sign-in refused",
                          summary=f"Failed sign-in to the {request.organization} workspace (account {_sec_audit.email_ref(request.email)})")
        raise HTTPException(401, "Incorrect email, password, or organization")

    return LoginResponse(
        access_token=_encode_token(request.organization, account["email"]),
        organization=request.organization,
        organization_name=account["name"],
        site_id=account["site_id"],
        email=account["email"],
    )


@app.get("/api/v1/auth/me")
def current_user(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Login required")
    identity = _decode_token(authorization.removeprefix("Bearer ").strip())
    organization = identity["organization"]
    account = ORGANIZATIONS[organization]
    database_name = DATABASE_NAMES[organization]
    database_number = {"KU": 1, "OTHERCOMPANY": 2, "MALL": 3, "BUS_STATION": 4, "GOV_AGENCY": 5}[organization]
    return {
        "email": identity["email"],
        "organization": organization,
        "organization_name": account["name"],
        "site_id": account["site_id"],
        "database_label": f"{account['name']} Database",
        "display_name": account["name"],
        "internal_tenant_id": organization,
        "database_name": database_name,
        "database_number": database_number,
    }


@app.get("/api/v1/health")
def health(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Login required")
    identity = _decode_token(authorization.removeprefix("Bearer ").strip())
    if identity["organization"] in SESSION_ORGANIZATIONS:
        from app.platform import store as plat_store
        db = plat_store.engine(identity["organization"]).connect()
    else:
        db = open_tenant_session(identity["organization"])
    try:
        db.execute(text("SELECT 1"))
        database_status = "connected"
    except Exception:
        database_status = "unavailable"
    finally:
        db.close()

    return {
        "api": "healthy",
        "database": database_status,
        "version": "2.0.0",
        "timestamp": datetime.now(timezone.utc),
    }


@app.get("/api/v1/integration/contracts")
def integration_contracts():
    return {
        "team1_forecast": {
            "endpoint": "POST /api/v1/forecasts",
            "required_outputs": [
                "site_id",
                "forecast_time",
                "horizon_hours",
                "p10",
                "p50",
                "p90",
                "model_name",
                "transfer_decision",
                "model_version",
                "data_mode",
                "data_source",
                "explanations (optional feature/value/contribution/direction/human_text)",
                "decision_explanation (optional gate method/decision/confidence/expected planning gain/factors)",
            ],
            "unit_assumption": (
                "LEGACY EVision contract: P10/P50/P90 on /api/v1/forecasts are kWh "
                "over the whole forecast horizon (target_kind=horizon_total_energy). "
                "Single-target-hour forecasts (h1/h6/h24 = energy in ONE "
                "hour; h24 is not next-day total) use the External Research routes "
                "/api/v1/research/* and /api/v1/team1/simulator/* with "
                "target_kind=single_hour_energy."
            ),
            "target_kind": "horizon_total_energy (legacy)",
        },
        "security_verdict": {
            "schema_only": True,
            "required_outputs": [
                "device_id",
                "site_id",
                "timestamp",
                "sequence_id",
                "accepted",
                "attack_type",
                "trust_score",
                "reason",
            ],
        },
    }


@app.post("/api/v1/measurements")
def receive_measurement(
    measurement: Measurement,
    db: Session = Depends(get_db),
):
    started = time.perf_counter()

    assert_site_access(db, measurement.site_id)

    try:
        max_power_kw = float(os.getenv("EVISION_MAX_POWER_KW", "50"))
        if not math.isfinite(max_power_kw) or max_power_kw <= 0:
            raise ValueError
    except ValueError:
        raise HTTPException(
            503,
            "EVISION_MAX_POWER_KW must be a finite positive value.",
        )
    accepted, reasons, trust_score = validate_measurement(
        measurement,
        max_power_kw=max_power_kw,
    )
    duplicate = (
        db.query(MeasurementDB)
        .filter(
            MeasurementDB.site_id == measurement.site_id,
            MeasurementDB.device_id == measurement.device_id,
            MeasurementDB.sequence_id == measurement.sequence_id,
        )
        .first()
    )
    if duplicate is not None:
        accepted = False
        reasons.append("DUPLICATE_SEQUENCE")
        trust_score = min(trust_score, 0.20)

    timestamp = measurement.timestamp
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    profile, _, emission_factor = active_energy_mix(db, measurement.site_id)
    data_source = (measurement.data_source or "REST API").strip()[:255]

    if accepted:
        previous_energy = None
        if measurement.energy_kind == "cumulative":
            previous = (
                db.query(MeasurementDB)
                .filter(
                    MeasurementDB.site_id == measurement.site_id,
                    MeasurementDB.device_id == measurement.device_id,
                    MeasurementDB.session_id == measurement.session_id,
                    MeasurementDB.timestamp < timestamp,
                )
                .order_by(MeasurementDB.timestamp.desc(), MeasurementDB.id.desc())
                .first()
            )
            previous_energy = previous.energy_kwh if previous else None
        delta_kwh, energy_note = energy_increment(
            measurement.energy_kwh, previous_energy, measurement.energy_kind
        )
        row = MeasurementDB(
            device_id=measurement.device_id,
            site_id=measurement.site_id,
            timestamp=timestamp,
            sequence_id=measurement.sequence_id,
            energy_kwh=measurement.energy_kwh,
            power_kw=measurement.power_kw,
            voltage_v=measurement.voltage_v,
            current_a=measurement.current_a,
            session_id=measurement.session_id,
        )
        db.add(row)
        db.flush()
        db.add(MeasurementEvidenceDB(
            measurement_id=row.id,
            site_id=measurement.site_id,
            timestamp=timestamp,
            data_mode=measurement.data_mode,
            data_source=data_source,
            energy_kind=measurement.energy_kind,
            energy_delta_kwh=delta_kwh,
            energy_note=energy_note,
            grid_profile_id=profile.id,
            emission_factor_kgco2e_per_kwh=emission_factor,
            co2e_kg=calculate_emissions(delta_kwh, emission_factor),
        ))
        db.commit()
        db.refresh(row)

        return {
            "status": "accepted",
            "database_id": row.id,
            "trust_score": trust_score,
            "validation_result": "ACCEPTED",
            "energy_kind": measurement.energy_kind,
            "energy_delta_kwh": round(delta_kwh, 6),
            "energy_note": energy_note,
            "emission_factor_kgco2e_per_kwh": emission_factor,
            "co2e_kg": round(calculate_emissions(delta_kwh, emission_factor), 6),
            "grid_profile_id": profile.id,
            "processing_latency_ms": round(
                (time.perf_counter() - started) * 1000,
                3,
            ),
        }

    quarantine = QuarantinedMeasurementDB(
        device_id=measurement.device_id,
        site_id=measurement.site_id,
        timestamp=timestamp,
        sequence_id=measurement.sequence_id,
        energy_kwh=measurement.energy_kwh,
        power_kw=measurement.power_kw,
        voltage_v=measurement.voltage_v,
        current_a=measurement.current_a,
        session_id=measurement.session_id,
        reason=", ".join(reasons),
        trust_score=trust_score,
    )

    alert = SecurityAlertDB(
        device_id=measurement.device_id,
        site_id=measurement.site_id,
        alert_type=reasons[0],
        severity=(
            "CRITICAL"
            if "POWER_OUT_OF_RANGE" in reasons and measurement.power_kw >= 200
            else "HIGH"
        ),
        description=(
            f"Measured power {measurement.power_kw:g} kW; energy "
            f"{measurement.energy_kwh:g} kWh; measurement seq "
            f"{measurement.sequence_id} at {timestamp.isoformat()} "
            f"quarantined: {', '.join(reasons)}"
        ),
        status="OPEN",
    )
    event_payload = {
        "organization": db.info["organization"],
        "site_id": measurement.site_id,
        "device_id": measurement.device_id,
        "sequence_id": measurement.sequence_id,
        "timestamp": timestamp.isoformat(),
        "reason": sorted(set(reasons)),
    }
    event_key = hashlib.sha256(
        json.dumps(event_payload, sort_keys=True).encode("utf-8")
    ).hexdigest()
    prior_event = db.query(SecurityEventDB).filter(SecurityEventDB.event_key == event_key).first()
    db.add(quarantine)
    db.flush()
    db.add(MeasurementEvidenceDB(
        quarantine_id=quarantine.id,
        site_id=measurement.site_id,
        timestamp=timestamp,
        data_mode=measurement.data_mode,
        data_source=data_source,
        energy_kind=measurement.energy_kind,
        energy_delta_kwh=0.0,
        energy_note="Quarantined readings are excluded from energy and emissions totals.",
        grid_profile_id=profile.id,
        emission_factor_kgco2e_per_kwh=emission_factor,
        co2e_kg=0.0,
    ))
    if prior_event is None:
        db.add(alert)
        db.flush()
        db.add(SecurityEventDB(event_key=event_key, alert_id=alert.id))
    db.commit()
    db.refresh(quarantine)
    alert_id = prior_event.alert_id if prior_event else alert.id
    from app.security import audit as _sec_audit  # v20.1 runtime security log (never raises)
    _method, _sev = _sec_audit.legacy_reason_info(reasons)
    _sec_audit.record(
        db.info["organization"], "legacy_measurements", "measurement_verdict", "quarantined", reasons=sorted(set(reasons)),
        severity=_sev, detection_method=_method, action_taken="Quarantined — excluded from energy, emissions and forecasting",
        requires_review=True, is_test=("ACCEPTANCE_TEST" in data_source or "pipeline-check" in data_source),
        device_id=measurement.device_id[:160], site_id=measurement.site_id, source_time=timestamp,
        energy_kwh=measurement.energy_kwh, trust_score=trust_score,
        summary=(f"{measurement.device_id}: sequence {measurement.sequence_id} at {timestamp.isoformat()} quarantined "
                 f"({', '.join(reasons)}) — user-session authenticated, not device-signed"),
        details={"alert_id": alert_id, "data_source": data_source[:120]})

    return {
        "status": "quarantined",
        "database_id": quarantine.id,
        "reason": reasons,
        "trust_score": trust_score,
        "validation_result": "QUARANTINED",
        "alert_id": alert_id,
        "alert_created": prior_event is None,
        "processing_latency_ms": round(
            (time.perf_counter() - started) * 1000,
            3,
        ),
    }


@app.get("/api/v1/sites")
def get_sites(db: Session = Depends(get_db)):
    return [_site_for_organization(db.info["organization"])]


@app.get("/api/v1/measurements")
def get_measurements(
    limit: int = Query(default=200, ge=1, le=5000),
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    query = db.query(MeasurementDB).filter(MeasurementDB.site_id == site_id)
    rows = query.order_by(MeasurementDB.id.desc()).limit(limit).all()
    ids = [row.id for row in rows]
    evidence_rows = db.query(MeasurementEvidenceDB).filter(
        MeasurementEvidenceDB.measurement_id.in_(ids)
    ).all() if ids else []
    evidence_by_id = {row.measurement_id: row for row in evidence_rows}
    return [measurement_to_dict(row, evidence_by_id.get(row.id)) for row in rows]


@app.get("/api/v1/measurements/latest")
def get_latest_measurement(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    row = (
        db.query(MeasurementDB)
        .filter(MeasurementDB.site_id == site_id)
        .order_by(MeasurementDB.timestamp.desc(), MeasurementDB.id.desc())
        .first()
    )
    evidence = (
        db.query(MeasurementEvidenceDB)
        .filter(MeasurementEvidenceDB.measurement_id == row.id)
        .first()
        if row else None
    )
    return measurement_to_dict(row, evidence) if row else None


@app.get("/api/v1/measurements/timeseries")
def get_measurement_timeseries(
    site_id: Optional[str] = None,
    period: Literal["day", "month", "year"] = "day",
    db: Session = Depends(get_db),
):
    """
    day   -> hourly buckets, last 24 h
    month -> daily buckets, last 30 d
    year  -> monthly buckets, last 365 d
    """
    site_id = requested_site(db, site_id)
    now = datetime.now(timezone.utc)

    if period == "day":
        start_time = now - timedelta(hours=24)
        bucket_unit = "hour"
    elif period == "month":
        start_time = now - timedelta(days=30)
        bucket_unit = "day"
    else:
        start_time = now - timedelta(days=365)
        bucket_unit = "month"

    bucket = func.date_trunc(
        bucket_unit,
        MeasurementDB.timestamp,
    ).label("bucket")

    rows = (
        db.query(
            bucket,
            func.avg(MeasurementDB.power_kw).label("avg_power_kw"),
            func.max(MeasurementDB.power_kw).label("peak_power_kw"),
            func.count(MeasurementDB.id).label("sample_count"),
        )
        .filter(
            MeasurementDB.site_id == site_id,
            MeasurementDB.timestamp >= start_time,
        )
        .group_by(bucket)
        .order_by(bucket.asc())
        .all()
    )

    return [
        {
            "bucket": row.bucket,
            "avg_power_kw": round(float(row.avg_power_kw), 3)
            if row.avg_power_kw is not None
            else None,
            "peak_power_kw": round(float(row.peak_power_kw), 3)
            if row.peak_power_kw is not None
            else None,
            "sample_count": int(row.sample_count),
        }
        for row in rows
    ]


@app.get("/api/v1/quarantine")
def get_quarantine(
    limit: int = Query(default=100, ge=1, le=5000),
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    query = db.query(QuarantinedMeasurementDB).filter(
        QuarantinedMeasurementDB.site_id == site_id
    )

    rows = (
        query
        .order_by(QuarantinedMeasurementDB.id.desc())
        .limit(limit)
        .all()
    )
    ids = [row.id for row in rows]
    evidence_rows = db.query(MeasurementEvidenceDB).filter(
        MeasurementEvidenceDB.quarantine_id.in_(ids)
    ).all() if ids else []
    evidence_by_id = {row.quarantine_id: row for row in evidence_rows}
    return [quarantine_to_dict(row, evidence_by_id.get(row.id)) for row in rows]


@app.get("/api/v1/alerts")
def get_alerts(
    limit: int = Query(default=100, ge=1, le=5000),
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    query = db.query(SecurityAlertDB).filter(SecurityAlertDB.site_id == site_id)

    rows = query.order_by(SecurityAlertDB.id.desc()).limit(limit).all()

    return [
        {
            "id": row.id,
            "device_id": row.device_id,
            "site_id": row.site_id,
            "timestamp": row.timestamp,
            "alert_type": row.alert_type,
            "severity": row.severity,
            "description": row.description,
            "status": row.status,
        }
        for row in rows
    ]


@app.put("/api/v1/alerts/{alert_id}/status")
def update_alert_status(
    alert_id: int,
    update: AlertStatusUpdate,
    db: Session = Depends(get_db),
):
    row = (
        db.query(SecurityAlertDB)
        .filter(SecurityAlertDB.id == alert_id)
        .first()
    )
    if row is None or row.site_id != _site_for_organization(db.info["organization"]):
        raise HTTPException(404, "Security alert not found")

    row.status = update.status
    db.commit()
    db.refresh(row)

    return {"id": row.id, "status": row.status}


@app.post("/api/v1/forecasts")
def create_forecast(
    forecast: Forecast,
    db: Session = Depends(get_db),
):
    """
    Team 1 generates the forecast.
    Platform only validates, stores, displays and consumes it.
    """
    if forecast.target_kind != "horizon_total_energy":
        raise HTTPException(
            422,
            "This legacy route stores energy over the whole horizon. Single-target-hour "
            "Research forecasts must use the External Research / simulator contract.",
        )
    if not (forecast.p10 <= forecast.p50 <= forecast.p90):
        raise HTTPException(
            422,
            "Forecast must satisfy P10 <= P50 <= P90",
        )
    if not all(math.isfinite(value) for value in (forecast.p10, forecast.p50, forecast.p90)):
        raise HTTPException(422, "Forecast quantiles must be finite numbers")
    for feature in forecast.explanations or []:
        if not math.isfinite(feature.contribution):
            raise HTTPException(422, "Explanation contributions must be finite numbers")
    if forecast.decision_explanation is not None:
        if forecast.decision_explanation.decision != forecast.transfer_decision:
            raise HTTPException(422, "Decision explanation must match transfer_decision")
        for feature in forecast.decision_explanation.factors:
            if not math.isfinite(feature.contribution):
                raise HTTPException(422, "Decision explanation contributions must be finite numbers")

    assert_site_access(db, forecast.site_id)
    row = ForecastDB(
        site_id=forecast.site_id,
        forecast_time=forecast.forecast_time,
        horizon_hours=forecast.horizon_hours,
        p10=forecast.p10,
        p50=forecast.p50,
        p90=forecast.p90,
        model_name=forecast.model_name,
        transfer_decision=forecast.transfer_decision,
    )
    db.add(row)
    db.flush()
    explanation_rows = [
        item.model_dump(mode="json") if hasattr(item, "model_dump") else item.dict()
        for item in (forecast.explanations or [])
    ]
    evidence = ForecastEvidenceDB(
        forecast_id=row.id,
        model_version=forecast.model_version or "unspecified",
        data_mode=forecast.data_mode,
        data_source=(forecast.data_source or f"research input; declared mode {forecast.data_mode}")[:255],
        is_realtime=False,
        explanation_method=forecast.explanation_method,
        explanations=explanation_rows or None,
        explanation_text=forecast.explanation_text,
    )
    db.add(evidence)
    gate_evidence = None
    if forecast.decision_explanation is not None:
        gate_explanation = forecast.decision_explanation
        gate_evidence = ForecastDecisionExplanationDB(
            forecast_id=row.id,
            method=gate_explanation.method,
            decision=gate_explanation.decision,
            summary=gate_explanation.summary,
            confidence=gate_explanation.confidence,
            expected_planning_gain_aed=gate_explanation.expected_planning_gain_aed,
            factors=[
                item.model_dump(mode="json") if hasattr(item, "model_dump") else item.dict()
                for item in gate_explanation.factors
            ],
        )
        db.add(gate_evidence)
    db.commit()
    db.refresh(row)

    return {
        "status": "stored",
        "forecast_id": row.id,
        "site_id": row.site_id,
        "transfer_decision": row.transfer_decision,
        "model_name": row.model_name,
        "model_version": evidence.model_version,
        "data_mode": evidence.data_mode,
        "decision_explanation": forecast_gate_explanation_to_dict(gate_evidence),
    }


@app.get("/api/v1/forecasts")
def get_forecasts(
    limit: int = Query(default=100, ge=1, le=5000),
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    query = db.query(ForecastDB).filter(ForecastDB.site_id == site_id)

    rows = query.order_by(ForecastDB.generated_at.desc(), ForecastDB.id.desc()).limit(limit).all()
    ids = [row.id for row in rows]
    evidence_rows = db.query(ForecastEvidenceDB).filter(
        ForecastEvidenceDB.forecast_id.in_(ids)
    ).all() if ids else []
    evidence_by_id = {row.forecast_id: row for row in evidence_rows}
    gate_rows = db.query(ForecastDecisionExplanationDB).filter(
        ForecastDecisionExplanationDB.forecast_id.in_(ids)
    ).all() if ids else []
    gate_by_id = {row.forecast_id: row for row in gate_rows}
    return [
        forecast_to_dict(row, evidence_by_id.get(row.id), gate_by_id.get(row.id))
        for row in rows
    ]


@app.get("/api/v1/forecasts/latest")
def get_latest_forecast(
    site_id: Optional[str] = None,
    horizon_hours: Optional[int] = Query(default=None, ge=1, le=8760),
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    query = db.query(ForecastDB).filter(ForecastDB.site_id == site_id)
    if horizon_hours is not None:
        query = query.filter(ForecastDB.horizon_hours == horizon_hours)
    row = query.order_by(ForecastDB.generated_at.desc(), ForecastDB.id.desc()).first()
    evidence = (
        db.query(ForecastEvidenceDB)
        .filter(ForecastEvidenceDB.forecast_id == row.id)
        .first()
        if row else None
    )
    gate_evidence = (
        db.query(ForecastDecisionExplanationDB)
        .filter(ForecastDecisionExplanationDB.forecast_id == row.id)
        .first()
        if row else None
    )
    return forecast_to_dict(row, evidence, gate_evidence) if row else None


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@app.post("/api/v1/forecasts/realtime")
def refresh_realtime_forecasts(
    request: RealtimeForecastRequest,
    db: Session = Depends(get_db),
):
    """Persist/reuse 1 h, 6 h, and 24 h transparent forecasts from accepted data."""
    assert_site_access(db, request.site_id)
    measurements = (
        db.query(MeasurementDB)
        .filter(MeasurementDB.site_id == request.site_id)
        .order_by(MeasurementDB.timestamp.desc(), MeasurementDB.id.desc())
        .limit(500)
        .all()
    )
    if not measurements:
        return {"site_id": request.site_id, "status": "NO_ACCEPTED_DATA", "forecasts": []}

    ids = [row.id for row in measurements]
    evidence_rows = db.query(MeasurementEvidenceDB).filter(
        MeasurementEvidenceDB.measurement_id.in_(ids)
    ).all()
    evidence_by_id = {row.measurement_id: row for row in evidence_rows}
    inputs = []
    for row in reversed(measurements):
        evidence = evidence_by_id.get(row.id)
        inputs.append({
            "id": row.id,
            "timestamp": row.timestamp,
            "power_kw": row.power_kw,
            "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
        })

    latest_measurement_id = measurements[0].id
    now = datetime.now(timezone.utc)
    results = []
    for horizon in (1, 6, 24):
        existing = (
            db.query(ForecastDB, ForecastEvidenceDB)
            .join(ForecastEvidenceDB, ForecastEvidenceDB.forecast_id == ForecastDB.id)
            .filter(
                ForecastDB.site_id == request.site_id,
                ForecastDB.horizon_hours == horizon,
                ForecastEvidenceDB.is_realtime.is_(True),
                ForecastEvidenceDB.source_measurement_id == latest_measurement_id,
            )
            .order_by(ForecastDB.id.desc())
            .first()
        )
        if existing:
            forecast_row, evidence = existing
            results.append(forecast_to_dict(forecast_row, evidence))
            continue

        try:
            calculated = infer_forecast(
                inputs,
                horizon,
                now,
                os.getenv("EVISION_TIMEZONE", "Asia/Dubai"),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        forecast_row = ForecastDB(
            site_id=request.site_id,
            forecast_time=calculated["forecast_time"],
            horizon_hours=horizon,
            p10=calculated["p10"],
            p50=calculated["p50"],
            p90=calculated["p90"],
            model_name=calculated["model_name"],
            transfer_decision="ABSTAIN",
        )
        db.add(forecast_row)
        db.flush()
        evidence = ForecastEvidenceDB(
            forecast_id=forecast_row.id,
            model_version=calculated["model_version"],
            data_mode=calculated["data_mode"],
            data_source=calculated["data_source"][:255],
            is_realtime=True,
            source_measurement_id=calculated["source_measurement_id"],
            explanation_method=calculated["explanation_method"],
            explanations=calculated["explanations"],
            explanation_text=calculated["explanation_text"],
        )
        db.add(evidence)
        db.commit()
        db.refresh(forecast_row)
        results.append(forecast_to_dict(forecast_row, evidence))
    return {
        "site_id": request.site_id,
        "status": "UPDATED_FROM_ACCEPTED_MEASUREMENTS",
        "generated_at": now,
        "source_measurement_id": latest_measurement_id,
        "data_source": results[0]["data_source"] if results else None,
        "forecasts": results,
    }


@app.get("/api/v1/forecasts/evaluation")
def get_forecast_evaluation(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Score only completed forecasts with measurements spanning the same window."""
    site_id = requested_site(db, site_id)
    now = datetime.now(timezone.utc)
    forecasts = (
        db.query(ForecastDB)
        .filter(ForecastDB.site_id == site_id, ForecastDB.forecast_time <= now)
        .order_by(ForecastDB.id.desc())
        .limit(1000)
        .all()
    )
    details = []
    for forecast_row in forecasts:
        generated = _utc(forecast_row.generated_at)
        end = _utc(forecast_row.forecast_time)
        if generated is None or end is None:
            continue
        readings = (
            db.query(MeasurementDB)
            .filter(
                MeasurementDB.site_id == site_id,
                MeasurementDB.timestamp > generated,
                MeasurementDB.timestamp <= end,
            )
            .order_by(MeasurementDB.timestamp.asc())
            .all()
        )
        if not is_aligned_measurement_window(
            [row.timestamp for row in readings], generated, end
        ):
            continue
        reading_ids = [row.id for row in readings]
        audits = db.query(MeasurementEvidenceDB).filter(
            MeasurementEvidenceDB.measurement_id.in_(reading_ids)
        ).all()
        energy_by_id = {row.measurement_id: row.energy_delta_kwh for row in audits}
        if len(energy_by_id) != len(readings):
            continue
        actual_energy = sum(energy_by_id[row.id] for row in readings)
        evidence = db.query(ForecastEvidenceDB).filter(
            ForecastEvidenceDB.forecast_id == forecast_row.id
        ).first()
        details.append({
            "forecast_id": forecast_row.id,
            "horizon_hours": forecast_row.horizon_hours,
            "generated_at": forecast_row.generated_at,
            "forecast_time": forecast_row.forecast_time,
            "model_name": forecast_row.model_name,
            "model_version": evidence.model_version if evidence else "unknown",
            "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
            "p50_kwh": forecast_row.p50,
            "actual_energy_kwh": actual_energy,
            "error_kwh": actual_energy - forecast_row.p50,
            "sample_count": len(readings),
        })
    by_horizon = {}
    for horizon in (1, 6, 24):
        rows = [row for row in details if row["horizon_hours"] == horizon]
        errors = [row["error_kwh"] for row in rows]
        abs_pct = [
            200.0 * abs(row["actual_energy_kwh"] - row["p50_kwh"])
            / max(abs(row["actual_energy_kwh"]) + abs(row["p50_kwh"]), 1e-9)
            for row in rows
        ]
        by_horizon[str(horizon)] = {
            "n_aligned_forecasts": len(rows),
            "mae_kwh": sum(abs(error) for error in errors) / len(errors) if errors else None,
            "rmse_kwh": math.sqrt(sum(error * error for error in errors) / len(errors)) if errors else None,
            "smape_percent": sum(abs_pct) / len(abs_pct) if abs_pct else None,
            "current_error_kwh": errors[0] if errors else None,
        }
    return {
        "site_id": site_id,
        "alignment": (
            "Completed forecast window only; at least three distinct actual "
            "timestamps must cover both boundaries within two sampling steps "
            "and contain no internal gap over three sampling steps."
        ),
        "metrics_by_horizon": by_horizon,
        "aligned_forecasts": details,
    }


@app.get("/api/v1/forecasts/{forecast_id}/explanation")
def get_forecast_explanation(forecast_id: int, db: Session = Depends(get_db)):
    forecast_row = db.query(ForecastDB).filter(ForecastDB.id == forecast_id).first()
    if forecast_row is None or forecast_row.site_id != _site_for_organization(db.info["organization"]):
        raise HTTPException(404, "Forecast not found")
    evidence = db.query(ForecastEvidenceDB).filter(
        ForecastEvidenceDB.forecast_id == forecast_id
    ).first()
    gate_evidence = db.query(ForecastDecisionExplanationDB).filter(
        ForecastDecisionExplanationDB.forecast_id == forecast_id
    ).first()
    if (evidence is None or not evidence.explanations) and gate_evidence is None:
        raise HTTPException(404, "No feature or transfer-gate explanation was provided for this forecast")
    return {
        "forecast_id": forecast_id,
        "site_id": forecast_row.site_id,
        "explanation_timestamp": forecast_row.generated_at,
        "forecast_time": forecast_row.forecast_time,
        "horizon_hours": forecast_row.horizon_hours,
        "model_name": forecast_row.model_name,
        "model_version": evidence.model_version if evidence else "unknown (legacy record)",
        "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
        "data_source": evidence.data_source if evidence else "Unrecorded in this project version",
        "method": evidence.explanation_method if evidence else None,
        "summary": evidence.explanation_text if evidence else None,
        "features": evidence.explanations if evidence else None,
        "decision_explanation": forecast_gate_explanation_to_dict(gate_evidence),
    }


def _infrastructure_evidence_for(organization: str) -> dict:
    """Evidence class of the infrastructure behind a legacy optimization run."""
    if organization == "KU":
        return {
            "profile_id": "KU_MAIN_FACILITIES_LIST",
            "charger_inventory": "VERIFIED (facilities list)",
            "planner_inputs": "USER-ENTERED / ILLUSTRATIVE (capacity per charger, cost, penalties)",
            "feeder_limit": "UNKNOWN",
            "status": "ENGINEERING REVIEW REQUIRED",
        }
    return {
        "profile_id": None,
        "charger_inventory": "SCENARIO",
        "planner_inputs": "USER-ENTERED / ILLUSTRATIVE",
        "feeder_limit": "UNKNOWN",
        "status": "CONDITIONAL RESEARCH RESULT — use /api/v1/research/planning/runs for External Research",
    }


def _latest_forecast_or_404(site_id: str, db: Session):
    assert_site_access(db, site_id)
    row = (
        db.query(ForecastDB)
        .filter(ForecastDB.site_id == site_id)
        .order_by(ForecastDB.generated_at.desc(), ForecastDB.id.desc())
        .first()
    )
    if row is None:
        raise HTTPException(
            404,
            f"No forecast found for site {site_id}",
        )
    return row


def _optimizer_kwargs(forecast, request):
    return dict(
        p10=forecast.p10,
        p50=forecast.p50,
        p90=forecast.p90,
        transfer_decision=forecast.transfer_decision,
        current_chargers=request.current_chargers,
        max_additional_chargers=request.max_additional_chargers,
        capacity_kwh_per_charger=request.capacity_kwh_per_charger,
        charger_cost_aed=request.charger_cost_aed,
        unserved_penalty_aed_per_kwh=(
            request.unserved_penalty_aed_per_kwh
        ),
        overload_penalty_aed=request.overload_penalty_aed,
        risk_alpha=request.risk_alpha,
        risk_weight=request.risk_weight,
        monitor_uncertainty_threshold=(
            request.monitor_uncertainty_threshold
        ),
    )


@app.post("/api/v1/optimize")
def run_optimization(
    request: OptimizationRequest,
    db: Session = Depends(get_db),
):
    forecast = _latest_forecast_or_404(request.site_id, db)
    forecast_evidence = db.query(ForecastEvidenceDB).filter(
        ForecastEvidenceDB.forecast_id == forecast.id
    ).first()
    gate_evidence = db.query(ForecastDecisionExplanationDB).filter(
        ForecastDecisionExplanationDB.forecast_id == forecast.id
    ).first()

    result = optimize_infrastructure(
        **_optimizer_kwargs(forecast, request),
        method="cvar",
    )

    optimization = OptimizationResultDB(
        site_id=request.site_id,
        forecast_id=forecast.id,
        current_chargers=request.current_chargers,
        recommended_chargers=result["recommended_chargers"],
        added_chargers=result["added_chargers"],
        capacity_kwh_per_charger=request.capacity_kwh_per_charger,
        charger_cost_aed=request.charger_cost_aed,
        expected_cost_aed=result["expected_cost_aed"],
        expected_unserved_kwh=result["expected_unserved_kwh"],
        overload_probability=result["overload_probability"],
        cvar_aed=result["cvar_aed"],
        uncertainty_ratio=result["uncertainty_ratio"],
        infrastructure_decision=result["infrastructure_decision"],
        reason=result["reason"],
    )
    db.add(optimization)
    db.flush()
    assumptions = {
        "current_chargers": request.current_chargers,
        "max_additional_chargers": request.max_additional_chargers,
        "capacity_kwh_per_charger": request.capacity_kwh_per_charger,
        "charger_cost_aed": request.charger_cost_aed,
        "unserved_penalty_aed_per_kwh": request.unserved_penalty_aed_per_kwh,
        "overload_penalty_aed": request.overload_penalty_aed,
        "forecast_id": forecast.id,
        "forecast_horizon_hours": forecast.horizon_hours,
        "forecast_p10_kwh": forecast.p10,
        "forecast_p50_kwh": forecast.p50,
        "forecast_p90_kwh": forecast.p90,
    }
    decision_explanation = dict(result["decision_explanation"])
    decision_explanation.update({
        "forecast_id": forecast.id,
        "optimization_id": optimization.id,
        "explanation_timestamp": datetime.now(timezone.utc).isoformat(),
        "forecast_time": forecast.forecast_time,
        "horizon_hours": forecast.horizon_hours,
        "model_name": forecast.model_name,
        "model_version": forecast_evidence.model_version if forecast_evidence else "unknown (legacy record)",
        "data_mode": forecast_evidence.data_mode if forecast_evidence else "UNKNOWN (legacy record)",
        "data_source": forecast_evidence.data_source if forecast_evidence else "Unrecorded in this project version",
        "upstream_transfer_gate": (
            {
                "status": "EXPLANATION_PROVIDED",
                **forecast_gate_explanation_to_dict(gate_evidence),
            }
            if gate_evidence else {
                "status": "NOT_PROVIDED",
                "decision": forecast.transfer_decision,
                "summary": (
                    "EVision used the forecast's transfer_decision field as an input. "
                    "The upstream transfer model did not provide its own explanation, "
                    "so EVision cannot explain why it selected this transfer action."
                ),
            }
        ),
    })
    # v17 bug fix: forecast_time is a datetime and broke JSON persistence on
    # both SQLite and PostgreSQL. Serialize the trace to JSON-safe values.
    decision_explanation = json.loads(json.dumps(decision_explanation, default=str))
    assumptions["decision_explanation"] = decision_explanation
    assumptions["target_kind"] = "horizon_total_energy (legacy EVision forecast contract)"
    assumptions["infrastructure_evidence"] = _infrastructure_evidence_for(db.info["organization"])
    assumptions = json.loads(json.dumps(assumptions, default=str))
    result["decision_explanation"] = decision_explanation
    db.add(OptimizationEvidenceDB(
        optimization_id=optimization.id,
        method="cvar",
        risk_alpha=request.risk_alpha,
        risk_weight=request.risk_weight,
        scenario_probabilities=result["scenario_probabilities"],
        assumptions=assumptions,
    ))
    db.commit()
    db.refresh(optimization)

    measurement_count = (
        db.query(MeasurementDB)
        .filter(MeasurementDB.site_id == request.site_id)
        .count()
    )
    quarantined_count = (
        db.query(QuarantinedMeasurementDB)
        .filter(
            QuarantinedMeasurementDB.site_id == request.site_id
        )
        .count()
    )
    total = measurement_count + quarantined_count
    # PLATFORM PLACEHOLDER ONLY. Replace with Security's final score.
    data_trust_score = (
        measurement_count / total if total > 0 else None
    )

    provenance = DecisionProvenanceDB(
        site_id=request.site_id,
        forecast_id=forecast.id,
        optimization_id=optimization.id,
        measurement_count=measurement_count,
        data_trust_score=data_trust_score,
        p10=forecast.p10,
        p50=forecast.p50,
        p90=forecast.p90,
        model_name=forecast.model_name,
        transfer_decision=forecast.transfer_decision,
        current_chargers=request.current_chargers,
        recommended_chargers=result["recommended_chargers"],
        expected_cost_aed=result["expected_cost_aed"],
        expected_unserved_kwh=result["expected_unserved_kwh"],
        overload_probability=result["overload_probability"],
        cvar_aed=result["cvar_aed"],
        final_decision=result["infrastructure_decision"],
        reason=result["reason"],
    )
    db.add(provenance)
    db.commit()
    db.refresh(provenance)

    return {
        "optimization_id": optimization.id,
        "provenance_id": provenance.id,
        "forecast_id": forecast.id,
        "site_id": request.site_id,
        "forecast": {
            "p10": forecast.p10,
            "p50": forecast.p50,
            "p90": forecast.p90,
            "horizon_hours": forecast.horizon_hours,
            "model_name": forecast.model_name,
            "transfer_decision": forecast.transfer_decision,
        },
        "assumptions": assumptions,
        "risk_alpha": request.risk_alpha,
        "risk_weight": request.risk_weight,
        **result,
    }


@app.post("/api/v1/optimize/compare")
def compare_optimization_methods(
    request: OptimizationRequest,
    db: Session = Depends(get_db),
):
    forecast = _latest_forecast_or_404(request.site_id, db)

    return {
        "site_id": request.site_id,
        "forecast_id": forecast.id,
        **compare_methods(
            **_optimizer_kwargs(forecast, request)
        ),
    }


@app.post("/api/v1/optimize/sensitivity")
def run_sensitivity(
    request: OptimizationRequest,
    db: Session = Depends(get_db),
):
    forecast = _latest_forecast_or_404(request.site_id, db)
    kwargs = _optimizer_kwargs(forecast, request)

    # sensitivity_analysis has its own alpha/weight grid
    kwargs.pop("risk_alpha")
    kwargs.pop("risk_weight")

    rows = sensitivity_analysis(
        **kwargs,
        alphas=[0.80, 0.90, 0.95],
        risk_weights=[0.0, 0.25, 0.50, 1.00],
    )

    return {
        "site_id": request.site_id,
        "forecast_id": forecast.id,
        "rows": rows,
    }


@app.get("/api/v1/optimizations")
def get_optimizations(
    site_id: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=5000),
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    query = db.query(OptimizationResultDB).filter(OptimizationResultDB.site_id == site_id)

    rows = (
        query
        .order_by(OptimizationResultDB.id.desc())
        .limit(limit)
        .all()
    )
    ids = [row.id for row in rows]
    evidence_rows = db.query(OptimizationEvidenceDB).filter(
        OptimizationEvidenceDB.optimization_id.in_(ids)
    ).all() if ids else []
    evidence_by_id = {row.optimization_id: row for row in evidence_rows}
    return [optimization_to_dict(row, evidence_by_id.get(row.id)) for row in rows]


@app.get("/api/v1/optimizations/latest")
def get_latest_optimization(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    row = (
        db.query(OptimizationResultDB)
        .filter(OptimizationResultDB.site_id == site_id)
        .order_by(OptimizationResultDB.id.desc())
        .first()
    )
    evidence = (
        db.query(OptimizationEvidenceDB)
        .filter(OptimizationEvidenceDB.optimization_id == row.id)
        .first()
        if row else None
    )
    return optimization_to_dict(row, evidence) if row else None


def provenance_to_dict(row, forecast=None, forecast_evidence=None, optimization_evidence=None):
    result = {
        "id": row.id,
        "site_id": row.site_id,
        "created_at": row.created_at,
        "forecast_id": row.forecast_id,
        "optimization_id": row.optimization_id,
        "measurement_count": row.measurement_count,
        "data_trust_score": row.data_trust_score,
        "p10": row.p10,
        "p50": row.p50,
        "p90": row.p90,
        "model_name": row.model_name,
        "transfer_decision": row.transfer_decision,
        "current_chargers": row.current_chargers,
        "recommended_chargers": row.recommended_chargers,
        "expected_cost_aed": row.expected_cost_aed,
        "expected_unserved_kwh": row.expected_unserved_kwh,
        "overload_probability": row.overload_probability,
        "cvar_aed": row.cvar_aed,
        "final_decision": row.final_decision,
        "reason": row.reason,
    }
    result["forecast_time"] = forecast.forecast_time if forecast else None
    result["horizon_hours"] = forecast.horizon_hours if forecast else None
    result["model_version"] = forecast_evidence.model_version if forecast_evidence else None
    result["data_mode"] = forecast_evidence.data_mode if forecast_evidence else "UNKNOWN (legacy record)"
    result["data_source"] = forecast_evidence.data_source if forecast_evidence else "Unrecorded in this project version"
    result["optimization_method"] = optimization_evidence.method if optimization_evidence else None
    result["risk_alpha"] = optimization_evidence.risk_alpha if optimization_evidence else None
    result["risk_weight"] = optimization_evidence.risk_weight if optimization_evidence else None
    result["assumptions"] = optimization_evidence.assumptions if optimization_evidence else None
    assumptions = optimization_evidence.assumptions if optimization_evidence else None
    result["decision_explanation"] = assumptions.get("decision_explanation") if isinstance(assumptions, dict) else None
    return result


def _provenance_with_evidence(row, db):
    forecast = db.query(ForecastDB).filter(ForecastDB.id == row.forecast_id).first()
    forecast_evidence = db.query(ForecastEvidenceDB).filter(
        ForecastEvidenceDB.forecast_id == row.forecast_id
    ).first()
    optimization_evidence = db.query(OptimizationEvidenceDB).filter(
        OptimizationEvidenceDB.optimization_id == row.optimization_id
    ).first()
    return provenance_to_dict(row, forecast, forecast_evidence, optimization_evidence)


@app.get("/api/v1/provenance")
def get_provenance_history(
    site_id: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=5000),
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    query = db.query(DecisionProvenanceDB).filter(DecisionProvenanceDB.site_id == site_id)

    rows = (
        query
        .order_by(DecisionProvenanceDB.id.desc())
        .limit(limit)
        .all()
    )
    return [_provenance_with_evidence(row, db) for row in rows]


@app.get("/api/v1/provenance/latest")
def get_latest_provenance(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    row = (
        db.query(DecisionProvenanceDB)
        .filter(DecisionProvenanceDB.site_id == site_id)
        .order_by(DecisionProvenanceDB.id.desc())
        .first()
    )
    return _provenance_with_evidence(row, db) if row else None


@app.get("/api/v1/evidence/passport/latest")
def get_evidence_passport(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    provenance = (
        db.query(DecisionProvenanceDB)
        .filter(DecisionProvenanceDB.site_id == site_id)
        .order_by(DecisionProvenanceDB.id.desc())
        .first()
    )
    if provenance is None:
        return None

    forecast = (
        db.query(ForecastDB)
        .filter(ForecastDB.id == provenance.forecast_id)
        .first()
    )
    optimization = (
        db.query(OptimizationResultDB)
        .filter(
            OptimizationResultDB.id == provenance.optimization_id
        )
        .first()
    )

    quarantined_count = (
        db.query(QuarantinedMeasurementDB)
        .filter(QuarantinedMeasurementDB.site_id == site_id)
        .count()
    )
    forecast_model_evidence = (
        db.query(ForecastEvidenceDB)
        .filter(ForecastEvidenceDB.forecast_id == provenance.forecast_id)
        .first()
    )
    optimization_evidence = (
        db.query(OptimizationEvidenceDB)
        .filter(OptimizationEvidenceDB.optimization_id == provenance.optimization_id)
        .first()
    )

    return {
        "decision_id": provenance.id,
        "site_id": site_id,
        "created_at": provenance.created_at,
        "data_evidence": {
            "accepted_measurements": provenance.measurement_count,
            "quarantined_measurements": quarantined_count,
            "data_trust_score": provenance.data_trust_score,
            "trust_score_note": (
                "Temporary platform proxy until Security supplies final "
                "Data Trust Score."
            ),
        },
        "forecast_evidence": {
            "forecast_id": provenance.forecast_id,
            "forecast_time": (
                forecast.forecast_time if forecast else None
            ),
            "horizon_hours": (
                forecast.horizon_hours if forecast else None
            ),
            "model_name": provenance.model_name,
            "model_version": (
                forecast_model_evidence.model_version
                if forecast_model_evidence else "unknown (legacy record)"
            ),
            "data_mode": (
                forecast_model_evidence.data_mode
                if forecast_model_evidence else "UNKNOWN (legacy record)"
            ),
            "data_source": (
                forecast_model_evidence.data_source
                if forecast_model_evidence else "Unrecorded in this project version"
            ),
            "p10": provenance.p10,
            "p50": provenance.p50,
            "p90": provenance.p90,
            "transfer_decision": provenance.transfer_decision,
            "unit": "kWh over forecast horizon",
        },
        "optimization_evidence": {
            "optimization_id": provenance.optimization_id,
            "current_chargers": provenance.current_chargers,
            "recommended_chargers": provenance.recommended_chargers,
            "added_chargers": (
                optimization.added_chargers
                if optimization
                else (
                    provenance.recommended_chargers
                    - provenance.current_chargers
                )
            ),
            "capacity_kwh_per_charger": (
                optimization.capacity_kwh_per_charger
                if optimization
                else None
            ),
            "expected_cost_aed": provenance.expected_cost_aed,
            "expected_unserved_kwh": (
                provenance.expected_unserved_kwh
            ),
            "overload_probability": (
                provenance.overload_probability
            ),
            "cvar_aed": provenance.cvar_aed,
            "method": optimization_evidence.method if optimization_evidence else "unknown (legacy record)",
            "risk_alpha": optimization_evidence.risk_alpha if optimization_evidence else None,
            "risk_weight": optimization_evidence.risk_weight if optimization_evidence else None,
            "scenario_probabilities": optimization_evidence.scenario_probabilities if optimization_evidence else None,
            "assumptions": optimization_evidence.assumptions if optimization_evidence else None,
        },
        "decision": {
            "final_decision": provenance.final_decision,
            "reason": provenance.reason,
        },
    }


@app.get("/api/v1/platform/data-freshness")
def get_data_freshness(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    row = (
        db.query(MeasurementDB)
        .filter(MeasurementDB.site_id == site_id)
        .order_by(MeasurementDB.timestamp.desc(), MeasurementDB.id.desc())
        .first()
    )

    if row is None:
        return {
            "site_id": site_id,
            "latest_measurement_at": None,
            "age_seconds": None,
            "freshness": "NO_DATA",
            "data_mode": None,
        }

    evidence = db.query(MeasurementEvidenceDB).filter(
        MeasurementEvidenceDB.measurement_id == row.id
    ).first()

    timestamp = row.timestamp
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    age_seconds = max(
        0.0,
        (
            datetime.now(timezone.utc)
            - timestamp.astimezone(timezone.utc)
        ).total_seconds(),
    )

    if age_seconds <= 15:
        freshness = "FRESH"
    elif age_seconds <= 60:
        freshness = "DELAYED"
    else:
        freshness = "STALE"

    return {
        "site_id": site_id,
        "latest_measurement_at": row.timestamp,
        "age_seconds": round(age_seconds, 2),
        "freshness": freshness,
        "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
        "data_source": evidence.data_source if evidence else "Unrecorded in this project version",
    }


@app.get("/api/v1/platform/summary")
def get_platform_summary(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    accepted_count = (
        db.query(MeasurementDB)
        .filter(MeasurementDB.site_id == site_id)
        .count()
    )
    quarantined_count = (
        db.query(QuarantinedMeasurementDB)
        .filter(QuarantinedMeasurementDB.site_id == site_id)
        .count()
    )
    open_alerts = (
        db.query(SecurityAlertDB)
        .filter(
            SecurityAlertDB.site_id == site_id,
            SecurityAlertDB.status != "RESOLVED",
        )
        .count()
    )

    latest_measurement = (
        db.query(MeasurementDB)
        .filter(MeasurementDB.site_id == site_id)
        .order_by(MeasurementDB.timestamp.desc(), MeasurementDB.id.desc())
        .first()
    )
    latest_forecast = (
        db.query(ForecastDB)
        .filter(ForecastDB.site_id == site_id)
        .order_by(ForecastDB.id.desc())
        .first()
    )
    latest_optimization = (
        db.query(OptimizationResultDB)
        .filter(OptimizationResultDB.site_id == site_id)
        .order_by(OptimizationResultDB.id.desc())
        .first()
    )
    latest_measurement_evidence = (
        db.query(MeasurementEvidenceDB)
        .filter(MeasurementEvidenceDB.measurement_id == latest_measurement.id)
        .first()
        if latest_measurement else None
    )
    latest_forecast_evidence = (
        db.query(ForecastEvidenceDB)
        .filter(ForecastEvidenceDB.forecast_id == latest_forecast.id)
        .first()
        if latest_forecast else None
    )

    total_seen = accepted_count + quarantined_count
    acceptance_rate = (
        accepted_count / total_seen if total_seen > 0 else None
    )

    return {
        "site_id": site_id,
        "accepted_count": accepted_count,
        "quarantined_count": quarantined_count,
        "open_alerts": open_alerts,
        "acceptance_rate": acceptance_rate,
        "latest_power_kw": (
            latest_measurement.power_kw
            if latest_measurement
            else None
        ),
        "latest_measurement_at": (
            latest_measurement.timestamp
            if latest_measurement
            else None
        ),
        "latest_data_mode": (
            latest_measurement_evidence.data_mode
            if latest_measurement_evidence else "UNKNOWN (legacy record)"
        ),
        "latest_data_source": (
            latest_measurement_evidence.data_source
            if latest_measurement_evidence else None
        ),
        "forecast_id": latest_forecast.id if latest_forecast else None,
        "forecast_generated_at": latest_forecast.generated_at if latest_forecast else None,
        "forecast_time": latest_forecast.forecast_time if latest_forecast else None,
        "forecast_horizon_hours": latest_forecast.horizon_hours if latest_forecast else None,
        "forecast_model_name": latest_forecast.model_name if latest_forecast else None,
        "forecast_model_version": latest_forecast_evidence.model_version if latest_forecast_evidence else None,
        "forecast_data_mode": latest_forecast_evidence.data_mode if latest_forecast_evidence else None,
        "transfer_decision": (
            latest_forecast.transfer_decision
            if latest_forecast
            else None
        ),
        "p10": latest_forecast.p10 if latest_forecast else None,
        "p50": latest_forecast.p50 if latest_forecast else None,
        "p90": latest_forecast.p90 if latest_forecast else None,
        "infrastructure_decision": (
            latest_optimization.infrastructure_decision
            if latest_optimization
            else None
        ),
        "current_chargers": (
            latest_optimization.current_chargers
            if latest_optimization
            else None
        ),
        "recommended_chargers": (
            latest_optimization.recommended_chargers
            if latest_optimization
            else None
        ),
        "overload_probability": (
            latest_optimization.overload_probability
            if latest_optimization
            else None
        ),
    }


def grid_mix_to_dict(db: Session, profile: EnergyMixProfileDB):
    sources = (
        db.query(EnergyMixSourceDB)
        .filter(EnergyMixSourceDB.profile_id == profile.id)
        .order_by(EnergyMixSourceDB.id.asc())
        .all()
    )
    rows = [
        {
            "source_name": row.source_name,
            "share_percent": row.share_percent,
            "emission_factor_kgco2e_per_kwh": row.emission_factor_kgco2e_per_kwh,
        }
        for row in sources
    ]
    return {
        "profile_id": profile.id,
        "site_id": profile.site_id,
        "profile_name": profile.profile_name,
        "version": profile.version,
        "is_active": profile.is_active,
        "is_demo": profile.is_demo,
        "sources": rows,
        "weighted_emission_factor_kgco2e_per_kwh": weighted_emission_factor(rows),
        "share_total_percent": sum(row["share_percent"] for row in rows),
        "created_at": profile.created_at,
    }


@app.get("/api/v1/sustainability/grid-mix")
def get_grid_mix(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    profile = ensure_default_energy_mix(db, site_id)
    db.commit()
    return grid_mix_to_dict(db, profile)


@app.put("/api/v1/sustainability/grid-mix")
def update_grid_mix(
    update: EnergyMixUpdate,
    db: Session = Depends(get_db),
):
    assert_site_access(db, update.site_id)
    try:
        sources = validate_grid_mix(
            [source.model_dump() if hasattr(source, "model_dump") else source.dict() for source in update.sources],
            tolerance_percent=float(os.getenv("EVISION_GRID_MIX_TOLERANCE_PERCENT", "1.0")),
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    current_profiles = db.query(EnergyMixProfileDB).filter(
        EnergyMixProfileDB.site_id == update.site_id
    ).all()
    next_version = max((row.version for row in current_profiles), default=0) + 1
    for profile in current_profiles:
        profile.is_active = False
    profile = EnergyMixProfileDB(
        site_id=update.site_id,
        profile_name=update.profile_name.strip(),
        version=next_version,
        is_active=True,
        is_demo=False,
    )
    db.add(profile)
    db.flush()
    for source in sources:
        db.add(EnergyMixSourceDB(profile_id=profile.id, **source))
    db.commit()
    db.refresh(profile)
    return grid_mix_to_dict(db, profile)


@app.get("/api/v1/sustainability/summary")
def get_sustainability_summary(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    profile, sources, active_factor = active_energy_mix(db, site_id)
    try:
        from zoneinfo import ZoneInfo
        site_timezone = ZoneInfo(os.getenv("EVISION_TIMEZONE", "Asia/Dubai"))
    except Exception:
        site_timezone = timezone.utc
    local_now = datetime.now(site_timezone)
    local_midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_utc = local_midnight.astimezone(timezone.utc)

    latest = (
        db.query(MeasurementEvidenceDB)
        .filter(
            MeasurementEvidenceDB.site_id == site_id,
            MeasurementEvidenceDB.measurement_id.isnot(None),
        )
        .order_by(MeasurementEvidenceDB.timestamp.desc(), MeasurementEvidenceDB.id.desc())
        .first()
    )
    today_rows = (
        db.query(MeasurementEvidenceDB)
        .filter(
            MeasurementEvidenceDB.site_id == site_id,
            MeasurementEvidenceDB.measurement_id.isnot(None),
            MeasurementEvidenceDB.timestamp >= today_start_utc,
        )
        .all()
    )

    forecasts = []
    for horizon in (1, 6, 24):
        row = (
            db.query(ForecastDB)
            .filter(
                ForecastDB.site_id == site_id,
                ForecastDB.horizon_hours == horizon,
            )
            .order_by(ForecastDB.generated_at.desc(), ForecastDB.id.desc())
            .first()
        )
        if not row:
            continue
        evidence = db.query(ForecastEvidenceDB).filter(
            ForecastEvidenceDB.forecast_id == row.id
        ).first()
        forecasts.append({
            "forecast_id": row.id,
            "horizon_hours": row.horizon_hours,
            "forecast_time": row.forecast_time,
            "generated_at": row.generated_at,
            "model_name": row.model_name,
            "model_version": evidence.model_version if evidence else "unknown (legacy record)",
            "data_mode": evidence.data_mode if evidence else "UNKNOWN (legacy record)",
            "data_source": evidence.data_source if evidence else "Unrecorded in this project version",
            "energy_kwh": {"p10": row.p10, "p50": row.p50, "p90": row.p90},
            "co2e_kg": {
                "p10": calculate_emissions(row.p10, active_factor),
                "p50": calculate_emissions(row.p50, active_factor),
                "p90": calculate_emissions(row.p90, active_factor),
            },
            "emission_factor_kgco2e_per_kwh": active_factor,
            "profile_id": profile.id,
        })

    return {
        "site_id": site_id,
        "timezone": str(site_timezone),
        "generated_at": datetime.now(timezone.utc),
        "active_grid": {
            "profile_id": profile.id,
            "profile_name": profile.profile_name,
            "version": profile.version,
            "is_demo": profile.is_demo,
            "sources": sources,
            "weighted_emission_factor_kgco2e_per_kwh": active_factor,
        },
        "real_time": {
            "timestamp": latest.timestamp if latest else None,
            "energy_delta_kwh": latest.energy_delta_kwh if latest else None,
            "co2e_kg": latest.co2e_kg if latest else None,
            "factor_at_ingestion_kgco2e_per_kwh": latest.emission_factor_kgco2e_per_kwh if latest else None,
            "data_mode": latest.data_mode if latest else None,
            "data_source": latest.data_source if latest else None,
        },
        "today": {
            "date": local_midnight.date().isoformat(),
            "energy_kwh": sum(row.energy_delta_kwh for row in today_rows),
            "co2e_kg": sum(row.co2e_kg or 0.0 for row in today_rows),
            "measurement_count": len(today_rows),
        },
        "forecast_emissions": forecasts,
        "calculation": "accepted incremental/session energy_kWh × point-in-time or selected weighted grid factor; quarantined readings are excluded.",
    }


@app.post("/api/v1/sustainability/scenarios")
def calculate_emission_scenario(
    request: EmissionScenarioRequest,
    db: Session = Depends(get_db),
):
    assert_site_access(db, request.site_id)
    profile, _, baseline_factor = active_energy_mix(db, request.site_id)
    linked_forecast = None
    if request.forecast_id is not None:
        linked_forecast = db.query(ForecastDB).filter(
            ForecastDB.id == request.forecast_id,
            ForecastDB.site_id == request.site_id,
        ).first()
        if linked_forecast is None:
            raise HTTPException(404, "Forecast not found for this site")
    if request.energy_kwh is not None:
        energy_kwh = request.energy_kwh
    elif linked_forecast is not None:
        energy_kwh = linked_forecast.p50
    else:
        raise HTTPException(422, "Provide energy_kwh or a forecast_id")
    baseline_co2e = calculate_emissions(energy_kwh, baseline_factor)
    scenario_co2e = calculate_emissions(
        energy_kwh, request.scenario_factor_kgco2e_per_kwh
    )
    row = EmissionScenarioDB(
        site_id=request.site_id,
        forecast_id=linked_forecast.id if linked_forecast else None,
        profile_id=profile.id,
        scenario_name=request.scenario_name,
        scenario_basis=request.scenario_basis,
        energy_kwh=energy_kwh,
        baseline_factor_kgco2e_per_kwh=baseline_factor,
        scenario_factor_kgco2e_per_kwh=request.scenario_factor_kgco2e_per_kwh,
        baseline_co2e_kg=baseline_co2e,
        scenario_co2e_kg=scenario_co2e,
        avoided_co2e_kg=baseline_co2e - scenario_co2e,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "scenario_id": row.id,
        "site_id": row.site_id,
        "forecast_id": row.forecast_id,
        "profile_id": row.profile_id,
        "scenario_name": row.scenario_name,
        "scenario_basis": row.scenario_basis,
        "energy_kwh": row.energy_kwh,
        "baseline_factor_kgco2e_per_kwh": row.baseline_factor_kgco2e_per_kwh,
        "scenario_factor_kgco2e_per_kwh": row.scenario_factor_kgco2e_per_kwh,
        "baseline_co2e_kg": row.baseline_co2e_kg,
        "scenario_co2e_kg": row.scenario_co2e_kg,
        "avoided_co2e_kg": row.avoided_co2e_kg,
        "created_at": row.created_at,
        "interpretation": (
            "Positive avoided_co2e_kg means the named scenario emits less than "
            "the active grid mix; negative means it emits more."
        ),
    }


@app.get("/api/v1/sustainability/scenarios")
def get_emission_scenarios(
    site_id: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    site_id = requested_site(db, site_id)
    rows = (
        db.query(EmissionScenarioDB)
        .filter(EmissionScenarioDB.site_id == site_id)
        .order_by(EmissionScenarioDB.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "scenario_id": row.id,
            "forecast_id": row.forecast_id,
            "profile_id": row.profile_id,
            "scenario_name": row.scenario_name,
            "scenario_basis": row.scenario_basis,
            "energy_kwh": row.energy_kwh,
            "baseline_factor_kgco2e_per_kwh": row.baseline_factor_kgco2e_per_kwh,
            "scenario_factor_kgco2e_per_kwh": row.scenario_factor_kgco2e_per_kwh,
            "baseline_co2e_kg": row.baseline_co2e_kg,
            "scenario_co2e_kg": row.scenario_co2e_kg,
            "avoided_co2e_kg": row.avoided_co2e_kg,
            "created_at": row.created_at,
        }
        for row in rows
    ]


# -----------------------------------------------------------------------------
# TEAM 1 / ALIA SIMULATOR STREAM
# This is deliberately stored separately from accepted KU meter measurements.
# The feed contains synthetic kWh per completed hour, not instantaneous kW.
# -----------------------------------------------------------------------------

TEAM1_SIMULATOR_SOURCE_ID = "ALIA_LOGGER_SIMULATOR"
TEAM1_SIMULATOR_LABEL = "SIMULATED DATA — UPDATING LIVE"
SIMULATOR_MAX_PLAUSIBLE_KWH = float(
    os.getenv(
        "EVISION_SIMULATOR_MAX_HOURLY_KWH",
        str(3.0 * float(os.getenv("EVISION_TEAM1_PEAK_KWH", "9.5"))),
    )
)
TEAM1_EMISSIONS_FACTOR_KG_PER_KWH = 0.243
TEAM1_EMISSIONS_FACTOR_YEAR = 2024


def _team1_datetime(value: datetime, field: str, full_hour: bool = False):
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(422, f"{field} must include an explicit UTC offset")
    original = value.isoformat()
    utc_value = value.astimezone(timezone.utc)
    if full_hour and any((utc_value.minute, utc_value.second, utc_value.microsecond)):
        raise HTTPException(422, f"{field} must be aligned to a completed-hour boundary")
    return utc_value, original


def _team1_as_utc(value: Optional[datetime]):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def team1_hour_to_dict(row: Team1SimulatorHourDB):
    return {
        "reading_id": row.id,
        "site_id": row.site_id,
        "source_id": row.source_id,
        "timestamp_hour": row.timestamp_iso,
        "timestamp_utc": _team1_as_utc(row.timestamp_hour),
        "energy_kwh": row.energy_kwh,
        "drift_offset": row.drift_offset,
        "data_mode": row.data_mode,
        "data_kind": row.data_kind,
        "data_source": row.data_source,
        "is_bootstrap": row.is_bootstrap,
        "received_at": row.received_at,
    }


def team1_forecast_to_dict(row: Team1SimulatorForecastDB):
    factor = row.emissions_factor_kg_per_kwh
    return {
        "forecast_id": row.id,
        "site_id": row.site_id,
        "source_id": row.source_id,
        "origin": row.origin_iso,
        "issued_at": row.issued_at_iso,
        "target_hour_end": row.target_hour_end_iso,
        "horizon_hours": row.horizon_hours,
        "p10_kwh": row.p10_kwh,
        "p50_kwh": row.p50_kwh,
        "p90_kwh": row.p90_kwh,
        "interval80_lower_kwh": row.interval80_lower_kwh,
        "interval80_upper_kwh": row.interval80_upper_kwh,
        "emissions_proxy": {
            "factor_kg_co2_per_kwh": factor,
            "factor_year": row.emissions_factor_year,
            "scope": "EWEC 2024 annual generation reference; scenario proxy, not live carbon intensity or measured KU emissions",
            "p10_kg_co2": emissions_kg(row.p10_kwh, factor),
            "p50_kg_co2": emissions_kg(row.p50_kwh, factor),
            "p90_kg_co2": emissions_kg(row.p90_kwh, factor),
            "interval80_lower_kg_co2": emissions_kg(row.interval80_lower_kwh, factor),
            "interval80_upper_kg_co2": emissions_kg(row.interval80_upper_kwh, factor),
        },
        "model_name": row.model_name,
        "model_version": row.model_version,
        "model_run_id": row.model_run_id,
        "calibration_method": row.calibration_method,
        "training_origin": row.training_origin_iso,
        "fitted_at": row.fitted_at_iso,
        "training_rows": row.training_rows,
        "calibration_rows": row.calibration_rows,
        "last_fit_target": row.last_fit_target_iso,
        "last_calibration_target": row.last_calibration_target_iso,
        "data_mode": row.data_mode,
        "data_kind": row.data_kind,
        "data_source": row.data_source,
        "transfer_decision": None,
        "trust_status": "NOT_EVALUATED_FOR_SIMULATOR",
        "created_at": row.created_at,
    }


def team1_state_to_dict(row: Optional[Team1SimulatorStateDB]):
    if row is None:
        return {
            "service_status": "NOT_STARTED",
            "last_error": None,
            "last_successful_update_at": None,
            "latest_origin": None,
            "model_name": None,
            "model_version": None,
            "model_run_id": None,
            "last_trained_at": None,
            "tick_seconds": 60,
        }
    return {
        "service_status": row.service_status,
        "last_error": row.last_error,
        "last_successful_update_at": row.last_successful_update_iso or row.last_successful_update_at,
        "latest_origin": row.latest_origin_iso or row.latest_origin,
        "model_name": row.model_name,
        "model_version": row.model_version,
        "model_run_id": row.model_run_id,
        "last_trained_at": row.last_trained_at_iso or row.last_trained_at,
        "tick_seconds": row.tick_seconds,
        "updated_at": row.updated_at,
    }


def _require_external_research_writes(db: Session):
    """Simulator/external research data must never be written to, or read through, a KU (evision_ku) session."""
    if db.info.get("organization") != "OTHERCOMPANY":
        raise HTTPException(
            403,
            "Simulator data is External Research data and is only accepted by the "
            "External Research tenant (evision_othercompany). evision_ku is protected.",
        )


def _simulator_alert(db: Session, site_id: str, source_id: str, alert_type: str, severity: str,
                     description: str, key_payload: dict) -> int:
    """Create (or reuse) one deduplicated data-quality/security alert."""
    event_key = hashlib.sha256(
        json.dumps({"organization": db.info["organization"], "site_id": site_id, "source_id": source_id,
                    "alert_type": alert_type, **key_payload}, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    prior = db.query(SecurityEventDB).filter(SecurityEventDB.event_key == event_key).first()
    if prior is not None:
        return prior.alert_id
    alert = SecurityAlertDB(
        device_id=source_id,
        site_id=site_id,
        alert_type=alert_type,
        severity=severity,
        description=description[:255],
        status="OPEN",
    )
    db.add(alert)
    db.flush()
    db.add(SecurityEventDB(event_key=event_key, alert_id=alert.id))
    return alert.id


def _validate_simulator_record(record, existing: Optional[Team1SimulatorHourDB], latest_stamp: Optional[datetime]):
    """Return (status, reasons, utc_stamp, original_iso, flags).

    status: ACCEPTED, DUPLICATE (identical re-send, idempotent) or QUARANTINED.
    The simulated clock may run ahead of wall-clock time (accelerated test), so
    "future" is judged against the stream's own latest completed hour.
    """
    reasons: list[str] = []
    flags: list[str] = []
    stamp = record.timestamp_hour
    original = stamp.isoformat()
    utc_stamp = None
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        reasons.append("TIMESTAMP_WITHOUT_UTC_OFFSET")
    else:
        utc_stamp = stamp.astimezone(timezone.utc)
        if any((utc_stamp.minute, utc_stamp.second, utc_stamp.microsecond)):
            reasons.append("TIMESTAMP_NOT_A_COMPLETED_HOUR_BOUNDARY")
    energy = record.energy_kwh
    if energy is None or not math.isfinite(float(energy)):
        reasons.append("NON_FINITE_ENERGY")
    else:
        if energy < 0:
            reasons.append("NEGATIVE_ENERGY")
        if energy > SIMULATOR_MAX_PLAUSIBLE_KWH:
            reasons.append("IMPLAUSIBLE_ENERGY_ABOVE_BOUND")
    if reasons:
        return "QUARANTINED", reasons, utc_stamp, original, flags
    if existing is not None:
        if abs(existing.energy_kwh - float(energy)) <= 1e-9:
            return "DUPLICATE", [], utc_stamp, original, flags
        return "QUARANTINED", ["CONFLICTING_DUPLICATE_HOUR"], utc_stamp, original, flags
    if latest_stamp is not None:
        latest_utc = _team1_as_utc(latest_stamp)
        if utc_stamp <= latest_utc:
            return "QUARANTINED", ["LATE_OR_REPLAYED_TIMESTAMP"], utc_stamp, original, flags
        gap_hours = int((utc_stamp - latest_utc).total_seconds() // 3600) - 1
        if gap_hours > 0:
            flags.append(f"MISSING_HOURS_BEFORE:{gap_hours}")
    return "ACCEPTED", [], utc_stamp, original, flags


def _quarantine_simulator_record(db: Session, site_id: str, source_id: str, record, reasons: list[str]) -> int:
    energy = record.energy_kwh
    safe_energy = float(energy) if energy is not None and math.isfinite(float(energy)) else None
    payload = {
        "timestamp_hour": record.timestamp_hour.isoformat(),
        "energy_kwh": safe_energy if safe_energy is not None else str(energy),
        "data_kind": record.data_kind,
        "data_source": record.data_source,
    }
    alert_id = _simulator_alert(
        db, site_id, source_id,
        alert_type="SIMULATOR_" + reasons[0],
        severity="HIGH",
        description=(
            f"Simulated hour {record.timestamp_hour.isoformat()} ({energy} kWh) quarantined: {', '.join(reasons)}. "
            "Excluded from forecasting."
        ),
        key_payload={"timestamp": record.timestamp_hour.isoformat(), "energy": str(energy), "reasons": sorted(reasons)},
    )
    from app.security import audit as _sec_audit  # v20.1 runtime security log (never raises)
    from app.sim_site import ACCEPTANCE_MARKERS as _markers
    _sec_audit.record(
        db.info.get("organization", "OTHERCOMPANY"), "site_simulator", "measurement_verdict", "quarantined",
        reasons=list(reasons), severity="MEDIUM", detection_method="Simulator hour validation (session-authenticated, not device-signed)",
        action_taken="Quarantined — excluded from forecasting", requires_review=True,
        is_test=any(m in f"{payload!s} {source_id}" for m in _markers), device_id=source_id[:160], site_id=site_id,
        energy_kwh=safe_energy, summary=f"Simulated hour {record.timestamp_hour.isoformat()} quarantined ({', '.join(reasons)})",
        details={"alert_id": alert_id})
    db.add(SimulatorQuarantineDB(
        site_id=site_id,
        source_id=source_id,
        timestamp_text=record.timestamp_hour.isoformat(),
        energy_kwh=safe_energy,
        reasons=reasons,
        raw_payload=payload,
        alert_id=alert_id,
    ))
    return alert_id


def _latest_simulator_hour(db: Session, site_id: str, source_id: str):
    return (
        db.query(Team1SimulatorHourDB)
        .filter(Team1SimulatorHourDB.site_id == site_id, Team1SimulatorHourDB.source_id == source_id)
        .order_by(Team1SimulatorHourDB.timestamp_hour.desc())
        .first()
    )


@app.post("/api/v1/team1/simulator/hours")
def receive_team1_simulator_hour(
    request: Team1SimulatorHourRequest,
    db: Session = Depends(get_db),
):
    """Completed simulated hour -> validation -> ACCEPTED (stored once) or QUARANTINED."""
    _require_external_research_writes(db)
    site_id = requested_site(db, request.site_id)
    record = request.record
    existing = None
    if record.timestamp_hour.tzinfo is not None:
        existing = (
            db.query(Team1SimulatorHourDB)
            .filter(
                Team1SimulatorHourDB.site_id == site_id,
                Team1SimulatorHourDB.source_id == request.source_id,
                Team1SimulatorHourDB.timestamp_hour == record.timestamp_hour.astimezone(timezone.utc),
            )
            .first()
        )
    latest = _latest_simulator_hour(db, site_id, request.source_id)
    status, reasons, stamp, stamp_iso, flags = _validate_simulator_record(
        record, existing, latest.timestamp_hour if latest else None
    )
    if status == "DUPLICATE":
        return {"status": "duplicate", "inserted": False, "validation_result": "DUPLICATE_IGNORED",
                "reading": team1_hour_to_dict(existing)}
    if status == "QUARANTINED":
        alert_id = _quarantine_simulator_record(db, site_id, request.source_id, record, reasons)
        db.commit()
        return {"status": "quarantined", "inserted": False, "validation_result": "QUARANTINED",
                "reasons": reasons, "alert_id": alert_id}
    row = Team1SimulatorHourDB(
        site_id=site_id,
        source_id=request.source_id,
        timestamp_hour=stamp,
        timestamp_iso=stamp_iso,
        energy_kwh=float(record.energy_kwh),
        drift_offset=record.drift_offset,
        data_mode="SIMULATED",
        data_kind=record.data_kind,
        data_source=record.data_source,
        is_bootstrap=False,
    )
    db.add(row)
    for flag in flags:
        if flag.startswith("MISSING_HOURS_BEFORE:"):
            missing = int(flag.split(":", 1)[1])
            _simulator_alert(
                db, site_id, request.source_id, "SIMULATOR_MISSING_HOURS", "MEDIUM",
                f"{n_of(missing, 'simulated hour')} missing before {stamp_iso}; {by_n(missing, 'it stays', 'they stay')} missing (never zero-filled).",
                {"before": stamp_iso, "missing": missing},
            )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        again = (
            db.query(Team1SimulatorHourDB)
            .filter(Team1SimulatorHourDB.site_id == site_id, Team1SimulatorHourDB.source_id == request.source_id,
                    Team1SimulatorHourDB.timestamp_hour == stamp)
            .first()
        )
        if again is not None and abs(again.energy_kwh - float(record.energy_kwh)) <= 1e-9:
            return {"status": "duplicate", "inserted": False, "validation_result": "DUPLICATE_IGNORED",
                    "reading": team1_hour_to_dict(again)}
        raise HTTPException(409, "Concurrent duplicate simulator hour was rejected")
    db.refresh(row)
    return {
        "status": "accepted",
        "inserted": True,
        "validation_result": "ACCEPTED",
        "flags": flags,
        "reading": team1_hour_to_dict(row),
    }


@app.post("/api/v1/team1/simulator/hours/bootstrap")
def bootstrap_team1_simulator_hours(
    request: Team1SimulatorHoursBootstrapRequest,
    db: Session = Depends(get_db),
):
    """Load the packaged synthetic seed once (idempotent); invalid rows are quarantined."""
    _require_external_research_writes(db)
    site_id = requested_site(db, request.site_id)
    accepted_rows = []
    quarantined = 0
    seen = set()
    for record in request.rows:
        status, reasons, stamp, stamp_iso, _ = _validate_simulator_record(record, None, None)
        if status == "QUARANTINED":
            _quarantine_simulator_record(db, site_id, request.source_id, record, reasons)
            quarantined += 1
            continue
        if stamp in seen:
            raise HTTPException(422, "Bootstrap payload contains duplicate completed-hour timestamps")
        seen.add(stamp)
        accepted_rows.append((stamp, stamp_iso, record))
    stamps = [item[0] for item in accepted_rows]
    existing_rows = (
        db.query(Team1SimulatorHourDB)
        .filter(
            Team1SimulatorHourDB.site_id == site_id,
            Team1SimulatorHourDB.source_id == request.source_id,
            Team1SimulatorHourDB.timestamp_hour.in_(stamps),
        )
        .all()
    ) if stamps else []
    existing_by_stamp = {_team1_as_utc(row.timestamp_hour): row for row in existing_rows}
    inserted = 0
    duplicates = 0
    for stamp, stamp_iso, record in accepted_rows:
        old = existing_by_stamp.get(stamp)
        if old is not None:
            if abs(old.energy_kwh - float(record.energy_kwh)) > 1e-9:
                raise HTTPException(409, "Bootstrap conflicts with a stored simulator hour")
            duplicates += 1
            continue
        db.add(Team1SimulatorHourDB(
            site_id=site_id,
            source_id=request.source_id,
            timestamp_hour=stamp,
            timestamp_iso=stamp_iso,
            energy_kwh=float(record.energy_kwh),
            drift_offset=record.drift_offset,
            data_mode="SIMULATED",
            data_kind=record.data_kind,
            data_source=record.data_source,
            is_bootstrap=True,
        ))
        inserted += 1
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Concurrent bootstrap conflicted with stored simulator history; retry")
    return {
        "status": "ready",
        "site_id": site_id,
        "source_id": request.source_id,
        "inserted": inserted,
        "duplicates": duplicates,
        "quarantined": quarantined,
        "rows_received": len(request.rows),
        "data_mode": "SIMULATED",
        "data_kind": "SYNTHETIC_LOGGER_SOFTWARE_CHECK",
    }


@app.get("/api/v1/team1/simulator/hours")
def get_team1_simulator_hours(
    site_id: Optional[str] = None,
    limit: int = Query(default=500, ge=1, le=5000),
    db: Session = Depends(get_db),
):
    _require_external_research_writes(db)  # v18.4.1: reads are External Research only as well
    site_id = requested_site(db, site_id)
    rows = (
        db.query(Team1SimulatorHourDB)
        .filter(
            Team1SimulatorHourDB.site_id == site_id,
            Team1SimulatorHourDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        )
        .order_by(Team1SimulatorHourDB.timestamp_hour.desc())
        .limit(limit)
        .all()
    )
    return [team1_hour_to_dict(row) for row in reversed(rows)]


@app.post("/api/v1/team1/simulator/forecasts/batch")
def store_team1_simulator_forecast_batch(
    request: Team1SimulatorForecastBatch,
    db: Session = Depends(get_db),
):
    _require_external_research_writes(db)
    site_id = requested_site(db, request.site_id)
    origin, origin_iso = _team1_datetime(request.origin, "origin", full_hour=True)
    issued_at, issued_at_iso = _team1_datetime(request.issued_at, "issued_at")
    training_origin, training_origin_iso = _team1_datetime(
        request.training_origin, "training_origin", full_hour=True
    )
    fitted_at, fitted_at_iso = _team1_datetime(request.fitted_at, "fitted_at")
    points_by_horizon = {int(point.horizon_hours): point for point in request.forecasts}
    if set(points_by_horizon) != {1, 6, 24}:
        raise HTTPException(422, "A simulator forecast batch must contain exactly horizons 1, 6, and 24")
    source_hour = (
        db.query(Team1SimulatorHourDB)
        .filter(
            Team1SimulatorHourDB.site_id == site_id,
            Team1SimulatorHourDB.source_id == request.source_id,
            Team1SimulatorHourDB.timestamp_hour == origin,
        )
        .first()
    )
    if source_hour is None:
        raise HTTPException(409, "Forecast origin must match a stored completed simulated hour")

    prepared = []
    for horizon in (1, 6, 24):
        point = points_by_horizon[horizon]
        target, target_iso = _team1_datetime(point.target_hour_end, "target_hour_end", full_hour=True)
        if target != origin + timedelta(hours=horizon):
            raise HTTPException(422, f"{horizon}h forecast must target origin + {horizon} hours")
        if not (point.p10_kwh <= point.p50_kwh <= point.p90_kwh):
            raise HTTPException(422, "Each forecast must satisfy P10 <= P50 <= P90")
        if not (point.interval80_lower_kwh <= point.p10_kwh and point.interval80_upper_kwh >= point.p90_kwh):
            raise HTTPException(422, "Calibrated 80% bounds must contain the raw P10/P90 quantiles")
        fit_target, fit_target_iso = _team1_datetime(point.last_fit_target, "last_fit_target", full_hour=True)
        calibration_target, calibration_target_iso = _team1_datetime(
            point.last_calibration_target, "last_calibration_target", full_hour=True
        )
        prepared.append({
            "horizon_hours": horizon,
            "target_hour_end": target,
            "target_hour_end_iso": target_iso,
            "point": point,
            "last_fit_target_iso": fit_target_iso,
            "last_calibration_target_iso": calibration_target_iso,
        })

    existing = (
        db.query(Team1SimulatorForecastDB)
        .filter(
            Team1SimulatorForecastDB.site_id == site_id,
            Team1SimulatorForecastDB.source_id == request.source_id,
            Team1SimulatorForecastDB.origin == origin,
        )
        .all()
    )
    if existing:
        if {row.horizon_hours for row in existing} != {1, 6, 24}:
            raise HTTPException(409, "A partial forecast batch already exists for this origin; inspect the audit trail")
        return {
            "status": "duplicate",
            "inserted": 0,
            "forecasts": [
                team1_forecast_to_dict(row)
                for row in sorted(existing, key=lambda item: item.horizon_hours)
            ],
        }

    rows = []
    for item in prepared:
        point = item["point"]
        rows.append(Team1SimulatorForecastDB(
            site_id=site_id,
            source_id=request.source_id,
            origin=origin,
            origin_iso=origin_iso,
            issued_at=issued_at,
            issued_at_iso=issued_at_iso,
            target_hour_end=item["target_hour_end"],
            target_hour_end_iso=item["target_hour_end_iso"],
            horizon_hours=item["horizon_hours"],
            p10_kwh=point.p10_kwh,
            p50_kwh=point.p50_kwh,
            p90_kwh=point.p90_kwh,
            interval80_lower_kwh=point.interval80_lower_kwh,
            interval80_upper_kwh=point.interval80_upper_kwh,
            emissions_factor_kg_per_kwh=TEAM1_EMISSIONS_FACTOR_KG_PER_KWH,
            emissions_factor_year=TEAM1_EMISSIONS_FACTOR_YEAR,
            model_name=request.model_name,
            model_version=request.model_version,
            model_run_id=request.model_run_id,
            calibration_method=request.calibration_method,
            training_origin=training_origin,
            training_origin_iso=training_origin_iso,
            fitted_at=fitted_at,
            fitted_at_iso=fitted_at_iso,
            training_rows=point.training_rows,
            calibration_rows=point.calibration_rows,
            last_fit_target_iso=item["last_fit_target_iso"],
            last_calibration_target_iso=item["last_calibration_target_iso"],
            data_mode="SIMULATED",
            data_kind="SIMULATED_LOGGER_SERVICE",
            data_source=request.data_source[:255],
        ))
    db.add_all(rows)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(Team1SimulatorForecastDB)
            .filter(
                Team1SimulatorForecastDB.site_id == site_id,
                Team1SimulatorForecastDB.source_id == request.source_id,
                Team1SimulatorForecastDB.origin == origin,
            )
            .all()
        )
        if {row.horizon_hours for row in existing} == {1, 6, 24}:
            return {
                "status": "duplicate",
                "inserted": 0,
                "forecasts": [
                    team1_forecast_to_dict(row)
                    for row in sorted(existing, key=lambda item: item.horizon_hours)
                ],
            }
        raise HTTPException(409, "Concurrent duplicate forecast batch was rejected")
    for row in rows:
        db.refresh(row)
    return {
        "status": "stored",
        "inserted": len(rows),
        "forecasts": [team1_forecast_to_dict(row) for row in rows],
    }


@app.get("/api/v1/team1/simulator/forecasts")
def get_team1_simulator_forecasts(
    site_id: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=10000),
    db: Session = Depends(get_db),
):
    _require_external_research_writes(db)  # v18.4.1: reads are External Research only as well
    site_id = requested_site(db, site_id)
    rows = (
        db.query(Team1SimulatorForecastDB)
        .filter(
            Team1SimulatorForecastDB.site_id == site_id,
            Team1SimulatorForecastDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        )
        .order_by(Team1SimulatorForecastDB.origin.desc(), Team1SimulatorForecastDB.horizon_hours.asc())
        .limit(limit)
        .all()
    )
    return [team1_forecast_to_dict(row) for row in rows]


@app.put("/api/v1/team1/simulator/state")
def update_team1_simulator_state(
    request: Team1SimulatorStateUpdate,
    db: Session = Depends(get_db),
):
    _require_external_research_writes(db)
    site_id = requested_site(db, request.site_id)
    now = datetime.now(timezone.utc)
    last_success = None
    last_success_iso = None
    if request.last_successful_update_at is not None:
        last_success, last_success_iso = _team1_datetime(
            request.last_successful_update_at, "last_successful_update_at"
        )
    latest_origin = None
    latest_origin_iso = None
    if request.latest_origin is not None:
        latest_origin, latest_origin_iso = _team1_datetime(
            request.latest_origin, "latest_origin", full_hour=True
        )
    trained_at = None
    trained_at_iso = None
    if request.last_trained_at is not None:
        trained_at, trained_at_iso = _team1_datetime(request.last_trained_at, "last_trained_at")
    row = (
        db.query(Team1SimulatorStateDB)
        .filter(
            Team1SimulatorStateDB.site_id == site_id,
            Team1SimulatorStateDB.source_id == request.source_id,
        )
        .first()
    )
    if row is None:
        row = Team1SimulatorStateDB(site_id=site_id, source_id=request.source_id)
        db.add(row)
    row.service_status = request.service_status
    row.last_error = request.last_error
    if last_success is not None:
        row.last_successful_update_at = last_success
        row.last_successful_update_iso = last_success_iso
    if latest_origin is not None:
        row.latest_origin = latest_origin
        row.latest_origin_iso = latest_origin_iso
    if request.model_name is not None:
        row.model_name = request.model_name
    if request.model_version is not None:
        row.model_version = request.model_version
    if request.model_run_id is not None:
        row.model_run_id = request.model_run_id
    if trained_at is not None:
        row.last_trained_at = trained_at
        row.last_trained_at_iso = trained_at_iso
    row.tick_seconds = request.tick_seconds
    row.updated_at = now
    db.commit()
    db.refresh(row)
    return team1_state_to_dict(row)


@app.get("/api/v1/team1/simulator/summary")
def get_team1_simulator_summary(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    _require_external_research_writes(db)  # v18.4.1: reads are External Research only as well
    site_id = requested_site(db, site_id)
    latest_reading = (
        db.query(Team1SimulatorHourDB)
        .filter(
            Team1SimulatorHourDB.site_id == site_id,
            Team1SimulatorHourDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        )
        .order_by(Team1SimulatorHourDB.timestamp_hour.desc())
        .first()
    )
    state_row = (
        db.query(Team1SimulatorStateDB)
        .filter(
            Team1SimulatorStateDB.site_id == site_id,
            Team1SimulatorStateDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        )
        .first()
    )
    latest_batch = []
    if latest_reading is not None:
        batch_rows = (
            db.query(Team1SimulatorForecastDB)
            .filter(
                Team1SimulatorForecastDB.site_id == site_id,
                Team1SimulatorForecastDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
            )
            .order_by(Team1SimulatorForecastDB.origin.desc(), Team1SimulatorForecastDB.horizon_hours.asc())
            .limit(3)
            .all()
        )
        if batch_rows:
            newest_origin = batch_rows[0].origin
            latest_batch = [row for row in batch_rows if row.origin == newest_origin]
    status = team1_state_to_dict(state_row)
    last_success = _team1_as_utc(state_row.last_successful_update_at) if state_row else None
    stale_after = max(300, int(status.get("tick_seconds") or 60) * 3)
    age_seconds = (datetime.now(timezone.utc) - last_success).total_seconds() if last_success else None
    stale = age_seconds is None or age_seconds > stale_after or status["service_status"] in {"ERROR", "STOPPED"}
    forecast_matches_latest = bool(
        latest_reading is not None
        and latest_batch
        and _team1_as_utc(latest_batch[0].origin) == _team1_as_utc(latest_reading.timestamp_hour)
    )
    warning = None
    if latest_reading is None:
        warning = "No simulated completed-hour readings have arrived."
    elif status["service_status"] == "ERROR":
        warning = status.get("last_error") or "The simulator service reported an error."
    elif stale:
        warning = "The simulator forecast service has not updated within its expected freshness window."
    elif not forecast_matches_latest:
        warning = "The latest reading does not yet have a matching forecast batch."
    return {
        "site_id": site_id,
        "source_id": TEAM1_SIMULATOR_SOURCE_ID,
        "display_label": TEAM1_SIMULATOR_LABEL,
        "data_mode": "SIMULATED",
        "data_kind": "SIMULATED_LOGGER_SERVICE",
        "latest_reading": team1_hour_to_dict(latest_reading) if latest_reading else None,
        "latest_forecasts": [team1_forecast_to_dict(row) for row in sorted(latest_batch, key=lambda item: item.horizon_hours)],
        "forecast_matches_latest_reading": forecast_matches_latest,
        "readings_count": db.query(Team1SimulatorHourDB).filter(
            Team1SimulatorHourDB.site_id == site_id,
            Team1SimulatorHourDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        ).count(),
        "forecasts_count": db.query(Team1SimulatorForecastDB).filter(
            Team1SimulatorForecastDB.site_id == site_id,
            Team1SimulatorForecastDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        ).count(),
        "service": status,
        "last_success_age_seconds": age_seconds,
        "stale_after_seconds": stale_after,
        "is_stale": stale,
        "warning": warning,
        "emissions_factor_kg_per_kwh": TEAM1_EMISSIONS_FACTOR_KG_PER_KWH,
        "emissions_factor_year": TEAM1_EMISSIONS_FACTOR_YEAR,
        "emissions_label": "Estimated CO2e from EV charging electricity (SIMULATED energy) · 0.243 kg CO2e/kWh · EWEC 2024 UAE reference (not measured, not live carbon intensity, not avoided emissions)",
        "last_successful_ingestion_at": latest_reading.received_at if latest_reading else None,
        "quarantined_count": db.query(SimulatorQuarantineDB).filter(
            SimulatorQuarantineDB.site_id == site_id,
            SimulatorQuarantineDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        ).count() if db.info.get("organization") == "OTHERCOMPANY" else None,
        "simulated_device": {
            "source_id": TEAM1_SIMULATOR_SOURCE_ID,
            "label": "SIMULATED DEVICE (simulator) — not verified physical infrastructure",
        },
        "trust_status": "NOT_EVALUATED_FOR_SIMULATOR",
        "target_kind": "single_hour_energy",
    }


@app.get("/api/v1/team1/simulator/evaluation")
def evaluate_team1_simulator_forecasts(
    site_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    _require_external_research_writes(db)  # v18.4.1: reads are External Research only as well
    site_id = requested_site(db, site_id)
    readings = (
        db.query(Team1SimulatorHourDB)
        .filter(
            Team1SimulatorHourDB.site_id == site_id,
            Team1SimulatorHourDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        )
        .order_by(Team1SimulatorHourDB.timestamp_hour.desc())
        .limit(5000)
        .all()
    )
    forecasts = (
        db.query(Team1SimulatorForecastDB)
        .filter(
            Team1SimulatorForecastDB.site_id == site_id,
            Team1SimulatorForecastDB.source_id == TEAM1_SIMULATOR_SOURCE_ID,
        )
        .order_by(Team1SimulatorForecastDB.issued_at.desc())
        .limit(10000)
        .all()
    )
    evaluated = evaluate_aligned_simulator_forecasts(
        forecasts=[{
            "horizon_hours": row.horizon_hours,
            "issued_at": row.issued_at,
            "target_hour_end": row.target_hour_end,
            "p50_kwh": row.p50_kwh,
            "interval80_lower_kwh": row.interval80_lower_kwh,
            "interval80_upper_kwh": row.interval80_upper_kwh,
        } for row in forecasts],
        readings=[{
            "timestamp_hour": row.timestamp_hour,
            "received_at": row.received_at,
            "energy_kwh": row.energy_kwh,
        } for row in readings],
    )
    return {
        "site_id": site_id,
        "data_mode": "SIMULATED",
        **evaluated,
    }


# -----------------------------------------------------------------------------
# EXTERNAL RESEARCH (Team 1 handoff integration, Team 2 planning, export)
# -----------------------------------------------------------------------------
from app.research_api import router as research_router  # noqa: E402

app.include_router(research_router)

# -----------------------------------------------------------------------------
# KU MONTHLY WORKSPACE (v18.2): verified facilities inventory, monthly Model Lab,
# replay / rolling vintages, What-If. KU tenant only; additive ku_lab_* tables.
# -----------------------------------------------------------------------------
from app.ku_api import build_ku_router  # noqa: E402

app.include_router(build_ku_router(get_db))

# v18.5: read-only KU transfer-learning & data-scarcity research (E1–E4 artifacts). KU tenant only, GET only.
from app.ku_transfer_research import build_transfer_research_router  # noqa: E402

app.include_router(build_transfer_research_router(get_db))

# v19.0: operator-facing operations analytics, operator settings and EV Growth & Infrastructure Outlook
# (virtual site + KU). Reads observations only; settings/scenarios live in app.planning_store (never evision_ku).
from app.operations_api import build_operations_routers  # noqa: E402

for _ops_router in build_operations_routers(get_db):
    app.include_router(_ops_router)

# -----------------------------------------------------------------------------
# VIRTUAL CHARGING SITE (v18.4): Alia simulator as the External Research site —
# clock control, forecast path, adapted trust rule, CVaR optimizer, audit, alerts.
# -----------------------------------------------------------------------------
from app.sim_site import build_router as build_site_router  # noqa: E402

app.include_router(build_site_router(get_db))


@app.get("/api/v1/infrastructure/profile")
def get_infrastructure_profile(db: Session = Depends(get_db)):
    """Infrastructure evidence for the signed-in tenant (field-level evidence classes)."""
    from app.team2_planning import load_profiles

    organization = db.info["organization"]
    profiles = [p for p in load_profiles() if p.get("tenant") == organization]
    if organization == "KU":
        profile = next((p for p in profiles if p["profile_id"] == "KU_MAIN_FACILITIES_LIST"), None)
        units = sum(item["count"] for item in (profile or {}).get("units", []))
        listed_kw = sum(item["count"] * item["listed_kw"] for item in (profile or {}).get("units", []))
        return {
            "tenant": "KU",
            "profile": profile,
            "summary": {
                "listed_units": units,
                "metered_units": sum(item["count"] for item in (profile or {}).get("units", []) if item.get("metered")),
                "sum_of_listed_kw": listed_kw,
                "sum_note": "Arithmetic sum of listed nameplate kW; not a feeder rating, diversity-adjusted demand or verified capacity.",
            },
        }
    return {
        "tenant": organization,
        "profiles": profiles,
        "note": "External Research infrastructure profiles are SCENARIO evidence only.",
    }


# ----------------------------------------------------------------------------- v20.0 Mall Use Case (Simulated)
from app.mall.api import build_router as build_mall_router  # noqa: E402

app.include_router(build_mall_router(_decode_token))

# ----------------------------------------------------------------------------- v20.1 cybersecurity & security monitoring
# Mohammed's EVGuard (SDP II cybersecurity work) integrated in-process: device gateway, Security Center API, demo.
from app.security.api import build_router as build_security_router, build_device_router  # noqa: E402

app.include_router(build_security_router(_decode_token))
from app.platform.api import build_router as build_platform_router  # noqa: E402  (v21.0 unified five-workspace API)
app.include_router(build_platform_router(_decode_token))
app.include_router(build_device_router())

# Read-only, opt-in physical KU monitoring; separate from virtual/monthly data.
from app.smappee import build_smappee_router
app.include_router(build_smappee_router(_decode_token))

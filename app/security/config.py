"""Security configuration (v20.1). Environment-driven, validated, no secrets."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SECRETS_PATH = Path(os.getenv("EVISION_SECURITY_SECRETS_PATH", str(ROOT / "var" / "security" / "device_secrets.json")))
CONTRIB_ROOT = ROOT / "contrib" / "mohammed_cybersecurity" / "SDP2_Cybersecurity"
STUDY_ROOT = ROOT / "research" / "security_detection"

POLICY_VERSION = "evision-security-1 (port of evguard-policy-1)"
# Mohammed's defaults, unchanged.
FRESHNESS_SECONDS = 300
FUTURE_SKEW_SECONDS = 30
GATE_RECEIVE_FRESHNESS_SECONDS = 300
MAX_BODY_BYTES = 16384
# v21.0: the v20 fictional Mall simulator is retired from the Mall workspace (which now holds the historical Shopping Mall
# sessions). Its signed meters, ingest checks and forecast-input manifests keep working under this hidden tenant, which no
# workspace can see (isolated test utility; started only with EVision.command --legacy-mall-sim).
LEGACY_MALL_TENANT = "MALL_LEGACY_SIM"
SESSION_LAB_DEVICE_RATING_KW = 120.0   # configured TEST-device rating for session-workspace labs (not a real charger rating)


def legacy_mall_enabled() -> bool:
    return os.getenv("EVISION_LEGACY_MALL_SIM", "0").strip() == "1"


def statistical_mode() -> str:
    """off | advisory | enforce. Default ADVISORY: a statistical flag creates a review event; the value is accepted.

    Mohammed's baseline (and the pre-registered study) did not validate statistical rejection, so EVision does not
    quarantine plausible readings on a statistical score unless an operator explicitly opts in with ``enforce``.
    """
    value = os.getenv("EVISION_SECURITY_STATISTICAL_MODE", "advisory").strip().lower()
    return value if value in ("off", "advisory", "enforce") else "advisory"


def gate_mode() -> str:
    """Always REPORT in v20.1: Mohammed's strict 24-hour gate is computed and shown, never used to block forecasts, because it
    allowed only 48.22 % of clean origins in his evaluation (and 26–60 % with EVision's forecaster, see the study). An enforcing
    mode is deliberately not implemented; the variable EVISION_SECURITY_GATE_MODE is reserved."""
    return "report"


def mall_enforce() -> bool:
    """Mall readings are stored only after a device-signed security verdict (default on in v20.1)."""
    return os.getenv("EVISION_SECURITY_MALL_ENFORCE", "1").strip() not in ("0", "false", "no")


def allow_remote_devices() -> bool:
    """Device ingestion over plain HTTP is only accepted from the loopback interface (the HMAC still protects
    integrity, but a device token would be visible on a network). Remote devices require HTTPS termination."""
    return os.getenv("EVISION_SECURITY_ALLOW_REMOTE_DEVICES", "0").strip() in ("1", "true", "yes")

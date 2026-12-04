"""Runtime security-log sink (v20.1).

Every ingestion path writes its security-relevant decisions here, so the Security Center shows one history:
  device_gateway       signed packets (Mohammed's contract) — written by the engine itself
  mall_ingest          Mall hours: reading accepted only with a matching device-signed security record
  legacy_measurements  POST /api/v1/measurements (user-session authenticated, NOT device-signed)
  site_simulator       External Research virtual-site simulator (user-session authenticated, NOT device-signed)
  auth                 failed workspace sign-ins (email stored only as a SHA-256 prefix; passwords never)
  forecast_integrity   forecast-input manifests and their verification
  demo / review / system

Logging must never break ingestion: failures are swallowed and printed once (without payloads).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

UTC = timezone.utc
_warned = {"x": False}


def record(tenant: str, channel: str, event_type: str, status: str, *, reasons: Optional[list[str]] = None,
           severity: str = "INFO", detection_method: Optional[str] = None, action_taken: Optional[str] = None,
           requires_review: bool = False, summary: Optional[str] = None, details: Optional[dict[str, Any]] = None,
           is_test: bool = False, db=None, **fields: Any) -> Optional[int]:
    from app.security import store
    from app.security.models import SecAudit
    own = db is None
    try:
        s = db or store.open_session()

        def fit(v, n):                     # never lose an audit event because a text is longer than its column
            return v if v is None or len(v) <= n else v[: n - 1] + "…"
        detection_method, action_taken = fit(detection_method, 80), fit(action_taken, 120)
        for k, n in (("device_id", 160), ("stream_id", 160), ("message_id", 160), ("record_id", 40), ("site_id", 160), ("data_origin", 32)):
            if isinstance(fields.get(k), str):
                fields[k] = fit(fields[k], n)
        row = SecAudit(tenant=tenant, at=fields.pop("at", None) or datetime.now(UTC), channel=channel, event_type=event_type,
                       status=status, reasons=list(reasons or []), severity=severity, detection_method=detection_method,
                       action_taken=action_taken, requires_review=requires_review,
                       review_status=(("TEST" if is_test else "OPEN") if requires_review else "NONE"),
                       summary=summary, details=details or {}, is_test=is_test, **fields)
        s.add(row)
        if own:
            s.commit()
        else:
            s.flush()
        rid = row.id
        if own:
            s.close()
        return rid
    except Exception as exc:  # noqa: BLE001
        if not _warned["x"]:
            print(f"WARNING: security audit log unavailable ({type(exc).__name__}); ingestion continues.")
            _warned["x"] = True
        try:
            if own:
                s.close()
        except Exception:  # noqa: BLE001
            pass
        return None


def email_ref(email: str) -> str:
    return "sha256:" + hashlib.sha256((email or "").strip().lower().encode()).hexdigest()[:12]


def legacy_reason_info(reasons: list[str]) -> tuple[str, str]:
    """Detection method / severity for EVision's pre-existing rule validator (measurement_validation.py)."""
    if not reasons:
        return "Measurement sanity rules (legacy endpoint)", "INFO"
    if "DUPLICATE_SEQUENCE" in reasons:
        return "Duplicate sequence check (legacy endpoint)", "MEDIUM"
    return "Measurement sanity rules (legacy endpoint)", "MEDIUM"

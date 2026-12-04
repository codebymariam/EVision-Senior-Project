"""Shared security engines and startup initialization."""

from __future__ import annotations

import re
import threading
from typing import Optional

from app.security import config, store
from app.security.engine import PgSecurityEngine

_lock = threading.Lock()
_engines: dict[str, PgSecurityEngine] = {}
_LAB_STREAM = re.compile(r"^(?P<base>.+)-r(?P<run>\d{1,9})$")
STARTUP: dict[str, object] = {"ready": False, "error": None, "devices": 0}


def _lab_stream_allowed(device, stream_id: str) -> bool:
    """A security-lab stream is valid only for a RUNNING demonstration run of the device's own tenant."""
    from app.security.models import SecDemoRun
    m = _LAB_STREAM.fullmatch(stream_id or "")
    if not m or m.group("base") != device.stream_base:
        return False
    with store.session_scope() as db:
        run = db.get(SecDemoRun, int(m.group("run")))
        return run is not None and run.tenant == device.tenant and run.status == "RUNNING"


def _resolver(device):
    if device.stream_policy == "mall_generation":
        from app.security.mall_link import generation_stream_allowed
        return lambda s: generation_stream_allowed(device, s)
    if device.stream_policy == "lab_run":
        return lambda s: _lab_stream_allowed(device, s)
    return lambda s: False


def engine(statistical_mode: Optional[str] = None) -> PgSecurityEngine:
    """``statistical_mode=None`` follows EVISION_SECURITY_STATISTICAL_MODE; "off" is used for simulated-history bootstrap."""
    key = statistical_mode or "env"
    with _lock:
        if key not in _engines:
            from app.security import detectors
            _engines[key] = PgSecurityEngine(store.open_session, detectors=detectors.provider, stream_resolver=_resolver,
                                             statistical_mode=statistical_mode)
        return _engines[key]


def startup() -> dict[str, object]:
    """Create the evision_security schema, apply the additive v20.2 migrations, sync the device registry.
    Never raises (EVision keeps running without security monitoring and says so)."""
    from app.security import audit, detectors, migrations, registry
    try:
        store.ensure_schema()
        report = migrations.run(store.engine())
        with store.session_scope() as db:
            n = registry.sync_registry(db)
        code, label = detectors.runtime_candidate()
        STARTUP.update(ready=True, error=None, devices=n, migrations=report)
        from app.security.views import WORKSPACES as _WS
        for tenant in _WS:                                     # one note per workspace (no shared SYSTEM rows)
            audit.record(tenant, "system", "security_startup", "info",
                         summary=(f"Security monitoring started (EVGuard Security Engine, {config.POLICY_VERSION}); statistical detection "
                                  f"{config.statistical_mode().upper()} ({detectors.detector_name(code)}); 24-Hour Trust Gate "
                                  f"{config.gate_mode().upper()}"),
                         details={"policy_version": config.POLICY_VERSION, "statistical_mode": config.statistical_mode(),
                                  "gate_mode": config.gate_mode(), "detector": code, "detector_label": label})
    except Exception as exc:  # noqa: BLE001
        STARTUP.update(ready=False, error=f"{type(exc).__name__}: {str(exc)[:300]}")
        print(f"WARNING: security monitoring not available ({type(exc).__name__}). Run scripts/setup_databases.sh to create evision_security.")
    return STARTUP

"""v21.0 platform start-up (called from app.main). Never raises: KU and External Research must keep working even if the
platform databases are missing (the platform endpoints then answer 503 with a clear message).

1. evision_platform schema; the three history databases' schema and immutability triggers.
2. KU default customer tariff: FREE (AED 0/kWh) — created once, never overwritten.
3. Historical import: if a session workspace has no imported sessions, the idempotent importer runs in a background thread
   (the launcher normally runs scripts/import_historical_dataset.py before the backend starts).
4. Evidence verification in a background thread: every stored historical record is compared with its source fingerprint and
   one operational audit event per workspace is written (Security Center › Overview "Is the historical evidence intact?").
"""

from __future__ import annotations

import threading
from typing import Any

from sqlalchemy import func, select

STATUS: dict[str, Any] = {"ready": False, "error": None, "history": {}, "import": {}, "verification": {}}


def _imported(ws: str) -> int:
    from app.platform import store
    from app.platform.models import HistSession
    with store.history(ws) as s:
        return int(s.execute(select(func.count()).select_from(HistSession)).scalar() or 0)


def _background(sessions_to_import: list[str]) -> None:
    from app.platform import changes, importer, integrity, providers
    from app.platform.workspaces import SESSION_WORKSPACES
    for ws in sessions_to_import:
        try:
            rep = importer.import_workspace(ws)
            STATUS["import"][ws] = {"stored": rep.get("stored_sessions"), "rejected": rep.get("rejected"), "duplicates": rep.get("duplicates")}
            changes.log(ws, "DATA_IMPORTED", f"Historical sessions imported: {rep.get('stored_sessions'):,} records "
                                              f"({rep.get('category')}, source archive {str(rep.get('archive_sha256'))[:12]}…).")
            providers.clear_cache()
        except Exception as exc:  # noqa: BLE001
            STATUS["import"][ws] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    # Defaults dependent on source TOU may be unavailable until the first import finishes.
    from app.platform import config_store as C
    from app.platform.workspaces import ORDER as WS_ORDER
    for ws in WS_ORDER:
        try:
            C.ensure_default_tariff(ws)
        except Exception as exc:  # noqa: BLE001
            STATUS.setdefault("tariff_defaults", {})[ws] = f"{type(exc).__name__}: {str(exc)[:160]}"
    # v21.1: build the virtual-operations profiles (drivers + forecast reference) so the first sign-in opens instantly.
    from app.platform import operations
    from app.platform.workspaces import ORDER
    for ws in ORDER:
        try:
            operations.profile(ws)
            STATUS.setdefault("operations", {})[ws] = "READY"
        except Exception as exc:  # noqa: BLE001
            STATUS.setdefault("operations", {})[ws] = f"{type(exc).__name__}: {str(exc)[:200]}"
    for ws in list(SESSION_WORKSPACES) + ["KU"]:
        try:
            res = integrity.verify_and_record(ws)
            STATUS["verification"][ws] = {k: res.get(k) for k in ("status", "checked", "stored", "mismatched")}
        except Exception as exc:  # noqa: BLE001
            STATUS["verification"][ws] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def startup(run_background: bool = True) -> dict[str, Any]:
    try:
        from app.platform import config_store, store
        from app.platform.workspaces import SESSION_WORKSPACES
        store.ensure_platform_schema()
        missing = []
        for ws in SESSION_WORKSPACES:
            store.ensure_history_schema_any(ws)
            n = _imported(ws)
            STATUS["history"][ws] = n
            if n == 0:
                missing.append(ws)
        from app.platform.workspaces import ORDER
        for ws in ORDER:
            config_store.ensure_default_tariff(ws)
        STATUS.update(ready=True, error=None)
        if run_background:
            threading.Thread(target=_background, args=(missing,), name="evision-platform-startup", daemon=True).start()
    except Exception as exc:  # noqa: BLE001
        STATUS.update(ready=False, error=f"{type(exc).__name__}: {str(exc)[:300]}")
        print(f"WARNING: EVision platform databases unavailable ({type(exc).__name__}). Run scripts/setup_databases.sh and "
              "scripts/import_historical_dataset.py.")
    return STATUS

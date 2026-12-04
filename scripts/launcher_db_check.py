#!/usr/bin/env python3
"""READ-ONLY database readiness check used by EVision.command.

Prints shell-friendly KEY=VALUE lines, e.g.

    KU_DB=READY            (exists and reachable)
    KU_TABLES=27           (pre-existing KU tables, excluding the additive ku_lab_* tables)
    KU_LAB=READY | NOT_INITIALIZED | NO_MONTHLY_DATA   (v18.2 KU Model Lab)
    EXTERNAL_DB=READY      (Team 1 handoff imported)
    EXTERNAL_DB=NOT_INITIALIZED   (exists, but no completed Team 1 import)
    EXTERNAL_DB=MISSING    (database does not exist)
    EXTERNAL_LAST_IMPORT=import-20261007T081305Z-589e67a0
    SAME_DATABASE=NO

It only runs SELECT statements. It never creates, alters, deletes or resets
anything, in evision_ku or in evision_othercompany.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

from sqlalchemy import create_engine, inspect, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402


def _emit(key: str, value: object) -> None:
    text_value = str(value).replace("\n", " ").strip()
    print(f"{key}={text_value}")


def _probe(url: str):
    """Return (status, current_database, server_identity, inspector-or-None, engine)."""
    engine = create_engine(url, pool_pre_ping=True)
    try:
        connection = engine.connect()
    except Exception as exc:  # noqa: BLE001 - classify any connection failure
        message = str(exc).lower()
        if "does not exist" in message:
            return "MISSING", None, None, None, engine
        if "connection refused" in message or "could not connect" in message or "no such file" in message:
            return "UNREACHABLE", None, None, None, engine
        if "password authentication failed" in message or "role" in message and "does not exist" in message:
            return "AUTH_FAILED", None, None, None, engine
        return "ERROR", None, None, None, engine
    with connection:
        current = connection.execute(text("SELECT current_database()")).scalar()
        identity = connection.execute(text("SELECT inet_server_addr()::text || ':' || inet_server_port()::text")).scalar()
    return "REACHABLE", current, identity, inspect(engine), engine


def main() -> int:
    ku_url = os.getenv("KU_DATABASE_URL", "")
    ext_url = os.getenv("OTHERCOMPANY_DATABASE_URL", "")
    if not ku_url or not ext_url:
        _emit("CONFIG", "MISSING_DATABASE_URLS")
        return 1
    _emit("KU_DB_NAME", make_url(ku_url).database)
    _emit("EXTERNAL_DB_NAME", make_url(ext_url).database)
    if make_url(ext_url).database == "evision_ku" or ku_url == ext_url:
        _emit("SAME_DATABASE", "YES")
        return 1

    status, ku_current, ku_identity, ku_inspector, ku_engine = _probe(ku_url)
    if status == "REACHABLE":
        _emit("KU_DB", "READY")
        ku_tables = set(ku_inspector.get_table_names())
        _emit("KU_TABLES", len([t for t in ku_tables if not t.startswith("ku_lab_")]))
        # v18.2 KU Model Lab (additive ku_lab_* tables). SELECT only.
        if "ku_lab_monthly_energy" not in ku_tables:
            _emit("KU_LAB", "NOT_INITIALIZED")
        else:
            with ku_engine.connect() as connection:
                rows = connection.execute(text("SELECT count(*) FROM ku_lab_monthly_energy")).scalar()
                runs = connection.execute(text("SELECT count(*) FROM ku_lab_forecast_runs")).scalar() if "ku_lab_forecast_runs" in ku_tables else 0
            _emit("KU_LAB", "READY" if rows else "NO_MONTHLY_DATA")
            _emit("KU_LAB_MONTHLY_ROWS", rows)
            _emit("KU_LAB_FORECAST_VINTAGES", runs)
    else:
        _emit("KU_DB", status)

    status, ext_current, ext_identity, ext_inspector, ext_engine = _probe(ext_url)
    if status != "REACHABLE":
        _emit("EXTERNAL_DB", status)
    else:
        tables = set(ext_inspector.get_table_names())
        if "research_import_runs" not in tables:
            _emit("EXTERNAL_DB", "NOT_INITIALIZED")
        else:
            with ext_engine.connect() as connection:
                row = connection.execute(text(
                    "SELECT import_run_id FROM research_import_runs WHERE status LIKE 'COMPLETED%' "
                    "ORDER BY started_at DESC LIMIT 1"
                )).first()
                counts = {
                    name: connection.execute(text(f"SELECT count(*) FROM {name}")).scalar()
                    for name in ("research_acn_forecasts", "research_urbanev_forecasts")
                    if name in tables
                }
            if row is None:
                _emit("EXTERNAL_DB", "NOT_INITIALIZED")
            else:
                _emit("EXTERNAL_DB", "READY")
                _emit("EXTERNAL_LAST_IMPORT", row[0])
                for name, value in counts.items():
                    _emit(name.upper(), value)

    same = (ku_current is not None and ext_current is not None
            and ku_current == ext_current and ku_identity == ext_identity)

    # v20.0 Mall Use Case (Simulated): its own database. SELECT only.
    mall_url = os.getenv("MALL_DATABASE_URL", "")
    if not mall_url:
        _emit("MALL_DB", "NOT_CONFIGURED")
    else:
        mall_name = make_url(mall_url).database
        _emit("MALL_DB_NAME", mall_name)
        if mall_name in ("evision_ku", "evision_othercompany") or mall_url in (ku_url, ext_url):
            _emit("MALL_DB", "CONFLICT")
            same = True
        else:
            status, mall_current, mall_identity, mall_inspector, mall_engine = _probe(mall_url)
            if status != "REACHABLE":
                _emit("MALL_DB", status)
            else:
                if (mall_current, mall_identity) in ((ku_current, ku_identity), (ext_current, ext_identity)):
                    _emit("MALL_DB", "CONFLICT")
                    same = True
                else:
                    tables = set(mall_inspector.get_table_names())
                    if "mall_hours" not in tables:
                        _emit("MALL_DB", "EMPTY")
                    else:
                        with mall_engine.connect() as connection:
                            hours = connection.execute(text("SELECT count(*) FROM mall_hours")).scalar()
                        _emit("MALL_DB", "READY" if hours else "EMPTY")
                        _emit("MALL_HOURS", hours)
    # v20.1 security monitoring: its own database. SELECT only.
    sec_url = os.getenv("SECURITY_DATABASE_URL", "")
    if not sec_url:
        _emit("SECURITY_DB", "NOT_CONFIGURED")
    else:
        sec_name = make_url(sec_url).database
        _emit("SECURITY_DB_NAME", sec_name)
        if sec_name in ("evision_ku", "evision_othercompany", "evision_mall") or sec_url in (ku_url, ext_url, mall_url):
            _emit("SECURITY_DB", "CONFLICT")
        else:
            status, _c, _i, sec_inspector, sec_engine = _probe(sec_url)
            if status != "REACHABLE":
                _emit("SECURITY_DB", status)
            else:
                tables = set(sec_inspector.get_table_names())
                if "sec_audit" not in tables:
                    _emit("SECURITY_DB", "EMPTY")
                else:
                    with sec_engine.connect() as connection:
                        events = connection.execute(text("SELECT count(*) FROM sec_audit WHERE NOT is_test")).scalar()
                    _emit("SECURITY_DB", "READY")
                    _emit("SECURITY_EVENTS", events)
    # v21.0: history databases (Mall / Bus Station / Government Agency) and the platform database. SELECT only.
    taken = {"evision_ku", "evision_othercompany", "evision_mall", "evision_security"}
    for key, env_key, table in (("MALL_HISTORY", "MALL_HISTORY_DATABASE_URL", "hist_sessions"),
                                ("BUS_STATION", "BUS_STATION_DATABASE_URL", "hist_sessions"),
                                ("GOV_AGENCY", "GOV_AGENCY_DATABASE_URL", "hist_sessions"),
                                ("PLATFORM", "PLATFORM_DATABASE_URL", "plat_tariffs")):
        url = os.getenv(env_key, "")
        if not url:
            _emit(f"{key}_DB", "NOT_CONFIGURED")
            continue
        name = make_url(url).database
        if name in taken:
            _emit(f"{key}_DB", "CONFLICT")
            continue
        taken.add(name)
        status, _c, _i, insp, eng = _probe(url)
        if status != "REACHABLE":
            _emit(f"{key}_DB", status)
            continue
        if table not in set(insp.get_table_names()):
            _emit(f"{key}_DB", "EMPTY")
            continue
        _emit(f"{key}_DB", "READY")
        if table == "hist_sessions":
            with eng.connect() as connection:
                _emit(f"{key}_SESSIONS", connection.execute(text("SELECT count(*) FROM hist_sessions")).scalar())
    _emit("SAME_DATABASE", "YES" if same else "NO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

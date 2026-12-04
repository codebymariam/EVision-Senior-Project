#!/usr/bin/env python3
"""Internal helper for reset_othercompany_for_team1.sh. Do not run directly.

Subcommands:
  target-name   print the database name in OTHERCOMPANY_DATABASE_URL
  ku-name       print the database name in KU_DATABASE_URL
  check         verify the PostgreSQL server is reachable (maintenance DB)
  recreate      DROP + CREATE exactly "evision_othercompany" (hard-coded)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

from sqlalchemy.engine import make_url  # noqa: E402

from app.db_safety import (  # noqa: E402
    EXTERNAL_RESEARCH_DATABASE,
    UnsafeDatabaseTarget,
    require_external_research_target,
)

DEFAULT_OTHER = "postgresql+psycopg2://localhost:5432/evision_othercompany"
DEFAULT_KU = "postgresql+psycopg2://localhost:5432/evision_ku"


def _other_url() -> str:
    return os.getenv("OTHERCOMPANY_DATABASE_URL", DEFAULT_OTHER)


def _ku_url() -> str:
    return os.getenv("KU_DATABASE_URL", DEFAULT_KU)


def _maintenance_connection():
    import psycopg2

    url = make_url(_other_url())
    params = {
        "dbname": "postgres",
        "host": url.host or url.query.get("host"),
        "port": url.port,
        "user": url.username,
        "password": url.password,
    }
    params = {key: value for key, value in params.items() if value}
    connection = psycopg2.connect(**params)
    connection.autocommit = True
    return connection


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 64
    command = sys.argv[1]
    if command == "target-name":
        print(make_url(_other_url()).database or "")
        return 0
    if command == "ku-name":
        print(make_url(_ku_url()).database or "")
        return 0
    try:
        require_external_research_target(_other_url(), _ku_url())
    except UnsafeDatabaseTarget as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    if command == "check":
        try:
            connection = _maintenance_connection()
            with connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                print(cursor.fetchone()[0])
            connection.close()
            return 0
        except Exception as exc:
            print(f"PostgreSQL is not reachable: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
    if command == "recreate":
        # The database name below is a constant, never taken from user input.
        name = EXTERNAL_RESEARCH_DATABASE
        assert name == "evision_othercompany"
        connection = _maintenance_connection()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = %s AND pid <> pg_backend_pid()",
                    (name,),
                )
                cursor.execute('DROP DATABASE IF EXISTS "evision_othercompany"')
                cursor.execute('CREATE DATABASE "evision_othercompany"')
            print("Recreated empty database evision_othercompany.")
            return 0
        except Exception as exc:
            print(f"Could not recreate evision_othercompany: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        finally:
            connection.close()
    print(f"Unknown command {command!r}", file=sys.stderr)
    return 64


if __name__ == "__main__":
    raise SystemExit(main())

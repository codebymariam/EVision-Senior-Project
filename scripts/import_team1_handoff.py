#!/usr/bin/env python3
"""Import the Team 1 -> Team 2 handoff into External Research (evision_othercompany).

Safe to rerun: identical rows are skipped, conflicting rows are rejected and
reported, nothing is overwritten. Refuses evision_ku and any database whose
name is not exactly evision_othercompany.

Usage (from the project folder, with .venv active):

    python scripts/import_team1_handoff.py
    python scripts/import_team1_handoff.py --report-json var/import_report.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

from sqlalchemy import create_engine, text  # noqa: E402

from app.db_safety import UnsafeDatabaseTarget, require_external_research_target  # noqa: E402
from app.team1_import import run_import  # noqa: E402


DEFAULT_URL = "postgresql+psycopg2://localhost:5432/evision_othercompany"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=None,
                        help="Override OTHERCOMPANY_DATABASE_URL (must still be evision_othercompany)")
    parser.add_argument("--project-root", default=str(PROJECT_ROOT))
    parser.add_argument("--report-json", default=None, help="Write the import report to this JSON file")
    parser.add_argument("--allow-sqlite-for-tests", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    url = args.database_url or os.getenv("OTHERCOMPANY_DATABASE_URL", DEFAULT_URL)
    ku_url = os.getenv("KU_DATABASE_URL")
    try:
        name = require_external_research_target(url, ku_url, allow_sqlite_for_tests=args.allow_sqlite_for_tests)
    except UnsafeDatabaseTarget as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2

    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "postgresql":
                actual = connection.execute(text("SELECT current_database()")).scalar()
                if actual != name:
                    print(f"REFUSED: connected database is {actual!r}, expected {name!r}", file=sys.stderr)
                    return 2
            else:
                connection.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        print(f"ERROR: cannot connect to External Research database: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("Start Postgres.app and check OTHERCOMPANY_DATABASE_URL in .env.", file=sys.stderr)
        return 1

    print(f"Importing Team 1 handoff into {name} ...")
    try:
        report = run_import(engine, Path(args.project_root))
    except Exception as exc:
        print(f"IMPORT FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({
        "import_run_id": report["import_run_id"],
        "status": report["status"],
        "actual_counts": report["actual_counts"],
        "documented_counts": report["documented_counts"],
        "discrepancies": report["discrepancies"],
        "package_checksums_match": report["checksum_verification"].get("all_match"),
        "inserted": {k: v["inserted"] for k, v in report["counts"].items() if isinstance(v, dict) and "inserted" in v},
        "skipped_identical": {k: v["skipped_identical"] for k, v in report["counts"].items() if isinstance(v, dict) and "skipped_identical" in v},
        "rejected": {k: v["rejected"] for k, v in report["counts"].items() if isinstance(v, dict) and "rejected" in v},
        "norway": report["not_included"]["integration_status"],
    }, indent=2))
    if args.report_json:
        Path(args.report_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_json).write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"Full report written to {args.report_json}")
    return 0 if report["status"] in {"COMPLETED", "COMPLETED_WITH_REJECTIONS"} else 1


if __name__ == "__main__":
    raise SystemExit(main())

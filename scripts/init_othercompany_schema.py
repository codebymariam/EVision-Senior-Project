#!/usr/bin/env python3
"""Create the EVision schema in evision_othercompany ONLY (no demo data).

Called by reset_othercompany_for_team1.sh after it recreates the database.
Creates the shared operational tables plus the External Research tables.
It never connects to evision_ku and never inserts sample rows.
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
from sqlalchemy.orm import declarative_base  # noqa: E402,F401

from app.db_safety import UnsafeDatabaseTarget, require_external_research_target  # noqa: E402


def main() -> int:
    url = os.getenv("OTHERCOMPANY_DATABASE_URL", "postgresql+psycopg2://localhost:5432/evision_othercompany")
    try:
        name = require_external_research_target(url, os.getenv("KU_DATABASE_URL"))
    except UnsafeDatabaseTarget as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    # Import model metadata without creating the multi-tenant engines in
    # app.database (which would also connect to KU).
    from app.database import Base
    from app import models as _models  # noqa: F401
    from app.research_models import ResearchBase

    engine = create_engine(url, pool_pre_ping=True)
    with engine.connect() as connection:
        actual = connection.execute(text("SELECT current_database()")).scalar()
    if actual != name:
        print(f"REFUSED: connected to {actual!r}, expected {name!r}", file=sys.stderr)
        return 2
    Base.metadata.create_all(bind=engine)
    ResearchBase.metadata.create_all(bind=engine)
    tables = sorted(inspect(engine).get_table_names())
    print(f"Schema ready in {actual}: {len(tables)} tables (no demo rows inserted).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

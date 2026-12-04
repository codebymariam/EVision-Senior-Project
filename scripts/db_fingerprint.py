#!/usr/bin/env python3
"""READ-ONLY fingerprint of a PostgreSQL database (row counts + content hash).

Used to prove that evision_ku is unchanged by External Research tooling.
It only runs SELECT statements inside a READ ONLY transaction.

    python scripts/db_fingerprint.py --which KU --out var/ku_before.json
    python scripts/db_fingerprint.py --which KU --compare var/ku_before.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

from sqlalchemy import create_engine, inspect, text  # noqa: E402


def fingerprint(url: str, exclude_prefixes: tuple[str, ...] = ()) -> dict:
    engine = create_engine(url)
    result = {"database": None, "tables": {}}
    if exclude_prefixes:
        result["excluded_table_prefixes"] = list(exclude_prefixes)
    with engine.connect() as connection:
        if engine.dialect.name == "postgresql":
            connection.execute(text("SET TRANSACTION READ ONLY"))
            result["database"] = connection.execute(text("SELECT current_database()")).scalar()
        tables = sorted(t for t in inspect(connection).get_table_names() if not t.startswith(exclude_prefixes or ("\0",)))
        for table in tables:
            quoted = engine.dialect.identifier_preparer.quote(table)
            count = connection.execute(text(f"SELECT COUNT(*) FROM {quoted}")).scalar()
            digest = hashlib.sha256()
            if engine.dialect.name == "postgresql":
                rows = connection.execute(text(
                    f"SELECT md5(t::text) AS h FROM {quoted} AS t ORDER BY 1"
                ))
            else:
                rows = connection.execute(text(f"SELECT * FROM {quoted} ORDER BY 1"))
            for row in rows:
                digest.update(str(tuple(row)).encode("utf-8"))
            result["tables"][table] = {"rows": int(count), "sha256": digest.hexdigest()}
    engine.dispose()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--which", choices=("KU", "OTHERCOMPANY"), default="KU")
    parser.add_argument("--url", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument("--compare", default=None)
    parser.add_argument("--exclude-ku-lab", action="store_true",
                        help="Fingerprint only the pre-existing KU tables (skip the additive v18.2 ku_lab_* tables).")
    args = parser.parse_args()
    url = args.url or os.getenv(f"{args.which}_DATABASE_URL")
    if not url:
        print(f"{args.which}_DATABASE_URL is not set", file=sys.stderr)
        return 1
    try:
        current = fingerprint(url, ("ku_lab_",) if args.exclude_ku_lab else ())
    except Exception as exc:
        print(f"Could not fingerprint {args.which}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(current, indent=2), encoding="utf-8")
        total = sum(item["rows"] for item in current["tables"].values())
        print(f"Fingerprint of {current['database']}: {len(current['tables'])} tables, {total} rows -> {args.out}")
    if args.compare:
        before = json.loads(Path(args.compare).read_text(encoding="utf-8"))
        if before == current:
            print(f"UNCHANGED: {current['database']} matches {args.compare} (all tables, rows and content hashes).")
            return 0
        print(f"CHANGED: {current['database']} differs from {args.compare}", file=sys.stderr)
        for table in sorted(set(before["tables"]) | set(current["tables"])):
            if before["tables"].get(table) != current["tables"].get(table):
                print(f"  {table}: before={before['tables'].get(table)} after={current['tables'].get(table)}", file=sys.stderr)
        return 3
    if not args.out:
        print(json.dumps(current, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

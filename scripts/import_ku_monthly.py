#!/usr/bin/env python3
"""Import a canonical KU monthly CSV into evision_ku (additive ku_lab_* tables only).

Usage: python scripts/import_ku_monthly.py [path/to/file.csv]   (default: data/ku/ku_monthly_facilities.csv)

* Validates every row first; nothing is written if any row is invalid.
* Never overwrites: identical rows are skipped, conflicting rows are REJECTED and reported.
* Creates missing ku_lab_* tables (CREATE TABLE only). Existing KU tables are never altered.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    from sqlalchemy.orm import sessionmaker

    from app.database import engines
    from app.ku_lab_store import create_ku_lab_tables, import_rows
    from app.ku_monthly import read_canonical_csv

    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "ku" / "ku_monthly_facilities.csv"
    res = read_canonical_csv(path.read_text(encoding="utf-8"))
    if not res.ok:
        print(f"REJECTED: {len(res.errors)} invalid rows; nothing imported.")
        for e in res.errors[:20]:
            print("  ", e)
        return 2
    engine = engines["KU"]
    created = create_ku_lab_tables(engine)
    if created:
        print("created KU lab tables:", ", ".join(created))
    db = sessionmaker(bind=engine)()
    try:
        out = import_rows(db, res.rows, [path.name])
    finally:
        db.close()
    print(json.dumps({k: v for k, v in out.items() if k != "rejected"}, indent=2))
    for r in out["rejected"][:10]:
        print("  REJECTED", r)
    return 0 if out["rows_rejected"] == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())

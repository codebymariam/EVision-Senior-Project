#!/usr/bin/env python3
"""Import the Jiaxing EV charging dataset into the Mall / Bus Station / Government Agency history databases.

    .venv/bin/python scripts/import_historical_dataset.py            # import (idempotent) + print the quality report
    .venv/bin/python scripts/import_historical_dataset.py --verify   # also verify every stored row against the archive

* Source: data/historical/jiaxing_ev_charging/Dataset.zip (kept byte-for-byte; its SHA-256 is checked against SHA256SUMS).
* Each workspace has its own database (evision_mall_history, evision_bus_station, evision_government_agency); rows are
  insert-only and protected by database triggers. Re-running is a no-op (a completed run with the same archive and importer
  version returns its stored report).
* Nothing here touches evision_ku, evision_othercompany, evision_mall (legacy simulator) or evision_security.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true", help="verify every stored session against the archive")
    ap.add_argument("--workspace", choices=["MALL", "BUS_STATION", "GOV_AGENCY"], action="append")
    a = ap.parse_args()
    from app.platform import importer
    sums = (importer.ARCHIVE.parent / "SHA256SUMS").read_text().split()
    expected = dict(zip(sums[1::2], sums[0::2])).get("Dataset.zip")
    actual = hashlib.sha256(importer.ARCHIVE.read_bytes()).hexdigest()
    if expected and expected != actual:
        print(f"REFUSED: Dataset.zip SHA-256 {actual[:16]}… does not match SHA256SUMS ({expected[:16]}…).")
        return 2
    print(f"Source archive OK: {importer.ARCHIVE.relative_to(ROOT)} sha256 {actual[:16]}…")
    ok = True
    for ws in a.workspace or ["MALL", "BUS_STATION", "GOV_AGENCY"]:
        rep = importer.import_workspace(ws)
        keep = {k: rep.get(k) for k in ("category", "source_rows_category", "stored_sessions", "rejected", "duplicates", "flagged",
                                         "posts", "districts", "period", "energy_kwh_total", "actual_payment_cny_total",
                                         "counts_match_source", "already_imported")}
        print(f"\n{ws}: " + json.dumps(keep, indent=1, default=str))
        ok = ok and bool(rep.get("counts_match_source"))
        if a.verify:
            v = importer.verify_integrity(ws)
            print(f"  verification: {v['status']} — {v['checked']} checked, {v['mismatched']} mismatched")
            ok = ok and v["status"] == "VERIFIED"
    print("\nRESULT:", "PASS" if ok else "CHECK REPORT")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

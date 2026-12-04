#!/usr/bin/env python3
"""Build data/ku/ku_verified_inventory.json from the KU facilities asset spreadsheets.

Usage: python scripts/build_ku_inventory.py [--check]
--check  exit 1 if the committed JSON differs from a fresh build (no write).
Read-only with respect to databases.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.ku_inventory import build_inventory  # noqa: E402

OUT = ROOT / "data" / "ku" / "ku_verified_inventory.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    inv = build_inventory(ROOT / "data" / "ku" / "sources")
    text = json.dumps(inv, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.check:
        same = OUT.exists() and OUT.read_text(encoding="utf-8") == text
        print("KU inventory JSON:", "UP TO DATE" if same else "DIFFERS FROM SOURCES")
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8")
    for c, v in inv["campuses"].items():
        s = v["summary"]
        print(f"{c}: {s['listed_assets']} listed assets, {s['metered_assets']} metered, listed kW {s['listed_kw_total']}, ports {s['port_count_evidence']}")
    print("wrote", OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Convert the KU facilities meter workbooks into the canonical KU monthly import CSV.

Inputs (data/ku/sources/):
  Main_Campus_EV_Charger_6_units_Meter_Reading_2021_to_2026.xlsx   (6 metered chargers, cumulative readings)
  SAN_Campus_EV_charger_consumption_Last_12_Months.xlsx            (5 feeder meters, Mar 2025 - Feb 2026)
Outputs:
  data/ku/ku_monthly_facilities.csv            canonical import file (see app/ku_monthly.py)
  data/ku/ku_monthly_conversion_report.json    exclusions, reading-difference checks, facilities-total check
No database access.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.ku_inventory import load_inventory, sha256_file  # noqa: E402
from app.ku_monthly import convert_main_meter_workbook, convert_san_feeder_workbook, write_canonical_csv  # noqa: E402

SRC = ROOT / "data" / "ku" / "sources"
MAIN = SRC / "Main_Campus_EV_Charger_6_units_Meter_Reading_2021_to_2026.xlsx"
SAN = SRC / "SAN_Campus_EV_charger_consumption_Last_12_Months.xlsx"


def main() -> int:
    inv = load_inventory(ROOT / "data" / "ku" / "ku_verified_inventory.json")
    main_rows, main_rep = convert_main_meter_workbook(MAIN, inv["campuses"]["MAIN"])
    san_rows, san_rep = convert_san_feeder_workbook(SAN, inv["campuses"]["SAN"])
    out = ROOT / "data" / "ku" / "ku_monthly_facilities.csv"
    write_canonical_csv(main_rows + san_rows, out)
    report = {"MAIN": {"source_file": MAIN.name, "source_sha256": sha256_file(MAIN), "rows": len(main_rows), **main_rep},
              "SAN": {"source_file": SAN.name, "source_sha256": sha256_file(SAN), "rows": len(san_rows), **san_rep},
              "provenance": "KU Facilities meter data supplied to the SDP team (Mr. Babu): Main = 6 metered chargers since installation; SAN = feeder meters, last 12 months, only some chargers metered."}
    (ROOT / "data" / "ku" / "ku_monthly_conversion_report.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"MAIN rows {len(main_rows)} | excluded {len(main_rep['excluded'])} | reading-diff checks ok {main_rep['reading_checks']['ok']} mismatch {len(main_rep['reading_checks']['mismatch'])} | facilities total agree {main_rep['facilities_total_row_check']['agree']}")
    print(f"SAN rows {len(san_rows)} | feeders {len(san_rep['feeders'])}")
    print("wrote", out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

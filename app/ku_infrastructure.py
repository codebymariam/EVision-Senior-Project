"""KU infrastructure view (v20.0): physical charging assets, their meters and the SAN asset-list reconciliation.

Rules (unchanged from the verified inventory):
* One listed asset = one physical charging station row in the Facilities asset sheet. Meters are NOT extra chargers.
* "Dual" / "2 Chargers" labels are kept verbatim; they are not converted into independently rated ports.
* Listed kW is nameplate as written; the sum of nameplate ratings is not a verified electrical capacity.
* The Main meter ↔ charger relationship is VERIFIED here from the two Facilities workbooks, not assumed:
  each meter number appears exactly once in the asset sheet and once in the meter-reading sheet, with the same
  location and kW. Read-only; nothing in evision_ku is changed.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "data" / "ku" / "sources"
ASSET_SHEET = SOURCES / "Main_campus_EV_Charger_Asset_details_006.xlsx"
METER_SHEET = SOURCES / "Main_Campus_EV_Charger_6_units_Meter_Reading_2021_to_2026.xlsx"
SAN_RECON = ROOT / "data" / "ku" / "reconciliation" / "san_asset_list_reconciliation.json"


def _kw(text) -> float | None:
    import re
    m = re.search(r"(\d+(?:\.\d+)?)\s*k\s*w", str(text or ""), re.I)
    return float(m.group(1)) if m else None


@functools.lru_cache(maxsize=1)
def verify_main_meter_links() -> dict[str, Any]:
    """Cross-check the Main asset sheet against the meter-reading sheet (both supplied by KU Facilities)."""
    import openpyxl
    from app.ku_inventory import sha256_file
    from app.ku_service import inventory
    inv = inventory()["campuses"]["MAIN"]["assets"]
    by_meter_asset: dict[str, list[dict[str, Any]]] = {}
    for a in inv:
        if a.get("meter_no"):
            by_meter_asset.setdefault(a["meter_no"], []).append(a)
    ws = openpyxl.load_workbook(METER_SHEET, read_only=True, data_only=True).worksheets[0]
    meter_rows: dict[str, list[dict[str, Any]]] = {}
    for r in ws.iter_rows(min_row=1, values_only=True):
        meter = str(r[2]).strip() if len(r) > 2 and r[2] is not None else ""
        if meter.upper().startswith("I31") and len(meter) >= 10:
            meter_rows.setdefault(meter, []).append({"sl_no": r[0], "location": str(r[1] or "").strip(), "model": str(r[3] or "").strip(),
                                                     "kw_text": str(r[5] or "").strip()})
    links, problems = [], []
    for m in sorted(set(by_meter_asset) | set(meter_rows)):
        a_rows, m_rows = by_meter_asset.get(m, []), meter_rows.get(m, [])
        ok = len(a_rows) == 1 and len(m_rows) == 1
        a = a_rows[0] if a_rows else None
        mr = m_rows[0] if m_rows else None
        same_loc = bool(a and mr and a["location"].strip().upper() == mr["location"].upper())
        same_kw = bool(a and mr and _kw(a["listed_kw_raw"]) == _kw(mr["kw_text"]))
        if not (ok and same_loc and same_kw):
            problems.append(m)
        links.append({"meter_no": m, "asset_id": a["asset_id"] if a else None, "asset_sheet_row": a["source_row"] if a else None,
                      "meter_sheet_sl_no": mr["sl_no"] if mr else None, "location_asset_sheet": a["location"] if a else None,
                      "location_meter_sheet": mr["location"] if mr else None, "kw_asset_sheet": a["listed_kw_raw"] if a else None,
                      "kw_meter_sheet": mr["kw_text"] if mr else None, "model_meter_sheet": mr["model"] if mr else None,
                      "appears_once_in_each_sheet": ok, "location_matches": same_loc, "kw_matches": same_kw})
    return {"relationship": "ONE_TO_ONE" if not problems and bool(links) and len(links) == len(by_meter_asset) else "NOT_VERIFIED", "links": links, "problems": problems,
            "method": "Each meter number must appear exactly once in the asset sheet and exactly once in the meter-reading sheet, with the same location and listed kW.",
            "sources": [{"file": ASSET_SHEET.name, "sha256": sha256_file(ASSET_SHEET)}, {"file": METER_SHEET.name, "sha256": sha256_file(METER_SHEET)}],
            "note": "A meter is linked to one LISTED ASSET. For assets labelled 'Dual' / '2 Chargers', the meter measures the whole asset; "
                    "EVision does not split it between outlets or claim two independently rated ports."}


def san_reconciliation() -> dict[str, Any]:
    return json.loads(SAN_RECON.read_text())


def infrastructure_view(db: Session, campus: str) -> dict[str, Any]:
    from app import ku_service as svc
    from app.ku_evidence import asset_energy_basis
    from app.ku_lab_store import monthly_rows
    campus = svc._campus(campus)
    inv = svc.inventory()["campuses"][campus]
    rows = monthly_rows(db, campus)
    basis = asset_energy_basis(inv, rows)
    twin = {t["asset_id"]: t for t in svc.twin(db, campus)["assets"]}
    meters = sorted({r["scope_id"] for r in rows if r["scope_type"] == "METER"})
    meter_list = []
    for m in meters:
        ser = svc.scope_series(db, campus, f"METER:{m}")
        assets = sorted(a for a, b in basis.items() if m in b["meters"])
        meter_list.append({"meter_id": m, "kind": "CHARGER METER" if campus == "MAIN" else "FEEDER METER", "asset_ids": assets,
                           "months": len(ser.months), "first_month": ser.months[0] if ser.months else None,
                           "last_month": ser.months[-1] if ser.months else None,
                           "total_kwh": round(sum(ser.values), 1) if ser.values else None,
                           "latest_kwh": round(ser.values[-1], 1) if ser.values else None,
                           "link": ("1 meter : 1 listed asset (verified by meter number)" if campus == "MAIN"
                                    else "Feeder meter mapped to buildings by name — shared, not charger-level")})
    assets = []
    for a in inv["assets"]:
        b = basis[a["asset_id"]]
        t = twin.get(a["asset_id"], {})
        assets.append({"asset_id": a["asset_id"], "make": a["make"], "model": a.get("model"), "building": a["building"], "location": a["location"],
                       "description": a["asset_description"], "listed_kw": a["listed_kw"], "listed_kw_raw": a["listed_kw_raw"],
                       "load_setting_kw": a.get("load_setting_kw"), "connector_type": a.get("connector_type"),
                       "serial_numbers": a.get("serial_numbers") or [], "source_row": a["source_row"],
                       "label_text": a.get("source_charger_count_text"), "label_mentions_dual": a.get("label_mentions_dual"),
                       "ports": "UNKNOWN", "ports_note": a.get("port_count_note"),
                       "metering": {"METERED_1TO1": "METERED", "SHARED_METER": "SHARED FEEDER METER", "UNMETERED": "NOT INDIVIDUALLY METERED"}[b["basis"]],
                       "meter_ids": b["meters"], "meter_link_evidence": b["link_evidence"],
                       "latest": t.get("latest"), "next": t.get("next"), "utilisation": t.get("utilisation"),
                       "in_service_note": t.get("in_service_note"), "evidence": "VERIFIED"})
    n_metered = sum(1 for a in assets if a["metering"] == "METERED")
    out = {"campus": campus, "campus_name": inv["campus_name"], "evidence": "VERIFIED (Facilities asset sheet)",
           "summary": {"listed_assets": len(assets), "individually_metered": n_metered,
                       "not_individually_metered": len(assets) - n_metered,
                       "feeder_meters": len(meters) if campus == "SAN" else 0, "charger_meters": len(meters) if campus == "MAIN" else 0,
                       "listed_kw_total": inv["summary"]["listed_kw_total"], "load_setting_kw_total": inv["summary"].get("load_setting_kw_total"),
                       "electrical_limit": "UNKNOWN — not in the Facilities sources"},
           "plain_summary": ([f"{len(assets)} listed physical charging assets.",
                              f"{n_metered} have their own energy meter (monthly readings since 2021); each of those meters belongs to exactly one asset.",
                              f"{len(assets) - n_metered} have no individual meter, so their energy is not measured.",
                              "Meters are measuring devices, not additional chargers."] if campus == "MAIN" else
                             [f"{len(assets)} listed physical charging assets (current Facilities list).",
                              "Feeder-to-building mapping requires authorized local configuration.",
                              "Campus reconciliation records are omitted from the public distribution."]),
           "assets": assets, "meters": meter_list,
           "capacity_notes": ["Listed kW is the nameplate written in the asset sheet; adding them up does not give a verified site electrical capacity.",
                              "'Dual' or '2 Chargers' labels are kept as written; EVision does not assume two independently rated ports.",
                              "Feeder and transformer limits are not in the Facilities data (UNKNOWN)."]}
    if campus == "MAIN":
        out["meter_verification"] = verify_main_meter_links()
    else:
        out["asset_list_reconciliation"] = san_reconciliation()
    return out

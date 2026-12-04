"""KU VERIFIED charger inventory built from the KU facilities spreadsheets.

Source of truth (supplied by KU facilities, uploaded by the SDP team):
  * Main_campus_EV_Charger_Asset_details_006.xlsx
  * SAN_Campus_EV_Charger_Asset_details_008.xlsx

Scientific rules implemented here
---------------------------------
* One spreadsheet row = one LISTED CHARGING ASSET / STATION.  Nothing more.
* Connector / port counts are NOT inferred from words such as "Dual",
  "2 Chargers" or "1Dual".  ``port_count`` stays ``None`` and
  ``port_count_evidence`` = "UNKNOWN" unless a source states it explicitly.
* Listed kW is taken exactly as written (a "Dual 44KW" asset is 44 kW listed,
  never 2 x 44 kW).
* SAN "Load set - Limited, 11 Kw" is stored as a separate *load setting* that
  can be chosen as the capacity basis; the listed (nameplate) kW is kept too.
* "Last Month Consumption" is a single facilities SNAPSHOT (month not stated,
  unit label written as "kw").  It is preserved verbatim and is never used
  as a time series.
* The inventory is read-only: What-If Analysis works on deep copies
  (see ``app/ku_whatif.py``).
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

INVENTORY_SCHEMA_VERSION = "ku-inventory-1"
EVIDENCE_VERIFIED = "VERIFIED"

SOURCE_FILES = {
    "MAIN": "Main_campus_EV_Charger_Asset_details_006.xlsx",
    "SAN": "SAN_Campus_EV_Charger_Asset_details_008.xlsx",
}
CAMPUS_NAMES = {"MAIN": "Main Campus", "SAN": "SAN Campus"}

_KW_RE = re.compile(r"(\d+(?:\.\d+)?)\s*k\s*w", re.IGNORECASE)
_LOAD_RE = re.compile(r"load\s*set\s*-\s*(limited|full)\s*,\s*(\d+(?:\.\d+)?)\s*kw", re.IGNORECASE)
_AMP_RE = re.compile(r"(\d+)\s*amps?", re.IGNORECASE)
_CABLE_RE = re.compile(r"cable\s*(\d+(?:\.\d+)?)\s*m", re.IGNORECASE)
_TYPE_RE = re.compile(r"type\s*(\d)", re.IGNORECASE)
_COUNT_TEXT_RE = re.compile(r"(\d+)\s*chargers?", re.IGNORECASE)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _clean(v: Any) -> str | None:
    if v is None:
        return None
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s or None


def _parse_kw(text: str | None) -> float | None:
    if not text:
        return None
    m = _KW_RE.search(text)
    return float(m.group(1)) if m else None


def _label_flags(description: str) -> dict[str, Any]:
    """Keep the wording facilities used, without turning it into port counts."""
    d = description.upper()
    count = _COUNT_TEXT_RE.search(description)
    return {
        "source_charger_count_text": f"{count.group(1)} Chargers" if count else None,
        "label_mentions_dual": "DUAL" in d,
        "label_mentions_single": "SINGLE" in d,
        "label_mentions_dc": " DC" in d or "(EV DC)" in d,
        "label_old_new": "OLD" if "OLD" in d else ("NEW" if "NEW" in d else None),
    }


def _base_asset(campus: str, s_no: int) -> dict[str, Any]:
    return {
        "asset_id": f"KU-{campus}-A{s_no:02d}",
        "campus": campus,
        "source_row": s_no,
        "evidence": EVIDENCE_VERIFIED,
        "record_type": "LISTED_CHARGING_ASSET",
        "port_count": None,
        "port_count_evidence": "UNKNOWN",
        "port_count_note": (
            "Port/connector count is not stated explicitly in the facilities source. "
            "Labels such as 'Dual' or '2 Chargers' are preserved verbatim and are not "
            "converted into independent full-rated ports."
        ),
    }


def parse_main(path: Path) -> list[dict[str, Any]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    header = [(_clean(h) or "").upper() for h in rows[0]]
    expected = ["S.NO", "ASSET DESCRIPTION", "BUILDING", "LOCATION", "MAKE", "KW", "METER NO:", "LAST MONTH CONSUMPTION"]
    if header[: len(expected)] != expected:
        raise ValueError(f"Unexpected Main header {header}")
    assets = []
    for r in rows[1:]:
        if r[0] is None:
            continue
        s_no = int(r[0])
        desc = _clean(r[1]) or ""
        kw_raw = _clean(r[5])
        meter_raw = _clean(r[6])
        cons_raw = _clean(r[7])
        meter = None if (meter_raw is None or "NO METER" in meter_raw.upper()) else meter_raw
        cons_val = None
        cons_unit = None
        if cons_raw and cons_raw not in {"-", "--"}:
            m = re.match(r"(-?\d+(?:\.\d+)?)\s*([A-Za-z]*)", cons_raw)
            if m:
                cons_val = float(m.group(1))
                cons_unit = m.group(2) or None
        a = _base_asset("MAIN", s_no)
        a.update({
            "asset_description": desc,
            "building": _clean(r[2]),
            "location": _clean(r[3]),
            "make": _clean(r[4]),
            "model": None,
            "model_evidence": "NOT IN SOURCE",
            "serial_numbers": [],
            "serial_evidence": "NOT IN SOURCE",
            "listed_kw": _parse_kw(kw_raw),
            "listed_kw_raw": kw_raw,
            "technical_specification": None,
            "load_setting": None,
            "load_setting_kw": None,
            "meter_no": meter,
            "metered": meter is not None,
            "meter_raw": meter_raw,
            "last_month_consumption_snapshot": {
                "raw": cons_raw,
                "value": cons_val,
                "unit_as_recorded": cons_unit,
                "month": None,
                "note": (
                    "Facilities snapshot column 'Last Month Consumption'. The month is not stated "
                    "and the unit is written as 'kw' (an energy quantity would be kWh). Displayed as a "
                    "snapshot only; never used as a time series or for forecasting."
                ) if cons_val is not None else "No consumption snapshot in source (unmetered).",
            },
            "data_quality_notes": [],
        })
        a.update(_label_flags(desc))
        assets.append(a)
    return assets


def parse_san(path: Path) -> list[dict[str, Any]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    header = [(_clean(h) or "").upper() for h in rows[0]]
    expected = ["S.NO", "ASSET DESCRIPTION", "BUILDING", "LOCATION", "MAKE", "MODEL NO.", "SERIAL NO.", "TECHNICAL SPECIFICATION"]
    if header[: len(expected)] != expected:
        raise ValueError(f"Unexpected SAN header {header}")
    assets = []
    for r in rows[1:]:
        if r[0] is None:
            continue
        s_no = int(r[0])
        desc = _clean(r[1]) or ""
        spec_raw = str(r[7]).strip() if r[7] is not None else None
        spec = _clean(spec_raw)
        serial_cell = str(r[6]).strip() if r[6] is not None else ""
        serials = [s.strip() for s in serial_cell.splitlines() if s.strip() and s.strip().upper() != "NA"]
        load = _LOAD_RE.search(spec or "")
        notes = []
        if len(serials) > 1:
            notes.append(
                f"{len(serials)} serial numbers are recorded for this single listed asset row; the physical "
                "unit/port count is not stated and is left UNKNOWN."
            )
        flags = _label_flags(desc)
        if flags["label_mentions_dc"] and spec and "type 2" in spec.lower():
            notes.append(
                "Description says 'EV DC' but the technical specification lists a 22 kW, 32 A, Type 2 (AC) "
                "unit. Both are preserved exactly as recorded; no correction applied."
            )
        a = _base_asset("SAN", s_no)
        a.update({
            "asset_description": desc,
            "building": _clean(r[2]),
            "location": _clean(r[3]),
            "make": _clean(r[4]),
            "model": _clean(r[5]),
            "model_evidence": EVIDENCE_VERIFIED if _clean(r[5]) else "NOT IN SOURCE",
            "serial_numbers": serials,
            "serial_evidence": EVIDENCE_VERIFIED if serials else "NA IN SOURCE",
            "listed_kw": _parse_kw(spec),
            "listed_kw_raw": spec.split(",")[0].strip() if spec else None,
            "technical_specification": spec_raw,
            "rated_current_a": int(_AMP_RE.search(spec).group(1)) if spec and _AMP_RE.search(spec) else None,
            "cable_length_m": float(_CABLE_RE.search(spec).group(1)) if spec and _CABLE_RE.search(spec) else None,
            "connector_type": f"Type {_TYPE_RE.search(spec).group(1)}" if spec and _TYPE_RE.search(spec) else None,
            "load_setting": load.group(1).title() if load else None,
            "load_setting_kw": float(load.group(2)) if load else None,
            "meter_no": None,
            "metered": False,
            "meter_raw": None,
            "meter_note": (
                "The SAN asset sheet has no meter column. SAN energy is metered at feeder level "
                "(see KU monthly import); feeder-to-asset mapping is by building name only."
            ),
            "last_month_consumption_snapshot": None,
            "data_quality_notes": notes,
        })
        a.update(flags)
        assets.append(a)
    return assets


def summarize(assets: list[dict[str, Any]]) -> dict[str, Any]:
    listed = [a["listed_kw"] for a in assets if a["listed_kw"] is not None]
    load = [a["load_setting_kw"] for a in assets if a.get("load_setting_kw") is not None]
    by_make: dict[str, int] = {}
    by_building: dict[str, int] = {}
    for a in assets:
        by_make[a["make"] or "UNKNOWN"] = by_make.get(a["make"] or "UNKNOWN", 0) + 1
        by_building[a["building"] or "UNKNOWN"] = by_building.get(a["building"] or "UNKNOWN", 0) + 1
    metered = [a for a in assets if a["metered"]]
    return {
        "listed_assets": len(assets),
        "metered_assets": len(metered),
        "unmetered_assets": len(assets) - len(metered),
        "listed_kw_total": round(sum(listed), 3) if listed else None,
        "listed_kw_metered": round(sum(a["listed_kw"] or 0 for a in metered), 3) if metered else None,
        "load_setting_kw_total": round(sum(load), 3) if len(load) == len(assets) else None,
        "load_setting_available": len(load) == len(assets),
        "ports_verified": False,
        "port_count_total": None,
        "port_count_evidence": "UNKNOWN",
        "by_make": by_make,
        "by_building": by_building,
        "electrical_limit_kw": None,
        "electrical_limit_evidence": "UNKNOWN",
        "cost_evidence": "UNKNOWN",
    }


def build_inventory(sources_dir: Path) -> dict[str, Any]:
    campuses = {}
    for campus, fname in SOURCE_FILES.items():
        path = sources_dir / fname
        assets = parse_main(path) if campus == "MAIN" else parse_san(path)
        campuses[campus] = {
            "campus": campus,
            "campus_name": CAMPUS_NAMES[campus],
            "evidence": EVIDENCE_VERIFIED,
            "source_label": "KU INFRASTRUCTURE — VERIFIED INVENTORY",
            "source_file": fname,
            "source_sha256": sha256_file(path),
            "source_owner": "KU Facilities (asset details spreadsheet)",
            "summary": summarize(assets),
            "assets": assets,
        }
    return {
        "schema_version": INVENTORY_SCHEMA_VERSION,
        "read_only": True,
        "semantics": {
            "unit_of_record": "listed charging asset/station (one spreadsheet row)",
            "port_rule": "Port counts are UNKNOWN unless stated explicitly; 'Dual'/'2 Chargers' wording is preserved, not multiplied.",
            "listed_kw_rule": "Listed kW as written per asset; never doubled for 'Dual' labels.",
            "snapshot_rule": "'Last Month Consumption' is a facilities snapshot, not a time series.",
        },
        "campuses": campuses,
    }


def load_inventory(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def frozen_copy(inventory: dict[str, Any]) -> dict[str, Any]:
    """Callers that might mutate must work on a deep copy."""
    return copy.deepcopy(inventory)


def inventory_fingerprint(inventory: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(inventory, sort_keys=True, default=str).encode()).hexdigest()


def charger_types(campus_inventory: dict[str, Any]) -> list[dict[str, Any]]:
    """Distinct charger types that exist in the VERIFIED inventory (for What-If 'add charger')."""
    seen: dict[tuple, dict[str, Any]] = {}
    for a in campus_inventory["assets"]:
        key = (a["make"], a.get("model"), a["listed_kw"], a.get("load_setting_kw"))
        if key not in seen:
            seen[key] = {
                "type_id": f"{campus_inventory['campus']}-T{len(seen) + 1}",
                "make": a["make"],
                "model": a.get("model"),
                "listed_kw": a["listed_kw"],
                "load_setting_kw": a.get("load_setting_kw"),
                "example_asset_id": a["asset_id"],
                "count_in_inventory": 0,
                "evidence": "TYPE OBSERVED IN VERIFIED INVENTORY",
            }
        seen[key]["count_in_inventory"] += 1
    return list(seen.values())

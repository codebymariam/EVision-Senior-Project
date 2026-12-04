"""KU monthly EV-energy data: canonical import format, validation, converters
and series construction.

Canonical import file (CSV, UTF-8, one row per month x scope):

    month          YYYY-MM                         (required)
    campus         MAIN | SAN                      (required)
    scope_type     CAMPUS_AGGREGATE | METER | ASSET (required)
    scope_id       meter id / asset id / campus     (required)
    meter_id       meter number as recorded         (optional)
    asset_id       KU-<CAMPUS>-Axx when known       (optional; may be "|"-separated)
    asset_link_evidence  METER_NO_MATCH | BUILDING_NAME_MATCH | NONE
    energy_kwh     float >= 0; empty only with a MISSING/NO_READING flag
    source         short source id                  (required)
    source_file    file the value came from         (required)
    source_ref     cell / column reference           (optional)
    quality_flag   MEASURED | METER_CORRECTION | NO_READING | MISSING_IN_SOURCE
    notes          free text

Not every month needs per-charger data: campus aggregates, meter (feeder)
aggregates and individual metered assets are all supported.  Importing never
overwrites: a row whose key exists with a different checksum is REJECTED
(see ``app/ku_lab_store.py``).
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable

CANONICAL_COLUMNS = [
    "month", "campus", "scope_type", "scope_id", "meter_id", "asset_id",
    "asset_link_evidence", "energy_kwh", "source", "source_file", "source_ref",
    "quality_flag", "notes",
]
CAMPUSES = {"MAIN", "SAN"}
SCOPE_TYPES = {"CAMPUS_AGGREGATE", "METER", "ASSET"}
VALUE_FLAGS = {"MEASURED", "METER_CORRECTION"}
GAP_FLAGS = {"NO_READING", "MISSING_IN_SOURCE"}
QUALITY_FLAGS = VALUE_FLAGS | GAP_FLAGS
MAX_PLAUSIBLE_MONTHLY_KWH = 5_000_000.0  # per row; guards against unit errors (Wh vs kWh)
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")

MONTH_NAMES = {
    "JANUARY": 1, "FEBRUARY": 2, "MARCH": 3, "APRIL": 4, "MAY": 5, "JUNE": 6,
    "JULY": 7, "AUGUST": 8, "SEPTEMBER": 9, "OCTOBER": 10, "NOVEMBER": 11, "DECEMBER": 12,
}


# ----------------------------------------------------------------------------- months
def month_key(y: int, m: int) -> str:
    return f"{y:04d}-{m:02d}"


def parse_month(s: str) -> tuple[int, int]:
    m = _MONTH_RE.match(s.strip())
    if not m:
        raise ValueError(f"month must be YYYY-MM, got {s!r}")
    y, mo = int(m.group(1)), int(m.group(2))
    if not 1 <= mo <= 12:
        raise ValueError(f"invalid month {s!r}")
    return y, mo


def month_index(s: str) -> int:
    y, m = parse_month(s)
    return y * 12 + (m - 1)


def month_from_index(i: int) -> str:
    return month_key(i // 12, i % 12 + 1)


def add_months(s: str, k: int) -> str:
    return month_from_index(month_index(s) + k)


def month_label(s: str) -> str:
    y, m = parse_month(s)
    return date(y, m, 1).strftime("%b %Y")


def hours_in_month(s: str) -> int:
    y, m = parse_month(s)
    nxt = date(y + (m // 12), m % 12 + 1, 1)
    return (nxt - date(y, m, 1)).days * 24


# ----------------------------------------------------------------------------- rows
@dataclass
class ImportRow:
    month: str
    campus: str
    scope_type: str
    scope_id: str
    meter_id: str | None
    asset_id: str | None
    asset_link_evidence: str
    energy_kwh: float | None
    source: str
    source_file: str
    source_ref: str | None
    quality_flag: str
    notes: str | None

    def key(self) -> tuple[str, str, str, str, str]:
        return (self.campus, self.scope_type, self.scope_id, self.month, self.source)

    def checksum(self) -> str:
        payload = "|".join(
            "" if v is None else (repr(round(v, 6)) if isinstance(v, float) else str(v))
            for v in (self.month, self.campus, self.scope_type, self.scope_id, self.meter_id,
                      self.asset_id, self.energy_kwh, self.source, self.quality_flag)
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {c: getattr(self, c) for c in CANONICAL_COLUMNS}


@dataclass
class ValidationResult:
    rows: list[ImportRow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _opt(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def validate_records(records: Iterable[dict[str, Any]]) -> ValidationResult:
    res = ValidationResult()
    seen: dict[tuple, int] = {}
    for i, rec in enumerate(records, start=2):  # header is line 1
        where = f"line {i}"
        try:
            month = _opt(rec.get("month")) or ""
            parse_month(month)
            campus = (_opt(rec.get("campus")) or "").upper()
            if campus not in CAMPUSES:
                raise ValueError(f"campus must be one of {sorted(CAMPUSES)}")
            scope_type = (_opt(rec.get("scope_type")) or "").upper()
            if scope_type not in SCOPE_TYPES:
                raise ValueError(f"scope_type must be one of {sorted(SCOPE_TYPES)}")
            scope_id = _opt(rec.get("scope_id"))
            if not scope_id:
                raise ValueError("scope_id is required")
            source = _opt(rec.get("source"))
            source_file = _opt(rec.get("source_file"))
            if not source or not source_file:
                raise ValueError("source and source_file are required (provenance)")
            flag = (_opt(rec.get("quality_flag")) or "MEASURED").upper()
            if flag not in QUALITY_FLAGS:
                raise ValueError(f"quality_flag must be one of {sorted(QUALITY_FLAGS)}")
            raw = _opt(rec.get("energy_kwh"))
            energy: float | None
            if raw is None:
                if flag not in GAP_FLAGS:
                    raise ValueError("energy_kwh is empty; use quality_flag NO_READING or MISSING_IN_SOURCE")
                energy = None
            else:
                if flag in GAP_FLAGS:
                    raise ValueError(f"{flag} rows must not carry an energy value")
                energy = float(raw.replace(",", ""))
                if not math.isfinite(energy):
                    raise ValueError("energy_kwh must be finite")
                if energy < 0 and flag != "METER_CORRECTION":
                    raise ValueError("negative energy_kwh is only accepted with quality_flag METER_CORRECTION")
                if abs(energy) > MAX_PLAUSIBLE_MONTHLY_KWH:
                    raise ValueError(f"energy_kwh {energy} exceeds plausibility bound (unit error?)")
            row = ImportRow(
                month=month, campus=campus, scope_type=scope_type, scope_id=scope_id,
                meter_id=_opt(rec.get("meter_id")), asset_id=_opt(rec.get("asset_id")),
                asset_link_evidence=(_opt(rec.get("asset_link_evidence")) or "NONE").upper(),
                energy_kwh=energy, source=source, source_file=source_file,
                source_ref=_opt(rec.get("source_ref")), quality_flag=flag, notes=_opt(rec.get("notes")),
            )
            k = row.key()
            if k in seen:
                raise ValueError(f"duplicate key {k} (also on line {seen[k]})")
            seen[k] = i
            res.rows.append(row)
        except (ValueError, TypeError) as exc:
            res.errors.append(f"{where}: {exc}")
    return res


def read_canonical_csv(text: str) -> ValidationResult:
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in ("month", "campus", "scope_type", "scope_id", "energy_kwh", "source", "source_file")
               if c not in (reader.fieldnames or [])]
    if missing:
        r = ValidationResult()
        r.errors.append(f"missing required columns: {missing}")
        return r
    return validate_records(reader)


def write_canonical_csv(rows: list[ImportRow], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CANONICAL_COLUMNS)
        w.writeheader()
        for r in rows:
            d = r.as_dict()
            d["energy_kwh"] = "" if r.energy_kwh is None else f"{r.energy_kwh:g}"
            w.writerow({k: ("" if v is None else v) for k, v in d.items()})


# ----------------------------------------------------------------------------- converters
MAIN_METER_SOURCE = "KU_FACILITIES_MAIN_METER_READINGS"
SAN_FEEDER_SOURCE = "KU_FACILITIES_SAN_FEEDER_CONSUMPTION"


def convert_main_meter_workbook(path: Path, inventory_main: dict[str, Any]) -> tuple[list[ImportRow], dict[str, Any]]:
    """Main Campus '6 units Meter Reading 2021 to 2026' workbook -> canonical METER rows.

    Each month block holds (cumulative reading, consumption).  Consumption is
    attributed to the month column under which facilities recorded it.
    """
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb.worksheets[0]
    rows = [list(r) + [None] * 4 for r in ws.iter_rows(values_only=True)]
    hdr_row = next(i for i, r in enumerate(rows) if r[2] and str(r[2]).strip().upper().startswith("METER"))
    yr, mo = rows[hdr_row], rows[hdr_row + 1]
    cols: list[tuple[int, str]] = []
    year = None
    for j in range(6, len(mo)):
        if yr[j] is not None:
            year = int(yr[j])
        name = str(mo[j]).strip().upper() if mo[j] is not None else ""
        if name in MONTH_NAMES and year is not None:
            cols.append((j, month_key(year, MONTH_NAMES[name])))
    meter_to_asset = {a["meter_no"]: a["asset_id"] for a in inventory_main["assets"] if a.get("meter_no")}
    out: list[ImportRow] = []
    report: dict[str, Any] = {"excluded": [], "reading_checks": {"ok": 0, "mismatch": []}, "meters": []}
    fname = path.name
    for r in rows[hdr_row + 2:]:
        meter = str(r[2]).strip() if r[2] else ""
        if not meter.startswith("I31"):
            continue
        report["meters"].append(meter)
        asset_id = meter_to_asset.get(meter)
        valid_idx = [k for k, (j, _) in enumerate(cols) if isinstance(r[j], (int, float))]
        last_reading_k = max(valid_idx) if valid_idx else -1
        for k, (j, mkey) in enumerate(cols):
            reading, cons = r[j], r[j + 1]
            ref = f"col {j + 2} ({mkey})"
            nxt = r[cols[k + 1][0]] if k + 1 < len(cols) else None
            if k >= last_reading_k:
                # consumption needs the NEXT reading; at/after the last reading the sheet holds
                # formula artefacts (e.g. -<reading>) or zeros with no reading.
                if cons not in (None, 0):
                    report["excluded"].append({"meter": meter, "month": mkey, "value": cons,
                                               "reason": "NEXT_READING_ABSENT_FORMULA_ARTEFACT"})
                continue
            base = dict(campus="MAIN", scope_type="METER", scope_id=meter, meter_id=meter, asset_id=asset_id,
                        asset_link_evidence="METER_NO_MATCH" if asset_id else "NONE",
                        source=MAIN_METER_SOURCE, source_file=fname, source_ref=ref)
            if reading is None:
                out.append(ImportRow(month=mkey, energy_kwh=None, quality_flag="NO_READING",
                                     notes="No meter reading recorded for this month (consumption cell shows 0 without a reading).",
                                     **base))
                continue
            if cons is None:
                continue
            val = float(cons)
            diff = (float(nxt) - float(reading)) if isinstance(nxt, (int, float)) else None
            if diff is not None and abs(diff - val) > 0.5:
                report["reading_checks"]["mismatch"].append({"meter": meter, "month": mkey, "consumption": val, "reading_diff": diff})
            elif diff is not None:
                report["reading_checks"]["ok"] += 1
            flag = "METER_CORRECTION" if val < 0 else "MEASURED"
            note = "Negative value recorded by facilities (cumulative reading decreased); kept as recorded." if val < 0 else None
            out.append(ImportRow(month=mkey, energy_kwh=val, quality_flag=flag, notes=note, **base))
    # facilities total row cross-check
    total_row = next((r for r in rows if r[0] is None and r[2] is None and isinstance(r[7], (int, float))), None)
    if total_row is not None:
        ours: dict[str, float] = {}
        for x in out:
            if x.energy_kwh is not None:
                ours[x.month] = ours.get(x.month, 0.0) + x.energy_kwh
        agree, disagree = 0, []
        for j, mkey in cols:
            tv = total_row[j + 1]
            if isinstance(tv, (int, float)) and mkey in ours:
                if abs(tv - ours[mkey]) < 0.5:
                    agree += 1
                else:
                    disagree.append({"month": mkey, "facilities_total": tv, "sum_of_meters": ours[mkey]})
        report["facilities_total_row_check"] = {"agree": agree, "disagree": disagree}
    note_cells = [str(c) for r in rows for c in r if isinstance(c, str) and "started" in c.lower()]
    report["facilities_notes"] = note_cells
    return out, report


SAN_FEEDERS = []


def convert_san_feeder_workbook(path: Path, inventory_san: dict[str, Any]) -> tuple[list[ImportRow], dict[str, Any]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    title = str(rows[0][0]) if rows and rows[0][0] else ""
    header = [str(h) if h is not None else "" for h in rows[1]]
    month_col = header.index("Month")
    feeder_cols = []
    for frag, sid, buildings in SAN_FEEDERS:
        j = next(i for i, h in enumerate(header) if h.startswith(frag))
        assets = [a["asset_id"] for a in inventory_san["assets"] if a["building"] in buildings]
        feeder_cols.append((j, sid, header[j], assets))
    out: list[ImportRow] = []
    fname = path.name
    for i, r in enumerate(rows[2:], start=3):
        mval = r[month_col]
        if mval is None:
            continue
        mkey = month_key(mval.year, mval.month)
        for j, sid, hdr, assets in feeder_cols:
            v = r[j]
            base = dict(month=mkey, campus="SAN", scope_type="METER", scope_id=sid, meter_id=hdr,
                        asset_id="|".join(assets) if assets else None,
                        asset_link_evidence="BUILDING_NAME_MATCH" if assets else "NONE",
                        source=SAN_FEEDER_SOURCE, source_file=fname, source_ref=f"row {i} col {j + 1}")
            if v is None:
                out.append(ImportRow(energy_kwh=None, quality_flag="MISSING_IN_SOURCE",
                                     notes="Blank cell in facilities export.", **base))
            else:
                out.append(ImportRow(energy_kwh=float(v), quality_flag="MEASURED",
                                     notes="Feeder-level 'Active energy import' meter (kWh).", **base))
    return out, {"title": title, "feeders": [f[1] for f in feeder_cols],
                 "feeder_asset_mapping": {f[1]: f[3] for f in feeder_cols},
                 "mapping_evidence": "BUILDING_NAME_MATCH (feeder description vs asset building); not verified per asset"}


# ----------------------------------------------------------------------------- series
@dataclass
class MonthlySeries:
    campus: str
    scope: str                      # e.g. CAMPUS_AGGREGATE(METERED_SUBSET)
    scope_label: str
    months: list[str]
    values: list[float]
    meters: list[str]
    month_flags: dict[str, list[str]]
    trimmed_leading: list[str]
    excluded_months: list[dict[str, Any]]
    gaps: list[str]
    available: bool
    reason: str | None
    data_version: str
    sources: list[str]
    covered_asset_ids: list[str]

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def build_campus_series(rows: list[dict[str, Any]], campus: str) -> MonthlySeries:
    """Campus monthly series from stored rows (dicts with canonical keys).

    Preference: explicit CAMPUS_AGGREGATE rows; otherwise the sum of METER rows.
    A month is used only when every meter in scope reports a value; leading
    incomplete months are trimmed, interior gaps make the series unavailable
    for forecasting (no silent imputation).
    """
    crow = [r for r in rows if r["campus"] == campus]
    agg = [r for r in crow if r["scope_type"] == "CAMPUS_AGGREGATE"]
    meters = sorted({r["scope_id"] for r in crow if r["scope_type"] == "METER"})
    sources = sorted({r["source"] for r in crow})
    version = hashlib.sha256("|".join(sorted(f"{r['month']}|{r['scope_id']}|{r['energy_kwh']}|{r['quality_flag']}|{r['source']}" for r in crow)).encode()).hexdigest()[:16]
    covered: set[str] = set()
    for r in crow:
        if r.get("asset_id"):
            covered.update(str(r["asset_id"]).split("|"))
    flags: dict[str, list[str]] = {}
    per_month: dict[str, float] = {}
    complete: dict[str, bool] = {}
    if agg:
        scope = "CAMPUS_AGGREGATE"
        label = "Campus aggregate (as supplied)"
        for r in agg:
            m = r["month"]
            if r["energy_kwh"] is None:
                complete[m] = False
                flags.setdefault(m, []).append(r["quality_flag"])
            else:
                per_month[m] = per_month.get(m, 0.0) + float(r["energy_kwh"])
                complete[m] = True
    else:
        scope = "METERED_SUBSET"
        label = f"Sum of {len(meters)} metered {'feeders' if campus == 'SAN' else 'chargers'} (metered subset)"
        months = sorted({r["month"] for r in crow if r["scope_type"] == "METER"})
        for m in months:
            mr = {r["scope_id"]: r for r in crow if r["scope_type"] == "METER" and r["month"] == m}
            missing = [s for s in meters if s not in mr or mr[s]["energy_kwh"] is None]
            vals = [float(mr[s]["energy_kwh"]) for s in meters if s in mr and mr[s]["energy_kwh"] is not None]
            for s in meters:
                if s in mr and mr[s]["quality_flag"] != "MEASURED":
                    flags.setdefault(m, []).append(f"{mr[s]['quality_flag']}:{s}")
                elif s not in mr:
                    flags.setdefault(m, []).append(f"NOT_IN_SOURCE:{s}")
            complete[m] = not missing
            if vals:
                per_month[m] = sum(vals)
    all_months = sorted(complete)
    trimmed: list[str] = []
    excluded: list[dict[str, Any]] = []
    while all_months and not complete[all_months[0]]:
        m = all_months.pop(0)
        trimmed.append(m)
        excluded.append({"month": m, "reason": "INCOMPLETE_LEADING_MONTH", "flags": flags.get(m, [])})
    while all_months and not complete[all_months[-1]]:
        m = all_months.pop()
        excluded.append({"month": m, "reason": "INCOMPLETE_TRAILING_MONTH", "flags": flags.get(m, [])})
    gaps: list[str] = []
    if all_months:
        lo, hi = month_index(all_months[0]), month_index(all_months[-1])
        for i in range(lo, hi + 1):
            m = month_from_index(i)
            if not complete.get(m, False):
                gaps.append(m)
    months = [m for m in all_months if complete.get(m)]
    values = [round(per_month[m], 6) for m in months]
    reason = None
    available = True
    if not months:
        available, reason = False, f"No historical monthly energy series has been imported for {campus}."
    elif gaps:
        available, reason = False, f"Interior gaps in the monthly series ({', '.join(gaps)}); no imputation is applied."
    return MonthlySeries(
        campus=campus, scope=scope, scope_label=label, months=months, values=values, meters=meters,
        month_flags=flags, trimmed_leading=trimmed, excluded_months=excluded, gaps=gaps,
        available=available, reason=reason, data_version=version, sources=sources,
        covered_asset_ids=sorted(covered),
    )

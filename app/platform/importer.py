"""Reproducible, idempotent import of the Jiaxing EV charging dataset into the per-workspace history databases.

Source: data/historical/jiaxing_ev_charging/Dataset.zip (the original archive, kept byte-for-byte; SHA256SUMS next to it).
The importer reads the CSV files directly from the archive — the extracted copies are never edited.

For one workspace (category) it:
  1. registers each source file (SHA-256, size, data rows, encoding);
  2. streams Charging_Data.csv line by line, hashing the raw line bytes (CRLF removed) → ``source_row_sha256``;
  3. keeps only rows of the workspace's location category; parses timestamps exactly as recorded (no time-zone conversion);
  4. validates each row — REJECTS only rows that cannot be a session (unparseable times, end before start, negative or
     missing energy, missing post id, a post outside the documented range); FLAGS rows that are valid but notable
     (zero energy, payment recorded before the end, order created after start, amount ≠ electricity + service, payment above
     amount, missing fault flags, > 24 h);
  5. detects exact duplicates (same user, post, start, end, energy, payment) — kept once, reported;
  6. inserts in chunks (insert-only; an existing source_row_sha256 is skipped, so re-running is a no-op);
  7. imports the workspace district's weather rows and the time-of-use reference table;
  8. builds the charging-post registry and writes an import-quality report.

The history tables are protected by database triggers (UPDATE / DELETE / TRUNCATE refused).
"""

from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from sqlalchemy import func, select

from app.platform import store
from app.platform.models import HistImportRun, HistPost, HistSession, HistSourceFile, HistTouReference, HistWeather
from app.platform.workspaces import WORKSPACES

IMPORTER_VERSION = "hist-import-1.0"
ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data" / "historical" / "jiaxing_ev_charging" / "Dataset.zip"
ENCODING = "latin-1"   # data rows are ASCII; the header's temperature unit is GBK '℃' (bytes A1 E6), decoded byte-preserving
COLS = ["UserID", "Charging Post ID", "Location Information", "District Name", "Order creation time", "Transaction power/kwh",
        "Electricity cost/Yuan", "Service charge/Yuan", "Transaction Amount/Yuan", "Actual Payment/Yuan", "Start Time", "End Time",
        "Payment time", "Temperature", "Relative Humidity(%)", "Precipitation(mm)", "end_cause", "is_full_charge", "is_user_stop",
        "is_nonsystem_fault", "is_system_issue", "is_EV_fault", "is_other_fault", "is_abnormal"]
FLAG_COLS = ["is_full_charge", "is_user_stop", "is_nonsystem_fault", "is_system_issue", "is_EV_fault", "is_other_fault", "is_abnormal"]
TS_FMT = "%Y-%m-%d %H:%M:%S"
CHUNK = 5000
# Flags that make a stored row FLAGGED (data-quality attention). Other entries are informational notes (row stays VALID).
QUALITY_FLAGS = {"ZERO_ENERGY", "AMOUNT_NOT_EQUAL_COMPONENTS", "PAYMENT_ABOVE_AMOUNT", "MISSING_FAULT_FLAGS",
                 "LONGER_THAN_24H"}
INFO_NOTES = {"ORDER_AFTER_START", "PAYMENT_BEFORE_END"}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def archive_sha256(path: Path = ARCHIVE) -> str:
    return _sha(path.read_bytes())


def _member(zf: zipfile.ZipFile, name: str) -> str:
    for n in zf.namelist():
        if n.endswith("/" + name) or n == name:
            return n
    raise FileNotFoundError(name)


def _lines(zf: zipfile.ZipFile, name: str) -> Iterator[tuple[int, bytes]]:
    """(1-based line number, raw line bytes without CR/LF)."""
    with zf.open(_member(zf, name)) as fh:
        for i, raw in enumerate(fh, start=1):
            yield i, raw.rstrip(b"\r\n")


def _ts(s: str) -> Optional[datetime]:
    try:
        return datetime.strptime(s.strip(), TS_FMT)
    except (ValueError, AttributeError):
        return None


def _num(s: str) -> Optional[float]:
    try:
        return float(s.strip())
    except (ValueError, AttributeError):
        return None


def _flag(s: str) -> Optional[int]:
    s = (s or "").strip()
    return int(s) if s in ("0", "1") else None


def parse_row(fields: list[str]) -> dict[str, Any]:
    """Field list (already split) → normalized dict (no validation)."""
    f = [x.strip() for x in fields] + [""] * (len(COLS) - len(fields))
    return {
        "user_id": f[0], "post_id": int(f[1]) if f[1].isdigit() else None, "location_category": f[2], "district": f[3],
        "order_created_at": _ts(f[4]), "energy_kwh": _num(f[5]), "electricity_cost_cny": _num(f[6]),
        "service_charge_cny": _num(f[7]), "transaction_amount_cny": _num(f[8]), "actual_payment_cny": _num(f[9]),
        "start_at": _ts(f[10]), "end_at": _ts(f[11]), "paid_at": _ts(f[12]), "temperature_c": _num(f[13]),
        "humidity_pct": _num(f[14]), "precipitation_mm": _num(f[15]), "end_cause": f[16] or None,
        "is_full_charge": _flag(f[17]), "is_user_stop": _flag(f[18]), "is_nonsystem_fault": _flag(f[19]),
        "is_system_issue": _flag(f[20]), "is_ev_fault": _flag(f[21]), "is_other_fault": _flag(f[22]), "is_abnormal": _flag(f[23]),
    }


def validate(r: dict[str, Any], post_ids: list[int]) -> tuple[Optional[str], list[str]]:
    """→ (rejection reason or None, flags)."""
    if r["post_id"] is None:
        return "MISSING_POST_ID", []
    if r["post_id"] not in post_ids:
        return "POST_OUTSIDE_DOCUMENTED_RANGE", []
    for k in ("order_created_at", "start_at", "end_at", "paid_at"):
        if r[k] is None:
            return f"UNPARSEABLE_{k.upper()}", []
    if r["end_at"] < r["start_at"]:
        return "END_BEFORE_START", []
    if r["energy_kwh"] is None:
        return "MISSING_ENERGY", []
    if r["energy_kwh"] < 0:
        return "NEGATIVE_ENERGY", []
    for k in ("electricity_cost_cny", "service_charge_cny", "transaction_amount_cny", "actual_payment_cny"):
        if r[k] is None:
            return f"MISSING_{k.upper()}", []
    flags = []
    if r["energy_kwh"] == 0:
        flags.append("ZERO_ENERGY")
    if r["paid_at"] < r["end_at"]:
        flags.append("PAYMENT_BEFORE_END")
    if (r["order_created_at"] - r["start_at"]).total_seconds() > 60:
        flags.append("ORDER_AFTER_START")
    if abs(r["transaction_amount_cny"] - (r["electricity_cost_cny"] + r["service_charge_cny"])) > 0.05:
        flags.append("AMOUNT_NOT_EQUAL_COMPONENTS")
    if r["actual_payment_cny"] > r["transaction_amount_cny"] + 0.01:
        flags.append("PAYMENT_ABOVE_AMOUNT")
    if any(r[k] is None for k in ("is_full_charge", "is_user_stop", "is_nonsystem_fault", "is_system_issue", "is_ev_fault",
                                  "is_other_fault", "is_abnormal")):
        flags.append("MISSING_FAULT_FLAGS")
    if (r["end_at"] - r["start_at"]).total_seconds() > 24 * 3600:
        flags.append("LONGER_THAN_24H")
    return None, flags


def _register_files(s, zf: zipfile.ZipFile, arch_sha: str) -> dict[str, str]:
    out = {}
    for name in ("Charging_Data.csv", "Time-of-use_Price.csv", "Weather_Data.csv"):
        data = zf.read(_member(zf, name))
        sha = _sha(data)
        out[name] = sha
        if s.execute(select(HistSourceFile).where(HistSourceFile.sha256 == sha)).scalar_one_or_none() is None:
            s.add(HistSourceFile(file_name=name, sha256=sha, size_bytes=len(data), data_rows=data.count(b"\n") - 1,
                                 archive_name=ARCHIVE.name, archive_sha256=arch_sha, encoding=ENCODING))
    return out


def import_workspace(workspace: str, archive: Path = ARCHIVE) -> dict[str, Any]:
    """Import one session workspace. Idempotent: a completed run with the same key returns its stored report."""
    w = WORKSPACES[workspace]
    category, post_ids = w["category"], w["post_ids"]
    store.ensure_history_schema_any(workspace)
    arch_sha = _sha(archive.read_bytes())
    run_key = f"{arch_sha[:16]}|{category}|{IMPORTER_VERSION}"
    with store.history(workspace) as s:
        done = s.execute(select(HistImportRun).where(HistImportRun.run_key == run_key, HistImportRun.status == "COMPLETED")).scalar_one_or_none()
        if done is not None:
            return {**(done.report or {}), "already_imported": True}
    started = datetime.now(timezone.utc)
    zf = zipfile.ZipFile(archive)
    with store.history(workspace) as s:
        files = _register_files(s, zf, arch_sha)
        run = s.execute(select(HistImportRun).where(HistImportRun.run_key == run_key)).scalar_one_or_none()
        if run is None:
            run = HistImportRun(run_key=run_key, workspace=workspace, category=category, importer_version=IMPORTER_VERSION,
                                started_at=started, status="RUNNING")
            s.add(run)
        else:                    # an interrupted run is resumed: rows already stored are skipped by their source hash
            run.status, run.started_at = "RUNNING", started
        s.flush()
        run_id = run.id
        existing = set(s.execute(select(HistSession.source_row_sha256)).scalars().all())

    total = in_cat = 0
    rejected: Counter = Counter()
    rejected_lines: list[int] = []
    flags_c: Counter = Counter()
    dups, dup_lines = 0, []
    seen_keys: set = set()
    batch: list[dict[str, Any]] = []
    imported = flagged = skipped_existing = 0
    header_raw = b""

    def flush():
        nonlocal batch
        if batch:
            with store.history(workspace) as s2:
                s2.bulk_insert_mappings(HistSession, batch)
            batch = []

    for ln, raw in _lines(zf, "Charging_Data.csv"):
        if ln == 1:
            header_raw = raw
            continue
        total += 1
        text_line = raw.decode(ENCODING)
        fields = next(csv.reader(io.StringIO(text_line)))
        if len(fields) < 3 or fields[2].strip() != category:
            continue
        in_cat += 1
        r = parse_row(fields)
        reason, flags = validate(r, post_ids)
        if reason:
            rejected[reason] += 1
            if len(rejected_lines) < 200:
                rejected_lines.append(ln)
            continue
        key = (r["user_id"], r["post_id"], r["start_at"], r["end_at"], r["energy_kwh"], r["actual_payment_cny"])
        if key in seen_keys:
            dups += 1
            if len(dup_lines) < 200:
                dup_lines.append(ln)
            continue
        seen_keys.add(key)
        sha = _sha(raw)
        if sha in existing:
            skipped_existing += 1
            continue
        quality = [f for f in flags if f in QUALITY_FLAGS]
        flagged += bool(quality)
        batch.append({**r, "source_line": ln, "source_row_sha256": sha, "validation_status": "FLAGGED" if quality else "VALID",
                      "validation_flags": flags, "import_run_id": run_id})
        imported += 1
        if len(batch) >= CHUNK:
            flush()
    flush()

    districts = set()
    with store.history(workspace) as s:
        districts = set(s.execute(select(HistSession.district).distinct()).scalars().all())
        # weather of the workspace's district(s)
        wexisting = {(d, dt) for d, dt in s.execute(select(HistWeather.district, HistWeather.date)).all()}
        w_rows, w_dups, w_conflicts, w_seen = 0, [], [], {}
        for ln, raw in _lines(zf, "Weather_Data.csv"):
            if ln == 1:
                continue
            f = next(csv.reader(io.StringIO(raw.decode(ENCODING))))
            if f[0].strip() not in districts:
                continue
            d = datetime.strptime(f[1].strip(), "%Y%m%d").date()
            key = (f[0].strip(), d)
            if key in w_seen:          # the source repeats some dates (identical values): first occurrence kept, reported
                (w_dups if w_seen[key] == f[2:] else w_conflicts).append(ln)
                continue
            w_seen[key] = f[2:]
            if key in wexisting:
                continue
            s.add(HistWeather(district=f[0].strip(), date=d, humidity_pct=_num(f[2]), precipitation_mm=_num(f[3]),
                              temperature_c=_num(f[4]), source_line=ln, source_row_sha256=_sha(raw)))
            w_rows += 1
        tou_rows = 0
        if not s.execute(select(func.count()).select_from(HistTouReference)).scalar():
            for ln, raw in _lines(zf, "Time-of-use_Price.csv"):
                if ln == 1:
                    continue
                f = next(csv.reader(io.StringIO(raw.decode(ENCODING))))
                a, b = f[0].strip().split("-")
                sm = int(a[:2]) * 60 + int(a[3:])
                em = int(b[:2]) * 60 + int(b[3:])
                if b == "23:59":
                    em = 1440
                s.add(HistTouReference(period_text=f[0].strip(), start_minute=sm, end_minute=em, price_cny_per_kwh=float(f[1]),
                                       source_line=ln, source_row_sha256=_sha(raw)))
                tou_rows += 1
        # charging-post registry (written once)
        if not s.execute(select(func.count()).select_from(HistPost)).scalar():
            for pid, dist, n, first, last in s.execute(
                    select(HistSession.post_id, HistSession.district, func.count(), func.min(HistSession.start_at),
                           func.max(HistSession.end_at)).group_by(HistSession.post_id, HistSession.district)).all():
                s.add(HistPost(post_id=pid, category=category, district=dist, first_start_at=first, last_end_at=last, sessions=n,
                               source="Charging_Data.csv"))
        stored = s.execute(select(func.count()).select_from(HistSession)).scalar()
        rng = s.execute(select(func.min(HistSession.start_at), func.max(HistSession.end_at))).one()
        energy = s.execute(select(func.sum(HistSession.energy_kwh))).scalar() or 0.0
        payments = s.execute(select(func.sum(HistSession.actual_payment_cny))).scalar() or 0.0
        posts = sorted(s.execute(select(HistSession.post_id).distinct()).scalars().all())
        flags_c = Counter()
        for fl_list in s.execute(select(HistSession.validation_flags)).scalars():
            for fl in fl_list or []:
                flags_c[fl] += 1
        flagged_stored = s.execute(select(func.count()).where(HistSession.validation_status == "FLAGGED")).scalar()
        report = {
            "workspace": workspace, "category": category, "importer_version": IMPORTER_VERSION, "archive": ARCHIVE.name,
            "archive_sha256": arch_sha, "file_sha256": files,
            "header_note": "Temperature column header bytes A1 E6 = '℃' in GBK; stored as temperature_c (°C)."
                           if b"\xa1\xe6" in header_raw else None,
            "source_rows_total": total, "source_rows_category": in_cat, "imported_this_run": imported,
            "already_present_skipped": skipped_existing, "stored_sessions": stored, "rejected": dict(rejected),
            "rejected_lines_sample": rejected_lines, "duplicates": dups, "duplicate_lines_sample": dup_lines,
            "flagged": flagged_stored, "flags": dict(flags_c),
            "flag_rule": "FLAGGED rows need data-quality attention but are kept unchanged: " + ", ".join(sorted(QUALITY_FLAGS)) +
                         ". Informational notes (row stays VALID): ORDER_AFTER_START (order created > 60 s after charging started) and "
                         "PAYMENT_BEFORE_END (payment time recorded before the end time — systematic in the Shopping Mall category).", "posts": posts, "districts": sorted(districts),
            "period": {"first_start": rng[0].isoformat() if rng[0] else None, "last_end": rng[1].isoformat() if rng[1] else None},
            "energy_kwh_total": round(energy, 3), "actual_payment_cny_total": round(payments, 2),
            "weather_rows_imported": w_rows, "weather_duplicate_lines": w_dups, "weather_conflicting_lines": w_conflicts,
            "weather_rule": "Weather is daily per district; repeated (district, date) rows keep the first occurrence.",
            "tou_rows_imported": tou_rows,
            "counts_match_source": stored == in_cat - sum(rejected.values()) - dups,
            "time_basis": "Source local time exactly as recorded (no time-zone conversion).",
        }
    with store.history(workspace) as s:
        run = s.get(HistImportRun, run_id)
        run.finished_at = datetime.now(timezone.utc)
        run.status = "COMPLETED"
        run.source_rows_total, run.source_rows_category = total, in_cat
        run.imported, run.flagged, run.rejected, run.duplicates = imported, flagged_stored, sum(rejected.values()), dups
        run.report = report
    store.freeze_posts(workspace)
    return report


def verify_integrity(workspace: str, archive: Path = ARCHIVE, sample: Optional[int] = None) -> dict[str, Any]:
    """Recompute every stored session's raw-line hash from the original archive and compare (read-only)."""
    w = WORKSPACES[workspace]
    zf = zipfile.ZipFile(archive)
    with store.history(workspace) as s:
        stored = dict(s.execute(select(HistSession.source_line, HistSession.source_row_sha256)).all())
    want = set(stored)
    mismatched, checked = [], 0
    for ln, raw in _lines(zf, "Charging_Data.csv"):
        if ln in want:
            checked += 1
            if _sha(raw) != stored[ln]:
                mismatched.append(ln)
            if sample and checked >= sample:
                break
    return {"workspace": workspace, "category": w["category"], "checked": checked, "stored": len(stored),
            "mismatched": len(mismatched), "mismatched_lines_sample": mismatched[:20],
            "archive_sha256": _sha(archive.read_bytes()), "status": "VERIFIED" if not mismatched and checked == len(stored) else
            ("PARTIAL" if not mismatched else "MISMATCH")}

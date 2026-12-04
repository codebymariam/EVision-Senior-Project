"""Record-level integrity checks (read-only) used by the Security Center and the Security Test Labs.

* ``check_session_copy`` — is a submitted session record identical to the original source line it claims to be? The stored
  record's SHA-256 is first re-verified against the line in the preserved archive, then the submitted fields are compared
  with that original line.
* ``check_import_candidate`` — would the importer accept this record as a NEW session? Same validation rules as the importer
  plus duplicate detection against the stored sessions (exact user / post / start / end / energy / payment).
* ``check_ku_month_copy`` — KU: does a submitted monthly value match the imported record and its checksum, and would a
  re-import with a different value be refused (the KU import rule: same key + different checksum = REJECT)?
Nothing here writes to a history or KU database.
"""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select

from app.platform import importer, store
from app.platform.models import HistSession
from app.platform.workspaces import WORKSPACES
from app.wording import by_n, n_of

COMPARED = ("post_id", "start_at", "end_at", "energy_kwh", "actual_payment_cny", "user_id")


def archive_lines(lines: set[int]) -> dict[int, bytes]:
    out: dict[int, bytes] = {}
    zf = zipfile.ZipFile(importer.ARCHIVE)
    for ln, raw in importer._lines(zf, "Charging_Data.csv"):
        if ln in lines:
            out[ln] = raw
            if len(out) == len(lines):
                break
    return out


def stored_session(ws: str, source_line: int) -> Optional[dict[str, Any]]:
    with store.history(ws) as s:
        r = s.execute(select(HistSession).where(HistSession.source_line == source_line)).scalar_one_or_none()
        if r is None:
            return None
        return {c: getattr(r, c) for c in COMPARED} | {"source_line": r.source_line, "source_row_sha256": r.source_row_sha256}


def check_session_copy(ws: str, source_line: int, submitted: dict[str, Any], raw: Optional[bytes] = None) -> dict[str, Any]:
    st = stored_session(ws, source_line)
    if st is None:
        return {"verdict": "REJECTED", "reasons": ["UNKNOWN_SOURCE_RECORD"],
                "explanation": f"Source line {source_line} is not a recorded session of {WORKSPACES[ws]['display_name']}."}
    raw = raw if raw is not None else archive_lines({source_line}).get(source_line)
    if raw is None or importer._sha(raw) != st["source_row_sha256"]:
        return {"verdict": "REJECTED", "reasons": ["SOURCE_HASH_MISMATCH"],
                "explanation": "The stored record's fingerprint does not match the preserved source archive."}
    orig = importer.parse_row(next(csv.reader(io.StringIO(raw.decode(importer.ENCODING)))))
    diffs = [{"field": k, "source": str(orig[k]), "submitted": str(submitted.get(k))} for k in COMPARED
             if submitted.get(k) != orig[k]]
    if diffs:
        return {"verdict": "REJECTED", "reasons": ["RECORD_DOES_NOT_MATCH_SOURCE"], "differences": diffs,
                "source_row_sha256": st["source_row_sha256"],
                "explanation": "The submitted copy differs from the original source line (verified by SHA-256 against the archive): "
                               + ", ".join(f"{d['field']} {d['source']} → {d['submitted']}" for d in diffs) + "."}
    return {"verdict": "VERIFIED", "reasons": [], "source_row_sha256": st["source_row_sha256"],
            "explanation": "Identical to the original source line; the stored fingerprint matches the preserved archive."}


def check_import_candidate(ws: str, rec: dict[str, Any]) -> dict[str, Any]:
    w = WORKSPACES[ws]
    full = {k: rec.get(k) for k in ("user_id", "post_id", "order_created_at", "start_at", "end_at", "paid_at", "energy_kwh",
                                     "electricity_cost_cny", "service_charge_cny", "transaction_amount_cny", "actual_payment_cny",
                                     "is_full_charge", "is_user_stop", "is_nonsystem_fault", "is_system_issue", "is_ev_fault",
                                     "is_other_fault", "is_abnormal")}
    reason, flags = importer.validate(full, w["post_ids"])
    if reason:
        mapped = {"END_BEFORE_START": "END_BEFORE_START", "POST_OUTSIDE_DOCUMENTED_RANGE": "UNKNOWN_SOURCE_RECORD"}.get(reason, reason)
        return {"verdict": "REJECTED", "reasons": [mapped], "explanation": f"Import validation refused the record ({reason})."}
    with store.history(ws) as s:
        dup = s.execute(select(HistSession.source_line).where(
            HistSession.user_id == full["user_id"], HistSession.post_id == full["post_id"], HistSession.start_at == full["start_at"],
            HistSession.end_at == full["end_at"], HistSession.energy_kwh == full["energy_kwh"],
            HistSession.actual_payment_cny == full["actual_payment_cny"])).first()
    if dup:
        return {"verdict": "REJECTED", "reasons": ["DUPLICATE_SESSION_RECORD"], "duplicate_of_source_line": dup[0],
                "explanation": f"Identical to the stored session from source line {dup[0]} — duplicates are never imported twice."}
    return {"verdict": "ACCEPTABLE", "reasons": [], "flags": flags, "explanation": "Passes import validation (not stored by this check)."}


def ku_month_rows(campus: str = "MAIN", limit: int = 5) -> list[Any]:
    from app.database import open_tenant_session
    from app.ku_lab_store import KUMonthlyEnergyDB
    db = open_tenant_session("KU")
    try:
        rows = db.execute(select(KUMonthlyEnergyDB).where(KUMonthlyEnergyDB.campus == campus, KUMonthlyEnergyDB.energy_kwh.isnot(None))
                          .order_by(KUMonthlyEnergyDB.month.desc(), KUMonthlyEnergyDB.scope_id).limit(limit)).scalars().all()
        for r in rows:
            db.expunge(r)
        return rows
    finally:
        db.close()


def check_ku_month_copy(row, submitted_kwh: float) -> dict[str, Any]:
    from app.ku_monthly import ImportRow
    fields = {c: getattr(row, c) for c in ("month", "campus", "scope_type", "scope_id", "meter_id", "asset_id", "asset_link_evidence",
                                           "energy_kwh", "source", "source_file", "source_ref", "quality_flag", "notes")}
    stored_ok = ImportRow(**fields).checksum() == row.row_sha256
    copy = ImportRow(**{**fields, "energy_kwh": submitted_kwh})
    if not stored_ok:
        return {"verdict": "REJECTED", "reasons": ["SOURCE_HASH_MISMATCH"], "explanation": "The stored KU record failed its own checksum."}
    if copy.checksum() != row.row_sha256:
        return {"verdict": "REJECTED", "reasons": ["IMPORT_VALUE_MISMATCH", "CONFLICTING_REIMPORT"],
                "explanation": (f"{row.month} {row.scope_id}: submitted {submitted_kwh:g} kWh vs imported {row.energy_kwh:g} kWh. The "
                                "checksum differs, and the KU import rule refuses a different value for an existing key — the "
                                "imported evidence is never overwritten.")}
    return {"verdict": "VERIFIED", "reasons": [], "explanation": "Identical to the imported KU record (checksum matches)."}


# ============================================================================ evidence verification (operational, audited)
def verify_ku_rows() -> dict[str, Any]:
    """Recompute every imported KU monthly row's checksum (read-only). Mismatches would mean the stored evidence changed."""
    from app.database import open_tenant_session
    from app.ku_lab_store import KUMonthlyEnergyDB
    from app.ku_monthly import ImportRow
    db = open_tenant_session("KU")
    try:
        rows = db.execute(select(KUMonthlyEnergyDB)).scalars().all()
        bad = []
        for r in rows:
            fields = {c: getattr(r, c) for c in ("month", "campus", "scope_type", "scope_id", "meter_id", "asset_id", "asset_link_evidence",
                                                   "energy_kwh", "source", "source_file", "source_ref", "quality_flag", "notes")}
            if ImportRow(**fields).checksum() != r.row_sha256:
                bad.append(f"{r.campus} {r.month} {r.scope_id}")
        return {"workspace": "KU", "checked": len(rows), "stored": len(rows), "mismatched": len(bad), "mismatched_sample": bad[:20],
                "status": "VERIFIED" if rows and not bad else ("MISMATCH" if bad else "NO_RECORDS"),
                "method": "Row checksum recomputed for every imported KU monthly record (read-only)."}
    finally:
        db.close()


def verify_and_record(ws: str) -> dict[str, Any]:
    """Verify the workspace's stored historical evidence against its source and write ONE operational audit event
    (channel import_validation). Never modifies evidence. External Research has a read-only research file only."""
    from app.security import audit
    if WORKSPACES[ws]["kind"] == "SESSIONS":
        res = importer.verify_integrity(ws)
        res["method"] = ("SHA-256 of every stored session's original CSV line recomputed from the preserved Dataset.zip "
                         f"(archive sha256 {res['archive_sha256'][:16]}…).")
    elif ws == "KU":
        res = verify_ku_rows()
    else:
        return {"workspace": ws, "status": "NOT_APPLICABLE", "method": "Research files are read-only inputs; no imported evidence to verify."}
    ok = res["status"] == "VERIFIED"
    audit.record(ws, "import_validation", "evidence_verification", "passed" if ok else "failed",
                 reasons=[] if ok else ["SOURCE_HASH_MISMATCH"], severity="INFO" if ok else "HIGH", requires_review=not ok,
                 detection_method="Historical evidence integrity check", action_taken="Stored records compared with their source (read-only)",
                 summary=(f"Historical evidence verified: {res['checked']:,} of {res['stored']:,} stored records match their source fingerprints."
                          if ok else f"Historical evidence check: {n_of(res['mismatched'], 'record')} {by_n(res['mismatched'], 'does', 'do')} not match {by_n(res['mismatched'], 'its', 'their')} source fingerprint — investigate."),
                 details={k: res.get(k) for k in ("checked", "stored", "mismatched", "status", "method")})
    return res


def latest_verification(ws: str) -> Optional[dict[str, Any]]:
    from app.security import store as sstore
    from app.security.models import SecAudit
    with sstore.session_scope() as db:
        a = db.execute(select(SecAudit).where(SecAudit.tenant == ws, SecAudit.channel == "import_validation",
                                              SecAudit.event_type == "evidence_verification", SecAudit.is_test.is_(False))
                       .order_by(SecAudit.id.desc()).limit(1)).scalars().first()
        if a is None:
            return None
        return {"at": a.at.isoformat() if a.at else None, "status": (a.details or {}).get("status"), "summary": a.summary,
                "checked": (a.details or {}).get("checked"), "stored": (a.details or {}).get("stored"),
                "mismatched": (a.details or {}).get("mismatched"), "method": (a.details or {}).get("method")}


# ============================================================================ operational forecast provenance (platform forecasts)
def forecast_provenance(ws: str, verify: bool = False) -> dict[str, Any]:
    """Which evidence the latest operational (CURRENT) platform forecast used, and whether its input fingerprint still
    matches the stored evidence (recomputed on request)."""
    from datetime import timedelta
    import numpy as np
    from app.platform import forecasting as F
    from app.platform.models import PlatForecast
    from app.platform.services import pv_for
    with store.platform() as s:
        f = s.execute(select(PlatForecast).where(PlatForecast.workspace == ws, PlatForecast.context == "CURRENT",
                                                 PlatForecast.measure == "energy_kwh").order_by(PlatForecast.id.desc()).limit(1)).scalars().first()
        if f is None:
            return {"available": False, "reason": "No operational forecast has been issued yet (open Forecasting once)."}
        origin, through, n, sha, period = f.origin, f.input_through, f.input_count, f.input_sha256, f.period
        targets = [r.target.isoformat() for r in s.execute(select(PlatForecast).where(
            PlatForecast.workspace == ws, PlatForecast.context == "CURRENT", PlatForecast.measure == "energy_kwh",
            PlatForecast.origin == origin, PlatForecast.input_sha256 == sha)).scalars()]
    pv = pv_for(ws)
    out = {"available": True, "origin": origin.isoformat(), "period": period, "input_periods": n,
           "input_through": through.isoformat() if through else None, "recorded_sha256": sha, "targets": sorted(set(targets)),
           "model": F.MODEL, "evidence": "HISTORICAL" if WORKSPACES[ws]["kind"] != "RESEARCH" else "RESEARCH"}
    if WORKSPACES[ws]["kind"] == "SESSIONS":
        m = pv.end <= np.datetime64(origin)
        out["sessions_included"] = int(m.sum())
        out["flagged_sessions_included"] = int((m & pv.flagged).sum())
        out["zero_energy_sessions_included"] = int((m & (pv.energy == 0)).sum())
        out["sessions_excluded"] = 0
        out["inclusion_rule"] = ("Every imported session that ENDED before the forecast origin contributes its recorded energy to its end "
                                 "day. FLAGGED sessions (zero energy) are kept as recorded (they add 0 kWh). No session was rejected at "
                                 "import, so none is excluded.")
    elif ws == "KU":
        out["excluded_months"] = list(pv.excluded or [])
        out["inclusion_rule"] = "Complete metered months before the origin; incomplete months are excluded and listed."
    else:
        out["inclusion_rule"] = "Daily totals of the ACN research file before the origin (UTC days)."
    if verify:
        fp, n2, _ = F.fingerprint(pv.periods(), origin, "energy_kwh")
        out["recomputed_sha256"] = fp
        out["verification_status"] = "VERIFIED" if fp == sha and n2 == n else "MISMATCH"
        out["explanation"] = ("The forecast's input series was recomputed from the stored evidence and its SHA-256 matches the value "
                              "recorded with the forecast. This proves consistency, not that every recorded value is true."
                              if out["verification_status"] == "VERIFIED" else
                              "The recomputed input series differs from the one recorded with the forecast — investigate.")
    return out

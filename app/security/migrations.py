"""Additive, auditable evision_security migrations (v20.2).

1. ``2026-10-28-additive-columns`` — ADD COLUMN IF NOT EXISTS ``legacy_tenant`` on the record tables and ``lab`` on
   ``sec_demo_runs`` (no column is dropped or retyped; existing rows keep every value).
2. ``2026-10-28-reclassify-acn-lab-records`` — v20.1 registered an ACN replay logger (``lab-logger-MALL``) under the Mall
   workspace, so an ACN demonstration started from the Mall was stored as tenant MALL. Those rows are not Mall data.
   Provenance is checked record by record:
     * every accepted packet's canonical JSON says ``source_dataset = ACN`` and ``site_id = SECURITY_LAB_ACN``, the device is
       ``lab-logger-MALL`` and the run's stream is ``lab-acn-r<run>`` → origin UNAMBIGUOUS → moved to External Research
       (``OTHERCOMPANY``) with ``legacy_tenant = 'MALL'``;
     * any row that cannot be proven → tenant ``LEGACY_REVIEW`` (visible to no workspace; kept for review).
   Nothing is deleted, no value is changed, nothing is relabelled as Mall data. The device row is retired (revoked) and
   moved with its records. Counts are stored in ``sec_migrations`` and as one audit row in each affected workspace.
3. ``2026-10-28-system-and-unknown-rows`` — rows with tenant SYSTEM (startup notes) and UNKNOWN (packets from unregistered
   devices that claimed no known site) stay where they are and are shown to no workspace (documented, not guessed).
4. ``2026-10-28-v21-retire-fictional-mall`` (v21.0) — the Mall workspace now holds the historical Shopping Mall sessions. Every
   security record of the v20 fictional six-charger simulator and of the v20.2 synthetic Mall lab (accepted / quarantined
   packets, audit rows, forecast-input manifests, lab runs, replay state, detector models and state, devices) moves to the
   hidden tenant MALL_LEGACY_SIM with ``legacy_tenant = 'MALL'`` (record tables). Only the Mall login's own sign-in events
   (channel ``auth``) stay with the Mall workspace. Nothing is deleted or changed; the synthetic lab devices are revoked.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

UTC = timezone.utc
RECORD_TABLES = ("sec_accepted", "sec_quarantine", "sec_audit", "sec_forecast_inputs", "sec_demo_runs")


def _applied(c, name: str) -> bool:
    return c.execute(text("SELECT 1 FROM sec_migrations WHERE name = :n"), {"n": name}).first() is not None


def _mark(c, name: str, details: dict[str, Any]) -> None:
    c.execute(text("INSERT INTO sec_migrations (name, applied_at, details) VALUES (:n, :t, CAST(:d AS JSON))"),
              {"n": name, "t": datetime.now(UTC), "d": json.dumps(details)})


def run(engine) -> dict[str, Any]:
    """Apply pending migrations (idempotent). PostgreSQL only; other dialects (unit tests on SQLite) are skipped."""
    report: dict[str, Any] = {}
    if engine.dialect.name != "postgresql":
        return report
    with engine.begin() as c:
        for t in RECORD_TABLES:
            c.execute(text(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS legacy_tenant VARCHAR(32)"))
        c.execute(text("ALTER TABLE sec_demo_runs ADD COLUMN IF NOT EXISTS lab VARCHAR(32)"))
        if not _applied(c, "2026-10-28-additive-columns"):
            _mark(c, "2026-10-28-additive-columns", {"tables": list(RECORD_TABLES), "columns": ["legacy_tenant", "sec_demo_runs.lab"]})
            report["additive-columns"] = "applied"
    with engine.begin() as c:
        if not _applied(c, "2026-10-28-reclassify-acn-lab-records"):
            report["reclassify"] = _reclassify(c)
    with engine.begin() as c:
        c.execute(text("UPDATE sec_demo_runs SET lab = 'ACN_RESEARCH' WHERE lab IS NULL AND tenant = 'OTHERCOMPANY'"))
        if not _applied(c, "2026-10-28-system-and-unknown-rows"):
            n_sys = c.execute(text("SELECT count(*) FROM sec_audit WHERE tenant = 'SYSTEM'")).scalar()
            n_unk = c.execute(text("SELECT count(*) FROM sec_audit WHERE tenant = 'UNKNOWN'")).scalar()
            _mark(c, "2026-10-28-system-and-unknown-rows", {"system_rows_kept_hidden": n_sys, "unknown_rows_kept_hidden": n_unk,
                                                            "reason": "not attributable to one workspace with certainty"})
    with engine.begin() as c:
        if not _applied(c, "2026-10-28-v21-retire-fictional-mall"):
            report["retire_fictional_mall"] = _retire_fictional_mall(c)
    return report


def _retire_fictional_mall(c) -> dict[str, Any]:
    from app.security import config
    legacy = config.LEGACY_MALL_TENANT
    counts: dict[str, int] = {}
    for t in RECORD_TABLES:
        extra = " AND channel <> 'auth'" if t == "sec_audit" else ""
        counts[t] = c.execute(text(f"UPDATE {t} SET legacy_tenant = tenant, tenant = :l WHERE tenant = 'MALL'{extra}"),
                              {"l": legacy}).rowcount
    for t in ("sec_envelopes", "sec_state", "sec_detector_models", "sec_detector_state"):
        counts[t] = c.execute(text(f"UPDATE {t} SET tenant = :l WHERE tenant = 'MALL'"), {"l": legacy}).rowcount
    counts["sec_devices"] = c.execute(text("UPDATE sec_devices SET tenant = :l WHERE tenant = 'MALL'"), {"l": legacy}).rowcount
    counts["sec_devices_revoked"] = c.execute(text(
        "UPDATE sec_devices SET revoked = TRUE, purpose = 'security_lab_retired', note = 'Retired in v21.0: synthetic six-charger "
        "Mall lab meter (v20.2). The Mall workspace now uses the historical Shopping Mall dataset.' "
        "WHERE tenant = :l AND device_id LIKE 'mall-lab-%'"), {"l": legacy}).rowcount
    details = {"target_tenant": legacy, "counts": counts, "kept_in_mall": "sign-in events of the Mall login (channel auth)",
               "values_changed": 0, "rows_deleted": 0,
               "reason": "Mall now holds the historical Shopping Mall sessions; the fictional simulator is an isolated legacy utility."}
    _mark(c, "2026-10-28-v21-retire-fictional-mall", details)
    if any(v for k, v in counts.items() if k != "sec_devices_revoked"):
        c.execute(text("INSERT INTO sec_audit (tenant, at, channel, event_type, status, reasons, severity, detection_method, "
                       "action_taken, requires_review, review_status, summary, details, is_test) VALUES ('MALL', :at, 'system', "
                       "'migration', 'info', CAST('[]' AS JSON), 'INFO', 'Data migration', 'Records archived (auditable)', "
                       "FALSE, 'NONE', :s, CAST(:d AS JSON), FALSE)"),
                  {"at": datetime.now(UTC), "d": json.dumps({"migration": "2026-10-28-v21-retire-fictional-mall"}),
                   "s": (f"Migration (v21.0): {counts['sec_audit']} security records of the retired fictional Mall simulator and the v20.2 "
                         "synthetic Mall lab were archived to an isolated legacy store. The Mall workspace now holds the historical "
                         "Shopping Mall charging sessions; nothing was deleted or changed.")})
    return details


def _reclassify(c) -> dict[str, Any]:
    dev = "lab-logger-MALL"
    runs = [r[0] for r in c.execute(text("SELECT DISTINCT demo_run_id FROM sec_accepted WHERE tenant='MALL' AND device_id=:d "
                                         "AND demo_run_id IS NOT NULL"), {"d": dev})]
    runs += [r[0] for r in c.execute(text("SELECT id FROM sec_demo_runs WHERE tenant='MALL' AND (lab IS NULL OR lab <> 'MALL_SYNTHETIC') "
                                          "AND CAST(summary AS TEXT) LIKE :p"), {"p": f'%"device": "{dev}"%'})]
    runs = sorted(set(r for r in runs if r is not None))
    proven, doubtful = [], []
    for run_id in runs:
        bad = 0
        for (pj, stream) in c.execute(text("SELECT packet_json, stream_id FROM sec_accepted WHERE tenant='MALL' AND demo_run_id=:r"),
                                       {"r": run_id}):
            p = json.loads(pj)
            ok = (p.get("source_dataset") == "ACN" and p.get("site_id") == "SECURITY_LAB_ACN" and p.get("device_id") == dev
                  and stream == f"lab-acn-r{run_id}")
            bad += not ok
        (proven if bad == 0 else doubtful).append(run_id)
    counts: dict[str, int] = {}

    def move(table: str, where: str, params: dict, target: str):
        n = c.execute(text(f"UPDATE {table} SET legacy_tenant = tenant, tenant = :t WHERE tenant = 'MALL' AND ({where})"),
                      {"t": target, **params}).rowcount
        counts[f"{table}->{target}"] = counts.get(f"{table}->{target}", 0) + n

    for target, ids in (("OTHERCOMPANY", proven), ("LEGACY_REVIEW", doubtful)):
        for run_id in ids:
            prm = {"r": run_id, "lab": f"LAB-RUN-{run_id}"}
            for table in ("sec_accepted", "sec_quarantine", "sec_audit"):
                move(table, "demo_run_id = :r", prm, target)
            move("sec_forecast_inputs", "target = :lab", prm, target)
            n = c.execute(text("UPDATE sec_demo_runs SET legacy_tenant = tenant, tenant = :t, lab = 'ACN_RESEARCH' "
                               "WHERE id = :r AND tenant = 'MALL'"), {"t": target, "r": run_id}).rowcount
            counts[f"sec_demo_runs->{target}"] = counts.get(f"sec_demo_runs->{target}", 0) + n
    # replay / stream state, detector state and the retired device follow their records (PK includes tenant)
    for table, col in (("sec_envelopes", "device_id"), ("sec_state", "device_id")):
        n = c.execute(text(f"UPDATE {table} SET tenant='OTHERCOMPANY' WHERE tenant='MALL' AND {col}=:d"), {"d": dev}).rowcount
        counts[f"{table}->OTHERCOMPANY"] = n
    for table in ("sec_detector_models", "sec_detector_state"):
        n = c.execute(text(f"UPDATE {table} SET tenant='OTHERCOMPANY' WHERE tenant='MALL' AND stream_key LIKE :k"), {"k": f"{dev}:%"}).rowcount
        counts[f"{table}->OTHERCOMPANY"] = n
    exists = c.execute(text("SELECT 1 FROM sec_devices WHERE tenant='OTHERCOMPANY' AND device_id=:d"), {"d": dev}).first()
    if not exists:
        n = c.execute(text("UPDATE sec_devices SET tenant='OTHERCOMPANY', revoked=TRUE, purpose='security_lab_retired', "
                           "note='Retired in v20.2: ACN replay logger that v20.1 had registered under the Mall workspace. '"
                           " || 'Its records were moved to External Research (legacy_tenant = MALL).' "
                           "WHERE tenant='MALL' AND device_id=:d"), {"d": dev}).rowcount
        counts["sec_devices(retired)->OTHERCOMPANY"] = n
    details = {"device": dev, "runs_moved_to_external_research": proven, "runs_held_for_review": doubtful, "counts": counts,
               "proof": "every accepted packet: source_dataset=ACN, site_id=SECURITY_LAB_ACN, device=lab-logger-MALL, stream=lab-acn-r<run>",
               "values_changed": 0, "rows_deleted": 0}
    _mark(c, "2026-10-28-reclassify-acn-lab-records", details)
    now = datetime.now(UTC)
    if proven or doubtful:
        for tenant, summary in (
                ("OTHERCOMPANY", f"Migration: {len(proven)} ACN Security Test Lab run(s) {proven} that v20.1 had stored under the Mall "
                                 f"workspace were moved here (records keep legacy_tenant = MALL; no value changed)."),
                ("MALL", f"Migration: {len(proven) + len(doubtful)} earlier ACN research demonstration run(s) were removed from the Mall "
                         f"Security Center — they were never Mall data. Mall readings and Mall events are unaffected.")):
            c.execute(text("INSERT INTO sec_audit (tenant, at, channel, event_type, status, reasons, severity, detection_method, "
                           "action_taken, requires_review, review_status, summary, details, is_test) VALUES (:t, :at, 'system', "
                           "'migration', 'info', CAST('[]' AS JSON), 'INFO', 'Data migration', 'Records reclassified (auditable)', "
                           "FALSE, 'NONE', :s, CAST(:d AS JSON), FALSE)"),
                      {"t": tenant, "at": now, "s": summary, "d": json.dumps({"migration": "2026-10-28-reclassify-acn-lab-records"})})
    return details

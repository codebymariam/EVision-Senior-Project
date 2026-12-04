"""Presentation layer of the Security Center (v20.2): classification, neutral wording, record → JSON.

Everything returned to the app passes through these functions, so user-facing text is neutral (no individual names) and
every event carries the same, documented classification:

  incident_class  VIOLATION   a measurement / packet that was rejected and quarantined (or a failed forecast-input check)
                  ADVISORY    accepted but flagged by the statistical detector — an anomaly, NOT a confirmed attack
                  ACCESS      a failed workspace sign-in (informational unless repeated)
                  INFORMATIONAL accepted, duplicate, startup, review and other routine records
                  TEST        Security Test Lab / acceptance-test records (never counted operationally)
  investigation   OPEN · REVIEWED · RESOLVED · NOT REQUIRED · TEST
  incident_key    device + measurement hour: the gateway rejection and the matching Mall-ingest exclusion of the same
                  reading are ONE incident with two linked audit records.

Navigation badge rule (documented, actionable): number of distinct OPEN incidents of class VIOLATION in the workspace
(operational only). Advisory anomalies awaiting review are counted separately and never in the badge.
"""

from __future__ import annotations

import csv
import json
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Optional

from app.security import config
from app.security.demo import neutral
from app.security.engine import CHECKS

UTC = timezone.utc
WORKSPACES = ("KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY")
WORKSPACE_NAMES = {"KU": "Khalifa University", "OTHERCOMPANY": "External Research", "MALL": "Mall",
                   "BUS_STATION": "Bus Station", "GOV_AGENCY": "Government Agency"}
SESSION_WORKSPACES = ("MALL", "BUS_STATION", "GOV_AGENCY")
# Tenants that belong to no workspace view (kept as evidence, shown to nobody): startup/system rows, unattributable devices,
# rows held for review by a migration, and the retired v20 fictional Mall simulator (isolated test utility).
HIDDEN_TENANTS = ("SYSTEM", "UNKNOWN", "LEGACY_REVIEW", "MALL_LEGACY_SIM")
MEASUREMENT_CHANNELS = ("device_gateway", "mall_ingest", "legacy_measurements", "site_simulator", "import_validation")

REASON_GROUP = {
    "INTEGRITY_FAILED": "integrity",
    "AUTH_FAILED": "authentication", "UNKNOWN_DEVICE": "authentication", "DEVICE_REVOKED": "authentication",
    "SOURCE_UNAUTHORIZED": "authentication", "LOGIN_FAILED": "access",
    "MESSAGE_ID_REUSE": "replay", "STALE_SEQUENCE": "replay", "DUPLICATE_SEQUENCE": "replay",
    "STALE_SENT_AT": "timestamp", "FUTURE_SENT_AT": "timestamp", "FUTURE_MEASUREMENT": "timestamp", "TIMESTAMP_INVALID": "timestamp",
    "SOURCE_TIME_NOT_INCREASING": "timestamp", "SOURCE_INTERVAL_OVERLAP": "timestamp",
    "NEGATIVE_ENERGY": "physical", "ENERGY_ABOVE_LIMIT": "physical", "SCHEMA_INVALID": "schema",
    "ANOMALY": "advisory", "DETECTOR_UNAVAILABLE": "advisory",
    "RECORD_DOES_NOT_MATCH_SOURCE": "integrity", "SOURCE_HASH_MISMATCH": "integrity", "IMPORT_VALUE_MISMATCH": "integrity",
    "DUPLICATE_SESSION_RECORD": "replay", "CONFLICTING_REIMPORT": "replay", "END_BEFORE_START": "physical",
    "IMPLAUSIBLE_SESSION": "physical", "UNKNOWN_SOURCE_RECORD": "authentication",
}
GROUP_LABELS = {"integrity": "Integrity failures", "authentication": "Authentication failures", "replay": "Replay attempts",
                "timestamp": "Timestamp violations", "physical": "Physically impossible values", "schema": "Malformed packets",
                "ingest": "Unsigned / mismatching readings", "advisory": "Advisory anomalies", "access": "Failed sign-ins",
                "other": "Other rule violations"}

EXPLAIN = {
    "UNKNOWN_DEVICE": "The device id is not registered for this workspace.",
    "DEVICE_REVOKED": "The device was revoked; its packets are refused.",
    "AUTH_FAILED": "The device API token did not match (compared as SHA-256 digests in constant time).",
    "INTEGRITY_FAILED": "The HMAC-SHA256 signature does not match the packet: the content was changed or signed with another key.",
    "SCHEMA_INVALID": "The packet does not have exactly the 11 schema-1.0 fields with valid types.",
    "TIMESTAMP_INVALID": "A timestamp is not an unambiguous RFC 3339 instant (time zone missing or malformed).",
    "SOURCE_UNAUTHORIZED": "The device is not authorised for this site, dataset or stream.",
    "MESSAGE_ID_REUSE": "A different packet re-used an earlier message id (replay with altered content).",
    "STALE_SEQUENCE": "The sequence number is not higher than the last one from this device stream (replay).",
    "STALE_SENT_AT": "The packet was sent more than 300 s before it arrived (delayed or captured packet).",
    "FUTURE_SENT_AT": "The send time is more than 30 s in the future.",
    "FUTURE_MEASUREMENT": "The measurement time is later than the send time.",
    "SOURCE_TIME_NOT_INCREASING": "The measurement hour is not after the last accepted hour of this stream.",
    "SOURCE_INTERVAL_OVERLAP": "The measurement hour overlaps the previous accepted hour.",
    "NEGATIVE_ENERGY": "Hourly energy cannot be negative.",
    "ENERGY_ABOVE_LIMIT": "Energy is above the most the device or charger can deliver in one hour.",
    "ANOMALY": "The statistical detector scored the value as unusual (an anomaly — not proof of an attack).",
    "DETECTOR_UNAVAILABLE": "The statistical detector could not score this value.",
    "LOGIN_FAILED": "A sign-in attempt with a wrong email or password (the password is never logged).",
    "SECURITY_RECORD_MISSING": "The Mall reading had no device-signed record — it was not stored (the hour stays missing).",
    "SECURITY_VALUE_MISMATCH": "The Mall reading differs from the value in its signed packet — it was not stored.",
    "SECURITY_SERVICE_UNAVAILABLE": "The security database was unavailable, so the Mall reading could not be verified and was not stored.",
    "DUPLICATE_SEQUENCE": "The same device sequence number was sent twice to the measurement API.",
    "RECORD_DOES_NOT_MATCH_SOURCE": "The submitted record differs from the original source line it claims to be (verified against the "
                                    "SHA-256 of the line in the preserved source archive).",
    "SOURCE_HASH_MISMATCH": "The stored record's fingerprint does not match the preserved source archive.",
    "IMPORT_VALUE_MISMATCH": "The submitted monthly value differs from the imported record and its checksum.",
    "DUPLICATE_SESSION_RECORD": "A session with the same user, charging post, start, end, energy and payment already exists.",
    "CONFLICTING_REIMPORT": "A record for the same key already exists with a different checksum; re-imports never overwrite.",
    "END_BEFORE_START": "The record ends before it starts — not a possible charging session.",
    "IMPLAUSIBLE_SESSION": "The record's energy over its duration exceeds the configured test-device rating.",
    "UNKNOWN_SOURCE_RECORD": "The record claims a source line or charging post that does not exist in this workspace's source.",
}

DATA_PROVENANCE = {
    "KU": ("KU charging data are historical electricity records imported from KU Facilities exports. They are protected by "
           "authenticated workspace access, server-side validation and import provenance, but they were not sent as "
           "device-signed live packets — no KU charging logger exists yet, so per-reading signatures cannot be checked. "
           "Security monitoring here covers sign-ins, API access and measurement validation. Security tests never touch KU data."),
    "OTHERCOMPANY": ("External Research holds the cybersecurity research: the archived EVGuard experiments on the external ACN dataset, "
                     "the detection studies and the ACN Security Test Lab. Research uploads and the virtual-site simulator are "
                     "authenticated by the user session (not device-signed); their rule-based rejections are logged here."),
    "MALL": ("Each of the six simulated Mall chargers (MALL-01 … MALL-06) signs its hourly reading (HMAC-SHA256). A reading is "
             "stored only if its signed packet was accepted; otherwise it is quarantined and left missing. Charging data are "
             "SIMULATED; security processing is real. Mall history generated before v20.1 is unsigned."),
}
for _ws, _name in (("MALL", "Shopping Mall"), ("BUS_STATION", "Bus Station"), ("GOV_AGENCY", "Government Agency")):
    DATA_PROVENANCE[_ws] = (
        f"{WORKSPACE_NAMES[_ws]} charging data are historical session records (the {_name} category of a published Jiaxing, China "
        "dataset). They were not produced by signing chargers, so no per-reading device signature exists. They are protected by "
        "authenticated workspace access, server-side import validation, immutable storage and a SHA-256 fingerprint of every source "
        "line that is verified against the preserved original archive. The Security Test Lab uses synthetic signed TEST packets "
        "and TEST copies of records; it never modifies the historical records.")
DATA_NATURE = {
    "KU": "Real historical KU records (unsigned imports) · real access monitoring",
    "OTHERCOMPANY": "External research datasets · controlled experiments and session-authenticated uploads",
    "MALL": "Historical charging sessions (unsigned source records) · real access and import-integrity monitoring",
    "BUS_STATION": "Historical charging sessions (unsigned source records) · real access and import-integrity monitoring",
    "GOV_AGENCY": "Historical charging sessions (unsigned source records) · real access and import-integrity monitoring",
}


def iso(v) -> Optional[str]:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.astimezone(UTC).isoformat()


def verdict_of(status: str) -> str:
    return {"accepted": "ACCEPTED", "flagged": "ACCEPTED_FLAGGED", "quarantined": "QUARANTINED", "duplicate": "DUPLICATE",
            "failed": "FAILED", "passed": "PASSED"}.get(status, "INFO")


def incident_class(a) -> str:
    if a.is_test:
        return "TEST"
    if a.status == "quarantined":
        return "VIOLATION"
    if a.status == "flagged":
        return "ADVISORY"
    if a.event_type == "login_failure":
        return "ACCESS"
    if a.status == "failed" and a.channel == "forecast_integrity":
        return "VIOLATION"
    return "INFORMATIONAL"


def investigation(a) -> str:
    if a.is_test:
        return "TEST"
    if not a.requires_review:
        return "NOT REQUIRED"
    return a.review_status or "OPEN"


def incident_key(a) -> str:
    if a.device_id and a.source_time is not None:
        return f"{a.device_id}|{iso(a.source_time)}"
    return f"event:{a.id}"


def reason_group(reasons: list[str]) -> str:
    for r in reasons or []:
        if r.startswith("SECURITY_"):
            return "ingest"
        if r in REASON_GROUP:
            return REASON_GROUP[r]
    return "other" if reasons else "none"


def time_basis(a) -> Optional[str]:
    dev = a.device_id or ""
    if dev.startswith("mall-"):
        return "SIMULATED"
    if dev.startswith("lab-logger"):
        return "HISTORICAL REPLAY"
    if dev.startswith("lab-ku-"):
        return "SYNTHETIC TEST CLOCK"
    if dev.startswith("lab-") and "-post-" in dev:
        return "TEST COPY OF HISTORICAL TIME"
    if a.source_time is not None:
        return "MEASUREMENT"
    return None


def device_label(dev: str) -> str:
    if dev.startswith("lab-ku-"):
        return "Virtual KU test logger (Test Lab)" if dev == "lab-ku-logger" else f"{dev} (unregistered test device)"
    if dev.startswith("lab-") and "-post-" in dev:
        return f"Charging post {dev.rsplit('-', 1)[-1]} (Test Lab device)"
    if dev.startswith("mall-meter-"):
        return dev.replace("mall-meter-", "")
    if dev.startswith("mall-lab-"):
        return dev.replace("mall-lab-", "Lab ")
    return dev


WS_KIND = {"KU": "MONTHLY_METER", "OTHERCOMPANY": "RESEARCH", "MALL": "SESSIONS", "BUS_STATION": "SESSIONS", "GOV_AGENCY": "SESSIONS"}


def source_label(a) -> str:
    dev = a.device_id or ""
    if dev.startswith("lab-ku-") or (dev.startswith("lab-") and "-post-" in dev):
        return device_label(dev)
    if dev.startswith("mall-meter-"):
        return dev.replace("mall-meter-", "")
    if dev.startswith("mall-lab-"):
        return dev.replace("mall-lab-", "") + " (Test Lab)"
    if dev:
        return dev
    return {"auth": "Workspace sign-in", "forecast_integrity": "Forecast integrity", "system": "EVision system",
            "review": "Reviewer", "demo": "Security Test Lab", "import_validation": "Historical evidence (import validation)"}.get(a.channel, a.channel)


CHANNEL_LABELS = {"device_gateway": "Device gateway (signed)", "mall_ingest": "Mall ingest", "legacy_measurements": "Measurement API",
                  "import_validation": "Import validation",
                  "site_simulator": "Virtual-site simulator", "auth": "Sign-in", "forecast_integrity": "Forecast integrity",
                  "demo": "Security Test Lab", "review": "Review", "system": "System"}


def event_dict(a, brief: bool = True) -> dict[str, Any]:
    reasons = list(a.reasons or [])
    d = {"id": a.id, "workspace": a.tenant, "workspace_name": WORKSPACE_NAMES.get(a.tenant, a.tenant),
         "recorded_at": iso(a.at), "at": iso(a.at), "channel": a.channel, "channel_label": CHANNEL_LABELS.get(a.channel, a.channel),
         "event_type": a.event_type, "status": a.status, "verdict": verdict_of(a.status), "reasons": reasons,
         "reason_group": reason_group(reasons), "reason_label": GROUP_LABELS.get(reason_group(reasons), ""),
         "severity": a.severity, "detection_method": neutral(a.detection_method), "action_taken": neutral(a.action_taken),
         "requires_review": a.requires_review, "review_status": a.review_status, "investigation": investigation(a),
         "incident_class": incident_class(a), "incident_key": incident_key(a),
         "device_id": a.device_id, "source": source_label(a), "stream_id": a.stream_id, "site_id": a.site_id,
         "measurement_time": iso(a.source_time), "source_time": iso(a.source_time), "time_basis": time_basis(a),
         "energy_kwh": a.energy_kwh, "trust_score": a.trust_score, "record_id": a.record_id, "summary": neutral(a.summary),
         "is_test": a.is_test, "demo_run_id": a.demo_run_id, "data_origin": a.data_origin}
    if not brief:
        d["message_id"] = a.message_id
        d["anomaly_score"] = a.anomaly_score
    return d


def checks_for(reasons: list[str], severity: str) -> list[dict[str, str]]:
    out = []
    for c in reasons:
        name = CHECKS.get(c, ("Mall ingest: device-signed record check" if c.startswith("SECURITY_") else "Security policy", severity))[0]
        out.append({"code": c, "check": neutral(name), "explanation": EXPLAIN.get(c.split(":")[0], EXPLAIN.get(c, c))})
    return out


EXPORT_FIELDS = ("id", "recorded_at", "workspace", "source", "channel_label", "event_type", "incident_class", "severity", "verdict",
                 "reasons", "detection_method", "action_taken", "investigation", "measurement_time", "time_basis", "energy_kwh",
                 "summary", "is_test")


def export_rows(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Whitelisted, redacted export rows: no packet bodies, no message ids, no details JSON, no tokens / keys / signatures."""
    rows = []
    for e in events:
        r = {k: e.get(k) for k in EXPORT_FIELDS}
        r["reasons"] = ";".join(e.get("reasons") or [])
        rows.append(r)
    return rows


# ============================================================================ research & validation (External Research only)
def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


GLOSSARY = [
    {"term": "False-positive rate", "meaning": "Share of normal, untouched hours that a detector wrongly flags or rejects. 9.20 % means about 1 normal hour in 11."},
    {"term": "Attack recall", "meaning": "Share of manipulated hours that a detector catches. 1.04 % means about 1 manipulated hour in 100."},
    {"term": "Bias and drift", "meaning": "Bias: a trusted meter over-reports by a small, constant amount. Drift: the over-reporting grows slowly. Both stay within normal-looking values."},
    {"term": "Forecast coverage", "meaning": "Share of forecast times at which a forecast can still be issued after rejected hours are removed. Strict rules lower coverage."},
    {"term": "Forecast contamination", "meaning": "Share of issued forecasts whose input history still contains a manipulated value that was accepted."},
    {"term": "Advisory vs automatic rejection", "meaning": "Advisory: a suspicious value is flagged for a person to review but kept. Automatic rejection would discard it — only allowed after validation, which no statistical detector has passed."},
    {"term": "Cryptographic integrity vs truthfulness", "meaning": "A valid signature proves the packet came unchanged from a registered device. It does not prove the device reported the true energy."},
    {"term": "Post-hoc", "meaning": "A metric or analysis added after results were seen. It is labelled so it is not mistaken for a pre-planned test."},
]


# Same terms without any research figures (used outside External Research — no ACN numbers are shown there).
GLOSSARY_GENERIC = [
    {"term": "Prevented", "meaning": "A manipulated reading was rejected and quarantined, so it cannot reach forecasts."},
    {"term": "Detected — advisory", "meaning": "A suspicious reading was flagged for review but accepted, so it still reaches forecasts."},
    {"term": "Missed", "meaning": "A manipulated reading was accepted without any flag."},
    {"term": "False alarm", "meaning": "A legitimate reading was flagged. False alarms are counted and shown, never hidden."},
] + GLOSSARY[2:]


@lru_cache(maxsize=1)
def research_payload() -> dict[str, Any]:
    root = config.CONTRIB_ROOT / "results"
    out: dict[str, Any] = {"label": "SECURITY RESEARCH & VALIDATION — offline experiments on external research data, not live operational statistics",
                           "workspace": "External Research", "glossary": GLOSSARY}
    try:
        rows = _csv(root / "security_metrics.csv")
        clean_if = next(r for r in rows if r["scenario"] == "clean" and r["mode"] == "rules_if")
        per = defaultdict(lambda: defaultdict(list))
        for r in rows:
            per[r["scenario"]][r["mode"]].append(r)
        attacks = []
        for sc, modes in per.items():
            if sc in ("clean", "benign_retry"):
                continue
            entry = {"scenario": sc}
            for mode, rs in modes.items():
                rec = [_float(r["recall"]) for r in rs if _float(r["recall"]) is not None]
                newf = [_float(r["new_alert_fraction"]) for r in rs if _float(r["new_alert_fraction"]) is not None]
                entry[mode] = {"recall": statistics.mean(rec) if rec else None, "new_alert_fraction": statistics.mean(newf) if newf else None,
                               "seeds": len(rs), "attack_hours": sum(int(r["tp"]) + int(r["fn"]) for r in rs),
                               "detected_hours": sum(int(r["tp"]) for r in rs),
                               "malicious_not_inserted_fraction": statistics.mean([_float(r["malicious_not_inserted_fraction"]) or 0.0 for r in rs])}
            attacks.append(entry)
        fc = _csv(root / "forecast_metrics.csv")
        gate = next(r for r in fc if r["scenario"] == "clean" and r["mode"] == "rules_if_gate" and r["horizon_hours"] == "1")
        meta = json.loads((root / "model" / "model_metadata.json").read_text())
        out["baseline"] = {
            "title": "Original EVGuard experiment — archived results, preserved unchanged",
            "source": "Archived SDP II cybersecurity package (results folder)",
            "dataset": "ACN CALTECH_2 hourly aggregate (external); 1,206-hour test period",
            "clean_false_positive_rate": _float(clean_if["false_positive_rate"]), "clean_false_positives": int(clean_if["fp"]),
            "clean_hours": int(clean_if["samples"]), "gate_forecast_coverage": _float(gate["coverage"]),
            "gate_allowed_origins": int(gate["forecasts"]), "gate_candidate_origins": int(gate["candidates"]),
            "isolation_forest": {k: meta.get(k) for k in ("threshold", "n_estimators") if k in meta},
            "attacks": sorted(attacks, key=lambda a: a["scenario"]),
            "headline": {"false_positive_rate": "9.20 %", "spike_recall": "1.04 %", "bias_recall": "4.17 %", "drift_recall": "4.51 %",
                         "gate_coverage": "48.22 %"},
            "note": ("Cryptographic and rule attacks were stopped completely. Signed plausible manipulations (spike, bias, drift) were mostly "
                     "missed; bias and drift added no alerts beyond the normal false alarms. The 24-Hour Trust Gate allowed 48.22 % of "
                     "forecast origins. The original forecast / planning impact used a seasonal-naive forecast and a surrogate cost model.")}
    except (OSError, StopIteration, KeyError, ValueError) as exc:
        out["baseline"] = {"error": f"Archived result files not readable ({type(exc).__name__})"}
    sroot = config.STUDY_ROOT / "results"
    try:
        a = json.loads((sroot / "A_baseline_reproduction.json").read_text())
        out["reproduction"] = {k: a.get(k) for k in ("threshold_reproduced", "clean_fp_reproduced", "clean_samples",
                                                       "gate_allow_source_intervals", "all_identical")}
        out["reproduction"].update(threshold_archived=a.get("threshold_mohammed"), clean_fp_archived=a.get("clean_fp_mohammed"),
                                   note="Re-run with the original experiment code in EVision's environment; archived results unchanged.")
    except (OSError, ValueError):
        out["reproduction"] = None
    try:
        b = json.loads((sroot / "B_detection_study.json").read_text())
        out["study_v20_1"] = {
            "title": "v20.1 contextual detector study (pre-registered)",
            "preregistration_sha256": b["preregistration_sha256"],
            "rows": [{"detector": k, **v} for k, v in b["fresh_summary"].items()],
            "per_site_verdicts": b["per_site_verdicts"], "selected": b["runtime_advisory_detector"],
            "note": ("The selected method (C2, Contextual Anomaly Detector) met the predefined targets on only 2 of 7 fresh validation sites, "
                     "so it stayed advisory. POST-HOC: under the counterfactual episode metric added after the first run, no method passed "
                     "on any site. ACN results are development results (that test period had already been revealed).")}
    except (OSError, ValueError, KeyError):
        out["study_v20_1"] = None
    try:
        d = json.loads((sroot / "v20_2" / "D_detection_study.json").read_text())
        rows = []
        for kind, dets in d["summary"].items():
            for det, s in dets.items():
                rows.append({"kind": kind, "detector": det, **s})
        out["study_v20_2"] = {
            "title": "v20.2 follow-up study (pre-registered; unseen sites never used before)",
            "preregistration_sha256": d["preregistration_sha256"], "rows": rows, "decision": d["decision"],
            "note": ("Development = ACN + the 7 Norway sites already revealed in v20.1 (not independent). Unseen = Norway TRO + 8 UrbanEV zones "
                     "chosen by a hash rule before scoring (UrbanEV volume is itself an estimate, not metered kWh). Primary metric pre-registered: "
                     "an episode counts only if an alarm fires where the clean stream had none.")}
        try:
            e = json.loads((sroot / "v20_2" / "E_forecast_impact_unseen.json").read_text())
            out["study_v20_2"]["forecast_impact"] = e["summary"]
            out["study_v20_2"]["forecast_impact_sites"] = e["sites"]
        except (OSError, ValueError, KeyError):
            pass
    except (OSError, ValueError, KeyError):
        out["study_v20_2"] = None
    try:
        sup = _csv(sroot / "C_supplementary_own_forecasts.csv")
        agg = defaultdict(list)
        for r in sup:
            agg[(r["kind"], r["scenario"], r["policy"])].append(r)
        out["forecast_impact"] = {
            "forecaster": "EVision production forecaster (Team1QuantileForecaster), fitted on clean pre-test history",
            "post_hoc": True,
            "rows": [{"kind": k[0], "scenario": k[1], "policy": k[2], "coverage": statistics.mean(_float(x["coverage"]) for x in v),
                      "contaminated_share": statistics.mean(_float(x["contaminated_share"]) or 0.0 for x in v),
                      "awareness_change_rate": statistics.mean(_float(x["awareness_change_rate_own"]) or 0.0 for x in v),
                      "runs": len(v)} for k, v in sorted(agg.items())],
            "note": ("POST-HOC (v20.1 supplementary): coverage = share of forecast origins with a complete accepted input window; contaminated = "
                     "issued forecasts whose 168-hour inputs still contain a manipulated value.")}
    except (OSError, ValueError, KeyError):
        out["forecast_impact"] = None
    return out

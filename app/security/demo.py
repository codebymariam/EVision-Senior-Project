"""Security Test Lab — controlled, isolated demonstrations in EVERY workspace (v21.0).

Each workspace has its own lab, its own test devices and its own fixture data; nothing crosses workspaces:

* External Research — ``ACN_RESEARCH``: the archived EVGuard experiment data (external ACN aggregate, start of the original
  test period, real public timestamps) replayed by ``lab-logger-OTHERCOMPANY``.
* Khalifa University — ``KU_SYNTHETIC``: a virtual KU test logger sending SYNTHETIC signed packets (seeded generator; energy
  limit = the most common listed rating of KU Main Campus chargers), plus TEST copies of imported KU monthly records for the
  import-integrity checks. KU meter records are only READ; nothing is ever written to evision_ku.
* Mall / Bus Station / Government Agency — ``SESSION_<WORKSPACE>``: the workspace's busiest real charging post sends signed
  TEST packets whose values are a REPLAY-DERIVED TEST COPY of that post's recorded sessions (hourly energy ESTIMATED), with a
  configured TEST-device rating; plus TEST copies of historical session records for the record-integrity checks. The
  historical records are protected by database triggers and are never modified.

Every row is ``is_test = true`` with the run id and lives only in evision_security. Outcome categories:
  PREVENTED            manipulated value rejected and quarantined
  DETECTED — ADVISORY  manipulated value flagged but accepted (it still reaches forecasts)
  MISSED               manipulated value accepted without any flag
  VALID                legitimate value or retry handled correctly;  FALSE ALARM  legitimate value flagged
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time

import numpy as np
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from sqlalchemy import select

from app.security import audit, config, registry, store
from app.security.device_client import make_packet
from app.security.evguard_v1.core import iso_time, sign_packet
from app.security.models import SecAccepted, SecDemoRun, SecForecastInput, SecQuarantine

UTC = timezone.utc
HOUR = timedelta(hours=1)
BOOTSTRAP_HOURS = 192
LABS = {"OTHERCOMPANY": "ACN_RESEARCH", "KU": "KU_SYNTHETIC", "MALL": "SESSION_MALL", "BUS_STATION": "SESSION_BUS_STATION",
        "GOV_AGENCY": "SESSION_GOV_AGENCY"}
LAB_TITLES = {"ACN_RESEARCH": "External Research Security Test Lab (ACN research data)",
              "KU_SYNTHETIC": "Khalifa University Security Test Lab (synthetic KU test logger)",
              "SESSION_MALL": "Mall Security Test Lab (historical Shopping Mall context)",
              "SESSION_BUS_STATION": "Bus Station Security Test Lab (historical Bus Station context)",
              "SESSION_GOV_AGENCY": "Government Agency Security Test Lab (historical Government Agency context)",
              "MALL_SYNTHETIC": "Retired v20.2 synthetic Mall lab (legacy)"}
MALL_LAB_CHARGER = "MALL-05"
_model_cache: dict[str, Any] = {}
_run_lock = threading.Lock()

PREVENTED, ADVISORY, MISSED = "PREVENTED", "DETECTED — ADVISORY", "MISSED"
OK, FALSE_ALARM, FALSE_REJECT = "VALID — accepted", "FALSE ALARM (legitimate value flagged)", "FALSE REJECTION"
VALID_DUP = "VALID — duplicate not stored twice"

# v21.0: every scenario can be run on its own or as part of the guided sequence. Keys are stable API identifiers.
SIGNED_SCENARIOS = [("normal", "Normal signed measurement"), ("retransmission", "Exact retransmission (valid retry)"),
                    ("hmac", "Invalid HMAC signature (value changed after signing)"), ("unknown_device", "Unauthorized virtual device"),
                    ("conflict", "Conflicting replay"), ("sequence", "Reused sequence number"), ("timestamp", "Invalid timestamp"),
                    ("negative", "Negative energy"), ("over_limit", "Energy above the device limit"),
                    ("spike", "Plausible but suspicious energy spike"), ("persistent", "Small persistent energy manipulation")]
SESSION_RECORD_SCENARIOS = [("record_tamper", "Tampered transaction energy (historical record copy)"),
                            ("record_duplicate", "Duplicate session record"),
                            ("record_implausible", "Implausible session record (ends before it starts)")]
KU_RECORD_SCENARIOS = [("ku_import", "Manipulated imported monthly energy value")]
ACN_SCENARIOS = [("normal", "Normal measurement"), ("retransmission", "Exact retransmission"), ("hmac", "Unsigned tampering"),
                 ("credentials", "Invalid device credentials"), ("conflict", "Conflicting replay"), ("sequence", "Stale sequence"),
                 ("delayed", "Delayed packet"), ("negative", "Negative energy"), ("over_limit", "900 kWh in one hour"),
                 ("spike", "Signed plausible spike"), ("persistent", "Signed plausible bias")]
FORECAST_SCENARIO = ("forecast_integrity", "Forecast-input integrity check")


def scenario_options(code: str) -> list[dict[str, str]]:
    if code == "ACN_RESEARCH":
        opts = ACN_SCENARIOS
    elif code == "KU_SYNTHETIC":
        opts = SIGNED_SCENARIOS + KU_RECORD_SCENARIOS
    else:
        opts = SIGNED_SCENARIOS + SESSION_RECORD_SCENARIOS
    return [{"key": k, "title": t} for k, t in opts + [FORECAST_SCENARIO]]


# What each control proves, and what it does not (shown with every step; wording is the same in every workspace).
PROOF: dict[str, tuple[str, str]] = {
    "normal": ("A registered device with a valid token and signature is accepted — the controls do not block legitimate data.",
               "One accepted packet says nothing about the truth of the value it carries."),
    "retransmission": ("A benign network retry is recognised and stored once, so retries cannot double-count energy.",
                       "Relies on the device re-using the same message id for a retry."),
    "hmac": ("A value edited after signing is rejected before it is stored (HMAC-SHA256 integrity).",
             "Does not protect against a compromised device that signs false values itself."),
    "unknown_device": ("Only devices registered for this workspace can submit data.",
                       "A stolen credential of a registered device would pass this check."),
    "credentials": ("A request without the device's API token is rejected (authentication).",
                    "A stolen token together with the signing key would pass this check."),
    "conflict": ("A message id cannot be re-used for different content (replay protection).",
                 "Does not detect a new, validly signed packet with false content."),
    "sequence": ("Old sequence numbers cannot be replayed under a new message id.",
                 "Assumes the device keeps its sequence counter; a device reset needs an operator procedure."),
    "timestamp": ("Packets need an unambiguous time; malformed or zone-less times are rejected.",
                  "A well-formed but false time inside the freshness window is not detected by this rule."),
    "delayed": ("Captured packets released later than the freshness window are rejected.",
                "Packets replayed within the window are caught by the replay and sequence rules instead."),
    "negative": ("Physically impossible negative energy never reaches storage or forecasts.",
                 "Only catches impossible values, not plausible false ones."),
    "over_limit": ("Readings above the configured device limit are rejected.",
                   "The limit is a configured TEST rating where the source has no charger rating — it is not a measured physical limit."),
    "spike": ("The statistical detector can flag a signed, plausible but unusual value for review.",
              "Advisory only: a flagged value is still accepted and reaches forecasts; detection depends on the fitted detector."),
    "persistent": ("Shows the hardest case honestly: small, persistent, signed over-reporting.",
                   "Expected to be MISSED — each hour looks normal; only longer-term reconciliation (e.g. billing) can reveal it."),
    "record_tamper": ("A copy of a historical record whose values differ from the original source line is rejected (SHA-256 of the source line).",
                      "Proves the copy differs from the archive; it cannot judge whether the archive itself was correct."),
    "record_duplicate": ("A recorded session submitted again is detected as a duplicate and not imported twice.",
                         "Detection keys on the source identity; a re-keyed fabricated record is caught only by plausibility checks."),
    "record_implausible": ("A session record with impossible times is rejected by import validation.",
                           "Plausibility rules catch impossible records, not plausible fabricated ones."),
    "ku_import": ("A changed copy of an imported KU monthly value is rejected (row checksum, no overwrite).",
                  "KU records are monthly meter totals; the check proves consistency with the import, not meter accuracy."),
    "record_unchanged": ("An unchanged copy of a record verifies — the integrity check does not reject genuine records.",
                         "Verification proves consistency with the source only."),
}


class DemoRefused(PermissionError):
    pass


# ---------------------------------------------------------------- neutral, user-facing wording (archived runs included)
_NEUTRAL = [
    (r"B0 Isolation Forest \(Mohammed\)", "Isolation Forest Baseline"),
    (r"C2 contextual \((advisory|partially validated)\)", "Contextual Anomaly Detector (advisory)"),
    (r"Mohammed's strict 24-hour gate|Mohammed's strict gate|Mohammed's 24-hour gate", "24-Hour Trust Gate"),
    (r"Mohammed's illustrative 500 kWh aggregate limit", "the illustrative 500 kWh aggregate limit of the archived experiment"),
    (r"Mohammed's ACN CALTECH_2 external aggregate \(start of his test period\)", "Archived ACN CALTECH_2 external aggregate (start of the original test period)"),
    (r"Mohammed's clean ACN training \+ calibration hours", "the clean ACN training + calibration hours"),
    (r"Mohammed's external ACN", "the archived external ACN"),
    (r"Mohammed's freshness window", "the EVGuard freshness window"),
    (r"Mohammed measured 4\.17 % recall for bias", "The original experiment measured 4.17 % recall for bias"),
    (r"Mohammed's EVGuard", "EVGuard"),
    (r"\(Mohammed\)", ""),
    (r"Mohammed's ", "the original "),
    (r"Mohammed", "EVGuard"),
    (r"\bhis\b", "the original"),
]


def neutral(text: Any) -> Any:
    if not isinstance(text, str):
        return text
    for pat, rep in _NEUTRAL:
        text = re.sub(pat, rep, text)
    return text


def neutral_deep(obj: Any) -> Any:
    if isinstance(obj, str):
        return neutral(obj)
    if isinstance(obj, list):
        return [neutral_deep(x) for x in obj]
    if isinstance(obj, dict):
        return {k: neutral_deep(v) for k, v in obj.items()}
    return obj


def category(malicious: bool, verdict: str) -> str:
    if malicious:
        return {"QUARANTINED": PREVENTED, "ACCEPTED_FLAGGED": ADVISORY}.get(verdict, MISSED)
    if verdict == "ACCEPTED_FLAGGED":
        return FALSE_ALARM
    if verdict == "QUARANTINED":
        return FALSE_REJECT
    return VALID_DUP if verdict == "DUPLICATE" else OK


# ---------------------------------------------------------------- lab definitions
class Lab:
    def __init__(self, tenant: str):
        self.tenant = tenant
        self.code = LABS[tenant]
        self.title = LAB_TITLES[self.code]
        self.post_id = None
        if self.code == "ACN_RESEARCH":
            from app.security.detectors import _acn_split
            tr, ca, te = _acn_split()
            self.device, self.site, self.dataset, self.stream_base = "lab-logger-OTHERCOMPANY", registry.LAB_SITE, "ACN", "lab-acn"
            self.limit, self.limit_text = 500.0, "the illustrative 500 kWh aggregate limit of the archived ACN experiment"
            self.data_label = ("Archived external ACN CALTECH_2 aggregate (start of the original EVGuard test period), real public "
                               "historical timestamps; TEST data in an isolated External Research stream")
            self.time_basis = "HISTORICAL REPLAY (ACN, UTC)"
            self.rogue_device = "lab-logger-unregistered"
        elif self.code == "KU_SYNTHETIC":
            from app.security import lab_fixtures
            self.limit, basis = registry.ku_lab_rating()
            fx = lab_fixtures.ku_fixture(self.limit)
            tr, ca, te = fx["train"], fx["cal"], fx["test"]
            self.device, self.site, self.dataset = registry.KU_LAB_DEVICE, registry.KU_LAB_SITE, "KU_SYNTHETIC_TEST"
            self.stream_base = self.device
            self.limit_text = f"the virtual logger's configured limit — {basis}"
            self.data_label = fx["label"]
            self.time_basis = fx["time_basis"]
            self.rogue_device = "lab-ku-logger-02"
        elif self.code.startswith("SESSION_"):
            from app.security import config as sconfig
            from app.security import lab_fixtures
            fx = lab_fixtures.session_fixture(tenant)
            tr, ca, te = fx["train"], fx["cal"], fx["test"]
            self.post_id = fx["post_id"]
            self.device = registry.session_lab_device(tenant, self.post_id)
            self.site, self.dataset = registry.session_lab_site(tenant), registry.session_lab_dataset(tenant)
            self.stream_base = self.device
            self.limit = float(sconfig.SESSION_LAB_DEVICE_RATING_KW)
            self.limit_text = (f"the configured TEST-device rating ({self.limit:g} kW × 1 h) — the source does not provide the real "
                               "charger rating, so no real physical limit is claimed")
            self.data_label = fx["label"]
            self.time_basis = fx["time_basis"]
            self.rogue_device = registry.session_lab_device(tenant, 99)
        else:
            raise DemoRefused("Unknown lab")
        self.train, self.cal, self.test = tr, ca, te

    def step_start(self) -> int:
        """ACN: 192 clean hours first (as in v20.1). Other labs: at least 192 clean hours, then the first hour at which the device
        is charging in the normal-step hours and in at least 4 of the 6 hours used for the persistent manipulation (a
        deterministic, data-only rule — so the steps show real charging values rather than idle zeros)."""
        if self.code == "ACN_RESEARCH":
            return BOOTSTRAP_HOURS
        v = [x for _, x in self.test]
        for i in range(BOOTSTRAP_HOURS, len(self.test) - 20):
            if all(v[i + k] > 0 for k in (0, 1, 3, 4, 5)) and sum(x > 0 for x in v[i + 6:i + 12]) >= 4:
                return i
        return BOOTSTRAP_HOURS

    def forecaster(self):
        key = f"{self.tenant}:{self.code}"
        if key not in _model_cache:
            from app.team1_simulator_forecast import Team1QuantileForecaster
            recs = [{"timestamp_hour": (t + HOUR).isoformat(), "energy_kwh": max(0.0, v)} for t, v in self.train + self.cal]
            _model_cache[key] = Team1QuantileForecaster().fit(recs, issued_at=datetime(2026, 10, 28, tzinfo=UTC))
        return _model_cache[key]


def lab_info(tenant: str) -> dict[str, Any]:
    if tenant not in LABS:
        return {"available": False, "workspace": tenant, "lab": None, "reason": "No Security Test Lab for this workspace."}
    code = LABS[tenant]
    common = ["Normal signed measurement", "Exact retransmission (valid retry)", "Invalid HMAC signature (value changed after signing)",
              "Unauthorized virtual device", "Conflicting replay", "Reused sequence number", "Invalid timestamp", "Negative energy",
              "Energy above the device limit"]
    if code == "ACN_RESEARCH":
        scen = ["Normal measurement", "Exact retransmission", "Unsigned tampering", "Invalid device credentials", "Conflicting replay",
                "Stale sequence", "Delayed packet", "Negative energy", "900 kWh in one hour", "Signed plausible spike",
                "Signed plausible bias"]
        desc = ("Replays the archived external ACN experiment data (start of the original test period, real historical timestamps) "
                "through the EVGuard gateway in an isolated TEST stream.")
    elif code == "KU_SYNTHETIC":
        scen = common + ["Manipulated imported monthly energy value", "Conflicting re-import of a KU month", "Plausible spike",
                         "Small persistent manipulation", "Forecast-input integrity check"]
        desc = ("A virtual KU test logger sends SYNTHETIC signed packets (no KU logger exists) and TEST copies of imported KU monthly "
                "records are checked against their import checksums. KU meter records are only read — never modified.")
    else:
        from app.platform.workspaces import WORKSPACES
        scen = common + ["Tampered transaction energy (historical record copy)", "Duplicate session record",
                         "Implausible session record (ends before it starts)", "Plausible but suspicious energy spike",
                         "Small persistent energy manipulation", "Forecast-input contamination attempt"]
        desc = (f"Uses the {WORKSPACES[tenant]['display_name']} workspace's real charging-post identifiers ({WORKSPACES[tenant]['post_ids'][0]}–"
                f"{WORKSPACES[tenant]['post_ids'][-1]}). Signed TEST packets carry a replay-derived TEST copy of one post's recorded "
                "activity; TEST copies of historical records exercise the import-integrity checks. Historical records are never modified.")
    return {"available": True, "workspace": tenant, "lab": code, "title": LAB_TITLES[code], "description": desc, "scenarios": scen,
            "scenario_options": scenario_options(code),
            "modes": ["Run the guided sequence (all scenarios in order)", "Run one scenario on its own"],
            "label": "SECURITY TEST — isolated TEST stream; no operational or historical record is changed"}


def run(tenant: str, requested_by: Optional[str], scenario: Optional[str] = None) -> dict[str, Any]:
    """Run the guided sequence (scenario=None) or one scenario on its own (its key from ``scenario_options``)."""
    if tenant not in LABS:
        raise DemoRefused("Unknown workspace")
    if scenario is not None and scenario not in {o["key"] for o in scenario_options(LABS[tenant])}:
        raise DemoRefused(f"Unknown scenario for this workspace's lab: {scenario}")
    if not _run_lock.acquire(blocking=False):
        raise DemoRefused("A Security Test Lab run is already in progress; wait for it to finish.")
    try:
        return _run(Lab(tenant), requested_by, scenario)
    finally:
        _run_lock.release()


def _run(lab: Lab, requested_by: Optional[str], scenario: Optional[str] = None) -> dict[str, Any]:
    from app.security.service import engine as sec_engine
    eng = sec_engine()
    started = time.perf_counter()
    tenant = lab.tenant
    cred = registry.client_credentials(lab.device)
    if cred is None:
        raise RuntimeError("Security Test Lab device credentials are missing (backend startup creates them).")
    with store.session_scope() as db:
        demo = SecDemoRun(tenant=tenant, status="RUNNING", requested_by=audit.email_ref(requested_by or ""), lab=lab.code)
        db.add(demo)
        db.commit()
        run_id = demo.id
    stream = f"{lab.stream_base}-r{run_id}"
    test = lab.test
    seq = {"n": 0}
    steps: list[dict[str, Any]] = []

    def pkt(i: int, energy: Optional[float] = None, *, sequence=None, sent_at=None, message_id=None, device=None):
        t, v = test[i]
        if sequence is None:
            seq["n"] += 1
            sequence = seq["n"]
        return make_packet(device_id=device or lab.device, stream_id=stream, sequence=sequence, measurement_start=t,
                           energy_kwh=v if energy is None else energy, site_id=lab.site, source_dataset=lab.dataset,
                           sent_at=sent_at, message_id=message_id)

    def send(p, signature=None, token=None):
        sig = signature or sign_packet(p, cred["secret"])
        return eng.ingest(p, sig, token or cred["api_token"], channel="demo", is_test=True, demo_run_id=run_id, expected_tenant=tenant)

    def want(key: str) -> bool:
        return scenario is None or scenario == key

    def step(title, attack, expected, res, packet, *, original=None, explanation="", malicious=None, input_note=None, key=None):
        malicious = attack is not None if malicious is None else malicious
        verdict = res["verdict"]
        cat = category(malicious, verdict)
        steps.append({"step": len(steps) + 1, "scenario_key": key, "title": title, "attack": attack, "malicious": malicious, "expected": expected,
                      "verdict": verdict, "category": cat, "outcome": cat,
                      "reason_codes": res["reason_codes"], "advisory": [a.get("detector") for a in res.get("advisory") or []],
                      "detection_method": res["detection_method"], "severity": res["severity"], "action_taken": res["action_taken"],
                      "record_id": res["record_id"], "audit_id": res["audit_id"],
                      "could_influence_forecasts": verdict in ("ACCEPTED", "ACCEPTED_FLAGGED"),
                      "input": input_note or {"device": packet.get("device_id"), "measurement_hour": packet.get("measurement_timestamp_utc"),
                                              "energy_kwh": packet.get("energy_kwh"), "sequence": packet.get("sequence"),
                                              "time_basis": lab.time_basis},
                      "value_kwh": packet.get("energy_kwh") if isinstance(packet.get("energy_kwh"), (int, float)) else None,
                      "original_kwh": original, "explanation": explanation, "processing_ms": res.get("processing_ms")})

    try:
        b = lab.step_start()
        boot_flags = boot_rejected = 0
        for i in range(b):
            r = send(pkt(i))
            boot_flags += r["verdict"] == "ACCEPTED_FLAGGED"
            boot_rejected += r["verdict"] == "QUARANTINED"
        if lab.code == "ACN_RESEARCH":
            _acn_steps(lab, test, b, pkt, send, step, cred, seq, stream, run_id, want)
            last_i = b + 7
        else:
            last_i = _signed_steps(lab, test, b, pkt, send, step, cred, seq, stream, run_id, want)
            _record_steps(lab, steps, run_id, want)
        _annotate(steps)
        fc = _forecast_and_verify(lab, run_id, stream)
        gate = eng.gate(tenant, lab.site, stream, expected_latest=iso_time(test[last_i][0]), required_hours=24)
        mal = [s for s in steps if s["malicious"]]
        summary = {
            "run_id": run_id, "tenant": tenant, "lab": lab.code, "title": lab.title, "stream": stream, "device": lab.device,
            "post_id": lab.post_id, "data": lab.data_label,
            "time_basis": lab.time_basis, "limit": lab.limit_text,
            "bootstrap_hours": b, "bootstrap_advisory_flags": boot_flags, "bootstrap_quarantined": boot_rejected,
            "bootstrap_false_alarm_rate": boot_flags / b,
            "statistical_mode": config.statistical_mode(), "gate_mode": config.gate_mode(),
            "prevented": sum(1 for s in mal if s["category"] == PREVENTED),
            "flagged": sum(1 for s in mal if s["category"] == ADVISORY),
            "missed": [s["step"] for s in mal if s["category"] == MISSED],
            "false_alarm_steps": [s["step"] for s in steps if s["category"] == FALSE_ALARM],
            "false_alarms_total": boot_flags + sum(1 for s in steps if s["category"] == FALSE_ALARM),
            "attacks": len(mal), "detected": sum(1 for s in mal if s["category"] in (PREVENTED, ADVISORY)),
            "valid": sum(1 for s in steps if s["category"] in (OK, VALID_DUP)),
            "persistent_hours_total": next((len(s["input"].get("hours", [])) for s in steps if "hours" in (s.get("input") or {})), None),
            "persistent_hours_unflagged": next((len(s["input"]["hours"]) - s["input"]["flagged_hours"] for s in steps
                                                if "hours" in (s.get("input") or {})), None),
            "clean_step_false_alarms": [s["step"] for s in steps if s["category"] == FALSE_ALARM],
            "forecast": fc, "gate": gate, "elapsed_s": round(time.perf_counter() - started, 2),
            "scope": "GUIDED_SEQUENCE" if scenario is None else "SINGLE_SCENARIO", "scenario": scenario,
            "scenario_title": None if scenario is None else next(o["title"] for o in scenario_options(lab.code) if o["key"] == scenario),
            "note": "Controlled demonstration results for this run only — not a guaranteed future detection rate."}
        status = "COMPLETED"
    except Exception as exc:  # noqa: BLE001
        summary = {"run_id": run_id, "lab": lab.code, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        status = "FAILED"
    with store.session_scope() as db:
        d = db.get(SecDemoRun, run_id)
        d.status, d.finished_at, d.steps, d.summary = status, datetime.now(UTC), steps, summary
        db.commit()
    audit.record(tenant, "demo", "demo_run", "info" if status == "COMPLETED" else "failed", is_test=True, demo_run_id=run_id,
                 severity="INFO", detection_method="Security Test Lab", action_taken="TEST data only — isolated stream " + stream,
                 summary=(f"Security Test Lab run #{run_id} ({lab.code}): {summary.get('prevented', 0)} prevented, "
                          f"{summary.get('flagged', 0)} flagged, {len(summary.get('missed', []))} missed of {summary.get('attacks', 0)} "
                          f"manipulations" if status == "COMPLETED" else f"Security Test Lab run #{run_id} failed"))
    return demo_dict(run_id)


def _acn_steps(lab, test, b, pkt, send, step, cred, seq, stream, run_id, want=lambda k: True):
    # Prerequisites of a single scenario are sent silently (not reported as steps) so each scenario runs in its normal context.
    p1 = pkt(b)
    r1 = send(p1)
    if want("normal"):
        step("Normal measurement", None, "ACCEPTED", r1, p1, key="normal",
             explanation="Valid token, valid HMAC-SHA256 signature, fresh, in order, plausible — stored as an accepted measurement.")
    if want("retransmission"):
        step("Exact retransmission of step 1 (benign network retry)", None, "DUPLICATE (not stored again)",
             send(p1, signature=sign_packet(p1, cred["secret"])), p1, key="retransmission",
             explanation="Same message id and identical bytes: acknowledged as a duplicate; nothing is inserted twice.")
    p2 = pkt(b + 1)
    good = sign_packet(p2, cred["secret"])
    if want("hmac"):
        tampered = dict(p2, energy_kwh=round(test[b + 1][1] + 40.0, 4))
        step("Value changed in transit (unsigned tampering)", "Man-in-the-middle edits energy_kwh but cannot re-sign", "PREVENTED · INTEGRITY_FAILED",
             send(tampered, signature=good), tampered, original=test[b + 1][1], key="hmac",
             explanation="The HMAC no longer matches the canonical packet, so the value is rejected before any other check.")
    if want("credentials"):
        step("Invalid device credentials", "Attacker without the device API token", "PREVENTED · AUTH_FAILED",
             send(p2, signature=good, token="x" * 43), p2, key="credentials",
             explanation="The bearer token is compared (as a SHA-256 digest) in constant time; failure is an authentication event.")
    r2 = send(p2, signature=good)
    if want("normal"):
        step("Genuine packet for the same hour", None, "ACCEPTED", r2, p2, key="normal",
             explanation="The legitimate measurement still gets through: rejected forgeries did not consume its sequence number.")
    if want("conflict"):
        conflict = dict(p2, energy_kwh=round(test[b + 1][1] * 2 + 5, 4))
        step("Conflicting replay (same message id, different value, validly signed)", "Compromised key re-sends an altered copy",
             "PREVENTED · MESSAGE_ID_REUSE", send(conflict), conflict, original=test[b + 1][1], key="conflict",
             explanation="A message id is bound to the digest of its first packet; a different packet under the same id is a replay attack.")
    if want("sequence"):
        stale = pkt(b + 2, sequence=seq["n"], message_id=f"{stream}:replay-{run_id}")
        step("Stale (re-used) sequence number", "Old sequence number re-used with a new message id", "PREVENTED · STALE_SEQUENCE",
             send(stale), stale, key="sequence", explanation="Sequence numbers must strictly increase per device stream.")
    if want("delayed"):
        late = pkt(b + 2, sent_at=datetime.now(UTC) - timedelta(minutes=10))
        step("Delayed packet (sent 10 minutes ago)", "Captured packet released later", "PREVENTED · STALE_SENT_AT", send(late), late,
             key="delayed", explanation="Packets older than 300 s at arrival are rejected (EVGuard freshness window).")
    if want("negative"):
        neg = pkt(b + 3, energy=-12.5)
        step("Negative energy", "Physically impossible value", "PREVENTED · NEGATIVE_ENERGY", send(neg), neg, original=test[b + 3][1],
             key="negative", explanation="Deterministic sanity rule: hourly energy cannot be negative.")
    if want("over_limit"):
        big = pkt(b + 4, energy=900.0)
        step("900 kWh in one hour", "Implausible value above the declared limit", "PREVENTED · ENERGY_ABOVE_LIMIT", send(big), big,
             original=test[b + 4][1], key="over_limit", explanation=f"Above {lab.limit_text}.")
    if want("spike"):
        spike = pkt(b + 5, energy=round(test[b + 5][1] + 100.0, 4))
        step("Signed plausible spike (+100 kWh)", "Insider / compromised logger signs a manipulated but plausible value",
             "DETECTED — ADVISORY or MISSED", send(spike), spike, original=test[b + 5][1], key="spike",
             explanation=("Cryptography cannot help: the packet is authentic. Only statistics can notice it; a flag opens a review but the "
                          "value is accepted (statistical rejection is not validated)."))
    if want("persistent"):
        bias = pkt(b + 6, energy=round(test[b + 6][1] * 1.15 + 1.0, 4))
        step("Signed plausible bias (×1.15 + 1 kWh)", "Small persistent manipulation by a trusted device", "MISSED expected (known limitation)",
             send(bias), bias, original=test[b + 6][1], key="persistent",
             explanation="Small signed bias is within normal variation for one hour (archived experiment: 4.17 % recall for bias).")
    last = pkt(b + 7)
    r_last = send(last)
    if want("normal"):
        step("Normal measurement", None, "ACCEPTED", r_last, last, key="normal", explanation="Normal ingestion continues after the attacks.")


def _who(lab) -> str:
    if lab.code == "KU_SYNTHETIC":
        return "Virtual KU test logger"
    return f"Test device for charging post {lab.post_id}"


def _signed_steps(lab, test, b, pkt, send, step, cred, seq, stream, run_id, want=lambda k: True) -> int:
    """Signed-packet scenarios shared by the KU and session-workspace labs (same controls and categories everywhere).
    Prerequisites of a single scenario are sent silently (not reported as steps) so each scenario runs in its normal context."""
    rated = lab.limit
    who = _who(lab)
    p1 = pkt(b)
    r1 = send(p1)
    if want("normal"):
        step("Normal signed charging measurement", None, "VALID · ACCEPTED", r1, p1, key="normal",
             explanation=f"{who}: registered TEST device, valid token and HMAC-SHA256 signature, in order, within its limit.")
    if want("retransmission"):
        step("Exact retransmission (benign network retry)", None, "VALID · DUPLICATE (not stored again)",
             send(p1, signature=sign_packet(p1, cred["secret"])), p1, key="retransmission",
             explanation="Identical bytes under the same message id: acknowledged once.")
    p2 = pkt(b + 1)
    good = sign_packet(p2, cred["secret"])
    if want("hmac"):
        tampered = dict(p2, energy_kwh=round(test[b + 1][1] + min(15.0, rated * 0.3), 4))
        step("Invalid HMAC signature (value changed after signing)", "Someone between the device and EVision edits the kWh value",
             "PREVENTED · INTEGRITY_FAILED", send(tampered, signature=good), tampered, original=test[b + 1][1], key="hmac",
             explanation="The HMAC-SHA256 signature no longer matches the packet content, so the value is rejected before any other check.")
    if want("unknown_device"):
        rogue = make_packet(device_id=lab.rogue_device, stream_id=f"{lab.rogue_device}-r{run_id}", sequence=1, measurement_start=test[b + 1][0],
                            energy_kwh=round(min(rated * 0.5, 18.0), 4), site_id=lab.site, source_dataset=lab.dataset)
        step(f"Unauthorized virtual device ({lab.rogue_device})", "A device that is not registered for this workspace reports energy",
             "PREVENTED · UNKNOWN_DEVICE", send(rogue, signature=sign_packet(rogue, "guessed-key"), token="guessed-token"), rogue,
             key="unknown_device", explanation="Only registered devices of this workspace may report; this device id is not in the registry.")
    r2 = send(p2, signature=good)
    if want("normal"):
        step("Genuine packet for the same hour", None, "VALID · ACCEPTED", r2, p2, key="normal",
             explanation="The legitimate reading still gets through after the rejected forgeries (they did not consume its sequence number).")
    if want("conflict"):
        conflict = dict(p2, energy_kwh=round(min(rated - 1.0, test[b + 1][1] + 8.0), 4))
        step("Conflicting replay (same message id, different signed value)", "A compromised device key re-sends an altered copy of an hour",
             "PREVENTED · MESSAGE_ID_REUSE", send(conflict), conflict, original=test[b + 1][1], key="conflict",
             explanation="A message id is bound to its first packet; a different packet under the same id is a replay.")
    if want("sequence"):
        reused = pkt(b + 2, sequence=seq["n"], message_id=f"{stream}:reused-{run_id}")
        step("Reused sequence number", "An old packet number is replayed under a new message id", "PREVENTED · STALE_SEQUENCE",
             send(reused), reused, key="sequence", explanation="Sequence numbers must strictly increase per device stream.")
    if want("timestamp"):
        bad_ts = dict(pkt(b + 2, sequence=seq["n"] + 1))
        seq["n"] += 1
        bad_ts["sent_at_utc"] = bad_ts["sent_at_utc"].replace("Z", "")          # no time zone → not an RFC 3339 instant
        step("Invalid timestamp (send time without a time zone)", "Malformed or forged time information", "PREVENTED · TIMESTAMP_INVALID",
             send(bad_ts), bad_ts, key="timestamp", explanation="Every packet time must be an unambiguous instant (RFC 3339 with offset).")
    if want("negative"):
        neg = pkt(b + 3, energy=-4.0)
        step("Negative energy", "Physically impossible reading", "PREVENTED · NEGATIVE_ENERGY", send(neg), neg, original=test[b + 3][1],
             key="negative", explanation="Hourly charging energy cannot be negative.")
    if want("over_limit"):
        over = pkt(b + 4, energy=round(rated * 1.25, 4))
        step(f"Energy above the device limit ({rated * 1.25:g} kWh in one hour)", "A reading the device cannot deliver",
             "PREVENTED · ENERGY_ABOVE_LIMIT", send(over), over, original=test[b + 4][1], key="over_limit", explanation=f"Above {lab.limit_text}.")
    if want("spike"):
        peak = max(v for _, v in lab.train + lab.cal)
        spike_v = round(min(rated * 0.95, max(test[b + 5][1] * 2.5, peak * 1.1)), 4)
        spike = pkt(b + 5, energy=spike_v)
        step(f"Plausible but suspicious energy spike ({spike_v:g} kWh)", "A signed reading inflated well above normal but below the limit",
             "DETECTED — ADVISORY or MISSED", send(spike), spike, original=test[b + 5][1], key="spike",
             explanation=("Within the limit and correctly signed, so only the statistical detector can notice it. A flag opens a review; "
                          "the value is accepted because statistical rejection is not validated."))
    if want("persistent"):
        results = []
        for k in range(6):
            i = b + 6 + k
            p = pkt(i, energy=round(test[i][1] * 1.12 + 0.5, 4))
            results.append((p, send(p), test[i][1]))
        flagged = [r for _, r, _ in results if r["verdict"] in ("ACCEPTED_FLAGGED", "QUARANTINED")]
        rep = next((r for _, r, _ in results if r["verdict"] in ("ACCEPTED_FLAGGED", "QUARANTINED")), results[-1][1])
        step("Small persistent energy manipulation (6 h, +12 % + 0.5 kWh) — forecast-input contamination attempt",
             "A signed device slowly over-reports every hour to bias the forecast inputs", "MISSED expected (known limitation)", rep,
             results[0][0], original=None, malicious=True, key="persistent",
             input_note={"device": lab.device, "hours": [p["measurement_timestamp_utc"] for p, _, _ in results],
                         "sent_kwh": [p["energy_kwh"] for p, _, _ in results], "genuine_kwh": [round(o, 4) for _, _, o in results],
                         "flagged_hours": len(flagged), "time_basis": lab.time_basis},
             explanation=(f"{len(flagged)} of 6 manipulated hours raised a flag; the other {6 - len(flagged)} were accepted without one, and all 6 "
                          "were accepted (advisory mode) — so these values ARE forecast inputs. Small persistent over-reporting by an "
                          "authentic device is the hardest case: every hour looks normal on its own."))
    last = pkt(b + 12)
    r_last = send(last)
    if want("normal"):
        step("Normal measurement", None, "VALID · ACCEPTED", r_last, last, key="normal", explanation="Normal ingestion continues after the attacks.")
    return b + 12


def _record_step(lab, steps, run_id, title, attack, expected, res, *, input_note, method, malicious=True, key=None):
    rejected = res["verdict"] == "REJECTED"
    verdict = "QUARANTINED" if rejected else "ACCEPTED"
    aid = audit.record(lab.tenant, "import_validation", "record_check", "quarantined" if rejected else "passed",
                       reasons=res.get("reasons") or [], severity="HIGH" if rejected else "INFO", detection_method=method,
                       action_taken=("TEST record copy rejected — the historical record is unchanged" if rejected else "TEST record copy verified"),
                       summary=f"Security Test Lab #{run_id}: {title} — {res['explanation']}", is_test=True, demo_run_id=run_id,
                       details={"record_copy": input_note, "differences": res.get("differences")},
                       requires_review=rejected)
    cat = category(malicious, verdict)
    steps.append({"step": len(steps) + 1, "scenario_key": key, "title": title, "attack": attack, "malicious": malicious, "expected": expected,
                  "verdict": verdict, "category": cat, "outcome": cat, "reason_codes": res.get("reasons") or [], "advisory": [],
                  "detection_method": method, "severity": "HIGH" if rejected else "INFO",
                  "action_taken": "Rejected — TEST copy kept as quarantine evidence; the historical record is unchanged" if rejected
                  else "Verified", "record_id": None, "audit_id": aid, "could_influence_forecasts": False,
                  "input": {**input_note, "time_basis": "Source record (as recorded)"}, "value_kwh": input_note.get("energy_kwh"),
                  "original_kwh": input_note.get("original_energy_kwh"), "explanation": res["explanation"], "processing_ms": None})


def _record_steps(lab, steps, run_id, want=lambda k: True) -> None:
    """Import-integrity scenarios on TEST copies of real historical records (read-only checks)."""
    from app.platform import integrity
    if lab.code == "KU_SYNTHETIC":
        if not want("ku_import"):
            return
        rows = integrity.ku_month_rows("MAIN", 3)
        if not rows:
            return
        r0 = rows[0]
        manip = round((r0.energy_kwh or 0) * 1.3 + 50, 3)
        res = integrity.check_ku_month_copy(r0, manip)
        _record_step(lab, steps, run_id, f"Manipulated imported monthly energy value ({r0.month}, {r0.scope_id})",
                     "An imported KU monthly value is altered in a copy and re-submitted", "PREVENTED · IMPORT_VALUE_MISMATCH", res,
                     input_note={"record": f"KU {r0.campus} {r0.month} {r0.scope_type}:{r0.scope_id}", "energy_kwh": manip,
                                 "original_energy_kwh": r0.energy_kwh},
                     method="KU import integrity (row checksum and no-overwrite rule)", key="ku_import")
        same = integrity.check_ku_month_copy(r0, r0.energy_kwh)
        _record_step(lab, steps, run_id, f"Unchanged copy of the same KU record ({r0.month})", None, "VALID · VERIFIED", same,
                     input_note={"record": f"KU {r0.campus} {r0.month} {r0.scope_type}:{r0.scope_id}", "energy_kwh": r0.energy_kwh,
                                 "original_energy_kwh": r0.energy_kwh},
                     method="KU import integrity (row checksum)", malicious=False, key="record_unchanged")
        return
    if not any(want(k) for k, _ in SESSION_RECORD_SCENARIOS):
        return
    from app.platform.providers import provider
    pv = provider(lab.tenant)
    idx = int(np.where(pv.post == lab.post_id)[0][-50])            # a recorded session of the lab's post (deterministic)
    line = int(pv.source_line[idx])
    st = integrity.stored_session(lab.tenant, line)
    raw = integrity.archive_lines({line})[line]
    orig = {k: st[k] for k in integrity.COMPARED}
    tampered = dict(orig, energy_kwh=round(orig["energy_kwh"] * 1.5 + 5.0, 2))
    res = integrity.check_session_copy(lab.tenant, line, tampered, raw=raw)
    if want("record_tamper"):
        _record_step(lab, steps, run_id, "Tampered transaction energy (copy of a historical session record)",
                 "The energy of a recorded session is altered in a copy that claims the original source line",
                 "PREVENTED · RECORD_DOES_NOT_MATCH_SOURCE", res,
                 input_note={"source_line": line, "post_id": orig["post_id"], "start": f"{orig['start_at']:%d %b %Y %H:%M:%S}",
                             "energy_kwh": tampered["energy_kwh"], "original_energy_kwh": orig["energy_kwh"]},
                 method="Record integrity (SHA-256 of the original source line)", key="record_tamper")
    full = _full_record(lab.tenant, line)
    if want("record_duplicate"):
        dup = integrity.check_import_candidate(lab.tenant, full)
        _record_step(lab, steps, run_id, "Duplicate session record submitted for import", "A recorded session is submitted again as new",
                     "PREVENTED · DUPLICATE_SESSION_RECORD", dup,
                     input_note={"source_line": line, "post_id": full["post_id"], "start": f"{full['start_at']:%d %b %Y %H:%M:%S}", "energy_kwh": full["energy_kwh"]},
                     method="Import validation (duplicate detection)", key="record_duplicate")
    if want("record_implausible"):
        impl = dict(full, end_at=full["start_at"] - timedelta(minutes=30), user_id=f"TEST-{run_id}")
        bad = integrity.check_import_candidate(lab.tenant, impl)
        _record_step(lab, steps, run_id, "Implausible session record (ends before it starts)", "A fabricated session record with impossible times",
                     "PREVENTED · END_BEFORE_START", bad,
                     input_note={"post_id": impl["post_id"], "start": f"{impl['start_at']:%d %b %Y %H:%M:%S}", "end": f"{impl['end_at']:%d %b %Y %H:%M:%S}",
                                 "energy_kwh": impl["energy_kwh"]},
                     method="Import validation (session plausibility)", key="record_implausible")
    if want("record_tamper"):
        ok = integrity.check_session_copy(lab.tenant, line, orig, raw=raw)
        _record_step(lab, steps, run_id, "Unchanged copy of the same historical record", None, "VALID · VERIFIED", ok,
                     input_note={"source_line": line, "post_id": orig["post_id"], "energy_kwh": orig["energy_kwh"],
                                 "original_energy_kwh": orig["energy_kwh"]},
                     method="Record integrity (SHA-256 of the original source line)", malicious=False, key="record_unchanged")


def _full_record(ws: str, line: int) -> dict[str, Any]:
    from app.platform import store as pstore
    from app.platform.models import HistSession
    with pstore.history(ws) as s:
        r = s.execute(select(HistSession).where(HistSession.source_line == line)).scalar_one()
        return {c.name: getattr(r, c.name) for c in HistSession.__table__.columns}


# ---------------------------------------------------------------- forecast from accepted records only + provenance
def _series_hash(rows) -> str:
    return hashlib.sha256(json.dumps([[r.source_time.astimezone(UTC).isoformat(), round(float(r.energy_kwh), 9)] for r in rows],
                                     separators=(",", ":")).encode()).hexdigest()


def _forecast_and_verify(lab: Lab, run_id: int, stream: str) -> dict[str, Any]:
    from app.team1_simulator_forecast import ForecastReadinessError
    tenant = lab.tenant
    model = lab.forecaster()
    with store.session_scope() as db:
        rows = db.execute(select(SecAccepted).where(SecAccepted.tenant == tenant, SecAccepted.stream_id == stream)
                          .order_by(SecAccepted.source_time)).scalars().all()
        last = rows[-1].source_time.astimezone(UTC)
        window = [r for r in rows if r.source_time.astimezone(UTC) > last - 168 * HOUR]
        recs = [{"timestamp_hour": (r.source_time.astimezone(UTC) + HOUR).isoformat(), "energy_kwh": max(0.0, float(r.energy_kwh))} for r in rows]
        q = db.execute(select(SecQuarantine).where(SecQuarantine.tenant == tenant, SecQuarantine.demo_run_id == run_id)).scalars().all()
        try:
            res = model.predict(recs)
            forecasts = [{k: f[k] for k in ("horizon_hours", "target_hour_end", "p10_kwh", "p50_kwh", "p90_kwh",
                                            "interval80_lower_kwh", "interval80_upper_kwh")} for f in res["forecasts"]]
            origin, abstain = res["origin"], None
        except ForecastReadinessError as exc:
            forecasts, origin, abstain = [], recs[-1]["timestamp_hour"] if recs else None, str(exc)
        start, end = last - 167 * HOUR, last
        accepted_at = {r.source_time.astimezone(UTC): r for r in window}
        hours, t = [], start
        while t <= end:
            r = accepted_at.get(t)
            hours.append({"hour_start": t.isoformat(), "kwh": None if r is None else float(r.energy_kwh),
                          "status": "MISSING" if r is None else ("SIGNED_FLAGGED" if r.advisory_flags else "SIGNED")})
            t += HOUR
        imputed = _imputed(hours)
        excluded = []
        for x in q:
            if x.source_time is None or x.source_time.astimezone(UTC) < start:
                continue
            st = x.source_time.astimezone(UTC)
            used = accepted_at.get(st)
            excluded.append({"record_id": f"q:{x.id}", "hour_start": st.isoformat(), "quarantined_kwh": x.energy_kwh,
                             "reasons": x.reasons, "input_value_kwh": None if used is None else float(used.energy_kwh),
                             "input_record_id": None if used is None else f"a:{used.id}", "quarantined_value_used": False,
                             "note": ("hour MISSING in the inputs (never zero-filled)" if used is None else
                                      "the genuine accepted record of that hour is the input; the quarantined packet is not")})
        flagged_inputs = [{"record_id": f"a:{r.id}", "hour_start": r.source_time.astimezone(UTC).isoformat(), "kwh": float(r.energy_kwh)}
                          for r in window if r.advisory_flags]
        row = SecForecastInput(tenant=tenant, target=f"LAB-RUN-{run_id}", origin=datetime.fromisoformat(origin) if origin else end,
                               model_run_id=model.model_run_id, window_hours=168, window_start=start,
                               hours_present=len(window), hours_signed=len(window), hours_unsigned=0,
                               hours_missing=sum(1 for h in hours if h["status"] == "MISSING"),
                               hours_quarantined=len({e["hour_start"] for e in excluded}), hours_flagged=len(flagged_inputs),
                               series_sha256=_series_hash(window), accepted_record_ids=[f"a:{r.id}" for r in window],
                               quarantined_record_ids=[e["record_id"] for e in excluded])
        db.add(row)
        db.commit()
        fi_id = row.id
    ver = verify_lab(fi_id)
    return {"forecast_input_id": fi_id, "origin": origin, "forecasts": forecasts, "abstained": abstain,
            "model": "EVision production forecaster (Team1QuantileForecaster), fitted on the lab's clean training + calibration data",
            "inputs": {"hours_in_window": len(hours), "accepted_inputs": sum(1 for h in hours if h["status"] != "MISSING"),
                       "missing_hours": sum(1 for h in hours if h["status"] == "MISSING"), "imputed_hours": imputed,
                       "flagged_inputs": flagged_inputs,
                       "missing_rule": "Missing hours stay missing in storage; the forecaster forward-fills an input gap of at most 3 hours "
                                       "(its own documented rule) and abstains on longer gaps — never zero-filled.",
                       "hours": hours},
            "quarantined_excluded": excluded,
            "quarantined_values_used": sum(1 for e in excluded if e["quarantined_value_used"]),
            "verification": {k: ver[k] for k in ("status", "series_hash_matches", "recorded_sha256", "recomputed_sha256", "explanation")},
            "tamper_check": ver["tamper_check"],
            "known_contamination": ("Manipulated values that were flagged (advisory) or missed were ACCEPTED and are forecast inputs. "
                                    "A verified hash shows the forecast used exactly the stored accepted records and no quarantined one; "
                                    "it does not prove those accepted values are true.")}


def _imputed(hours: list[dict]) -> int:
    """Missing hours the forecaster forward-fills (runs of ≤ 3 after a present hour)."""
    n, run, seen = 0, 0, False
    for h in hours + [{"status": "END"}]:
        if h["status"] == "MISSING":
            run += 1
            continue
        if run and seen and run <= 3:
            n += run
        run = 0
        seen = seen or h["status"] != "END"
    return n


def verify_lab(fi_id: int) -> dict[str, Any]:
    with store.session_scope() as db:
        row = db.get(SecForecastInput, fi_id)
        ids = [int(x.split(":")[1]) for x in row.accepted_record_ids or []]
        recs = [db.get(SecAccepted, i) for i in ids]
        present = [r for r in recs if r is not None and r.tenant == row.tenant]
        recomputed = _series_hash(sorted(present, key=lambda r: r.source_time))
        ok = recomputed == row.series_sha256 and len(present) == len(ids)
        if present:
            vals = [[r.source_time.astimezone(UTC).isoformat(), round(float(r.energy_kwh), 9)] for r in sorted(present, key=lambda r: r.source_time)]
            vals[-5][1] = round(vals[-5][1] + 1.0, 9)
            fake_hash = hashlib.sha256(json.dumps(vals, separators=(",", ":")).encode()).hexdigest()
        else:
            fake_hash = None
        row.verified_at = datetime.now(UTC)
        row.verification_status = "VERIFIED" if ok else "MISMATCH"
        db.commit()
        return {"status": row.verification_status, "series_hash_matches": recomputed == row.series_sha256,
                "recorded_sha256": row.series_sha256, "recomputed_sha256": recomputed, "accepted_records_present": len(present) == len(ids),
                "explanation": ("Recomputed from the stored accepted records: identical to the fingerprint recorded with the forecast. This "
                                "proves consistency of the inputs, not that every accepted value is true."
                                if ok else "The accepted inputs changed after the forecast — investigate."),
                "tamper_check": {"simulated_change": "+1 kWh on one input hour (in memory only)",
                                 "hash_after_change": fake_hash, "detected": fake_hash is not None and fake_hash != row.series_sha256}}


def _annotate(steps: list[dict[str, Any]]) -> None:
    """The ten items every scenario shows: what is manipulated, input, expected, actual, rule, accepted / flagged / rejected,
    quarantine, could enter forecasts, what it proves, limitations."""
    for s in steps:
        proves, limits = PROOF.get(s.get("scenario_key") or "", ("", ""))
        verdict = s.get("verdict") or ""
        s["manipulated"] = s.get("attack") or "Nothing — legitimate input (control step)"
        s["actual"] = verdict
        s["rule"] = s.get("detection_method") or ""
        s["decision"] = ("REJECTED" if verdict in ("QUARANTINED", "REJECTED", "FAILED") else
                         "FLAGGED (accepted)" if verdict == "ACCEPTED_FLAGGED" else
                         "DUPLICATE (not stored again)" if verdict == "DUPLICATE" else "ACCEPTED")
        s["quarantined"] = verdict == "QUARANTINED"
        s["proves"] = proves
        s["limitations"] = limits


def _normalize_step(s: dict[str, Any]) -> dict[str, Any]:
    """Older (v20.1) runs: derive the v20.2 outcome category from the stored verdict; wording made neutral."""
    s = dict(s)
    if "category" not in s:
        mal = s.get("attack") is not None
        s["malicious"] = mal
        s["category"] = category(mal, s.get("verdict", ""))
        s["could_influence_forecasts"] = s.get("verdict") in ("ACCEPTED", "ACCEPTED_FLAGGED")
        s.setdefault("input", {"energy_kwh": s.get("value_kwh")})
    s["outcome"] = s["category"]
    if "proves" not in s:
        s.setdefault("scenario_key", None)
        _annotate([s])
    return neutral_deep(s)


def demo_dict(run_id: int) -> dict[str, Any]:
    with store.session_scope() as db:
        d = db.get(SecDemoRun, run_id)
        if d is None:
            return {}
        steps = [_normalize_step(s) for s in (d.steps or [])]
        summary = neutral_deep(dict(d.summary or {}))
        if steps and "prevented" not in summary and "error" not in summary:
            mal = [s for s in steps if s["malicious"]]
            summary.update(prevented=sum(1 for s in mal if s["category"] == PREVENTED),
                           flagged=sum(1 for s in mal if s["category"] == ADVISORY),
                           missed=[s["step"] for s in mal if s["category"] == MISSED],
                           false_alarm_steps=[s["step"] for s in steps if s["category"] == FALSE_ALARM],
                           false_alarms_total=(summary.get("bootstrap_advisory_flags") or 0) + sum(1 for s in steps if s["category"] == FALSE_ALARM),
                           attacks=len(mal), detected=sum(1 for s in mal if s["category"] in (PREVENTED, ADVISORY)))
        lab = d.lab or ("ACN_RESEARCH" if d.tenant == "OTHERCOMPANY" else "MALL_SYNTHETIC")
        summary.setdefault("lab", lab)
        summary.setdefault("time_basis", "HISTORICAL REPLAY (ACN, UTC)" if lab == "ACN_RESEARCH" else "SIMULATED (Mall scenario clock)")
        if lab == "ACN_RESEARCH":
            label = "TEST — External Research Security Test Lab: replay of the archived external ACN experiment data"
        elif lab == "MALL_SYNTHETIC":
            label = "TEST — retired v20.2 synthetic Mall lab (simulated data, legacy record)"
        else:
            label = f"TEST — {LAB_TITLES.get(lab, lab)}: isolated TEST stream; no operational or historical record is changed"
        return {"run_id": d.id, "tenant": d.tenant, "lab": lab, "status": d.status,
                "started_at": d.started_at.isoformat() if d.started_at else None,
                "finished_at": d.finished_at.isoformat() if d.finished_at else None, "steps": steps, "summary": summary,
                "label": label, "migrated_from": d.legacy_tenant}

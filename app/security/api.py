"""EVision Security Center API and EVGuard device gateway (v20.2).

Workspace isolation (requirement: a security property, not a display filter):
* The workspace is taken ONLY from the signed-in user's server-side session token (``decode_token``); no endpoint accepts
  a workspace / tenant parameter from the client.
* Every query filters ``tenant == <session workspace>``. Rows of tenant SYSTEM / UNKNOWN / LEGACY_REVIEW are shown to no
  workspace. Detail, review, verify, export and Test Lab endpoints return 404 for a record of another workspace (the same
  answer as for a record that does not exist, so ids cannot be probed).
* Security Research & Validation (archived EVGuard experiments, ACN / Norway / UrbanEV studies) belongs to External
  Research only; KU and Mall receive 403.
* No endpoint returns a password, HMAC key, device token, user token or packet signature.

Device gateway (unchanged contract): ``POST /api/v1/security/device/measurements`` (alias ``/v1/measurements``) and a batch
form for the co-located simulated meters; plain HTTP only from loopback.
"""

from __future__ import annotations

import csv
import io
import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select

from app.security import audit, config, detectors, store
from app.security import views as V
from app.security.demo import neutral, neutral_deep
from app.security.engine import AUTH_FAILURES
from app.security.models import (SecAccepted, SecAudit, SecDemoRun, SecDevice, SecForecastInput, SecQuarantine)
from app.wording import by_n, n_of

UTC = timezone.utc
LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
BATCH_MAX_BYTES = 2 * 1024 * 1024
BATCH_MAX_ITEMS = 400
PERIODS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30), "90d": timedelta(days=90)}
HOUR = timedelta(hours=1)


def _period(p: str) -> tuple[Optional[datetime], str]:
    if p == "all":
        return None, "All recorded time"
    if p not in PERIODS:
        raise HTTPException(422, "period must be 24h, 7d, 30d, 90d or all")
    return datetime.now(UTC) - PERIODS[p], {"24h": "Last 24 hours", "7d": "Last 7 days", "30d": "Last 30 days", "90d": "Last 90 days"}[p]


def _parse_time(v: Optional[str], name: str) -> Optional[datetime]:
    if not v:
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"{name} must be an ISO 8601 date or time") from None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


# ============================================================================ device gateway
def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property")
        result[key] = value
    return result


def _nonfinite(_):
    raise ValueError("Nonfinite JSON")


async def _read_json(request: Request, limit: int):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "Content-Type application/json is required")
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise HTTPException(415, "Compressed request bodies are not supported")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(413, f"Request body exceeds {limit} bytes")
    try:
        return json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_nonfinite)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise HTTPException(400, "Malformed or ambiguous JSON") from None


def _transport_ok(request: Request) -> None:
    host = request.client.host if request.client else ""
    if request.url.scheme == "https" or host in LOOPBACK or config.allow_remote_devices():
        return
    raise HTTPException(400, "Device ingestion over plain HTTP is only accepted from this computer (loopback). Use HTTPS for remote devices.")


def _device_token(request: Request) -> str:
    v = request.headers.get("authorization", "")
    return v[7:] if v.startswith("Bearer ") else ""


def _http_code(result: dict) -> int:
    if result["status"] in ("accepted", "duplicate"):
        return 200
    return 401 if AUTH_FAILURES.intersection(result["reason_codes"]) else 422


def build_device_router() -> APIRouter:
    from app.security.service import engine as sec_engine
    r = APIRouter(tags=["Security — device gateway"])

    async def single(request: Request):
        _transport_ok(request)
        env = await _read_json(request, config.MAX_BODY_BYTES)
        if type(env) is not dict or set(env) != {"packet", "signature"}:
            raise HTTPException(400, "Exactly packet and signature are required")
        try:
            result = sec_engine().ingest(env["packet"], env["signature"], _device_token(request))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(503, f"Security database unavailable ({type(exc).__name__})") from None
        return JSONResponse(result, status_code=_http_code(result), headers={"Cache-Control": "no-store"})

    r.add_api_route("/api/v1/security/device/measurements", single, methods=["POST"])
    r.add_api_route("/v1/measurements", single, methods=["POST"], include_in_schema=False)   # original EVGuard path

    @r.post("/api/v1/security/device/measurements/batch")
    async def batch(request: Request):
        _transport_ok(request)
        body = await _read_json(request, BATCH_MAX_BYTES)
        if type(body) is not dict or not set(body) <= {"items", "bootstrap"} or type(body.get("items")) is not list:
            raise HTTPException(400, "Body must be {items: [...], bootstrap?: bool}")
        items = body["items"]
        if not 1 <= len(items) <= BATCH_MAX_ITEMS:
            raise HTTPException(400, f"items must contain 1–{BATCH_MAX_ITEMS} envelopes")
        bootstrap = body.get("bootstrap") is True
        if bootstrap:
            ids = {(it.get("packet") or {}).get("device_id") if isinstance(it, dict) and isinstance(it.get("packet"), dict) else None for it in items}
            with store.session_scope() as db:
                purposes = {d.purpose for d in db.execute(select(SecDevice).where(SecDevice.device_id.in_([i for i in ids if isinstance(i, str)]))).scalars()}
            if purposes != {"production_simulated"} or None in ids:
                raise HTTPException(400, "bootstrap is only allowed for simulated production devices")
        eng = sec_engine("off" if bootstrap else None)
        results = []
        for it in items:
            if type(it) is not dict or set(it) != {"packet", "signature", "token"}:
                results.append({"status": "rejected", "verdict": "MALFORMED", "reason_codes": ["ENVELOPE_INVALID"]})
                continue
            try:
                res = eng.ingest(it["packet"], it["signature"], it["token"], channel="device_gateway")
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(503, f"Security database unavailable ({type(exc).__name__})") from None
            results.append({k: res[k] for k in ("status", "verdict", "reason_codes", "record_id", "severity")} |
                           {"advisory": [a.get("code") for a in res.get("advisory") or []]})
        c = Counter(x["verdict"] for x in results)
        return JSONResponse({"results": results, "counts": dict(c)}, headers={"Cache-Control": "no-store"})

    return r


# ============================================================================ Security Center
def build_router(decode_token: Callable[[str], dict]) -> APIRouter:
    r = APIRouter(prefix="/api/v1/security", tags=["EVision Security Center"])

    def identity(authorization: Optional[str] = Header(default=None)) -> dict:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Login required")
        ident = decode_token(authorization.removeprefix("Bearer ").strip())
        if ident.get("organization") not in V.WORKSPACES:
            raise HTTPException(403, "Unknown workspace")
        return {"tenant": ident["organization"], "email": ident["email"]}

    def sdb():
        try:
            s = store.open_session()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(503, f"Security database (evision_security) unavailable: {type(exc).__name__}. "
                                     "Run scripts/setup_databases.sh and restart EVision.") from None
        try:
            yield s
        finally:
            s.close()

    def own_event(db, t: str, event_id: int) -> SecAudit:
        a = db.get(SecAudit, event_id)
        if a is None or a.tenant != t:
            raise HTTPException(404, "Event not found")
        return a

    # ------------------------------------------------------------------ shared aggregates
    def _open_incidents(db, t: str) -> list[dict[str, Any]]:
        rows = db.execute(select(SecAudit).where(SecAudit.tenant == t, SecAudit.is_test.is_(False), SecAudit.requires_review.is_(True),
                                                 SecAudit.review_status == "OPEN")).scalars().all()
        groups: dict[str, list] = defaultdict(list)
        for a in rows:
            if V.incident_class(a) == "VIOLATION":
                groups[V.incident_key(a)].append(a)
        order = ["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
        out = []
        for k, evs in groups.items():
            evs.sort(key=lambda a: a.id)
            sev = max((a.severity for a in evs), key=lambda s: order.index(s) if s in order else 0)
            out.append({"incident_key": k, "severity": sev, "events": [a.id for a in evs], "first": evs[0], "latest_at": V.iso(evs[-1].at)})
        return out

    def _advisory_open(db, t: str) -> int:
        return int(db.execute(select(func.count(SecAudit.id)).where(SecAudit.tenant == t, SecAudit.is_test.is_(False),
                                                                    SecAudit.status == "flagged", SecAudit.review_status == "OPEN")).scalar() or 0)

    def _badge(db, t: str) -> dict[str, Any]:
        inc = _open_incidents(db, t)
        return {"count": len(inc), "open_investigations": len(inc), "advisory_open": _advisory_open(db, t),
                "rule": ("Open investigations: distinct unresolved incidents in which a measurement or packet was REJECTED (or a forecast-input "
                         "check failed), operational records only. Advisory anomalies awaiting review, informational events, resolved "
                         "incidents and Test Lab events are not counted in the badge.")}

    def _latest_fi(db, t: str):
        q = select(SecForecastInput).where(SecForecastInput.tenant == t, SecForecastInput.target.like("LAB-RUN-%"))
        return db.execute(q.order_by(SecForecastInput.id.desc()).limit(1)).scalars().first()

    # ------------------------------------------------------------------ overview
    @r.get("/badge")
    def badge(who=Depends(identity), db=Depends(sdb)):
        return _badge(db, who["tenant"])

    @r.get("/overview")
    def overview(period: str = Query("7d"), who=Depends(identity), db=Depends(sdb)):
        from app.security.service import STARTUP
        t = who["tenant"]
        since, label = _period(period)

        def count(*conds, test=False):
            q = select(func.count(SecAudit.id)).where(SecAudit.tenant == t, SecAudit.is_test.is_(test), *conds)
            if since is not None:
                q = q.where(SecAudit.at >= since)
            return int(db.execute(q).scalar() or 0)

        gw = SecAudit.channel == "device_gateway"
        meas = SecAudit.channel.in_(V.MEASUREMENT_CHANNELS)
        processed = count(gw, SecAudit.event_type.in_(("measurement_verdict", "advisory_flag")))
        accepted = count(gw, SecAudit.status.in_(("accepted", "flagged")))
        rejected = count(meas, SecAudit.status == "quarantined")
        anomalies = count(SecAudit.status == "flagged")
        duplicates = count(gw, SecAudit.status == "duplicate")
        recent_fail = db.execute(select(SecAudit).where(SecAudit.tenant == t, SecAudit.is_test.is_(False),
                                                        SecAudit.status.in_(("quarantined", "failed")))
                                 .order_by(SecAudit.id.desc()).limit(400)).scalars().all()
        authfail = [a for a in recent_fail if (since is None or a.at >= since) and V.reason_group(a.reasons or []) in ("integrity", "authentication")]
        logins = count(SecAudit.event_type == "login_failure")
        inc = _open_incidents(db, t)
        serious = [i for i in inc if i["severity"] in ("HIGH", "CRITICAL")]
        adv_open = _advisory_open(db, t)
        last = db.execute(select(SecAudit).where(SecAudit.tenant == t, SecAudit.is_test.is_(False), SecAudit.channel != "system")
                          .order_by(SecAudit.id.desc()).limit(1)).scalars().first()
        fi = _latest_fi(db, t)
        running = bool(STARTUP.get("ready"))
        code, det_label = detectors.runtime_candidate()
        # ---- plain answers
        ans = []
        ans.append({"key": "monitoring", "question": "Is security monitoring running?", "status": "ok" if running else "critical",
                    "answer": "Yes — every incoming record is checked" if running else "No — the security database is unavailable",
                    "detail": STARTUP.get("error") or f"EVGuard Security Engine, policy {config.POLICY_VERSION}"})
        ans.append({"key": "serious", "question": "Is there a serious security incident?", "status": "critical" if serious else "ok",
                    "answer": f"{n_of(len(serious), 'high-severity incident')} open" if serious else "No open high-severity incident",
                    "detail": f"{n_of(len(inc), 'open investigation')} in total"})
        if t in V.SESSION_WORKSPACES:
            ans.append({"key": "authenticated", "question": "Are measurements being authenticated?", "status": "info",
                        "answer": "Not per reading — the historical session records carry no device signatures",
                        "detail": ("Access is authenticated; the records are import-validated, stored immutably and fingerprinted (SHA-256 of "
                                   "every source line). Signed device packets are exercised only in the Security Test Lab (TEST).")})
        elif t == "KU":
            ans.append({"key": "authenticated", "question": "Are measurements being authenticated?", "status": "info",
                        "answer": "Not per reading — KU data are historical imports without device signatures",
                        "detail": "Access is authenticated; imports are validated and their provenance recorded. No KU charging logger exists yet."})
        else:
            ans.append({"key": "authenticated", "question": "Are measurements being authenticated?", "status": "info",
                        "answer": "Research uploads are session-authenticated; device signatures are exercised in the ACN Security Test Lab",
                        "detail": "No production signed-device stream belongs to External Research"})
        ans.append({"key": "rejected", "question": "How many measurements were rejected?", "status": "warn" if rejected else "ok",
                    "answer": f"{rejected:,} rejected and quarantined ({label.lower()})", "detail": "Quarantined values never reach forecasts"})
        ans.append({"key": "anomalies", "question": "How many anomalies need investigation?", "status": "warn" if adv_open else "ok",
                    "answer": f"{adv_open:,} advisory anomal{'y' if adv_open == 1 else 'ies'} awaiting review",
                    "detail": "Unusual but authentic values — flagged, not proven attacks; they were accepted"})
        ev = None
        if t in V.SESSION_WORKSPACES or t == "KU":
            from app.platform import integrity as pint
            ev = pint.latest_verification(t)
            ans.append({"key": "evidence", "question": "Is the historical evidence intact?",
                        "status": "info" if ev is None else ("ok" if ev["status"] == "VERIFIED" else "critical"),
                        "answer": ("Not verified yet — the check runs at start-up" if ev is None else
                                   (f"Yes — {ev['checked']:,} stored records match their source fingerprints" if ev["status"] == "VERIFIED"
                                    else f"No — {n_of(ev['mismatched'], 'record')} {by_n(ev['mismatched'], 'differs', 'differ')} from {by_n(ev['mismatched'], 'its', 'their')} source")),
                        "detail": (f"Last check {ev['at'][:16].replace('T', ' ')} UTC. " + (ev.get("method") or "")) if ev else ""})
        op = None
        try:
            from app.platform import integrity as pint
            op = pint.forecast_provenance(t, verify=True)
        except Exception:  # noqa: BLE001 — platform data unavailable: fall back to the Test Lab record
            op = None
        if op and op.get("available"):
            okf = op.get("verification_status") == "VERIFIED"
            ans.append({"key": "forecasts", "question": "Are forecasts protected?",
                        "status": "ok" if okf else "critical",
                        "answer": ("Yes — the latest forecast's inputs match the stored evidence and no rejected record is an input"
                                   if okf else "Forecast input mismatch — investigate in Forecast Integrity"),
                        "detail": (f"Forecast origin {op['origin'][:10]}: {op['input_periods']} input periods, SHA-256 recomputed. "
                                   "A matching fingerprint proves consistency, not that every recorded value is true."
                                   + (f" Latest Security Test Lab record (TEST): {fi.verification_status or 'not yet verified'}." if fi is not None else ""))})
        elif fi is not None:
            fs = fi.verification_status or "NOT YET VERIFIED"
            caveat = (f"; {n_of(fi.hours_flagged, 'accepted value')} {by_n(fi.hours_flagged, 'was', 'were')} flagged as unusual" if fi.hours_flagged else "") + \
                     (f"; {n_of(fi.hours_unsigned, 'input hour')} {by_n(fi.hours_unsigned, 'is', 'are')} unsigned history" if fi.hours_unsigned else "")
            ans.append({"key": "forecasts", "question": "Are forecasts protected from quarantined readings?",
                        "status": "ok" if fs == "VERIFIED" and not fi.hours_flagged else ("critical" if fs == "MISMATCH" else "warn"),
                        "answer": f"Yes — no quarantined value is used{caveat}" if fs != "MISMATCH" else "Input mismatch detected — investigate",
                        "detail": ("Security Test Lab (TEST data) — " if fi.target.startswith("LAB-RUN-") else "") +
                                  f"latest forecast inputs ({fi.target}): {fs}. A matching fingerprint proves consistency, not truthfulness."})
        else:
            ans.append({"key": "forecasts", "question": "Are forecasts protected from quarantined readings?", "status": "info",
                        "answer": "No forecast-input record yet — open Forecasting or run the Security Test Lab", "detail": ""})
        lab_run = db.execute(select(SecDemoRun).where(SecDemoRun.tenant == t, SecDemoRun.status == "COMPLETED")
                             .order_by(SecDemoRun.id.desc()).limit(1)).scalars().first()
        if lab_run is not None:
            from app.security import demo as _demo
            ls = _demo.demo_dict(lab_run.id)["summary"]
            ans.append({"key": "lab", "question": "What was prevented, flagged and missed in the latest controlled test? (TEST)",
                        "status": "warn" if ls.get("missed") else "info",
                        "answer": (f"{ls.get('prevented', 0)} prevented · {ls.get('flagged', 0)} flagged (advisory) · "
                                   f"{len(ls.get('missed') or [])} missed · {n_of(ls.get('false_alarms_total', 0), 'false alarm')}"),
                        "detail": (f"Security Test Lab run #{lab_run.id} — isolated TEST data, not operational incidents. Missed attacks "
                                   "cannot be counted on operational data; the Test Lab measures them under controlled conditions.")})
        else:
            ans.append({"key": "lab", "question": "What was prevented, flagged and missed in a controlled test? (TEST)", "status": "info",
                        "answer": "No Security Test Lab run yet in this workspace",
                        "detail": "Missed attacks cannot be counted on operational data; run the Security Test Lab to measure them."})
        if serious:
            nxt = "Open Incidents and investigate each high-severity incident first; check the affected device or charger."
        elif inc:
            nxt = "Review the open investigations in Incidents and mark them reviewed or resolved."
        elif adv_open:
            nxt = "No attack is confirmed. Review the advisory anomalies when convenient; they may be unusual but legitimate demand."
        elif ev is not None and ev["status"] != "VERIFIED":
            nxt = "Investigate the historical evidence that no longer matches its source fingerprint."
        elif op and op.get("available") and op.get("verification_status") != "VERIFIED":
            nxt = "Investigate the forecast-input mismatch in Forecast Integrity."
        else:
            nxt = "No action needed. Monitoring is running and nothing is waiting for review."
        ans.append({"key": "next", "question": "What should the operator do next?", "status": "info", "answer": nxt, "detail": ""})
        metrics = [
            {"key": "processed", "label": "Signed measurements processed", "value": processed,
             "definition": "Device-signed packets evaluated by the gateway (excluding exact retries)"},
            {"key": "accepted", "label": "Accepted measurements", "value": accepted, "definition": "Passed every check (includes flagged ones)"},
            {"key": "rejected", "label": "Rejected & quarantined", "value": rejected,
             "definition": "Records rejected by any security or validation rule and kept as evidence"},
            {"key": "anomalies", "label": "Advisory anomalies", "value": anomalies, "definition": "Accepted but statistically unusual (not proven attacks)"},
            {"key": "open", "label": "Open investigations", "value": len(inc), "definition": "Unresolved incidents with a rejected record (badge)"},
            {"key": "authfail", "label": "Authentication & integrity failures", "value": len(authfail),
             "definition": "Unknown device, wrong token, broken signature, unauthorised source"},
            {"key": "logins", "label": "Failed sign-ins", "value": logins, "definition": "Wrong email or password for this workspace"},
            {"key": "duplicates", "label": "Exact retries suppressed", "value": duplicates, "definition": "Identical retransmissions acknowledged once"},
        ]
        return {
            "workspace": t, "workspace_name": V.WORKSPACE_NAMES[t], "period": period, "period_label": label,
            "period_start": V.iso(since), "generated_at": V.iso(datetime.now(UTC)), "data_nature": V.DATA_NATURE[t],
            "data_provenance": V.DATA_PROVENANCE[t],
            "monitoring": {"status": "ACTIVE" if running else "UNAVAILABLE", "error": STARTUP.get("error"), "engine": "EVGuard Security Engine",
                           "policy_version": config.POLICY_VERSION, "statistical_mode": config.statistical_mode().upper(),
                           "statistical_detector": detectors.detector_name(code),
                           "statistical_detector_label": (det_label if t == "OTHERCOMPANY" else
                                                          f"{det_label} — applied to signed TEST packets in the Security Test Lab only"),
                           "gate_mode": config.gate_mode().upper(), "mall_signed_ingest": None,
                           "last_event_at": V.iso(last.at) if last else None},
            "answers": ans, "metrics": metrics, "badge": _badge(db, t),
            "last_event": V.event_dict(last) if last else None,
            "recent_auth_failures": [V.event_dict(a) for a in authfail[:8]],
            "open_incidents": [{"incident_key": i["incident_key"], "severity": i["severity"], "events": i["events"],
                                "latest_at": i["latest_at"], "summary": neutral(i["first"].summary), "source": V.source_label(i["first"])}
                               for i in sorted(inc, key=lambda i: i["latest_at"] or "", reverse=True)[:8]],
            "latest_forecast_input": _fi_dict(fi) if fi else None,
            "test_counts": {"events": count(test=True), "demo_runs": int(db.execute(select(func.count(SecDemoRun.id)).where(SecDemoRun.tenant == t)).scalar() or 0)}}

    # ------------------------------------------------------------------ incidents / audit trail
    def _filtered(db, t, *, scope, from_, to, event_type, source, severity, verdict, incident_class, review, channel, demo_run_id):
        q = select(SecAudit).where(SecAudit.tenant == t)
        if scope == "operational":
            q = q.where(SecAudit.is_test.is_(False))
        elif scope == "test":
            q = q.where(SecAudit.is_test.is_(True))
        elif scope != "all":
            raise HTTPException(422, "scope must be operational, test or all")
        f, to_ = _parse_time(from_, "from"), _parse_time(to, "to")
        if f:
            q = q.where(SecAudit.at >= f)
        if to_:
            q = q.where(SecAudit.at <= to_)
        if event_type:
            q = q.where(SecAudit.event_type.in_(event_type.split(",")))
        if channel:
            q = q.where(SecAudit.channel.in_(channel.split(",")))
        if source:
            q = q.where((SecAudit.device_id == source) | (SecAudit.device_id == f"mall-meter-{source}") | (SecAudit.channel == source))
        if severity:
            q = q.where(SecAudit.severity.in_(severity.upper().split(",")))
        if verdict:
            m = {"ACCEPTED": "accepted", "ACCEPTED_FLAGGED": "flagged", "FLAGGED": "flagged", "QUARANTINED": "quarantined",
                 "DUPLICATE": "duplicate", "FAILED": "failed", "PASSED": "passed", "INFO": "info"}
            q = q.where(SecAudit.status.in_([m.get(v.upper(), v.lower()) for v in verdict.split(",")]))
        if review:
            q = q.where(SecAudit.review_status.in_(review.upper().split(",")))
        if demo_run_id is not None:
            q = q.where(SecAudit.demo_run_id == demo_run_id)
        if incident_class:
            wanted = set(incident_class.upper().split(","))
            conds = []
            if "VIOLATION" in wanted:
                conds.append((SecAudit.status == "quarantined") | ((SecAudit.status == "failed") & (SecAudit.channel == "forecast_integrity")))
            if "ADVISORY" in wanted:
                conds.append(SecAudit.status == "flagged")
            if "ACCESS" in wanted:
                conds.append(SecAudit.event_type == "login_failure")
            if "INFORMATIONAL" in wanted:
                conds.append(SecAudit.status.in_(("accepted", "duplicate", "info", "passed")))
            if conds:
                c0 = conds[0]
                for c in conds[1:]:
                    c0 = c0 | c
                q = q.where(c0)
        return q

    def _events_args(scope: str = Query("operational"), from_: Optional[str] = Query(None, alias="from"), to: Optional[str] = None,
                     event_type: Optional[str] = None, source: Optional[str] = None, severity: Optional[str] = None,
                     verdict: Optional[str] = None, incident_class: Optional[str] = None, review: Optional[str] = None,
                     channel: Optional[str] = None, demo_run_id: Optional[int] = None, include_test: bool = False, status: Optional[str] = None):
        if include_test and scope == "operational":
            scope = "all"
        if status and not verdict:          # v20.1 compatibility (status=quarantined,…)
            verdict = status
        return dict(scope=scope, from_=from_, to=to, event_type=event_type, source=source, severity=severity, verdict=verdict,
                    incident_class=incident_class, review=review, channel=channel, demo_run_id=demo_run_id)

    @r.get("/events")
    def events(limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0), args=Depends(_events_args),
               who=Depends(identity), db=Depends(sdb)):
        q = _filtered(db, who["tenant"], **args)
        total = db.execute(select(func.count()).select_from(q.subquery())).scalar()
        rows = db.execute(q.order_by(SecAudit.id.desc()).offset(offset).limit(limit)).scalars().all()
        return {"total": int(total or 0), "workspace": who["tenant"], "events": [V.event_dict(a) for a in rows]}

    @r.get("/incidents")
    def incidents(status: str = Query("open"), who=Depends(identity), db=Depends(sdb)):
        """Grouped incidents (VIOLATION class). status = open | resolved | all."""
        t = who["tenant"]
        q = select(SecAudit).where(SecAudit.tenant == t, SecAudit.is_test.is_(False),
                                   (SecAudit.status == "quarantined") | ((SecAudit.status == "failed") & (SecAudit.channel == "forecast_integrity")))
        if status == "open":
            q = q.where(SecAudit.review_status == "OPEN")
        elif status == "resolved":
            q = q.where(SecAudit.review_status.in_(("REVIEWED", "RESOLVED")))
        rows = db.execute(q.order_by(SecAudit.id.desc()).limit(2000)).scalars().all()
        groups: dict[str, list] = defaultdict(list)
        for a in rows:
            groups[V.incident_key(a)].append(a)
        order = ["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
        out = []
        for k, evs in groups.items():
            evs.sort(key=lambda a: a.id)
            head = evs[0]
            out.append({"incident_key": k, "severity": max((a.severity for a in evs), key=lambda s: order.index(s) if s in order else 0),
                        "source": V.source_label(head), "reasons": sorted({x for a in evs for x in (a.reasons or [])}),
                        "reason_label": V.GROUP_LABELS.get(V.reason_group(head.reasons or []), ""),
                        "first_recorded_at": V.iso(head.at), "measurement_time": V.iso(head.source_time), "time_basis": V.time_basis(head),
                        "investigation": V.investigation(evs[-1]), "summary": neutral(head.summary),
                        "events": [V.event_dict(a) for a in evs]})
        out.sort(key=lambda i: i["first_recorded_at"] or "", reverse=True)
        return {"workspace": t, "status": status, "total": len(out), "incidents": out[:300], "badge": _badge(db, t)}

    @r.get("/events/{event_id}")
    def event_detail(event_id: int, who=Depends(identity), db=Depends(sdb)):
        a = own_event(db, who["tenant"], event_id)
        out = V.event_dict(a, brief=False)
        reasons = list(a.reasons or [])
        out["checks"] = V.checks_for(reasons, a.severity)
        auth_fail = bool({"UNKNOWN_DEVICE", "DEVICE_REVOKED", "AUTH_FAILED"} & set(reasons))
        integ = "INTEGRITY_FAILED" in reasons
        valid_fail = bool(set(reasons) - AUTH_FAILURES - {"ANOMALY", "DETECTOR_UNAVAILABLE"} - {x for x in reasons if x.startswith("DUPLICATE_")})
        out["pipeline"] = None
        if a.channel in ("device_gateway", "demo") and a.event_type in ("measurement_verdict", "advisory_flag", "duplicate"):
            out["pipeline"] = [
                {"stage": "Device identity & token", "result": "FAILED" if auth_fail else "PASSED"},
                {"stage": "Packet integrity (HMAC-SHA256)", "result": "FAILED" if integ else ("NOT REACHED" if {"UNKNOWN_DEVICE", "DEVICE_REVOKED"} & set(reasons) else "PASSED")},
                {"stage": "Validation (schema, replay, time, physical limits)", "result": "NOT REACHED" if (auth_fail or integ) else ("FAILED" if valid_fail else "PASSED")},
                {"stage": "Statistical anomaly detector (advisory)", "result": ("FLAGGED" if a.status == "flagged" else "FLAGGED (enforce)" if "ANOMALY" in reasons
                                                                              else "NOT REACHED" if (auth_fail or integ or valid_fail) else "NOT FLAGGED")},
                {"stage": "Verdict", "result": V.verdict_of(a.status)},
                {"stage": "Action", "result": neutral(a.action_taken)}]
        rec_out, packet, adv = None, {}, []
        if a.record_id and a.record_id.startswith("a:"):
            rec = db.get(SecAccepted, int(a.record_id[2:]))
            if rec is not None and rec.tenant == a.tenant:
                packet = json.loads(rec.packet_json)
                adv = rec.advisory_flags or []
                rec_out = {"kind": "accepted", "id": a.record_id, "received_at": V.iso(rec.received_at), "review_status": None, "review_note": None}
        elif a.record_id and a.record_id.startswith("q:"):
            rec = db.get(SecQuarantine, int(a.record_id[2:]))
            if rec is not None and rec.tenant == a.tenant:
                packet = json.loads(rec.packet_json)
                rec_out = {"kind": "quarantine", "id": a.record_id, "received_at": V.iso(rec.received_at),
                           "review_status": rec.review_status, "review_note": rec.review_note}
        adv = adv or ((a.details or {}).get("advisory") or [])
        out["record"] = rec_out
        out["packet_fields"] = [{"name": k, "value": v if isinstance(v, str) else json.dumps(v)} for k, v in sorted(packet.items())]
        out["advisory_items"] = [{"code": x.get("code"), "detector": neutral(x.get("detector")), "score": x.get("score"),
                                  "threshold": x.get("threshold")} for x in adv if isinstance(x, dict)]
        out["policy_version"] = (a.details or {}).get("policy_version")
        out["statistical_mode"] = (a.details or {}).get("statistical_mode")
        out["attribution"] = (a.details or {}).get("attribution")
        related = []
        if a.device_id and a.source_time is not None:
            related = db.execute(select(SecAudit).where(SecAudit.tenant == a.tenant, SecAudit.device_id == a.device_id,
                                                        SecAudit.source_time == a.source_time, SecAudit.id != a.id)
                                 .order_by(SecAudit.id)).scalars().all()
        out["related_events"] = [V.event_dict(x) for x in related]
        out["relationship"] = ("Linked records describe the SAME reading at different layers (for example the gateway rejection and the "
                               "Mall-ingest exclusion that followed). They are one incident, not separate attacks.") if related else None
        return out

    @r.patch("/events/{event_id}/review")
    def review(event_id: int, body: dict = Body(...), who=Depends(identity), db=Depends(sdb)):
        st = str(body.get("status", "")).upper()
        if st not in ("OPEN", "REVIEWED", "RESOLVED"):
            raise HTTPException(422, "status must be OPEN, REVIEWED or RESOLVED")
        note = str(body.get("note") or "")[:500]
        a = own_event(db, who["tenant"], event_id)
        if not a.requires_review:
            raise HTTPException(422, "This event does not require review")
        if a.is_test:
            raise HTTPException(422, "Test Lab events are not part of the review queue")
        linked = [a]
        if a.device_id and a.source_time is not None:
            linked += db.execute(select(SecAudit).where(SecAudit.tenant == a.tenant, SecAudit.device_id == a.device_id,
                                                        SecAudit.source_time == a.source_time, SecAudit.id != a.id,
                                                        SecAudit.requires_review.is_(True), SecAudit.is_test.is_(False))).scalars().all()
        for x in linked:
            x.review_status = st
            if x.record_id and x.record_id.startswith("q:"):
                q = db.get(SecQuarantine, int(x.record_id[2:]))
                if q is not None and q.tenant == x.tenant:
                    q.review_status, q.review_note, q.reviewed_by, q.reviewed_at = st, note or None, audit.email_ref(who["email"]), datetime.now(UTC)
        db.commit()
        audit.record(who["tenant"], "review", "review_update", "info",
                     summary=f"Incident {V.incident_key(a)} marked {st} ({n_of(len(linked), 'linked record')})" + (f": {note}" if note else ""),
                     details={"event_ids": [x.id for x in linked], "by": audit.email_ref(who["email"])})
        return {**V.event_dict(a), "linked_updated": [x.id for x in linked]}

    @r.get("/audit/export")
    def export(format: str = Query("csv"), limit: int = Query(5000, ge=1, le=20000), args=Depends(_events_args),
               who=Depends(identity), db=Depends(sdb)):
        if format not in ("csv", "json"):
            raise HTTPException(422, "format must be csv or json")
        t = who["tenant"]
        q = _filtered(db, t, **args)
        rows = V.export_rows([V.event_dict(a) for a in db.execute(q.order_by(SecAudit.id.desc()).limit(limit)).scalars().all()])
        audit.record(t, "review", "audit_export", "info", summary=f"Security Audit Trail exported ({len(rows)} records, {format.upper()})",
                     details={"by": audit.email_ref(who["email"]), "filters": {k: v for k, v in args.items() if v}})
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%MZ")
        name = f"evision-security-audit-{t.lower()}-{stamp}.{format}"
        headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
        if format == "json":
            return Response(json.dumps({"workspace": t, "generated_at": V.iso(datetime.now(UTC)), "redaction":
                                        "No packet bodies, message ids, tokens, keys or signatures; emails appear only as SHA-256 prefixes.",
                                        "records": rows}, indent=1), media_type="application/json", headers=headers)
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(V.EXPORT_FIELDS))
        w.writeheader()
        w.writerows(rows)
        return Response(buf.getvalue(), media_type="text/csv", headers=headers)

    # ------------------------------------------------------------------ quarantine
    @r.get("/quarantine")
    def quarantine(scope: str = Query("operational"), include_test: bool = False, limit: int = Query(300, ge=1, le=2000),
                   who=Depends(identity), db=Depends(sdb)):
        t = who["tenant"]
        if include_test and scope == "operational":
            scope = "all"
        q = select(SecAudit).where(SecAudit.tenant == t, SecAudit.status == "quarantined")
        if scope == "operational":
            q = q.where(SecAudit.is_test.is_(False))
        elif scope == "test":
            q = q.where(SecAudit.is_test.is_(True))
        rows = db.execute(q.order_by(SecAudit.id.desc()).limit(limit)).scalars().all()
        groups: dict[str, list] = defaultdict(list)
        for a in rows:
            groups[V.incident_key(a)].append(a)
        items = []
        for k, evs in groups.items():
            evs.sort(key=lambda a: a.id)
            head = evs[0]
            reasons = sorted({x for a in evs for x in (a.reasons or [])})
            items.append({"incident_key": k, "source": V.source_label(head), "device_id": head.device_id,
                          "reasons": reasons, "checks": V.checks_for(reasons, head.severity),
                          "recorded_at": V.iso(head.at), "measurement_time": V.iso(head.source_time), "time_basis": V.time_basis(head),
                          "energy_kwh": head.energy_kwh, "severity": head.severity, "action_taken": neutral(head.action_taken),
                          "investigation": V.investigation(evs[-1]), "is_test": head.is_test, "demo_run_id": head.demo_run_id,
                          "layers": [{"event_id": a.id, "channel": a.channel, "channel_label": V.CHANNEL_LABELS.get(a.channel, a.channel),
                                      "reasons": a.reasons or [], "record_id": a.record_id, "recorded_at": V.iso(a.at)} for a in evs]})
        items.sort(key=lambda i: i["recorded_at"] or "", reverse=True)
        return {"workspace": t, "scope": scope, "total": len(items), "items": items,
                "note": ("Quarantined values are kept as evidence and are never used for forecasting, planning, revenue or CO₂e. They are "
                         "not released back into the data: a device must resend a reading with a new sequence number, which passes "
                         "through every check again."),
                "release_policy": "NO_RELEASE"}

    # ------------------------------------------------------------------ analytics
    def _bins(since: datetime, until: datetime, hourly: bool):
        step = HOUR if hourly else timedelta(days=1)
        start = since.replace(minute=0, second=0, microsecond=0) if hourly else since.replace(hour=0, minute=0, second=0, microsecond=0)
        out, t = [], start
        while t <= until:
            out.append(t)
            t += step
        return out, step

    @r.get("/analytics/incidents")
    def analytics_incidents(period: str = Query("7d"), scope: str = Query("operational"), who=Depends(identity), db=Depends(sdb)):
        t = who["tenant"]
        since, label = _period(period if period != "all" else "90d")
        now = datetime.now(UTC)
        q = select(SecAudit).where(SecAudit.tenant == t, SecAudit.at >= since,
                                   SecAudit.status.in_(("quarantined", "flagged", "failed")) | (SecAudit.event_type == "login_failure"))
        q = q.where(SecAudit.is_test.is_(scope == "test")) if scope in ("operational", "test") else q
        rows = db.execute(q).scalars().all()
        hourly = period == "24h"
        bins, step = _bins(since, now, hourly)
        groups = ("integrity", "authentication", "replay", "timestamp", "physical", "schema", "ingest", "advisory", "access", "other")
        series = {g: [0] * len(bins) for g in groups}
        sev = Counter()
        codes = Counter()
        for a in rows:
            g = "advisory" if a.status == "flagged" else ("access" if a.event_type == "login_failure" else V.reason_group(a.reasons or []))
            g = g if g in series else "other"
            i = min(len(bins) - 1, max(0, int((a.at - bins[0]) / step)))
            series[g][i] += 1
            sev[a.severity] += 1
            for c in a.reasons or []:
                codes[c] += 1
        return {"workspace": t, "period": period, "period_label": label, "bin": "hour" if hourly else "day", "scope": scope,
                "bins": [V.iso(b) for b in bins],
                "series": [{"key": g, "label": V.GROUP_LABELS[g], "counts": series[g], "total": sum(series[g])} for g in groups],
                "severity": [{"severity": s, "count": sev.get(s, 0)} for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")],
                "reason_codes": [{"code": c, "count": n, "explanation": V.EXPLAIN.get(c.split(":")[0], c)} for c, n in codes.most_common(15)],
                "open_investigations": len(_open_incidents(db, t)), "advisory_open": _advisory_open(db, t), "total": len(rows),
                "note": "Security incidents only — routine accepted readings are shown under Charging Data Security Activity."}

    @r.get("/analytics/activity")
    def analytics_activity(period: str = Query("7d"), scope: str = Query("operational"), who=Depends(identity), db=Depends(sdb)):
        t = who["tenant"]
        since, label = _period(period if period != "all" else "90d")
        now = datetime.now(UTC)
        hourly = period == "24h"
        bins, step = _bins(since, now, hourly)
        q = select(SecAudit.at, SecAudit.status, SecAudit.device_id).where(
            SecAudit.tenant == t, SecAudit.at >= since, SecAudit.channel.in_(("device_gateway", "demo")),
            SecAudit.event_type.in_(("measurement_verdict", "advisory_flag", "duplicate")))
        q = q.where(SecAudit.is_test.is_(scope == "test")) if scope in ("operational", "test") else q
        keys = ("accepted", "flagged", "quarantined", "duplicate")
        series = {k: [0] * len(bins) for k in keys}
        per_dev: dict[str, Counter] = defaultdict(Counter)
        last_seen: dict[str, datetime] = {}
        n = 0
        for at, st, dev in db.execute(q).all():
            i = min(len(bins) - 1, max(0, int((at - bins[0]) / step)))
            if st in series:
                series[st][i] += 1
            per_dev[dev or "?"][st] += 1
            last_seen[dev or "?"] = max(last_seen.get(dev or "?", at), at)
            n += 1
        hours = max(1.0, (now - since).total_seconds() / 3600)
        per_bin = [sum(series[k][i] for k in keys) for i in range(len(bins))]
        mall = None
        return {"workspace": t, "period": period, "period_label": label, "bin": "hour" if hourly else "day", "scope": scope,
                "bins": [V.iso(b) for b in bins],
                "series": [{"key": k, "label": {"accepted": "Accepted", "flagged": "Accepted · flagged", "quarantined": "Rejected",
                                                "duplicate": "Exact retries"}[k], "counts": series[k], "total": sum(series[k])} for k in keys],
                "processed_total": n, "per_hour_average": round(n / hours, 2), "per_bin_peak": max(per_bin) if per_bin else 0,
                "devices": [{"device_id": d, "source": V.device_label(d) if d else d,
                             "accepted": c.get("accepted", 0) + c.get("flagged", 0), "flagged": c.get("flagged", 0),
                             "rejected": c.get("quarantined", 0), "duplicates": c.get("duplicate", 0), "last_seen": V.iso(last_seen.get(d))}
                            for d, c in sorted(per_dev.items())],
                "mall_readings": mall,
                "available": n > 0,
                "note": (("Security Test Lab activity (TEST data) of this workspace." if scope == "test" else
                          {"KU": "KU has no device-signed stream, so there is no signing activity to show; access and validation events appear under Security Incidents.",
                           "OTHERCOMPANY": "External Research has no production signed stream; switch the scope to Test Lab to see the ACN Security Test Lab activity."}
                          .get(t, "These historical session records were not sent by signing chargers, so there is no operational signing activity; "
                                  "import-validation and access events appear under Security Incidents. Switch to Test Lab to see signed TEST packets.")))}

    # ------------------------------------------------------------------ raw logs (advanced)
    @r.get("/logs")
    def logs(limit: int = Query(300, ge=1, le=2000), channel: Optional[str] = None, scope: str = Query("all"),
             who=Depends(identity), db=Depends(sdb)):
        q = select(SecAudit).where(SecAudit.tenant == who["tenant"])
        if scope == "operational":
            q = q.where(SecAudit.is_test.is_(False))
        elif scope == "test":
            q = q.where(SecAudit.is_test.is_(True))
        if channel:
            q = q.where(SecAudit.channel.in_(channel.split(",")))
        rows = db.execute(q.order_by(SecAudit.id.desc()).limit(limit)).scalars().all()
        return {"lines": [{"id": a.id, "at": V.iso(a.at), "channel": a.channel, "event_type": a.event_type, "status": a.status,
                           "severity": a.severity, "summary": neutral(a.summary), "is_test": a.is_test,
                           "text": f"{V.iso(a.at)} [{a.channel}] {a.severity} {a.event_type}/{a.status} {','.join(a.reasons or [])}: {neutral(a.summary) or ''}"
                                   + (" (TEST)" if a.is_test else "")} for a in rows],
                "note": "Raw Security Audit Trail (evision_security.sec_audit) for this workspace. Passwords, keys, tokens and signatures are never logged."}

    # ------------------------------------------------------------------ devices / gate
    @r.get("/devices")
    def devices(who=Depends(identity), db=Depends(sdb)):
        rows = db.execute(select(SecDevice).where(SecDevice.tenant == who["tenant"]).order_by(SecDevice.device_id)).scalars().all()
        out = []
        for d in rows:
            last = db.execute(select(func.max(SecAccepted.received_at), func.count(SecAccepted.id)).where(
                SecAccepted.tenant == d.tenant, SecAccepted.device_id == d.device_id, SecAccepted.is_test.is_(d.purpose != "production_simulated"))).one()
            out.append({"device_id": d.device_id, "site_id": d.site_id, "source_dataset": d.source_dataset, "stream_base": d.stream_base,
                        "stream_policy": d.stream_policy, "data_origin": d.data_origin, "clock_policy": d.clock_policy,
                        "max_energy_kwh": d.max_energy_kwh, "max_energy_basis": neutral(d.max_energy_basis),
                        "purpose": d.purpose, "role": {"production_simulated": "Simulated production meter", "security_lab": "Security Test Lab (TEST)",
                                                       "security_lab_retired": "Retired"}.get(d.purpose, d.purpose),
                        "revoked": d.revoked, "note": neutral(d.note), "last_accepted_at": V.iso(last[0]), "accepted_records": int(last[1] or 0),
                        "credentials": "Stored on the backend only; never sent to the app."})
        return {"workspace": who["tenant"], "devices": out}

    def _gates(t: str, db) -> dict[str, Any]:
        from app.security.service import engine as sec_engine
        expl = ("24-Hour Trust Gate: ALLOW only when the latest 24 hours are all accepted and contiguous. It is shown for information "
                "and never blocks forecasts (it allowed only 48.22 % of clean forecast origins in the original experiment).")
        return {"available": False, "mode": config.gate_mode().upper(), "explanation": expl,
                "reason": ("No production device-signed stream exists in this workspace (" +
                           {"KU": "KU monthly meter imports", "OTHERCOMPANY": "research files"}.get(t, "historical session records") +
                           "), so the gate does not apply to operational data. The Security Test Lab evaluates it for every run.")}

    @r.get("/gate")
    def gate(who=Depends(identity), db=Depends(sdb)):
        return _gates(who["tenant"], db)

    # ------------------------------------------------------------------ research (External Research only)
    @r.get("/research")
    def research(who=Depends(identity), db=Depends(sdb)):
        """Same interface in every workspace; only evidence authorized for the workspace. External Research: the original
        experiments and studies. Every other workspace: its OWN validation (Test Lab runs, evidence verification) — never ACN."""
        t = who["tenant"]
        if t == "OTHERCOMPANY":
            out = V.research_payload()
            out["validation"] = _validation(db, t)
            return out
        return {"label": f"Security Research & Validation — {V.WORKSPACE_NAMES[t]} (this workspace only)", "workspace": t,
                "glossary": V.GLOSSARY_GENERIC,
                "validation": _validation(db, t)}

    def _validation(db, t: str) -> dict[str, Any]:
        from app.security import demo as _demo
        runs = db.execute(select(SecDemoRun).where(SecDemoRun.tenant == t, SecDemoRun.status == "COMPLETED")
                          .order_by(SecDemoRun.id.desc()).limit(10)).scalars().all()
        rows = []
        for d in runs:
            sm = _demo.demo_dict(d.id)["summary"]
            rows.append({"run_id": d.id, "lab": d.lab, "finished_at": V.iso(d.finished_at), "attacks": sm.get("attacks"),
                         "prevented": sm.get("prevented"), "flagged": sm.get("flagged"), "missed": sm.get("missed") or [],
                         "false_alarms": sm.get("false_alarms_total"), "valid": sm.get("valid"),
                         "forecast_verification": ((sm.get("forecast") or {}).get("verification") or {}).get("status"),
                         "migrated_from": d.legacy_tenant})
        ev = None
        if t != "OTHERCOMPANY":
            from app.platform import integrity as pint
            ev = pint.latest_verification(t)
        code, label = detectors.runtime_candidate()
        reproducible = len({(r["prevented"], r["flagged"], tuple(r["missed"]), r["false_alarms"]) for r in rows if r["lab"] == (rows[0]["lab"] if rows else None)}) <= 1
        return {"workspace": t, "lab_runs": rows,
                "reproducible": (reproducible if len(rows) >= 2 else None),
                "evidence_verification": ev,
                "detector_provenance": (f"Statistical detector used in this workspace's Test Lab: {detectors.detector_name(code)} ({label}). "
                                        "Its method was developed in External Research studies; its thresholds here are fitted only on this "
                                        "workspace's own TEST fixture (training and calibration days), never on external research results."
                                        if t != "OTHERCOMPANY" else f"Runtime advisory detector: {detectors.detector_name(code)} ({label})."),
                "statement": ("Results of controlled tests in this workspace only. They show how the protections behave on this workspace's "
                              "TEST data; they are not operational incidents and not a guaranteed detection rate."
                              if rows else "No organization-specific validation has been run yet in this workspace. Run the Security Test Lab."),
                "external_research_note": (None if t == "OTHERCOMPANY" else
                                           "External research results (research experiments and detector studies) belong to the External Research "
                                           "workspace and are not shown here as this site's performance.")}

    # ------------------------------------------------------------------ forecast integrity
    @r.get("/forecast-integrity")
    def forecast_integrity(who=Depends(identity), db=Depends(sdb)):
        t = who["tenant"]
        layers_common = [
            {"key": "packet", "label": "Cryptographic packet integrity", "meaning": "The packet was not changed after the device signed it (HMAC-SHA256)."},
            {"key": "identity", "label": "Authorized device identity", "meaning": "Only registered meters with a valid token can submit readings."},
            {"key": "physical", "label": "Physical measurement validity", "meaning": "Value is non-negative and within what the charger can deliver."},
            {"key": "statistical", "label": "Statistical anomaly detection", "meaning": "Unusual values are flagged for review (advisory) — they are still used."},
            {"key": "provenance", "label": "Forecast-input provenance", "meaning": "The fingerprint proves the forecast used exactly the stored accepted inputs and no quarantined value."},
            {"key": "accuracy", "label": "Forecast accuracy", "meaning": "Not established here — see Live and Insights (forecast vs actual)."}]
        labs = db.execute(select(SecForecastInput).where(SecForecastInput.tenant == t, SecForecastInput.target.like("LAB-RUN-%"))
                          .order_by(SecForecastInput.id.desc()).limit(10)).scalars().all()
        lab_rows = [_fi_row(x) for x in labs]
        try:
            from app.platform import integrity as pint
            op = pint.forecast_provenance(t, verify=True)
            ev = pint.latest_verification(t) if t != "OTHERCOMPANY" else None
        except Exception as exc:  # noqa: BLE001
            op, ev = {"available": False, "reason": f"Platform data unavailable ({type(exc).__name__})"}, None
        kind = V.WS_KIND.get(t, "SESSIONS")
        unsigned = {"SESSIONS": "historical session records", "MONTHLY_METER": "KU monthly meter imports", "RESEARCH": "research files"}[kind]
        layers = [dict(l) for l in layers_common]
        layers[0]["meaning"] = ("Signed packets: the packet was not changed after the device signed it (HMAC-SHA256). Historical records: "
                                "each stored record still matches the SHA-256 of its original source line.")
        layers[1]["meaning"] = "Only authorized sources (registered devices, the workspace's own authenticated import) can add data."
        layers[2]["meaning"] = "Values are non-negative, possible, well-formed (import validation and sanity rules)."
        layers[5]["meaning"] = "Not established here — see Forecasting (forecast versus actual, rolling-origin backtest)."
        okv = op.get("verification_status") == "VERIFIED" if op.get("available") else None
        status_of = {
            "packet": (("ok" if ev and ev["status"] == "VERIFIED" else ("critical" if ev else "info")),
                       (f"Operational data are {unsigned} — not device-signed. " +
                        (f"Source fingerprints: {ev['checked']:,} of {ev['stored']:,} records match ({ev['at'][:10]})." if ev else
                         ("Read-only research inputs." if kind == "RESEARCH" else "Not verified yet."))) +
                       " Signed packets are exercised in the Security Test Lab (TEST)."),
            "identity": ("ok", "Data enter only through this workspace's authenticated import; no other workspace can write them."),
            "physical": ("ok" if kind != "RESEARCH" else "info",
                         {"SESSIONS": "Import validation accepted every stored session (none rejected); zero-energy sessions are flagged and kept as recorded.",
                          "MONTHLY_METER": "Imported monthly values passed KU import validation; incomplete months are excluded.",
                          "RESEARCH": "Research files are used as published."}[kind]),
            "statistical": ("info", "Statistical anomaly detection applies to signed packets (Test Lab); historical imports are not re-scored."),
            "provenance": (("ok" if okv else "critical") if okv is not None else "info",
                           (op.get("explanation") if op.get("available") else op.get("reason", "No forecast yet"))),
            "accuracy": ("info", "Forecast accuracy is a separate question — see Forecasting (backtest and forecast versus actual).")}
        for l in layers:
            l["status"], l["detail"] = status_of[l["key"]]
        return {"workspace": t, "available": bool(op.get("available") or lab_rows), "kind": "OPERATIONAL_HISTORY",
                "origin": op.get("origin"), "targets": op.get("targets"), "time_basis": ("Source local time (as recorded)" if kind == "SESSIONS"
                                                                                         else "Month boundaries" if kind == "MONTHLY_METER" else "UTC"),
                "rows": lab_rows, "layers": layers, "signed_share": None, "operational": op,
                "statement": ("A verified fingerprint establishes that the forecast used exactly the stored evidence and that no rejected record "
                              "was an input. It does not prove the underlying measurements are truthful. Rows below are Security Test Lab "
                              "records (TEST)."),
                "reason": None if (op.get("available") or lab_rows) else op.get("reason")}

    @r.post("/forecast-integrity/verify")
    def forecast_integrity_verify(who=Depends(identity)):
        t = who["tenant"]
        from app.platform import integrity as pint
        try:
            op = pint.forecast_provenance(t, verify=True)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(503, f"Platform data unavailable ({type(exc).__name__})") from None
        if not op.get("available"):
            raise HTTPException(404, op.get("reason") or "No forecast")
        okv = op["verification_status"] == "VERIFIED"
        audit.record(t, "forecast_integrity", "forecast_input_verified", "passed" if okv else "failed",
                     severity="INFO" if okv else "HIGH", requires_review=not okv,
                     detection_method="Forecast Integrity (SHA-256 recomputation from stored evidence)",
                     action_taken="Verification requested from the Security Center",
                     summary=f"Operational forecast inputs (origin {op['origin'][:10]}): {op['verification_status']}")
        return op

    @r.get("/forecast-inputs")
    def forecast_inputs(limit: int = Query(30, ge=1, le=500), target: Optional[str] = None, who=Depends(identity), db=Depends(sdb)):
        q = select(SecForecastInput).where(SecForecastInput.tenant == who["tenant"])
        if target:
            q = q.where(SecForecastInput.target == target)
        rows = db.execute(q.order_by(SecForecastInput.id.desc()).limit(limit)).scalars().all()
        return {"items": [_fi_dict(x) for x in rows], "note": None}

    @r.get("/forecast-inputs/{fi_id}")
    def forecast_input_detail(fi_id: int, who=Depends(identity), db=Depends(sdb)):
        row = db.get(SecForecastInput, fi_id)
        if row is None or row.tenant != who["tenant"]:
            raise HTTPException(404, "Forecast input record not found")
        hours = []
        if not row.target.startswith("LAB-RUN-"):
            from app.mall import store as mstore
            from app.security import provenance
            with mstore.session_scope() as m:
                hours = provenance.manifest(m, db, row.target, row.origin)["hours"]
        else:
            run_id = int(row.target.split("-")[-1])
            d = db.get(SecDemoRun, run_id)
            hours = (((d.summary or {}).get("forecast") or {}).get("inputs") or {}).get("hours") or [] if d and d.tenant == row.tenant else []
            hours = [{"hour_end": h.get("hour_start"), "kwh": h.get("kwh"), "status": h.get("status")} for h in hours]
        return {**_fi_row(row, hours=hours), "hours": _mark_imputed(hours)}

    @r.post("/forecast-inputs/{fi_id}/verify")
    def verify_fi(fi_id: int, who=Depends(identity), db=Depends(sdb)):
        row = db.get(SecForecastInput, fi_id)
        if row is None or row.tenant != who["tenant"]:
            raise HTTPException(404, "Forecast input record not found")
        if row.target.startswith("LAB-RUN-"):
            from app.security import demo
            res = demo.verify_lab(fi_id)
            db.refresh(row)
        else:
            from app.mall import store as mstore
            from app.security import provenance
            with mstore.session_scope() as m:
                res = provenance.verify(m, db, row)
            row.verified_at, row.verification_status = datetime.now(UTC), res["status"]
            db.commit()
        res = dict(res)
        res.pop("hours", None)
        res["explanation"] = (res.get("explanation") or "") + " (A matching fingerprint proves consistency, not that every accepted value is true.)"
        audit.record(who["tenant"], "forecast_integrity", "forecast_input_verified", "passed" if res["status"] == "VERIFIED" else "failed",
                     severity="INFO" if res["status"] == "VERIFIED" else "HIGH", requires_review=res["status"] != "VERIFIED",
                     detection_method="Forecast Integrity (SHA-256 recomputation)", record_id=f"fi:{fi_id}",
                     action_taken="Verification requested from the Security Center", is_test=row.target.startswith("LAB-RUN-"),
                     summary=f"Forecast inputs of {row.target} at {V.iso(row.origin)}: {res['status']}")
        return {"item": _fi_dict(row), "verification": {k: res.get(k) for k in ("status", "series_hash_matches", "recorded_sha256",
                                                                                  "recomputed_sha256", "accepted_records_present", "explanation")}}

    # ------------------------------------------------------------------ Security Test Lab
    @r.get("/lab")
    def lab_info(who=Depends(identity)):
        from app.security import demo
        return demo.lab_info(who["tenant"])

    @r.post("/demo/run")
    def demo_run(body: Optional[dict] = Body(default=None), who=Depends(identity)):
        """Guided sequence (no body / no scenario) or one scenario on its own: {"scenario": "<key from /lab scenario_options>"}."""
        from app.security import demo
        scenario = (body or {}).get("scenario") or None
        try:
            return demo.run(who["tenant"], who["email"], scenario)
        except demo.DemoRefused as exc:
            raise HTTPException(409, str(exc)) from None

    @r.get("/demo/runs")
    def demo_runs(who=Depends(identity), db=Depends(sdb)):
        from app.security import demo
        rows = db.execute(select(SecDemoRun).where(SecDemoRun.tenant == who["tenant"]).order_by(SecDemoRun.id.desc()).limit(20)).scalars().all()
        runs = []
        for d in rows:
            s = demo.demo_dict(d.id)["summary"] if d.status == "COMPLETED" else {}
            runs.append({"run_id": d.id, "status": d.status, "lab": d.lab, "started_at": V.iso(d.started_at), "finished_at": V.iso(d.finished_at),
                         "prevented": s.get("prevented"), "flagged": s.get("flagged"), "missed": s.get("missed"),
                         "attacks": s.get("attacks"), "detected": s.get("detected"), "false_alarms": s.get("false_alarms_total"),
                         "scope": s.get("scope") or "GUIDED_SEQUENCE", "scenario_title": s.get("scenario_title"),
                         "migrated_from": d.legacy_tenant})
        return {"available": True, "workspace": who["tenant"], "runs": runs, "reason": None}

    @r.get("/demo/runs/{run_id}")
    def demo_get(run_id: int, who=Depends(identity), db=Depends(sdb)):
        from app.security import demo
        d = db.get(SecDemoRun, run_id)
        if d is None or d.tenant != who["tenant"]:
            raise HTTPException(404, "Security Test Lab run not found")
        return demo.demo_dict(run_id)

    return r


def _mark_imputed(hours: list[dict]) -> list[dict]:
    out = [dict(h) for h in hours]
    i = 0
    while i < len(out):
        if out[i].get("status") == "MISSING":
            j = i
            while j < len(out) and out[j].get("status") == "MISSING":
                j += 1
            if i > 0 and j - i <= 3:
                for k in range(i, j):
                    out[k]["status"] = "MISSING_IMPUTED"
            i = j
        else:
            i += 1
    return out


def _fi_row(x: SecForecastInput, hours: Optional[list] = None) -> dict[str, Any]:
    d = _fi_dict(x)
    marked = _mark_imputed(hours) if hours else []
    d["hours_imputed"] = sum(1 for h in marked if h.get("status") == "MISSING_IMPUTED") if hours else None
    d["charger_or_site"] = "Whole site" if x.target == "SITE" else (f"Test Lab run {x.target.split('-')[-1]}" if x.target.startswith("LAB-RUN-") else x.target)
    d["targets"] = [V.iso(x.origin + h * HOUR) for h in (1, 6, 24)]
    flagged = x.hours_flagged or 0
    st = x.verification_status
    d["protection"] = ("MISMATCH — investigate" if st == "MISMATCH" else
                       ("Consistent · " if st == "VERIFIED" else "Not yet verified · ") +
                       ("no quarantined value used" + (f" · {n_of(flagged, 'flagged value')} used" if flagged else "")))
    return d


def _fi_dict(x: SecForecastInput) -> dict[str, Any]:
    return {"id": x.id, "target": x.target, "origin": V.iso(x.origin), "model_run_id": x.model_run_id, "window_hours": x.window_hours,
            "window_start": V.iso(x.window_start), "hours_present": x.hours_present, "hours_signed": x.hours_signed,
            "hours_unsigned": x.hours_unsigned, "hours_missing": x.hours_missing, "hours_quarantined": x.hours_quarantined,
            "hours_flagged": x.hours_flagged or 0, "series_sha256": x.series_sha256, "accepted_records": len(x.accepted_record_ids or []),
            "quarantined_records_excluded": len(x.quarantined_record_ids or []), "created_at": V.iso(x.created_at),
            "verified_at": V.iso(x.verified_at), "verification_status": x.verification_status,
            "is_test": x.target.startswith("LAB-RUN-")}

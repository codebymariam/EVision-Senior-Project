#!/usr/bin/env python3
"""Live end-to-end check of the v20.2 EVision Security Center on the running backend.

    ./EVision.command start --no-xcode --no-browser
    .venv/bin/python tests/security_live_check.py

What it does (KU data is only READ through its normal API; no attack ever touches KU):
  * all three workspaces sign in; /health lists the security database; release 20.2;
  * a failed sign-in is logged with a hashed email and no password;
  * every Security Center endpoint answers for every workspace (Research only for External Research, 403 elsewhere);
    no device secret or token appears in any response or in the redacted audit export;
  * workspace isolation: every list is scoped to the caller's workspace; another workspace's event, demo run and
    forecast-input ids return 404; a client-supplied workspace parameter is ignored;
  * the badge counts only open violations (advisory anomalies are reported separately);
  * Mall: pause, step ONE simulated hour → the meters' signed packets are ACCEPTED, a forecast-input manifest is
    recorded for the new SITE forecast and verifies (VERIFIED); the 24-Hour Trust Gate stays report-only;
  * the device gateway (real HTTP) refuses an unknown-device packet, duplicate JSON keys and a wrong content type;
  * Security Test Lab: refused for KU (403); the Mall lab runs on synthetic Mall data; the ACN lab runs in External
    Research; neither changes operational counts of any workspace;
  * evision_ku core tables are unchanged versus the fingerprint taken before v20.1 work.
Evidence: evidence/runtime/v20_2/security_live_check.json
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE = os.environ.get("EVISION_API_BASE", "http://127.0.0.1:8000")
ENV = {}
for line in (ROOT / ".env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip("'\"")
results: list[tuple[bool, str, str]] = []


def check(ok, text, detail=""):
    results.append((bool(ok), text, str(detail)))
    print(f"  [{'PASS' if ok else 'FAIL'}] {text}{(' — ' + str(detail)) if detail != '' else ''}")


def raw(path, data=None, headers=None, method=None, timeout=300):
    req = urllib.request.Request(BASE + path, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def call(tok, path, params=None, method="GET", body=None, timeout=300):
    url = path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Content-Type": "application/json"}
    if tok:
        headers["Authorization"] = "Bearer " + tok
    st, b = raw(url, json.dumps(body).encode() if body is not None else None, headers, method, timeout)
    try:
        return st, json.loads(b or b"null")
    except ValueError:
        return st, None


def login(org, password=None):
    st, r = call(None, "/api/v1/auth/login", method="POST",
                 body={"organization": org, "email": ENV[f"{org}_LOGIN_EMAIL"], "password": password or ENV[f"{org}_LOGIN_PASSWORD"]})
    return st, (r or {}).get("access_token")


def main():
    print("v20.2 security live check against", BASE)
    toks = {}
    for org in ("KU", "OTHERCOMPANY", "MALL"):
        st, t = login(org)
        check(st == 200 and t, f"{org} signs in", st)
        toks[org] = t
    st, h = call(None, "/health")
    check(st == 200 and h.get("release") == "20.2" and h["databases"].get("SECURITY") == "connected",
          "/health: release 20.2, security database connected", h.get("databases") if h else st)

    print("\nSign-in failures are logged without the password")
    wrong = "wrong-password-" + str(int(time.time()))
    st, _ = login("KU", wrong)
    check(st == 401, "wrong KU password refused", st)
    st, lg = call(toks["KU"], "/api/v1/security/logs", {"channel": "auth", "limit": 5})
    blob = json.dumps(lg)
    check(st == 200 and lg["lines"] and lg["lines"][0]["channel"] == "auth" and "sha256:" in lg["lines"][0]["summary"],
          "failed sign-in appears in the KU security log (email hashed)", lg["lines"][0]["summary"] if lg and lg["lines"] else st)
    check(wrong not in blob and ENV["KU_LOGIN_EMAIL"] not in blob, "the log contains neither the password nor the email")

    print("\nSecurity Center endpoints, research access, no secrets")
    secrets_file = ROOT / "var" / "security" / "device_secrets.json"
    secrets = json.loads(secrets_file.read_text())["devices"] if secrets_file.is_file() else {}
    check(bool(secrets) and oct(secrets_file.stat().st_mode & 0o777) == "0o600", "device secrets file exists on the backend with mode 0600",
          oct(secrets_file.stat().st_mode & 0o777) if secrets_file.is_file() else "missing")
    endpoints = ("badge", "overview?period=24h", "overview?period=7d", "overview?period=30d", "overview?period=90d", "incidents",
                 "events?scope=all", "quarantine?scope=all", "analytics/incidents?period=30d", "analytics/activity?period=30d",
                 "logs", "devices", "gate", "forecast-integrity", "forecast-inputs", "lab", "demo/runs")
    leaked, bad, n = [], [], 0
    secret_values = [v for e in secrets.values() for v in (e["secret"], e["api_token"])]
    for org in ("KU", "OTHERCOMPANY", "MALL"):
        for path in endpoints:
            st, body = call(toks[org], f"/api/v1/security/{path}")
            n += 1
            if st != 200:
                bad.append(f"{org}:{path}:{st}")
                continue
            text = json.dumps(body)
            leaked += [f"{org}:{path}" for v in secret_values if v in text]
        for fmt in ("csv", "json"):
            st, b = raw(f"/api/v1/security/audit/export?format={fmt}&scope=all", headers={"Authorization": "Bearer " + toks[org]})
            n += 1
            text = b.decode("utf-8", "replace")
            if st != 200:
                bad.append(f"{org}:export.{fmt}:{st}")
            leaked += [f"{org}:export.{fmt}" for v in secret_values if v in text]
            for word in ("signature\"", "api_token", "password", "hmac_key"):
                if word in text.lower():
                    leaked.append(f"{org}:export.{fmt}:{word}")
    check(not bad, f"every Security Center endpoint answers for every workspace ({n} requests)", bad or "")
    check(not leaked, "no device secret, token, signature or password in any response or audit export", leaked or "")
    st_r = {org: call(toks[org], "/api/v1/security/research")[0] for org in ("KU", "OTHERCOMPANY", "MALL")}
    check(st_r == {"KU": 403, "OTHERCOMPANY": 200, "MALL": 403}, "Security Research & Validation only in External Research", st_r)
    st, res = call(toks["OTHERCOMPANY"], "/api/v1/security/research")
    rtext = json.dumps(res)
    check(all(x in rtext for x in ("0.092", "0.0104", "0.0417", "0.0451", "0.4822")) or
          all(x in rtext for x in ("9.20 %", "1.04 %", "4.17 %", "4.51 %", "48.22 %")),
          "original research results preserved (9.20 % · 1.04 % · 4.17 % · 4.51 % · 48.22 %)")
    check("2 of 7" in rtext and "POST-HOC" in rtext.upper(), "v20.1 study (2 of 7 fresh sites, post-hoc labels) preserved")
    check("mohammed" not in rtext.lower(), "no individual name in the research payload")

    print("\nWorkspace isolation (server-side identity, both directions)")
    evs, runs, fis = {}, {}, {}
    for org in ("KU", "OTHERCOMPANY", "MALL"):
        st, e = call(toks[org], "/api/v1/security/events", {"scope": "all", "limit": 1000})
        evs[org] = e["events"]
        check({x["workspace"] for x in e["events"]} <= {org}, f"{org}: every audit event belongs to {org}", len(e["events"]))
        st, q = call(toks[org], "/api/v1/security/quarantine", {"scope": "all", "limit": 2000})
        check(st == 200 and all(i["device_id"] is None or not i["device_id"].startswith(("mall-", "lab-logger-")) or
                                (org == "MALL") == i["device_id"].startswith("mall-") for i in q["items"]),
              f"{org}: quarantine shows only {org} devices", q["total"])
        st, r = call(toks[org], "/api/v1/security/demo/runs")
        runs[org] = [x["run_id"] for x in r["runs"]]
        st, f = call(toks[org], "/api/v1/security/forecast-inputs", {"limit": 50})
        fis[org] = [x["id"] for x in f["items"]]
        st, spoof = call(toks[org], "/api/v1/security/events", {"scope": "all", "limit": 1000, "workspace": "KU", "tenant": "KU"})
        top = max([x["id"] for x in evs[org]], default=0)
        check({x["workspace"] for x in spoof["events"]} <= {org} and
              [x["id"] for x in spoof["events"] if x["id"] <= top] == [x["id"] for x in evs[org]][:len([x for x in spoof["events"] if x["id"] <= top])],
              f"{org}: a client 'workspace' parameter is ignored (same records, still only {org})")
    crossed = []
    for org in ("KU", "OTHERCOMPANY", "MALL"):
        for other in ("KU", "OTHERCOMPANY", "MALL"):
            if other == org:
                continue
            for e in evs[other][:5]:
                for path, method in ((f"/api/v1/security/events/{e['id']}", "GET"),):
                    st, _ = call(toks[org], path, method=method)
                    if st != 404:
                        crossed.append(f"{org}->event {e['id']}:{st}")
                st, _ = call(toks[org], f"/api/v1/security/events/{e['id']}/review", method="PATCH", body={"status": "REVIEWED", "note": "x"})
                if st != 404:
                    crossed.append(f"{org}->review {e['id']}:{st}")
            for rid in runs[other][:3]:
                st, _ = call(toks[org], f"/api/v1/security/demo/runs/{rid}")
                if st != 404:
                    crossed.append(f"{org}->run {rid}:{st}")
            for fid in fis[other][:3]:
                for path, method in ((f"/api/v1/security/forecast-inputs/{fid}", "GET"), (f"/api/v1/security/forecast-inputs/{fid}/verify", "POST")):
                    st, _ = call(toks[org], path, method=method)
                    if st != 404:
                        crossed.append(f"{org}->fi {fid} {method}:{st}")
    check(not crossed, "ID manipulation never crosses workspaces (event, review, lab run, forecast input → 404)", crossed or "")

    print("\nBadge rule")
    for org in ("KU", "OTHERCOMPANY", "MALL"):
        st, b = call(toks[org], "/api/v1/security/badge")
        st, inc = call(toks[org], "/api/v1/security/incidents", {"status": "open"})
        check(st == 200 and b["count"] == b["open_investigations"] == inc["total"] and "Advisory" in b["rule"],
              f"{org}: badge = open violation incidents ({b['count']}); advisory anomalies separate ({b['advisory_open']})")

    print("\nMall: signed ingestion → stored hour → forecast-input integrity")
    M = toks["MALL"]
    st, ctl = call(M, "/api/v1/mall/control")
    original = ctl["status"]
    call(M, "/api/v1/mall/control", method="POST", body={"action": "pause"})
    time.sleep(4)
    st, ctl = call(M, "/api/v1/mall/control")
    c0 = datetime.fromisoformat(ctl["simulated_clock"])
    met = lambda ov: {m["key"]: m["value"] for m in ov["metrics"]}
    st, ov0 = call(M, "/api/v1/security/overview", {"period": "24h"})
    call(M, "/api/v1/mall/control", method="POST", body={"action": "step", "steps": 1})
    deadline = time.time() + 180
    fi = None
    while time.time() < deadline:
        st, items = call(M, "/api/v1/security/forecast-inputs", {"target": "SITE", "limit": 1})
        if items and items["items"] and datetime.fromisoformat(items["items"][0]["origin"]) == c0 + timedelta(hours=1):
            fi = items["items"][0]
            break
        time.sleep(1)
    st, ov1 = call(M, "/api/v1/security/overview", {"period": "24h"})
    m0, m1 = met(ov0), met(ov1)
    check(1 <= m1["processed"] - m0["processed"] <= 6 and m1["rejected"] == m0["rejected"],
          "one simulated hour → its meters' signed packets processed (≤ 6, a meter may be missing), nothing rejected",
          f"+{m1['processed'] - m0['processed']}")
    check(fi is not None, "a forecast-input manifest is recorded for the new SITE forecast", fi and fi["origin"])
    if fi:
        check(fi["hours_signed"] >= 1 and fi["hours_present"] + fi["hours_missing"] == 168,
              "manifest: 168-hour window split into signed / unsigned / missing hours",
              f"signed {fi['hours_signed']}, unsigned {fi['hours_unsigned']}, missing {fi['hours_missing']}")
        st, ver = call(M, f"/api/v1/security/forecast-inputs/{fi['id']}/verify", method="POST")
        check(st == 200 and ver["verification"]["status"] == "VERIFIED", "forecast inputs re-verified from the databases: VERIFIED",
              ver["verification"]["recomputed_sha256"][:16] if st == 200 else st)
    st, integ = call(M, "/api/v1/security/forecast-integrity")
    check(st == 200 and integ["available"] and [l["key"] for l in integ["layers"]] ==
          ["packet", "identity", "physical", "statistical", "provenance", "accuracy"] and "not" in integ["statement"],
          "Forecast Integrity: six separate layers; statement that the fingerprint proves consistency, not truthfulness",
          f"{len(integ.get('rows', []))} rows, origin {integ.get('origin')}")
    st, gate = call(M, "/api/v1/security/gate")
    check(st == 200 and gate["available"] and gate["mode"] == "REPORT" and len(gate["streams"]) == 6,
          "24-Hour Trust Gate evaluated per charger stream (report only — never blocks)", f"{gate.get('allow')}/{gate.get('total')} allow")
    st, al = call(M, "/api/v1/mall/alerts")
    check(st == 200, "Mall alerts still served")
    if original == "PLAYING":
        call(M, "/api/v1/mall/control", method="POST", body={"action": "play"})

    print("\nDevice gateway over real HTTP")
    pkt = {"schema_version": "1.0", "device_id": "intruder-1", "stream_id": "x", "message_id": "x:1", "sequence": 1,
           "sent_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"), "measurement_timestamp_utc": "2026-01-01T00:00:00Z",
           "site_id": "MALL_SIM_SITE", "source_dataset": "MALL_SIM", "interval_seconds": 3600, "energy_kwh": 10.0}
    body = json.dumps({"packet": pkt, "signature": "0" * 64}).encode()
    st, b = raw("/api/v1/security/device/measurements", body, {"Content-Type": "application/json", "Authorization": "Bearer guess"}, "POST")
    check(st == 401 and json.loads(b)["reason_codes"] == ["UNKNOWN_DEVICE"], "unknown, unsigned device refused (401 UNKNOWN_DEVICE)", st)
    st, _ = raw("/v1/measurements", b'{"packet": {}, "packet": {}, "signature": "x"}', {"Content-Type": "application/json"}, "POST")
    check(st == 400, "duplicate JSON keys refused on the original EVGuard path /v1/measurements", st)
    st, _ = raw("/api/v1/security/device/measurements", body, {"Content-Type": "text/plain"}, "POST")
    check(st == 415, "wrong content type refused", st)

    print("\nSecurity Test Lab")
    st, r = call(toks["KU"], "/api/v1/security/demo/run", method="POST")
    check(st == 403, "KU workspace: Security Test Lab refused (no attacks on KU data)", st)
    before = {org: met(call(toks[org], "/api/v1/security/overview", {"period": "all"})[1]) for org in ("KU", "OTHERCOMPANY", "MALL")}
    ku_events_before = len(call(toks["KU"], "/api/v1/security/events", {"scope": "all", "limit": 1000})[1]["events"])
    st, d = call(M, "/api/v1/security/demo/run", method="POST", timeout=900)
    ok = st == 200 and d["status"] == "COMPLETED" and d["lab"] == "MALL_SYNTHETIC"
    check(ok, "Mall Security Test Lab completed on synthetic Mall data (isolated TEST stream)", d["summary"].get("stream") if ok else (st, str(d)[:200]))
    if ok:
        s, steps = d["summary"], {x["step"]: x for x in d["steps"]}
        check(all(steps[n]["category"] == "PREVENTED" for n in (3, 4, 6, 7, 8, 9, 10)) and s["prevented"] == 7,
              "Mall lab: forged signature, unauthorized device, replay, reused sequence, bad timestamp, negative and over-limit energy PREVENTED")
        check("ACN" not in json.dumps(d["steps"]) and all((x.get("input") or {}).get("device", "mall-lab").startswith("mall-lab-") or
                                                         (x.get("input") or {}).get("device") in (None, "mall-meter-MALL-07")
                                                         for x in d["steps"]), "Mall lab steps use Mall lab identities only (no ACN data)")
        check(s["forecast"]["verification"]["status"] == "VERIFIED" and s["forecast"]["quarantined_values_used"] == 0,
              "Mall lab forecast used accepted lab readings only; fingerprint VERIFIED")
        print(f"     Mall lab: prevented {s['prevented']}, flagged {s['flagged']}, missed {s['missed']}, false alarms {s['false_alarms_total']}")
    st, d2 = call(toks["OTHERCOMPANY"], "/api/v1/security/demo/run", method="POST", timeout=900)
    ok2 = st == 200 and d2["status"] == "COMPLETED" and d2["lab"] == "ACN_RESEARCH"
    check(ok2, "External Research ACN lab completed on an isolated TEST stream", d2["summary"].get("stream") if ok2 else (st, str(d2)[:200]))
    if ok2:
        s2 = d2["summary"]
        check(s2["forecast"]["verification"]["status"] == "VERIFIED", "ACN lab forecast inputs VERIFIED")
        print(f"     ACN lab: prevented {s2['prevented']}, flagged {s2['flagged']}, missed {s2['missed']}, false alarms {s2['false_alarms_total']}")
    after = {org: met(call(toks[org], "/api/v1/security/overview", {"period": "all"})[1]) for org in ("KU", "OTHERCOMPANY", "MALL")}
    keys = ("rejected", "anomalies", "open", "authfail")
    check(all({k: after[o][k] for k in keys} == {k: before[o][k] for k in keys} for o in after),
          "operational counts of every workspace unchanged by both labs", {o: {k: after[o][k] for k in keys} for o in after})
    check(len(call(toks["KU"], "/api/v1/security/events", {"scope": "all", "limit": 1000})[1]["events"]) == ku_events_before,
          "no KU security record created by the labs")

    print("\nKU database untouched")
    before_fp = ROOT / "evidence" / "runtime" / "v20_1" / "ku_fingerprint_before_v20_1.json"
    if before_fp.is_file():
        from scripts.db_fingerprint import fingerprint
        now = fingerprint(ENV["KU_DATABASE_URL"])
        old = json.loads(before_fp.read_text())
        core = [t for t in old["tables"] if t != "ku_lab_replay_state"]
        diff = [t for t in core if now["tables"].get(t) != old["tables"][t]]
        check(not diff, "evision_ku core tables identical to the pre-v20.1 fingerprint (ku_lab_replay_state excluded: KU live replay cursor)",
              diff or f"{len(core)} tables")
    return finish()


def finish():
    passed = sum(1 for r in results if r[0])
    print(f"\n{passed}/{len(results)} checks passed")
    out = ROOT / "evidence" / "runtime" / "v20_2" / "security_live_check.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"base": BASE, "passed": passed, "total": len(results), "at": datetime.now().astimezone().isoformat(),
                               "checks": [{"ok": ok, "check": c, "detail": d} for ok, c, d in results]}, indent=2, ensure_ascii=False))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Run a workspace's Security Test Lab from the Mac terminal and print what happened (v21.0: every workspace has its own lab).

    ./EVision.command start            # backend running
    .venv/bin/python scripts/security_demo.py                                   # External Research (ACN lab), guided sequence
    .venv/bin/python scripts/security_demo.py --workspace MALL                  # Mall lab (real post ids, replay-derived TEST copy)
    .venv/bin/python scripts/security_demo.py --workspace KU                    # KU lab (synthetic test logger)
    .venv/bin/python scripts/security_demo.py --workspace BUS_STATION --scenario record_tamper   # one scenario on its own
    .venv/bin/python scripts/security_demo.py --workspace GOV_AGENCY --list     # list the lab's scenario keys

It signs in with the local credentials from .env (never printed), calls POST /api/v1/security/demo/run — the same lab as
Security Center → Test & Research → Security Test Lab in the app — and prints every step with its ten items, the
forecast-input verification and the limitations. All lab data is TEST data in an isolated stream of evision_security;
historical records are only read (never modified).
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def env() -> dict[str, str]:
    out = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip("'\"")
    return out


def call(base, path, token=None, body=None, timeout=600):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", default="OTHERCOMPANY", choices=["OTHERCOMPANY", "KU", "MALL", "BUS_STATION", "GOV_AGENCY"])
    ap.add_argument("--scenario", default=None, help="run one scenario on its own (key from --list)")
    ap.add_argument("--list", action="store_true", help="list this workspace's lab scenarios and exit")
    ap.add_argument("--api-base", default=None)
    a = ap.parse_args()
    e = env()
    base = (a.api_base or e.get("EVISION_API_BASE") or "http://127.0.0.1:8000").rstrip("/")
    st, login = call(base, "/api/v1/auth/login", body={"organization": a.workspace, "email": e[f"{a.workspace}_LOGIN_EMAIL"],
                                                        "password": e[f"{a.workspace}_LOGIN_PASSWORD"]})
    if st != 200:
        print(f"Sign-in failed (HTTP {st}). Is EVision running? ./EVision.command start")
        return 1
    if a.list:
        st, lab = call(base, "/api/v1/security/lab", token=login["access_token"])
        print(lab.get("title"))
        for o in lab.get("scenario_options", []):
            print(f"  {o['key']:<20} {o['title']}")
        return 0
    what = f"scenario '{a.scenario}'" if a.scenario else "guided sequence"
    print(f"Running the Security Test Lab in the {a.workspace} workspace — {what} (≈30–90 s)…")
    st, d = call(base, "/api/v1/security/demo/run", token=login["access_token"], body={"scenario": a.scenario} if a.scenario else {})
    if st != 200:
        print(f"HTTP {st}: {d.get('detail')}")
        return 1
    s = d["summary"]
    if s.get("error"):
        print("Demonstration failed:", s["error"])
        return 1
    print(f"\nLab run #{d['run_id']} · {d.get('lab')} · stream {s['stream']} · device {s['device']} · TEST data · {s.get('time_basis', '')}")
    print(f"Bootstrap: {s['bootstrap_hours']} clean replay hours → {s['bootstrap_advisory_flags']} advisory false alarms "
          f"({s['bootstrap_false_alarm_rate']:.1%}), {s['bootstrap_quarantined']} quarantined\n")
    for step in d["steps"]:
        codes = ",".join(step["reason_codes"]) or ("flag: " + ",".join(step["advisory"]) if step["advisory"] else "—")
        print(f"{step['step']:>2}. {step['title'][:62]:<62} {step['verdict']:<17} {codes:<22} {step.get('category', step['outcome'])}")
        if a.scenario:
            for k, label in (("manipulated", "Manipulated"), ("expected", "Expected"), ("rule", "Rule"), ("decision", "Decision"),
                             ("quarantined", "Quarantined"), ("could_influence_forecasts", "Could enter forecasts"),
                             ("proves", "What it proves"), ("limitations", "Limitations")):
                print(f"      {label}: {step.get(k)}")
    fc = s["forecast"]
    print(f"\nPrevented {s.get('prevented')} · detected (advisory) {s.get('flagged')} · missed steps {s['missed']} of {s['attacks']} "
          f"manipulations; falsely flagged {s.get('false_alarms_total')} (warm-up and clean steps)")
    if fc.get("abstained"):
        print("Forecast: the forecaster abstained —", fc["abstained"])
    else:
        for f in fc["forecasts"]:
            print(f"Forecast +{f['horizon_hours']:>2} h: P50 {f['p50_kwh']:.2f} kWh (P10 {f['p10_kwh']:.2f} – P90 {f['p90_kwh']:.2f})")
    v = fc["verification"]
    print(f"Inputs: {fc['inputs']['accepted_inputs']}/{fc['inputs']['hours_in_window']} accepted hours, "
          f"{fc['inputs']['missing_hours']} missing, quarantined values used: {fc['quarantined_values_used']}")
    print(f"Input hash: {v['status']} (recorded {v['recorded_sha256'][:16]}…, recomputed {v['recomputed_sha256'][:16]}…); "
          f"tamper test detected: {fc['tamper_check']['detected']}")
    g = s.get("gate") or {}
    print(f"24-Hour Trust Gate (report only): {g.get('status')} ({g.get('accepted_hours')}/{g.get('required_hours')} contiguous hours)")
    print("\nLimitation:", fc["known_contamination"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

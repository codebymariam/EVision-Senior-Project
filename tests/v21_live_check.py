#!/usr/bin/env python3
"""Live end-to-end check of EVision v21.0 on the running backend (five workspaces, unified modules, Security Center).

    ./EVision.command start --no-xcode --no-browser
    .venv/bin/python tests/v21_live_check.py

READ-ONLY for data: only GET requests, the tariff PREVIEW (validates and prices, stores nothing) and one sign-in with a
wrong password (logged as a failed sign-in, as in normal use). It does NOT run Security Test Labs, replays or
simulations against the shared databases — those are exercised by tests/test_v21_workspaces.py on isolated copies.

Checks
  * the five workspaces sign in; /auth/me names each workspace's own database; /health shows release 21.0 and every
    database connected; the retired simulated Mall API answers 410;
  * every unified module endpoint answers 200 in every workspace and every mode; Home has the same layout everywhere,
    its mode text matches the brief's wording, and the data-source indicator carries flag, country and classification;
  * workspace isolation: KU / External Research endpoints refuse session-workspace tokens and vice versa; a
    client-supplied workspace parameter is ignored; another workspace's simulation run and Test Lab run ids give 404;
  * the Security Center (Overview, Incidents, Analytics, Quarantine, Forecast Integrity, Audit Trail, Lab, Research)
    answers in every workspace; ACN results appear only in External Research; no secret appears in any response;
  * historical evidence verification is VERIFIED for Mall, Bus Station, Government Agency and KU;
  * no personal name appears in UI-facing responses;
  * evision_ku core tables are unchanged versus the fingerprint taken before v21.0 work.
Evidence: evidence/runtime/v21_5/v21_live_check.json (v21.5: + prefilled tariffs, decision support, charger detail)
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE = os.environ.get("EVISION_API_BASE", "http://127.0.0.1:8000")
ENV: dict[str, str] = {}
for line in (ROOT / ".env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip("'\"")
ORGS = ("KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY")
SESSION = ("MALL", "BUS_STATION", "GOV_AGENCY")
DBS = {"KU": "evision_ku", "OTHERCOMPANY": "evision_othercompany", "MALL": "evision_mall_history",
       "BUS_STATION": "evision_bus_station", "GOV_AGENCY": "evision_government_agency"}
CATEGORY = {"MALL": "Shopping Mall", "BUS_STATION": "Bus Station", "GOV_AGENCY": "Government Agency"}
results: list[tuple[bool, str, str]] = []


def check(ok, text, detail=""):
    results.append((bool(ok), text, str(detail)[:400]))
    print(f"  [{'PASS' if ok else 'FAIL'}] {text}{(' — ' + str(detail)[:200]) if detail != '' else ''}")


def call(tok, path, params=None, method="GET", body=None, timeout=300):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Content-Type": "application/json"}
    if tok:
        headers["Authorization"] = "Bearer " + tok
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            st = r.status
    except urllib.error.HTTPError as e:
        raw, st = e.read(), e.code
    try:
        return st, json.loads(raw or b"null"), raw
    except ValueError:
        return st, None, raw


def login(org, password=None):
    st, r, _ = call(None, "/api/v1/auth/login", method="POST",
                    body={"organization": org, "email": ENV[f"{org}_LOGIN_EMAIL"], "password": password or ENV[f"{org}_LOGIN_PASSWORD"]})
    return st, (r or {}).get("access_token")


SECRET_KEYS = re.compile(r'"(password|secret|api_token|hmac_key|private_key|signing_key|access_token)"\s*:', re.I)


def main() -> int:
    print("EVision v21.5 live check against", BASE)
    toks = {}
    for org in ORGS:
        st, tok = login(org)
        check(st == 200 and tok, f"{org} signs in", st)
        toks[org] = tok
    st, _ = login("MALL", password="wrong-password-for-check")
    check(st in (401, 403), "a wrong password is refused", st)

    st, h, _ = call(None, "/health")
    check(st == 200 and str(h.get("release", "")).startswith("21."), "/health reports release 21.x", (h or {}).get("release"))
    dbs = (h or {}).get("databases", {})
    check(all(dbs.get(k) == "connected" for k in ("KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY", "PLATFORM")),
          "/health: every v21 database connected", dbs)
    for org in ORGS:
        st, me, _ = call(toks[org], "/api/v1/auth/me")
        check(st == 200 and me.get("organization") == org and me.get("database_name") == DBS[org], f"{org} /auth/me names its own database",
              (me or {}).get("database_name"))
    st, _, _ = call(toks["MALL"], "/api/v1/mall/overview")
    check(st == 410, "retired simulated Mall API answers 410 (legacy simulator not started)", st)

    # -------------------------------------------------------------- unified modules
    modes = ("operations", "historical", "replay", "simulation", "security_test")
    layout = None
    for org in ORGS:
        t = toks[org]
        st, ws, _ = call(t, "/api/v1/platform/workspace")
        check(st == 200 and len(ws["modules"]) == 13 and ws["workspace"] == org, f"{org}: 13 modules", (ws or {}).get("modules"))
        card = ws["card"]
        check(all(card.get(k) for k in ("flag", "country", "classification", "source_description")), f"{org}: login card / data-source indicator complete",
              card)
        for mode in modes:
            st, home, _ = call(t, "/api/v1/platform/home", {"mode": mode, "record_visit": "false"})
            ok = st == 200
            keys = tuple(sorted(home)) if ok else None
            layout = layout or keys
            check(ok and keys == layout, f"{org} Home ({mode}): 200, same layout as every workspace", st)
            if not ok:
                continue
            text = home["mode_text"]
            if mode == "historical" and org in SESSION:
                check(text == f"Showing recorded {CATEGORY[org]} charging activity from the historical dataset.", f"{org} historical mode text", text)
            if mode == "replay":
                ok_text = (text.startswith("No replay is running") or
                           (text.startswith(f"Replaying recorded {ws['card']['display_name']} ") and "Current replay time:" in text))
                if org in SESSION and not text.startswith("No replay"):
                    ok_text = ok_text and " charging sessions. Current replay time:" in text
                check(ok_text, f"{org} replay mode text", text)
            if mode == "simulation":
                want = f"Showing hypothetical {ws['card']['display_name']} {'charging activity' if org in SESSION else 'activity'} generated from historical patterns."
                check(text == want, f"{org} simulation mode text", text)
            if mode == "security_test":
                check(text == "Showing isolated cybersecurity-test results. No actual historical records were modified.", f"{org} security-test mode text", text)
            check(len(home["kpis"]) <= 5, f"{org} ({mode}): at most five KPIs", len(home["kpis"]))
            check(home["decision"]["action"] in ("INVEST", "EXPAND", "MONITOR", "ABSTAIN", "HOLD"), f"{org} ({mode}): Decision Center action",
                  home["decision"]["action"])
        for ep in ("insights", "forecast", "infrastructure", "decisions", "alerts", "finance", "sustainability", "tariffs", "settings",
                   "replay", "simulation/runs", "data-source"):
            for mode in (("operations", "historical", "replay") if ep not in ("tariffs", "settings", "replay", "simulation/runs", "data-source") else ("historical",)):
                st, _, _ = call(t, f"/api/v1/platform/{ep}", {"mode": mode})
                check(st == 200, f"{org} /platform/{ep} ({mode})", st)
        # v21.1 Virtual Operations: running without a Start button, advancing between reads, consistent KPIs
        st, o1, _ = call(t, "/api/v1/platform/operations")
        check(st == 200 and o1["status"] in ("RUNNING", "PAUSED") and o1["counts"]["chargers"] >= 6,
              f"{org} virtual operations available without a Start button", (o1 or {}).get("counts"))
        import time as _t
        _t.sleep(4)
        st, o2, _ = call(t, "/api/v1/platform/operations")
        if o1["status"] == "RUNNING":
            check(o2["clock"] > o1["clock"], f"{org} virtual clock advances between reads", f"{o1['clock']} → {o2['clock']}")
        st, hh, _ = call(t, "/api/v1/platform/home", {"mode": "operations", "record_visit": "false"})
        labels = [k["label"] for k in hh["kpis"]]
        check(labels == ["Active Sessions", "Energy Delivered", "Charging Revenue", "Charger Occupancy", "Forecast Demand"],
              f"{org} Home KPI names in Virtual Operations", labels)
        check("not live charger telemetry" in hh["mode_text"], f"{org} virtual operations never presented as live telemetry", hh["mode_text"])
        st, fo, _ = call(t, "/api/v1/platform/forecast", {"mode": "operations"})
        check(st == 200 and sorted(x["horizon"] for x in fo["forecasts"]) in ([1, 6, 24], []), f"{org} virtual-operation forecasts +1/+6/+24 h",
              [x["horizon"] for x in fo.get("forecasts", [])])
        st, vf, _ = call(t, "/api/v1/platform/operations/verify")
        check(st == 200 and vf["status"] == "REPRODUCIBLE", f"{org} virtual sessions reproducible from their seed", vf.get("checked_arrivals"))
        st, f, _ = call(t, "/api/v1/platform/forecast")
        if st == 200 and f.get("forecasts"):
            check(len({x["horizon"] for x in f["forecasts"]}) == len(f["forecasts"]) and bool(f.get("never_stitched")),
                  f"{org}: separate forecast horizons, never stitched", [x["horizon"] for x in f["forecasts"]])
        st, prev, _ = call(t, "/api/v1/platform/tariffs/preview", method="POST",
                           body={"mode": "HOURLY", "definition": {"periods": [{"start": "00:00", "end": "08:00", "price": 0.4},
                                                                               {"start": "08:00", "end": "24:00", "price": 1.0}]}})
        check(st == 200 and prev.get("valid"), f"{org}: tariff preview (stores nothing)", st)
        st, bad, _ = call(t, "/api/v1/platform/tariffs/preview", method="POST",
                          body={"mode": "HOURLY", "definition": {"periods": [{"start": "00:00", "end": "08:00", "price": 0.4}]}})
        check(st == 422, f"{org}: a tariff with a gap is refused", st)
    st, tku, _ = call(toks["KU"], "/api/v1/platform/tariffs")
    check(st == 200 and tku["active"] and tku["active"]["mode"] == "FREE" and tku["currency"] == "AED", "KU default tariff FREE, AED",
          (tku or {}).get("active"))

    # -------------------------------------------------------------- isolation
    for org in SESSION:
        st, _, _ = call(toks[org], "/api/v1/ku/overview", {"campus": "MAIN"})
        check(st in (401, 403, 404), f"{org} token refused on KU endpoints", st)
        st, _, _ = call(toks[org], "/api/v1/measurements", {"site_id": "KU_MAIN"})
        check(st in (401, 403), f"{org} token refused on the legacy measurement API", st)
    st, w, _ = call(toks["MALL"], "/api/v1/platform/workspace", {"workspace": "KU", "organization": "KU"})
    check(st == 200 and w["workspace"] == "MALL", "a client-supplied workspace parameter is ignored", (w or {}).get("workspace"))
    runs = {org: (call(toks[org], "/api/v1/platform/simulation/runs")[1] or {}).get("runs", []) for org in ORGS}
    labs = {org: (call(toks[org], "/api/v1/security/demo/runs")[1] or {}).get("runs", []) for org in ORGS}
    for org in ORGS:
        for other in ORGS:
            if other == org:
                continue
            if runs[other]:
                st, _, _ = call(toks[org], f"/api/v1/platform/simulation/runs/{runs[other][0]['run_id']}")
                check(st == 404, f"{org} cannot open a {other} simulation run", st)
            if labs[other]:
                st, _, _ = call(toks[org], f"/api/v1/security/demo/runs/{labs[other][0]['run_id']}")
                check(st == 404, f"{org} cannot open a {other} Test Lab run", st)

    # -------------------------------------------------------------- Security Center
    for org in ORGS:
        t = toks[org]
        for ep, params in (("overview", {"period": "7d"}), ("incidents", {}), ("analytics/incidents", {"period": "30d"}),
                           ("analytics/activity", {"period": "30d"}), ("quarantine", {"scope": "all"}), ("forecast-integrity", {}),
                           ("events", {"limit": 50}), ("logs", {"limit": 50}), ("lab", {}), ("demo/runs", {}), ("research", {}), ("badge", {})):
            st, body, raw = call(t, f"/api/v1/security/{ep}", params)
            check(st == 200, f"{org} Security /{ep}", st)
            if st == 200:
                check(not SECRET_KEYS.search(raw.decode("utf-8", "replace")), f"{org} Security /{ep}: no secret fields")
        st, lab, _ = call(t, "/api/v1/security/lab")
        check(st == 200 and lab["available"] and len(lab.get("scenario_options", [])) >= 10, f"{org}: own Security Test Lab with individual scenarios",
              (lab or {}).get("lab"))
        st, res, raw = call(t, "/api/v1/security/research")
        acn = b"ACN" in raw
        check(acn == (org == "OTHERCOMPANY"), f"{org}: ACN results {'present' if org == 'OTHERCOMPANY' else 'absent'} in Research & Validation")
        ev = ((res or {}).get("validation") or {}).get("evidence_verification") or {}
        if org != "OTHERCOMPANY":
            check(ev.get("status") == "VERIFIED", f"{org}: stored historical records verified against the source", ev.get("summary"))
        st, fi, _ = call(t, "/api/v1/security/forecast-integrity")
        op = (fi or {}).get("operational") or {}
        if op.get("available"):
            check(op.get("verification_status") == "VERIFIED", f"{org}: operational forecast inputs VERIFIED", op.get("verification_status"))

    # -------------------------------------------------------------- no personal names in UI-facing responses
    # Citation author strings (kept in the documentation only) and any extra names given in EVISION_NAME_SCAN.
    names = ["Zhang Y.", "et al."] + [n for n in os.environ.get("EVISION_NAME_SCAN", "").split(",") if n.strip()]
    if names:
        blob = b""
        for org in ORGS:
            for mode in modes:
                blob += call(toks[org], "/api/v1/platform/home", {"mode": mode, "record_visit": "false"})[2]
            blob += call(toks[org], "/api/v1/security/overview")[2]
            blob += call(toks[org], "/api/v1/platform/data-source")[2] + call(toks[org], "/api/v1/platform/workspace")[2]
            blob += call(toks[org], "/api/v1/platform/workspaces/public")[2]
        found = [n for n in names if n.encode().lower() in blob.lower()]
        check(not found, "no listed personal name in UI-facing responses", found)

    # -------------------------------------------------------------- v21.5: prefilled tariffs, decision support, charger detail
    tou = [("00:00", "08:00", 0.3784), ("08:00", "11:00", 0.9014), ("11:00", "13:00", 0.3784), ("13:00", "19:00", 0.9014),
           ("19:00", "21:00", 1.2064), ("21:00", "22:00", 0.9014), ("22:00", "24:00", 0.3784)]
    symbols = {"KU": "د.إ", "OTHERCOMPANY": "$", "MALL": "¥", "BUS_STATION": "¥", "GOV_AGENCY": "¥"}
    for org in ORGS:
        tk = toks[org]
        st, t, _ = call(tk, "/api/v1/platform/tariffs")
        check(st == 200 and t.get("currency_symbol") == symbols[org], f"{org}: Tariffs currency symbol {symbols[org]}", t.get("currency_symbol"))
        ed = (t or {}).get("editor") or {}
        check(bool(ed.get("periods")), f"{org}: Tariffs editor prefilled with every period", len(ed.get("periods") or []))
        if org in ("KU", "OTHERCOMPANY"):
            check((t.get("active") or {}).get("mode") != "FREE" or ed["periods"] == [{"start": "00:00", "end": "24:00", "price": 0.0, "free": True}],
                  f"{org}: free charging shown as 0 per kWh in the fields", ed.get("periods"))
        else:
            ref = [(p["start"], p["end"], p["price"]) for p in ((t.get("reference") or {}).get("periods") or [])]
            check(ref == tou, f"{org}: imported reference = the seven Time-of-use_Price.csv periods", ref)
            if (t.get("active") or {}).get("is_reference_adopted"):
                check([(p["start"], p["end"], p["price"]) for p in ed["periods"]] == tou, f"{org}: adopted schedule in the editable fields", ed["periods"])
        st, cmp, _ = call(tk, "/api/v1/platform/tariffs/compare-reference", method="POST",
                          body={"mode": "FIXED", "definition": {"price_per_kwh": 0.5}})
        check(st == 200 and len(cmp.get("hours", [])) == 24, f"{org}: edited-vs-reference comparison (24 hours, stores nothing)", st)
        st, ce, _ = call(tk, "/api/v1/platform/finance/electricity-cost")
        check(st == 200 and ce.get("mode") in ce.get("modes", []), f"{org}: electricity cost editor prefilled ({ce.get('mode')})", st)
        st, fin, _ = call(tk, "/api/v1/platform/finance", {"mode": "operations", "period": "week"})
        check(st == 200 and fin.get("currency_symbol") == symbols[org] and fin.get("customer_tariff") and fin.get("electricity_cost_schedule"),
              f"{org}: Finance shows {symbols[org]}, the customer schedule and the electricity-cost schedule", st)
        st, hub, _ = call(tk, "/api/v1/platform/decisions/hub")
        ok = st == 200 and hub["investment"]["action"] in ("MONITOR", "ABSTAIN") and hub["operations"]["action"] == "MONITOR"
        check(ok, f"{org}: Decisions hub — investment {hub.get('investment', {}).get('action')}, never INVEST", st)
        ids = {r["id"]: r for r in hub.get("recommendations", [])}
        same = True
        for mod in ("activity", "insights", "forecasting", "infrastructure", "tariffs", "finance", "sustainability", "security"):
            st, rl, _ = call(tk, "/api/v1/platform/recommendations", {"module": mod})
            # the virtual clock keeps running between the two reads, so evidence VALUES may have moved on; identity must match
            # (equal evidence at a frozen clock is checked in tests/test_v21_5_tariffs_decisions.py)
            same = same and st == 200 and all(r["id"] in ids and r["module"] == ids[r["id"]]["module"] for r in rl["recommendations"])
        check(same, f"{org}: module recommendations are the hub's (same identifiers)", len(ids))
        check(all(r["evidence"] and r["uncertainty"] for r in ids.values()), f"{org}: every recommendation states evidence and uncertainty", len(ids))
        st, hm, _ = call(tk, "/api/v1/platform/home", {"mode": "operations", "record_visit": "false"})
        check(st == 200 and len(hm.get("recommendations", [])) <= 3 and all(r["id"] in ids for r in hm["recommendations"]),
              f"{org}: Home shows the top recommendations from the hub", [r["id"] for r in hm.get("recommendations", [])])
        st, tl, _ = call(tk, "/api/v1/platform/operations/timeline", {"hours": "24"})
        check(st == 200 and tl.get("chargers"), f"{org}: session timeline ({len(tl.get('sessions', []))} sessions)", st)
        cid = (tl.get("chargers") or ["?"])[0]
        st, cd, _ = call(tk, f"/api/v1/platform/operations/chargers/{cid}")
        check(st == 200 and len(cd.get("hourly_energy_day", [])) == 24, f"{org}: charger {cid} detail with 24 h energy and forecast", st)
        st, inf, _ = call(tk, "/api/v1/platform/infrastructure", {"mode": "operations"})
        check(st == 200 and len(inf.get("demand_vs_capacity", {}).get("hours", [])) == 24, f"{org}: demand versus capacity by hour", st)
    st, _, _ = call(toks["KU"], "/api/v1/platform/operations/chargers/21")
    check(st == 404, "a Mall charger id is not visible from KU", st)

    # -------------------------------------------------------------- KU unchanged
    from scripts.db_fingerprint import fingerprint
    before = json.loads((ROOT / "evidence/runtime/v21_5/ku_fingerprint_before_v21_5.json").read_text())
    now = fingerprint(ENV["KU_DATABASE_URL"])
    # ku_lab_replay_state is the KU Model Lab's own replay CLOCK (UI state: mode / cutoff / revealed months / updated_at), which
    # the KU screens and the iOS decode harness set and reset through the normal KU API. It holds no measurement; its row
    # count must not change. Every other table — all meter data and imported records — must be byte-identical.
    ui_state = {"ku_lab_replay_state"}
    changed = [t for t, v in before["tables"].items() if now["tables"].get(t) != v]
    data_changed = [t for t in changed if t not in ui_state]
    check(not data_changed, f"evision_ku data unchanged ({len(before['tables']) - len(ui_state)} data tables, "
                            f"{sum(v['rows'] for t, v in before['tables'].items() if t not in ui_state)} rows identical)", data_changed)
    check(all(now["tables"][t]["rows"] == before["tables"][t]["rows"] for t in ui_state),
          "KU Model Lab replay clock: same rows (state may be set/reset by the KU screens)",
          "changed" if set(changed) & ui_state else "unchanged")

    failed = [r for r in results if not r[0]]
    out = ROOT / "evidence/runtime/v21_5/v21_live_check.json"
    out.write_text(json.dumps({"checked_at": datetime.now(timezone.utc).isoformat(), "base": BASE, "passed": len(results) - len(failed),
                               "failed": len(failed), "results": [{"ok": a, "check": b, "detail": c} for a, b, c in results]}, indent=1))
    print(f"\nRESULT: {'PASS' if not failed else 'FAIL'} — {len(results) - len(failed)} passed, {len(failed)} failed → {out.relative_to(ROOT)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())

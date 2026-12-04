#!/usr/bin/env python3
"""Live end-to-end check of the v19.2 forecast-update path on the running backend (virtual site, SIMULATED data).

    ./EVision.command start --no-xcode --no-browser
    .venv/bin/python tests/forecast_update_live_check.py [--reset-after]

What it does (scenario numbers from the v19.2 request §6):
  * pauses the simulated data source, then posts ONE reading two hours after the site clock, so the hour in between is
    MISSING (S2–S4). The injected reading is labelled ACCEPTANCE_TEST in its data source;
  * issues the forecast update for that reading with the simulator service's own code path (S6), then lets the running
    simulator service add the next hour automatically (step) and forecast it (automatic update, S15 simulator auth);
  * checks the forecast-history API: gap kept, earlier forecasts for the new hour scored at their own horizons (S5),
    updated forecasts issued at the new clock only (S6), earlier vintages unchanged (S7), accuracy (S9);
  * duplicates, conflicting, late and invalid readings are rejected without filling the gap (S10);
  * explanations contain no invented contributions (S13); CO₂e categories (S12); KU stays monthly (S11);
    tenant isolation (S14); /health identity and the launcher's credential check (S15).
The injected gap stays in the simulated live history unless --reset-after is given (reset keeps the synthetic history and
removes every live simulated hour). evision_ku is never written. Evidence: evidence/runtime/v19_2/forecast_update_live_check.json
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE = os.environ.get("EVISION_API_BASE", "http://127.0.0.1:8000")
ENV = {}
for line in (ROOT / ".env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip("'\"")
H = timedelta(hours=1)
results: list[tuple[bool, str, str]] = []
TEST_SOURCE = "ACCEPTANCE_TEST forecast-update live check (v19.2)"


def check(ok, text, detail=""):
    results.append((bool(ok), text, str(detail)))
    print(f"  [{'PASS' if ok else 'FAIL'}] {text}{(' — ' + str(detail)) if detail != '' else ''}")


def login(org):
    body = json.dumps({"organization": org, "email": ENV[f"{org}_LOGIN_EMAIL"], "password": ENV[f"{org}_LOGIN_PASSWORD"]}).encode()
    return json.load(urllib.request.urlopen(urllib.request.Request(BASE + "/api/v1/auth/login", data=body, headers={"Content-Type": "application/json"})))["access_token"]


def call(tok, path, params=None, method="GET", body=None):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Content-Type": "application/json"}
    if tok:
        headers["Authorization"] = "Bearer " + tok
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method, headers=headers)
    try:
        r = urllib.request.urlopen(req, timeout=180)
        return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:  # noqa: BLE001
            return e.code, None


def iso(t: datetime) -> str:
    return t.isoformat()


def keys(o):
    if isinstance(o, dict):
        return set(o) | set().union(*(keys(v) for v in o.values()))
    if isinstance(o, list):
        return set().union(*(keys(v) for v in o)) if o else set()
    return set()


def post_hour(tok, t, kwh, source=TEST_SOURCE, drift=None):
    # drift_offset continues the generator state of the clock's reading, so the running simulator can add the next hour.
    rec = {"timestamp_hour": iso(t), "energy_kwh": kwh, "data_kind": "SIMULATED_LOGGER_SERVICE", "data_source": source}
    if drift is not None:
        rec["drift_offset"] = drift
    return call(tok, "/api/v1/team1/simulator/hours", method="POST",
                body={"site_id": "OTHERCOMPANY_MAIN", "source_id": "ALIA_LOGGER_SIMULATOR", "record": rec})


def wait_batch(tok, clock_iso, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        _, h = call(tok, "/api/v1/site/forecast-history", {"window": "24h", "horizon": 1})
        if h and h.get("clock") == clock_iso and h["freshness"]["forecast_matches_latest_reading"]:
            return h
        time.sleep(1.0)
    return None


def main():
    reset_after = "--reset-after" in sys.argv
    t, k = login("OTHERCOMPANY"), login("KU")
    print("v19.2 forecast-update live check")

    # ---- S15 identity + launcher credential check
    code, health = call(None, "/health")
    from app.instance import EVISION_RELEASE, INSTANCE_ID
    check(code == 200 and health.get("service") == "EVision" and health.get("release") == EVISION_RELEASE and health.get("instance_id") == INSTANCE_ID,
          "S15 /health identifies this EVision copy (service, release, instance id)", health.get("release"))
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "launcher_backend_check.py"), "--port", BASE.rsplit(":", 1)[1], "--probe", "--login-check"],
                         capture_output=True, text=True).stdout
    check("STATE=CURRENT" in out and "LOGIN_OTHERCOMPANY=OK" in out and "LOGIN_KU=OK" in out, "S15 launcher probe: CURRENT; both logins OK", out.replace("\n", " "))
    check(ENV.get("OTHERCOMPANY_LOGIN_PASSWORD", "x") not in out and ENV.get("KU_LOGIN_PASSWORD", "x") not in out, "S15 launcher check prints no password")

    # ---- pause and find the clock
    _, ctl0 = call(t, "/api/v1/site/control")
    was_playing = ctl0["status"] == "PLAYING"
    call(t, "/api/v1/site/control", method="POST", body={"action": "pause"})
    time.sleep(max(2.0, float(ctl0["seconds_per_hour"]) + 1.0))
    _, ctl = call(t, "/api/v1/site/control")
    clock = datetime.fromisoformat(ctl["simulated_clock"])
    h0 = wait_batch(t, iso(clock), 60)
    check(h0 is not None, "S1 baseline: forecasts exist for the latest reading before the test", iso(clock))
    pre = {r["target_hour_end"]: [(v["forecast_id"], v["p50_kwh"]) for v in r["vintages"]] for r in (h0 or {}).get("revisions", [])}

    # ---- S2/S3: the next-but-one hour arrives, the hour in between is missing
    gap_t, new_t = clock + H, clock + 2 * H
    _, hours = call(t, "/api/v1/team1/simulator/hours", {"site_id": "OTHERCOMPANY_MAIN", "limit": 5000})
    by_t = {datetime.fromisoformat(r["timestamp_hour"]): r for r in hours}
    ref = by_t.get(new_t - 24 * H) or by_t[clock]
    new_kwh = round(float(ref["energy_kwh"]), 2)
    code, res = post_hour(t, new_t, new_kwh, drift=by_t[clock].get("drift_offset"))
    check(code == 200 and res.get("status") == "accepted" and "MISSING_HOURS_BEFORE:1" in (res.get("flags") or []),
          "S2 new reading accepted, flagged with 1 missing hour before it", res.get("flags"))

    # ---- S10 duplicates / conflicts / late / invalid
    code, dup = post_hour(t, new_t, new_kwh, drift=by_t[clock].get("drift_offset"))
    check(dup.get("status") == "duplicate", "S10 identical re-send is an idempotent duplicate", dup.get("validation_result"))
    code, conf = post_hour(t, new_t, new_kwh + 1.0)
    check(conf.get("status") == "quarantined" and "CONFLICTING_DUPLICATE_HOUR" in conf.get("reasons", []), "S10 conflicting value for a stored hour is quarantined")
    code, late = post_hour(t, gap_t, new_kwh)
    check(late.get("status") == "quarantined" and "LATE_OR_REPLAYED_TIMESTAMP" in late.get("reasons", []), "S10/S4 a late reading cannot fill the missing hour")
    code, neg = post_hour(t, new_t + H, -2.0)
    check(neg.get("status") == "quarantined" and "NEGATIVE_ENERGY" in neg.get("reasons", []), "S10 negative energy is quarantined")

    # ---- S6: forecast update for the new reading, with the simulator service's own code path
    from simulator import team1_simulator_service as svc
    client = svc.EvisionApiClient(base_url=BASE, organization="OTHERCOMPANY")
    rows, model, state = svc.process_latest(client, "OTHERCOMPANY_MAIN", 60)
    check(state["origin"] and datetime.fromisoformat(state["origin"]) == new_t, "S6 forecast update issued at the new reading (origin = new clock)", state["origin"])
    check(datetime.fromisoformat(model.training_origin) <= new_t, "S6 model trained only on readings up to the clock", model.training_origin)

    h = wait_batch(t, iso(new_t), 30)
    check(h is not None, "S8 forecast-history serves the updated clock and matching forecasts")
    slot = next((s for s in h["observed"] if s["t"] == iso(gap_t)), None)
    check(slot and slot["status"] == "MISSING" and slot["kwh"] is None, "S3/S4 the skipped hour is MISSING with no value (not zero)")
    check(h["missing_count"] >= 1 and iso(gap_t) in h["missing_hours"], "S4 missing hour listed", h["missing_hours"][-3:])
    segs = h["observed_segments"]
    check(segs and segs[-1]["start"] == iso(new_t), "S4 observed line restarts after the gap (no bridging)", segs[-1] if segs else None)
    lc = h["latest_check"]
    hz = sorted(f["horizon_hours"] for f in lc["earlier_forecasts"])
    check(lc["actual_kwh"] == new_kwh and lc["missing_hours_before"] == 1, "S5 latest check uses the new actual and reports the gap")
    check(1 not in hz and set(hz) <= {6, 24} and hz, "S5 earlier forecasts for the new hour are the +6/+24 h ones (no +1 h exists after a missing hour)", hz)
    errs_ok = all(f["status"] == "SCORED" and abs(f["error_kwh"] - (new_kwh - f["p50_kwh"])) < 1e-3 for f in lc["earlier_forecasts"])
    check(errs_ok, "S5 errors = actual − P50 at each forecast's own horizon")
    upd = lc["updated_forecasts"]
    check([f["origin"] for f in upd] == [iso(new_t)] * 3 and [f["horizon_hours"] for f in upd] == [1, 6, 24],
          "S6 updated +1/+6/+24 h forecasts issued at the new clock", [f["target_hour_end"] for f in upd])
    allf = [f for r in h["revisions"] for f in r["vintages"]] + h["forecasts"]
    check(all(datetime.fromisoformat(f["origin"]) <= new_t for f in allf), "S6 no forecast with an origin after the clock is exposed")
    post_rev = {r["target_hour_end"]: {fid: p for fid, p in [(v["forecast_id"], v["p50_kwh"]) for v in r["vintages"]]} for r in h["revisions"]}
    preserved = all(all(post_rev.get(tgt, {}).get(fid) == p for fid, p in vs) for tgt, vs in pre.items() if tgt in post_rev)
    check(preserved, "S7 earlier forecast vintages are preserved unchanged")
    nxt = next((r for r in h["revisions"] if r["target_hour_end"] == iso(new_t + H)), None)
    check(nxt and nxt["updated"]["origin"] == iso(new_t) and len(nxt["vintages"]) >= 2, "S7 next target shows previous and updated forecasts for the same hour",
          [(v["horizon_hours"], v["origin"]) for v in (nxt or {}).get("vintages", [])])
    a = h["accuracy"]["window"]
    sc = [f for f in h["forecasts"] if f["status"] == "SCORED"]
    mae = round(sum(abs(f["error_kwh"]) for f in sc) / len(sc), 4) if sc else None
    check(a["n"] == len(sc) and (mae is None or abs(a["mae_kwh"] - mae) < 1e-3), "S9 accuracy recomputed independently", (a["n"], a["mae_kwh"], mae))
    h6 = call(t, "/api/v1/site/forecast-history", {"window": "24h", "horizon": 6})[1]
    st6 = {f["target_hour_end"]: f["status"] for f in h6["forecasts"]}
    check(st6.get(iso(gap_t)) == "ACTUAL_MISSING" and st6.get(iso(new_t)) == "SCORED", "S9 +6 h: missing hour unscored, new hour scored")

    # ---- automatic update by the running simulator service (step one hour)
    call(t, "/api/v1/site/control", method="POST", body={"action": "step", "steps": 1})
    h2 = wait_batch(t, iso(new_t + H), 90)
    check(h2 is not None, "S15 running simulator authenticated, added the next hour and forecast it automatically", iso(new_t + H))
    if h2:
        lc2 = h2["latest_check"]
        one = next((f for f in lc2["earlier_forecasts"] if f["horizon_hours"] == 1), None)
        check(one and one["origin"] == iso(new_t) and one["status"] == "SCORED", "S5 the +1 h forecast issued after the injected reading is scored automatically")
        still = next((s for s in h2["observed"] if s["t"] == iso(gap_t)), None)
        check(still and still["status"] == "MISSING", "S4 gap still preserved after further readings")
        check(h2["freshness"]["service_status"] == "RUNNING", "S15 simulator service status RUNNING after the automatic update", h2["freshness"]["service_status"])

    # ---- windows
    for w, n in (("7d", 168), ("30d", 720)):
        _, hw = call(t, "/api/v1/site/forecast-history", {"window": w, "horizon": 24})
        check(hw["window"]["hours"] == n and len(hw["observed"]) == n and all(f["horizon_hours"] == 24 for f in hw["forecasts"]),
              f"window {w}: {n} hourly slots, one horizon only")
    code, _ = call(t, "/api/v1/site/forecast-history", {"window": "12h"})
    check(code == 422, "invalid window rejected (422)")

    # ---- S13 explanations
    for hh in (1, 6, 24):
        code, x = call(t, "/api/v1/site/explain/forecast", {"horizon": hh})
        bad = [kk for kk in keys(x or {}) if "shap" in kk.lower() or "contribution" in kk.lower()]
        check(code == 200 and x.get("available") and not bad and "SHAP values" in x.get("not_provided", []),
              f"S13 Why this forecast? +{hh} h: available, no SHAP / contribution fields", bad)
        imp = x.get("importance", {})
        if imp.get("available"):
            check(imp["groups"] and "not a breakdown of one" in imp["interpretation"] and imp["model_run_id"] == x["model"]["run_id"],
                  f"S13 +{hh} h importance is a model-level permutation result for the same run")
        else:
            check(bool(imp.get("reason")), f"S13 +{hh} h importance unavailable with a stated reason", imp.get("reason"))
    code, x1 = call(t, "/api/v1/site/explain/forecast", {"horizon": 1})
    check(x1["data"]["input_window"]["missing_hours"] >= 1, "S13 explanation reports missing input hours", x1["data"]["input_window"]["missing_hours"])
    code, d = call(t, "/api/v1/site/explain/decision")
    check(code == 200 and d["short_term"]["action"] in ("MONITOR", "ABSTAIN") and "INVEST" not in json.dumps(d["short_term"]).replace("investment", ""),
          "S13 Why this decision? short-term MONITOR/ABSTAIN, never INVEST", d["short_term"]["action"])

    # ---- S12 CO2e categories
    _, ops = call(t, "/api/v1/site/operations")
    c = ops["co2"]
    cats = [c[x]["category"] for x in ("historical", "forecast", "scenario")]
    check(cats == ["HISTORICAL_ESTIMATED", "FORECAST_ESTIMATED", "SCENARIO_PROJECTED"], "S12 three separate CO₂e categories", cats)
    ef = c["factor"]["value_kg_per_kwh"]
    fcs = ops["forecasts"]
    check(all(abs(f["co2_kg_p50"] - round(f["p50_kwh"] * ef, 3)) < 1e-3 for f in c["forecast"]["target_hours"] for f in [f]) and len(c["forecast"]["target_hours"]) == len(fcs),
          "S12 forecast CO₂e = forecast kWh × factor, per target hour (not summed)")
    d0 = c["historical"]["daily"][-1]
    check(abs(d0["co2_kg"] - round(d0["kwh"] * ef, 2)) < 0.011, "S12 historical CO₂e = recorded kWh × factor")
    check(c["factor"]["configurable"] and c["factor"]["year"] and not c["factor"]["real_time"], "S12 factor metadata: year, configurable, not real-time")
    code, acn = call(t, "/api/v1/research/acn/evaluation", {"reconstruction": "ACN_constrained", "horizon": 1})
    check(code == 200 and "HYPOTHETICAL" in acn["emissions_proxy_total"]["label"], "S12 ACN CO₂e labelled HYPOTHETICAL (UAE factor on US data)")

    # ---- S11 KU monthly only; S14 isolation
    for campus in ("MAIN", "SAN"):
        _, ku = call(k, "/api/v1/ku/operations", {"campus": campus})
        months_ok = all(len(m["month"]) == 7 and m["month"][4] == "-" for m in ku["series"])
        check(months_ok and "daily" not in ku["co2"]["historical"] and "target_hours" not in ku["co2"]["forecast"]
              and "MONTHLY" in ku["co2"]["historical"]["basis"], f"S11 KU {campus}: monthly series and monthly CO₂e only (no hourly values)")
        _, kd = call(k, "/api/v1/ku/explain/decision", {"campus": campus})
        check(kd["short_term"] is None and "monthly" in kd["short_term_note"].lower(), f"S11 KU {campus}: no hourly short-term decision claimed")
    for tok, path, params, who in ((k, "/api/v1/site/forecast-history", None, "KU→site history"), (k, "/api/v1/site/explain/forecast", None, "KU→site explain"),
                                   (t, "/api/v1/ku/operations", {"campus": "MAIN"}, "External→KU ops"), (t, "/api/v1/ku/explain/decision", {"campus": "MAIN"}, "External→KU explain")):
        code, _ = call(tok, path, params)
        check(code == 403, f"S14 tenant isolation: {who} is 403", code)
    code, _ = call(None, "/api/v1/site/forecast-history")
    check(code == 401, "S14 no token → 401", code)
    code, _ = call(t + "x", "/api/v1/site/explain/decision")
    check(code == 401, "S14 tampered token → 401", code)

    # ---- restore
    if reset_after:
        call(t, "/api/v1/site/control", method="POST", body={"action": "reset", "confirm": True})
        print("  (reset: live simulated hours removed; synthetic history kept)")
    if was_playing:
        call(t, "/api/v1/site/control", method="POST", body={"action": "play"})

    passed = sum(1 for r in results if r[0])
    print(f"RESULT: {passed}/{len(results)} passed")
    out_dir = ROOT / "evidence" / "runtime" / "v19_2"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "forecast_update_live_check.json").write_text(json.dumps(
        {"generated": datetime.now().isoformat(), "passed": passed, "total": len(results), "clock_before": iso(clock),
         "injected_reading": iso(new_t), "missing_hour": iso(gap_t), "reset_after": reset_after,
         "results": [{"ok": a, "check": b, "detail": c} for a, b, c in results]}, indent=1))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

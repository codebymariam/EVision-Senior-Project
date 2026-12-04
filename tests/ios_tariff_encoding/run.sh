#!/usr/bin/env bash
# Encodes tariff drafts with the iPad app's REAL PlatTariffDraft (PlatformModels.swift) and posts each to the running backend's
# /api/v1/platform/tariffs/preview (validates and prices; stores nothing). Expected: 200 for fixed/hourly/weekly/free, 422 for "bad".
#   SWIFTC=swiftc bash tests/ios_tariff_encoding/run.sh      (EVision running)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."; W="$(mktemp -d)"
# v21.5: fetch each workspace's /tariffs (the editor's prefilled form) first
"${PYTHON:-$ROOT/.venv/bin/python}" - "$W" "$ROOT" <<'PY'
import json, os, sys, urllib.request
w, root = sys.argv[1], sys.argv[2]
env = {}
for l in open(os.path.join(root, ".env")):
    if "=" in l and not l.startswith("#"):
        k, v = l.strip().split("=", 1); env[k] = v.strip("\"'")
base = env.get("EVISION_API_BASE", "http://127.0.0.1:8000")
for org in ("KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY"):
    r = urllib.request.Request(base + "/api/v1/auth/login", data=json.dumps({"organization": org, "email": env[org + "_LOGIN_EMAIL"],
                               "password": env[org + "_LOGIN_PASSWORD"]}).encode(), headers={"Content-Type": "application/json"})
    tok = json.loads(urllib.request.urlopen(r).read())["access_token"]
    r = urllib.request.Request(base + "/api/v1/platform/tariffs", headers={"Authorization": "Bearer " + tok})
    open(os.path.join(w, f"tariffs_{org}.json"), "wb").write(urllib.request.urlopen(r).read())
PY
"${SWIFTC:-swiftc}" -swift-version 5 "$ROOT/ios/EVIntelligence/EVIntelligence/PlatformModels.swift" "$HERE/main.swift" -o "$W/enc"
"$W/enc" "$W"
"${PYTHON:-$ROOT/.venv/bin/python}" - "$W" "$ROOT" <<'PY'
import glob, json, os, sys, urllib.request, urllib.error
w, root = sys.argv[1], sys.argv[2]
env = {}
for l in open(os.path.join(root, ".env")):
    if "=" in l and not l.startswith("#"):
        k, v = l.strip().split("=", 1); env[k] = v.strip("\"'")
base = env.get("EVISION_API_BASE", "http://127.0.0.1:8000")
def call(tok, path, body):
    h = {"Content-Type": "application/json"}
    if tok: h["Authorization"] = "Bearer " + tok
    r = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=h)
    try:
        with urllib.request.urlopen(r) as x: return x.status, json.loads(x.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
fails = 0
for org in ("KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY"):
    st, l = call(None, "/api/v1/auth/login", {"organization": org, "email": env[org + "_LOGIN_EMAIL"], "password": env[org + "_LOGIN_PASSWORD"]})
    # v21.5: the prefilled editor, unchanged, must reproduce the active tariff exactly (0 hours different)
    pre = json.load(open(f"{w}/prefill_{org}.json"))
    act = json.load(open(f"{w}/tariffs_{org}.json"))["active"]
    st, b = call(l["access_token"], "/api/v1/platform/tariffs/compare-reference", pre)
    active_key = next((o for o in b.get("options", []) if o.startswith("Active")), None)
    same = st == 200 and active_key and all(abs(h["Edited"] - h[active_key]) < 1e-9 for h in b["hours"])
    ok = bool(same) and (pre["mode"] == "FREE") == (act["mode"] == "FREE")
    fails += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {org:<13} prefill HTTP {st} mode {pre['mode']:<7} = active v{act['version']} {act['mode']} in 24/24 hours")
    for f in sorted(glob.glob(w + "/*.json")):
        if os.path.basename(f).startswith(("tariffs_", "prefill_")):
            continue
        name = os.path.basename(f)[:-5]
        st, b = call(l["access_token"], "/api/v1/platform/tariffs/preview", json.load(open(f)))
        ok = st == (422 if name == "bad" else 200)
        fails += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {org:<13} {name:<7} HTTP {st} {(b.get('description') or b.get('detail') or '')[:90]}")
print("RESULT:", "PASS" if not fails else f"FAIL {fails}")
sys.exit(1 if fails else 0)
PY

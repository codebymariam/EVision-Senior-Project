#!/usr/bin/env bash
# Non-destructive behaviour check for EVision.command (runs on macOS or Linux).
# It starts/stops only EVision's own processes and never resets a database.
# Usage: bash tests/launcher_check.sh   (EVision must not already be running)
set -u
cd "$(dirname "$0")/.." || exit 1
L=./EVision.command
pass=0; failn=0
check() { if eval "$2"; then echo "[PASS] $1"; pass=$((pass+1)); else echo "[FAIL] $1"; failn=$((failn+1)); fi; }
$L stop >/dev/null 2>&1
.venv/bin/python scripts/db_fingerprint.py --which KU --exclude-ku-lab --out .runtime/ku_legacy_launcher_before.json >/dev/null 2>&1
imports_before="$(grep -c 'KU monthly import:' logs/ku_lab.log 2>/dev/null)"; imports_before="${imports_before:-0}"   # v19.2: grep -c already prints 0 (no '|| echo 0')
out="$($L start --no-xcode --no-browser < /dev/null 2>&1)"
check "start: backend healthy" 'echo "$out" | grep -q "Backend health: OK"'
check "start: simulator running" 'echo "$out" | grep -q "^Simulator: RUNNING"'
check "start: PID files written" '[ -s .runtime/backend.pid ] && [ -s .runtime/simulator.pid ]'
check "start: logs written" '[ -s logs/backend.log ] && [ -s logs/simulator.log ]'
check "start: databases checked, KU never reset" 'echo "$out" | grep -q "evision_ku: present (never reset; existing KU tables are not modified)"'
check "start: KU Model Lab ready (additive setup)" 'echo "$out" | grep -q "^KU Model Lab: READY"'
check "start: KU monthly data not re-imported on ordinary start" '[ "$(grep -c "KU monthly import:" logs/ku_lab.log)" = "$imports_before" ] || [ "$imports_before" = "0" ]'
check "start: External Research not reset" 'echo "$out" | grep -q "not reset on start"'
check "start: summary block" 'echo "$out" | grep -q "EVision is ready." && echo "$out" | grep -q "Simulator URL:" && echo "$out" | grep -q "Physical iPad URL:"'
b1="$(cat .runtime/backend.pid)"; s1="$(cat .runtime/simulator.pid)"
out2="$($L start --no-xcode --no-browser < /dev/null 2>&1)"
check "second start: no duplicate backend" 'echo "$out2" | grep -q "Backend already running (PID $b1)" && [ "$(cat .runtime/backend.pid)" = "$b1" ]'
check "second start: no duplicate simulator" 'echo "$out2" | grep -q "Simulator already running (PID $s1)" && [ "$(ps -eo command | grep -c "[p]ython.*team1_simulator_service.py --organization")" = "1" ]'
st="$($L status 2>&1)"
check "status: reports PostgreSQL, backend, simulator, health, DB readiness" 'echo "$st" | grep -q "PostgreSQL: RUNNING" && echo "$st" | grep -q "Backend: RUNNING" && echo "$st" | grep -q "Simulator: RUNNING" && echo "$st" | grep -q "Backend health: OK" && echo "$st" | grep -q "Database readiness: evision_ku=READY"'
check "status: reports KU Model Lab readiness" 'echo "$st" | grep -q "KU Model Lab: READY"'
check "status: v21 history and platform databases ready" 'echo "$st" | grep -q "evision_mall_history=READY (56605)" && echo "$st" | grep -q "evision_bus_station=READY (60809)" && echo "$st" | grep -q "evision_government_agency=READY (36551)" && echo "$st" | grep -q "evision_platform=READY"'
check "status: retired simulated Mall not started, reported as legacy" 'echo "$st" | grep -q "Legacy Mall simulator: not started" && ! ps -eo command | grep -q "[m]all_simulator_service.py"'
check "start: five sign-ins checked" 'echo "$out" | grep -q "Sign-in check: Khalifa University OK · External Research OK · Mall OK · Bus Station OK · Government Agency OK"'
sleep 300 & decoy=$!
cp .runtime/simulator.pid /tmp/evision_sim_pid.bak; echo "$decoy" > .runtime/simulator.pid
$L stop >/dev/null 2>&1
check "stop: never kills a process that is not EVision's (decoy PID survives)" 'kill -0 $decoy 2>/dev/null'
kill "$decoy" 2>/dev/null; kill "$s1" 2>/dev/null; sleep 1
check "stop: backend stopped" '! kill -0 $b1 2>/dev/null && [ ! -f .runtime/backend.pid ]'
check "stop: health no longer answers" '! curl -fsS --max-time 2 http://127.0.0.1:8000/health >/dev/null 2>&1'
out3="$($L restart --no-xcode --no-browser < /dev/null 2>&1)"
check "restart: healthy again" 'echo "$out3" | grep -q "Backend health: OK"'
$L stop >/dev/null 2>&1
check "pre-existing KU tables unchanged by start/stop/restart (KU Model Lab tables excluded)" '.venv/bin/python scripts/db_fingerprint.py --which KU --exclude-ku-lab --compare .runtime/ku_legacy_launcher_before.json >/dev/null 2>&1'
echo "RESULT: $pass passed, $failn failed"
[ $failn -eq 0 ]

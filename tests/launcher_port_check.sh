#!/usr/bin/env bash
# v19.2 non-destructive check: EVision.command identifies who owns the backend port and never stops foreign programs.
# Uses two harmless stand-in servers on the EVision port (an "older EVision" /health and a non-EVision web server).
# Usage: bash tests/launcher_port_check.sh   (stops this copy of EVision first; restarts it at the end)
set -u
cd "$(dirname "$0")/.." || exit 1
L=./EVision.command
PORT="$(grep -E '^EVISION_BACKEND_PORT=' .env 2>/dev/null | tail -n1 | cut -d= -f2)"; PORT="${PORT:-8000}"
pass=0; failn=0
check() { if eval "$2"; then echo "[PASS] $1"; pass=$((pass+1)); else echo "[FAIL] $1"; failn=$((failn+1)); fi; }
fake() {  # fake KIND -> starts a stand-in server, prints its PID
  .venv/bin/python - "$1" "$PORT" <<'PY' >/dev/null 2>&1 &
import http.server, json, sys
kind, port = sys.argv[1], int(sys.argv[2])
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if kind == "old" and self.path == "/health":
            body = json.dumps({"api": "healthy", "databases": {"KU": "connected", "OTHERCOMPANY": "connected"}}).encode(); code = 200
        else:
            body = b"<html>not EVision</html>"; code = 404
        self.send_response(code); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        self.send_response(401); self.end_headers()
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
PY
  echo $!
}
$L stop >/dev/null 2>&1; sleep 1
f1="$(fake old)"; sleep 1.5
out="$($L start --no-xcode --no-browser < /dev/null 2>&1)"; rc=$?
check "older EVision on the port: start refuses (non-zero exit)" '[ $rc -ne 0 ]'
check "older EVision on the port: identified as a DIFFERENT EVision backend" 'echo "$out" | grep -q "DIFFERENT EVision backend (release before-19.2"'
check "older EVision on the port: owner PID and folder shown" 'echo "$out" | grep -q "PID $f1"'
check "older EVision on the port: safe recovery steps shown" 'echo "$out" | grep -q "Safe ways to continue" && echo "$out" | grep -q "EVISION_BACKEND_PORT"'
check "older EVision on the port: nothing was stopped (non-interactive)" 'kill -0 $f1 2>/dev/null'
check "no simulator started against the wrong backend" '! [ -s .runtime/simulator.pid ] || ! kill -0 "$(cat .runtime/simulator.pid)" 2>/dev/null'
kill "$f1" 2>/dev/null; sleep 1
f2="$(fake other)"; sleep 1.5
out="$($L start --no-xcode --no-browser < /dev/null 2>&1)"; rc=$?
check "other program on the port: start refuses" '[ $rc -ne 0 ] && echo "$out" | grep -q "not an EVision backend"'
check "other program on the port: never stopped by EVision" 'kill -0 $f2 2>/dev/null && echo "$out" | grep -q "EVision never stops programs it did not start"'
kill "$f2" 2>/dev/null; sleep 1
out="$($L start --no-xcode --no-browser < /dev/null 2>&1)"; rc=$?
check "free port: starts, health identifies this folder" 'echo "$out" | grep -q "Backend health: OK (this folder, release"'
check "free port: sign-in check OK for all five workspaces" 'echo "$out" | grep -q "Sign-in check: Khalifa University OK · External Research OK · Mall OK · Bus Station OK · Government Agency OK"'
pw_ext="$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values(".env").get("OTHERCOMPANY_LOGIN_PASSWORD") or "")')"
pw_ku="$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values(".env").get("KU_LOGIN_PASSWORD") or "")')"
check "start output shows no password (hidden; ./EVision.command credentials shows them)" '[ -n "$pw_ext" ] && ! printf "%s" "$out" | grep -qF -- "$pw_ext" && ! printf "%s" "$out" | grep -qF -- "$pw_ku" && echo "$out" | grep -q "hidden — run ./EVision.command credentials"'
check "logs contain no password" '! grep -rqF -- "$pw_ext" logs/ && ! grep -rqF -- "$pw_ku" logs/'
echo "RESULT: $pass passed, $failn failed"
[ $failn -eq 0 ]

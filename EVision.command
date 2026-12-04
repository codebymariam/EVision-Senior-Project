#!/bin/bash
# =============================================================================
#  EVision — one-click launcher (macOS)
#
#  Double-click this file in Finder to start EVision. If EVision is already
#  running, double-clicking shows a small menu instead.
#
#    ./EVision.command                   start (or menu if already running)
#    ./EVision.command start [options]   start everything in the background
#    ./EVision.command stop              stop the EVision backend + simulator
#    ./EVision.command restart [options]
#    ./EVision.command status
#    y      show local development logins
#    ./EVision.command logs [--open]     follow logs (or open them in Console)
#    ./EVision.command reset-external    reset ONLY evision_othercompany + re-import Team 1
#
#  start options:
#    --no-simulator   do not start the simulator service
#    --no-xcode       do not open the Xcode project
#    --no-browser     do not open the /health page in the browser
#    --local-only     bind the backend to 127.0.0.1 (iOS Simulator only, no physical iPad)
#    --legacy-mall-sim also start the retired v20 fictional Mall simulator (isolated legacy test utility; not a workspace)
#
#  Safety:
#    * evision_ku is never reset, dropped or truncated, and its existing tables
#      are never modified. The only KU write is the v18.2 KU Model Lab setup
#      (scripts/init_ku_lab.py): it CREATEs the missing additive ku_lab_* tables
#      and imports the KU facilities monthly rows idempotently (identical rows
#      skipped, conflicting rows rejected — never overwritten).
#    * evision_othercompany is never reset on start. A first-time Team 1
#      import is offered only when it has never been initialised; it is
#      non-destructive and idempotent. A reset happens only through
#      "reset-external", which calls the existing guarded reset script.
#    * stop only signals the PIDs recorded in .runtime/*.pid after checking
#      that they are EVision's own processes. PostgreSQL is never stopped.
#    * The credentials are local development values from .env, not
#      production secrets.
# =============================================================================

set -u

# ---------------------------------------------------------------- locations --
ROOT="$(cd "$(dirname "$0")" && pwd -P)"
cd "$ROOT" || exit 1
RUNTIME_DIR="$ROOT/.runtime"
LOG_DIR="$ROOT/logs"
BACKEND_PID_FILE="$RUNTIME_DIR/backend.pid"
SIMULATOR_PID_FILE="$RUNTIME_DIR/simulator.pid"
BACKEND_LOG="$LOG_DIR/backend.log"
SIMULATOR_LOG="$LOG_DIR/simulator.log"
MALL_SIM_PID_FILE="$RUNTIME_DIR/mall_simulator.pid"
MALL_SIM_LOG="$LOG_DIR/mall_simulator.log"
KU_LAB_PID_FILE="$RUNTIME_DIR/ku_lab_precompute.pid"
KU_LAB_LOG="$LOG_DIR/ku_lab.log"
PY="$ROOT/.venv/bin/python"
XCODE_PROJECT="$ROOT/ios/EVIntelligence/EVIntelligence.xcodeproj"
IS_MAC=0; [ "$(uname -s)" = "Darwin" ] && IS_MAC=1

# -------------------------------------------------------------- appearance --
if [ -t 1 ]; then
  BOLD=$'\033[1m'; DIM=$'\033[2m'; RED=$'\033[31m'; GREEN=$'\033[32m'; YELLOW=$'\033[33m'; RESET=$'\033[0m'
else
  BOLD=""; DIM=""; RED=""; GREEN=""; YELLOW=""; RESET=""
fi
say()  { printf '%s\n' "$*"; }
step() { printf '%s▸ %s%s\n' "$BOLD" "$*" "$RESET"; }
ok()   { printf '  %s✓%s %s\n' "$GREEN" "$RESET" "$*"; }
warn() { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$*"; }
fail() { printf '  %s✗ %s%s\n' "$RED" "$*" "$RESET" >&2; }

interactive() { [ -t 0 ]; }

# confirm "Question" default(Y|N) -> 0 for yes
confirm() {
  local question="$1" default="${2:-N}" answer prompt="[y/N]"
  [ "$default" = "Y" ] && prompt="[Y/n]"
  if ! interactive; then [ "$default" = "Y" ]; return; fi
  printf '  %s %s ' "$question" "$prompt"
  read -r answer
  [ -z "$answer" ] && answer="$default"
  case "$answer" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

pause_if_double_clicked() {
  # Keep the Finder-launched window readable for a moment; harmless in a shell.
  if [ "${EVISION_LAUNCHED_FROM_FINDER:-0}" = "1" ] && interactive; then
    printf '\n%sPress Return to close this window (EVision keeps running in the background).%s ' "$DIM" "$RESET"
    read -r _
  fi
}

# ------------------------------------------------------------- .env access --
env_value() {
  # Last assignment wins; strips surrounding quotes. Never prints anything else.
  [ -f "$ROOT/.env" ] || return 0
  grep -E "^$1=" "$ROOT/.env" | tail -n 1 | cut -d= -f2- | sed -e 's/^["'\'']//' -e 's/["'\'']$//'
}

PORT="${EVISION_BACKEND_PORT:-}"
[ -z "$PORT" ] && PORT="$(env_value EVISION_BACKEND_PORT)"
[ -z "$PORT" ] && PORT=8000
HEALTH_URL="http://127.0.0.1:${PORT}/health"

# --------------------------------------------------------------- processes --
# pid_alive FILE PATTERN -> prints PID and returns 0 if the recorded process is
# alive AND its command line contains PATTERN (protects against PID reuse).
pid_alive() {
  local file="$1" pattern="$2" pid cmd
  [ -f "$file" ] || return 1
  pid="$(tr -cd '0-9' < "$file")"
  [ -n "$pid" ] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  cmd="$(ps -p "$pid" -o command= 2>/dev/null)"
  case "$cmd" in *"$pattern"*) printf '%s' "$pid"; return 0 ;; esac
  return 1
}

backend_pid()   { pid_alive "$BACKEND_PID_FILE" "uvicorn app.main:app"; }

# A simulator service started some other way (e.g. by hand in a Terminal).
# Only real Python processes running the service count — not editors, tail,
# grep or shells whose command line merely mentions the file name.
find_other_simulator() {
  local pid cmd
  for pid in $(pgrep -f 'team1_simulator_service.py' 2>/dev/null); do
    [ "$pid" = "$$" ] && continue
    cmd="$(ps -p "$pid" -o command= 2>/dev/null)"
    case "$cmd" in
      *python*" "*team1_simulator_service.py*)
        case "$cmd" in *bash*|*grep*|*tail*|*less*|*vim*|*nano*) continue ;; esac
        printf '%s' "$pid"; return 0 ;;
    esac
  done
  return 1
}
simulator_pid() { pid_alive "$SIMULATOR_PID_FILE" "team1_simulator_service.py"; }

health_ok() {
  local body
  body="$(curl -fsS --max-time 3 "$HEALTH_URL" 2>/dev/null)" || return 1
  case "$body" in *healthy*) return 0 ;; esac
  return 1
}

rotate_log() {
  local file="$1" size
  [ -f "$file" ] || return 0
  size="$(wc -c < "$file" | tr -d ' ')"
  if [ "${size:-0}" -gt 5242880 ]; then mv -f "$file" "$file.1"; fi
}

# launch_detached PIDFILE LOGFILE CMD... : runs CMD in its own session
# (setsid via Python), immune to the Terminal window closing (nohup), with
# stdin detached, output appended to LOGFILE and its PID written to PIDFILE.
launch_detached() {
  local pidfile="$1" logfile="$2"; shift 2
  mkdir -p "$RUNTIME_DIR" "$LOG_DIR"
  rotate_log "$logfile"
  printf '\n===== %s  %s =====\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$logfile"
  (
    nohup "$PY" -c 'import os, sys
try:
    os.setsid()
except OSError:
    pass
os.execv(sys.argv[1], sys.argv[1:])' "$@" < /dev/null >> "$logfile" 2>&1 &
    echo $! > "$pidfile"
  )
}

# stop_process NAME PIDFILE PATTERN
stop_process() {
  local name="$1" file="$2" pattern="$3" pid i
  if ! pid="$(pid_alive "$file" "$pattern")"; then
    rm -f "$file"
    ok "$name: not running"
    return 0
  fi
  kill -TERM "$pid" 2>/dev/null
  i=0
  while kill -0 "$pid" 2>/dev/null && [ $i -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
  if kill -0 "$pid" 2>/dev/null; then
    warn "$name (PID $pid) did not stop after 10 s; forcing"
    kill -KILL "$pid" 2>/dev/null
  fi
  rm -f "$file"
  ok "$name stopped (PID $pid)"
}

# ---------------------------------------------------------------- network --
lan_ip() {
  local ip="" iface
  if [ $IS_MAC -eq 1 ]; then
    iface="$(route -n get default 2>/dev/null | awk '/interface:/{print $2; exit}')"
    for candidate in $iface en0 en1 en2 en3 en4 en5 en6 en7 en8; do
      ip="$(ipconfig getifaddr "$candidate" 2>/dev/null)"
      [ -n "$ip" ] && break
    done
  else
    ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
  fi
  printf '%s' "$ip"
}

# --------------------------------------------------------------- PostgreSQL --
add_postgres_paths() {
  local dir
  for dir in /Applications/Postgres.app/Contents/Versions/latest/bin "$HOME/Applications/Postgres.app/Contents/Versions/latest/bin" \
             /opt/homebrew/opt/postgresql@16/bin /opt/homebrew/bin /usr/local/opt/postgresql@16/bin /usr/local/bin; do
    [ -d "$dir" ] && case ":$PATH:" in *":$dir:"*) ;; *) PATH="$PATH:$dir" ;; esac
  done
  export PATH
}

postgres_ready() {
  if command -v pg_isready >/dev/null 2>&1; then
    pg_isready -q 2>/dev/null && return 0
    pg_isready -q -h localhost 2>/dev/null && return 0
    return 1
  fi
  # No client tools on PATH: fall back to the read-only Python probe.
  [ -x "$PY" ] && "$PY" "$ROOT/scripts/launcher_db_check.py" 2>/dev/null | grep -Eq '^KU_DB=(READY|MISSING)$'
}

postgres_app_path() {
  local path
  for path in /Applications/Postgres.app "$HOME/Applications/Postgres.app"; do
    [ -d "$path" ] && { printf '%s' "$path"; return 0; }
  done
  return 1
}

ensure_postgres() {
  step "PostgreSQL"
  add_postgres_paths
  if postgres_ready; then ok "PostgreSQL: RUNNING"; return 0; fi
  local app started=0 i
  if [ $IS_MAC -eq 1 ] && app="$(postgres_app_path)"; then
    say "  Starting Postgres.app…"
    open -a "$app" && started=1
  elif [ $IS_MAC -eq 1 ] && command -v brew >/dev/null 2>&1 && brew list postgresql@16 >/dev/null 2>&1; then
    say "  Starting Homebrew postgresql@16…"
    brew services start postgresql@16 >/dev/null 2>&1 && started=1
  elif command -v pg_ctlcluster >/dev/null 2>&1; then
    pg_ctlcluster 16 main start >/dev/null 2>&1 && started=1
  fi
  if [ $started -eq 0 ]; then
    fail "PostgreSQL is not running and no Postgres.app / Homebrew postgresql@16 was found."
    say  "    Install Postgres.app (https://postgresapp.com) or: brew install postgresql@16"
    return 1
  fi
  i=0
  while [ $i -lt 60 ]; do
    if postgres_ready; then ok "PostgreSQL: RUNNING"; return 0; fi
    sleep 1; i=$((i + 1))
  done
  fail "PostgreSQL did not become ready within 60 s."
  [ $IS_MAC -eq 1 ] && say "    In Postgres.app, click Start (or Initialize) and run this launcher again."
  return 1
}

# ---------------------------------------------------------- Python + .env --
ensure_venv() {
  step "Python environment"
  if [ -x "$PY" ] && "$PY" -c 'import fastapi, sqlalchemy, uvicorn' >/dev/null 2>&1; then
    # Re-install only when requirements.txt changed since the last successful install
    # (v18.2 adds statsmodels/scipy pins for the KU Model Lab; versions matter for results).
    req_sha="$(shasum -a 256 "$ROOT/requirements.txt" 2>/dev/null | awk '{print $1}')"
    stamp="$ROOT/.venv/.evision_requirements_sha256"
    if [ ! -f "$stamp" ] || [ "$(cat "$stamp" 2>/dev/null)" != "$req_sha" ] || ! "$PY" -c 'import statsmodels, scipy, openpyxl' >/dev/null 2>&1; then
      say "  Updating .venv to requirements.txt (KU Model Lab: statsmodels 0.15.0, scipy 1.18.1, openpyxl)…"
      "$PY" -m pip install -q -r "$ROOT/requirements.txt" || { fail "pip install -r requirements.txt failed"; return 1; }
      printf '%s' "$req_sha" > "$stamp"
    fi
    ok ".venv ready ($("$PY" --version 2>&1))"
    return 0
  fi
  say "  First run: creating .venv and installing requirements (this takes a few minutes)…"
  if ! bash "$ROOT/setup_mac.sh"; then
    fail "Setup failed. See the messages above (Python 3.11+ required; 3.12 recommended)."
    return 1
  fi
  ok ".venv created"
}

ensure_credentials() {
  step "Local development credentials"
  [ -f "$ROOT/.env" ] || cp "$ROOT/.env.example" "$ROOT/.env"
  # Generates private local passwords only if .env still has placeholders.
  if ! "$PY" "$ROOT/scripts/configure_local_auth.py" > "$RUNTIME_DIR/auth_setup.log" 2>&1; then
    cat "$RUNTIME_DIR/auth_setup.log"
    fail "Could not prepare local credentials in .env"
    return 1
  fi
  if grep -qi "generated" "$RUNTIME_DIR/auth_setup.log"; then
    warn "New local passwords were generated and saved in .env"
  fi
  ok "Credentials present in .env (local development only)"
}

# ----------------------------------------------------------- database check --
DB_KU_DB=""; DB_EXTERNAL_DB=""; DB_SAME_DATABASE=""; DB_EXTERNAL_LAST_IMPORT=""; DB_CONFIG=""; DB_KU_LAB=""; DB_KU_LAB_VINTAGES=""
read_db_state() {
  local key value
  DB_KU_DB=""; DB_EXTERNAL_DB=""; DB_SAME_DATABASE=""; DB_EXTERNAL_LAST_IMPORT=""; DB_CONFIG=""; DB_KU_LAB=""; DB_KU_LAB_VINTAGES=""
  DB_MALL_DB=""; DB_MALL_HOURS=""; DB_SECURITY_DB=""; DB_SECURITY_EVENTS=""
  DB_HIST_MALL=""; DB_HIST_BUS=""; DB_HIST_GOV=""; DB_PLATFORM=""; DB_N_MALL=""; DB_N_BUS=""; DB_N_GOV=""
  while IFS='=' read -r key value; do
    case "$key" in KU_DB) DB_KU_DB="$value" ;; EXTERNAL_DB) DB_EXTERNAL_DB="$value" ;;
      SAME_DATABASE) DB_SAME_DATABASE="$value" ;; EXTERNAL_LAST_IMPORT) DB_EXTERNAL_LAST_IMPORT="$value" ;;
      CONFIG) DB_CONFIG="$value" ;; KU_LAB) DB_KU_LAB="$value" ;; KU_LAB_FORECAST_VINTAGES) DB_KU_LAB_VINTAGES="$value" ;;
      MALL_DB) DB_MALL_DB="$value" ;; MALL_HOURS) DB_MALL_HOURS="$value" ;;
      SECURITY_DB) DB_SECURITY_DB="$value" ;; SECURITY_EVENTS) DB_SECURITY_EVENTS="$value" ;;
      MALL_HISTORY_DB) DB_HIST_MALL="$value" ;; BUS_STATION_DB) DB_HIST_BUS="$value" ;; GOV_AGENCY_DB) DB_HIST_GOV="$value" ;;
      PLATFORM_DB) DB_PLATFORM="$value" ;; MALL_HISTORY_SESSIONS) DB_N_MALL="$value" ;; BUS_STATION_SESSIONS) DB_N_BUS="$value" ;;
      GOV_AGENCY_SESSIONS) DB_N_GOV="$value" ;; esac
  done <<EOF
$("$PY" "$ROOT/scripts/launcher_db_check.py" 2>/dev/null)
EOF
}

ensure_databases() {
  step "Databases"
  read_db_state
  if [ "$DB_CONFIG" = "MISSING_DATABASE_URLS" ]; then
    fail "KU_DATABASE_URL / OTHERCOMPANY_DATABASE_URL are missing from .env"; return 1
  fi
  if [ "$DB_SAME_DATABASE" = "YES" ]; then
    fail "KU and External Research resolve to the SAME database. Fix .env before continuing."; return 1
  fi
  case "$DB_KU_DB" in UNREACHABLE|AUTH_FAILED|ERROR|"")
    fail "Cannot connect to evision_ku (${DB_KU_DB:-no answer}). Check KU_DATABASE_URL in .env and that PostgreSQL is running."
    return 1 ;;
  esac

  if [ "$DB_KU_DB" = "MISSING" ] || [ "$DB_EXTERNAL_DB" = "MISSING" ]; then
    [ "$DB_KU_DB" = "MISSING" ] && warn "evision_ku does not exist yet"
    [ "$DB_EXTERNAL_DB" = "MISSING" ] && warn "evision_othercompany does not exist yet"
    if confirm "Create the missing EMPTY database(s) now with scripts/setup_databases.sh? (it never drops anything)" "Y"; then
      bash "$ROOT/scripts/setup_databases.sh" || { fail "Database creation failed"; return 1; }
      read_db_state
    else
      fail "Cannot start without both databases."; return 1
    fi
  fi
  [ "$DB_KU_DB" = "READY" ] && ok "evision_ku: present (never reset; existing KU tables are not modified)"

  # v20.0 fictional Mall simulator database evision_mall: retired in v21.0 (kept untouched; legacy test utility only).
  case "$DB_MALL_DB" in
    READY|EMPTY) ok "evision_mall: kept unchanged (retired fictional Mall simulator — legacy test utility, not a workspace)" ;;
    *) : ;;
  esac

  # v21.0 history databases (Mall / Bus Station / Government Agency) and the platform database — created EMPTY if missing.
  if [ "$DB_HIST_MALL" = "MISSING" ] || [ "$DB_HIST_BUS" = "MISSING" ] || [ "$DB_HIST_GOV" = "MISSING" ] || [ "$DB_PLATFORM" = "MISSING" ]; then
    warn "Some v21.0 databases do not exist yet (evision_mall_history / evision_bus_station / evision_government_agency / evision_platform)"
    if confirm "Create the missing EMPTY database(s) now with scripts/setup_databases.sh? (it never drops anything)" "Y"; then
      bash "$ROOT/scripts/setup_databases.sh" >/dev/null || warn "Could not create them; the Mall, Bus Station and Government Agency workspaces will be unavailable."
      read_db_state
    fi
  fi
  for pair in "MALL:$DB_HIST_MALL:${DB_N_MALL:-0}" "BUS_STATION:$DB_HIST_BUS:${DB_N_BUS:-0}" "GOV_AGENCY:$DB_HIST_GOV:${DB_N_GOV:-0}"; do
    ws="${pair%%:*}"; rest="${pair#*:}"; st="${rest%%:*}"; n="${rest#*:}"
    case "$st" in CONFLICT) fail "$ws history database URL points at another EVision database. Fix .env."; return 1 ;; esac
    if [ "$st" = "READY" ] && [ "${n:-0}" != "0" ]; then
      ok "$ws history: ${n} historical charging sessions (immutable source records)"
    elif [ "$st" = "READY" ] || [ "$st" = "EMPTY" ]; then
      say "    $ws history: importing the historical sessions from data/historical/jiaxing_ev_charging/Dataset.zip (about 1 minute; idempotent)…"
      "$PY" "$ROOT/scripts/import_historical_dataset.py" --workspace "$ws" > "$LOG_DIR/import_${ws}.log" 2>&1 \
        && ok "$ws history imported (report: logs/import_${ws}.log)" \
        || warn "$ws import did not finish — see logs/import_${ws}.log (the workspace shows an error until it is imported)"
    else
      warn "$ws history database: ${st:-unknown} — this workspace will be unavailable; the others are not affected"
    fi
  done

  # v20.1 Security monitoring (Mohammed's EVGuard integration): separate database evision_security (created empty if missing).
  case "$DB_SECURITY_DB" in
    CONFLICT)
      fail "SECURITY_DATABASE_URL points at a workspace database. Use evision_security."; return 1 ;;
    MISSING)
      warn "evision_security (security monitoring) does not exist yet"
      if confirm "Create the EMPTY evision_security database now (scripts/setup_databases.sh never drops anything)?" "Y"; then
        bash "$ROOT/scripts/setup_databases.sh" >/dev/null || warn "Could not create evision_security; the Security Center will be unavailable."
        read_db_state
      fi ;;
  esac
  case "$DB_SECURITY_DB" in
    READY) ok "evision_security: READY (${DB_SECURITY_EVENTS:-0} operational security events; device secrets stay in var/security, never in the app)" ;;
    EMPTY) ok "evision_security: present — the backend creates the security tables and device credentials on start" ;;
    NOT_CONFIGURED) warn "SECURITY_DATABASE_URL not set yet (it is added to .env automatically on the next start)" ;;
    *) warn "evision_security: ${DB_SECURITY_DB:-unknown} — the Security Center will be unavailable; Mall readings cannot be verified" ;;
  esac

  case "$DB_EXTERNAL_DB" in
    READY)
      ok "evision_othercompany: READY (Team 1 import ${DB_EXTERNAL_LAST_IMPORT:-present}; not reset on start)"
      ;;
    NOT_INITIALIZED)
      warn "evision_othercompany has never been initialised with the Team 1 handoff"
      if confirm "Initialise External Research now (create tables + import Team 1 data; non-destructive)?" "Y"; then
        "$PY" "$ROOT/scripts/init_othercompany_schema.py" || { fail "Schema initialisation refused/failed"; return 1; }
        mkdir -p "$ROOT/var"
        if "$PY" "$ROOT/scripts/import_team1_handoff.py" --report-json "$ROOT/var/team1_import_report.json" > "$LOG_DIR/team1_import.log" 2>&1; then
          ok "Team 1 handoff imported (report: var/team1_import_report.json, log: logs/team1_import.log)"
        else
          tail -n 15 "$LOG_DIR/team1_import.log"
          fail "Team 1 import failed — see logs/team1_import.log"; return 1
        fi
        read_db_state
      else
        warn "Skipped. External Research screens will say the handoff is not imported."
      fi
      ;;
    *)
      fail "evision_othercompany: ${DB_EXTERNAL_DB:-unknown state}"; return 1 ;;
  esac
}

# ------------------------------------------------------------- KU Model Lab --
KU_LAB_STATE="NOT CHECKED"
ensure_ku_lab() {
  if [ -f "$ROOT/PUBLIC_DISTRIBUTION" ]; then
    KU_LAB_STATE="OMITTED (public distribution; no campus data)"
    return 0
  fi
  step "KU monthly Model Lab"
  mkdir -p "$LOG_DIR"
  # Additive + idempotent: creates missing ku_lab_* tables, imports the KU
  # facilities monthly CSV only if it was never imported. Never resets KU.
  if "$PY" "$ROOT/scripts/init_ku_lab.py" >> "$KU_LAB_LOG" 2>&1; then
    KU_LAB_STATE="READY"
    ok "KU Model Lab tables + facilities monthly data ready (log: logs/ku_lab.log)"
  else
    KU_LAB_STATE="ERROR — see logs/ku_lab.log"
    warn "KU Model Lab setup failed — the KU screens will show the error. External Research is unaffected."
    tail -n 5 "$KU_LAB_LOG" 2>/dev/null | sed 's/^/    /'
  fi
}

ku_lab_pid() { pid_alive "$KU_LAB_PID_FILE" "init_ku_lab.py"; }

start_ku_precompute() {
  [ "$KU_LAB_STATE" = "READY" ] || return 0
  if ku_lab_pid >/dev/null; then return 0; fi
  # Stored vintages are reused, so this is fast after the first run.
  launch_detached "$KU_LAB_PID_FILE" "$KU_LAB_LOG" "$PY" "$ROOT/scripts/init_ku_lab.py" --precompute
  KU_LAB_STATE="READY (forecast vintages precomputing in the background; logs/ku_lab.log)"
}

# ------------------------------------------------------------------ backend --
BACKEND_STATE="RUNNING"

# probe_port -> sets PROBE_STATE (FREE | CURRENT | OTHER_EVISION | OTHER_APP), PROBE_RELEASE, PROBE_DETAIL.
# CURRENT = an EVision backend started from THIS folder; OTHER_EVISION = an EVision backend from another
# folder or an older version (its credentials and code may differ — the cause of earlier HTTP 401 logins).
probe_port() {
  local line
  PROBE_STATE="FREE"; PROBE_RELEASE=""; PROBE_DETAIL=""
  while IFS= read -r line; do
    case "$line" in
      STATE=*) PROBE_STATE="${line#STATE=}" ;;
      RELEASE=*) PROBE_RELEASE="${line#RELEASE=}" ;;
      DETAIL=*) PROBE_DETAIL="${line#DETAIL=}" ;;
    esac
  done < <("$PY" "$ROOT/scripts/launcher_backend_check.py" --port "$PORT" --probe 2>/dev/null)
  if [ "$PROBE_STATE" = "FREE" ] && port_listeners >/dev/null; then
    PROBE_STATE="OTHER_APP"; PROBE_DETAIL="listening, but no HTTP /health answer"
  fi
}

# port_listeners -> PIDs listening on $PORT (one per line); returns 1 if none found.
port_listeners() {
  local pids=""
  if command -v lsof >/dev/null 2>&1; then
    pids="$(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null | sort -u)"
  elif command -v ss >/dev/null 2>&1; then
    pids="$(ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u)"
  fi
  [ -n "$pids" ] || return 1
  printf '%s\n' "$pids"
}

process_cwd() {
  local pid="$1" cwd=""
  if [ -e "/proc/$pid/cwd" ]; then cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null)"; fi
  if [ -z "$cwd" ] && command -v lsof >/dev/null 2>&1; then
    cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
  fi
  printf '%s' "${cwd:-unknown}"
}

describe_port_owner() {
  local pid cmd
  OWNER_EVISION_PIDS=""
  for pid in $(port_listeners); do
    cmd="$(ps -p "$pid" -o command= 2>/dev/null | cut -c1-160)"
    say "    PID $pid · ${cmd:-unknown command}"
    say "      folder: $(process_cwd "$pid")"
    case "$cmd" in *"uvicorn app.main:app"*) OWNER_EVISION_PIDS="$OWNER_EVISION_PIDS $pid" ;; esac
  done
  [ -n "$(port_listeners)" ] || say "    (the owning process could not be identified — it may belong to another user)"
}

# stop_foreign_evision PID... : SIGTERM only, waits up to 10 s; never SIGKILL, never touches non-EVision processes.
stop_foreign_evision() {
  local pid i
  for pid in "$@"; do
    case "$(ps -p "$pid" -o command= 2>/dev/null)" in *"uvicorn app.main:app"*) ;; *) continue ;; esac
    kill -TERM "$pid" 2>/dev/null
    i=0; while kill -0 "$pid" 2>/dev/null && [ $i -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
    if kill -0 "$pid" 2>/dev/null; then warn "PID $pid is still running; stop it from its own Terminal or folder."; return 1; fi
    ok "Stopped the other EVision backend (PID $pid)"
  done
}

port_conflict_help() {
  say "    Safe ways to continue (nothing was stopped, no credentials or databases were changed):"
  say "      1. Stop the other copy from its own folder:   cd \"<that folder>\" && ./EVision.command stop"
  say "      2. Or quit its Terminal window (Ctrl+C) if it was started by hand."
  say "      3. Or run this copy on another port: add EVISION_BACKEND_PORT=8001 to this folder's .env"
  say "         (then use http://<Mac IP>:8001 on the iPad sign-in screen → Server connection)."
  say "    Then run ./EVision.command start again."
}

start_backend() {
  local host="$1" pid i
  step "Backend"
  BACKEND_STATE="RUNNING"
  if pid="$(backend_pid)"; then
    ok "Backend already running (PID $pid) — not starting a second copy"
  else
    probe_port
    case "$PROBE_STATE" in
      CURRENT)
        warn "An EVision backend from THIS folder is already serving port $PORT but was not started by this launcher."
        warn "Reusing it (same project folder and release ${PROBE_RELEASE})."
        BACKEND_STATE="RUNNING (started outside this launcher; ./EVision.command stop will not stop it)"
        ;;
      OTHER_EVISION)
        fail "Port $PORT is used by a DIFFERENT EVision backend (release ${PROBE_RELEASE:-unknown}, another folder or an older version)."
        say "    This copy will not connect to it: its code and .env credentials can differ, which causes HTTP 401 at sign-in."
        describe_port_owner
        if [ -n "$OWNER_EVISION_PIDS" ] && interactive && confirm "Stop that other EVision backend now (SIGTERM; databases are not touched)?" "N"; then
          # shellcheck disable=SC2086
          stop_foreign_evision $OWNER_EVISION_PIDS || { port_conflict_help; return 1; }
          probe_port
          [ "$PROBE_STATE" = "FREE" ] || { fail "Port $PORT is still in use."; port_conflict_help; return 1; }
          launch_detached "$BACKEND_PID_FILE" "$BACKEND_LOG" "$PY" -m uvicorn app.main:app --host "$host" --port "$PORT"
          ok "Backend starting (PID $(cat "$BACKEND_PID_FILE"), host $host, port $PORT)"
        else
          port_conflict_help
          return 1
        fi
        ;;
      OTHER_APP)
        fail "Port $PORT is already used by another program that is not an EVision backend (${PROBE_DETAIL:-unknown})."
        describe_port_owner
        say "    EVision never stops programs it did not start. Quit that program, or set EVISION_BACKEND_PORT in .env to a free port."
        return 1
        ;;
      *)
        launch_detached "$BACKEND_PID_FILE" "$BACKEND_LOG" "$PY" -m uvicorn app.main:app --host "$host" --port "$PORT"
        ok "Backend starting (PID $(cat "$BACKEND_PID_FILE"), host $host, port $PORT)"
        ;;
    esac
  fi
  printf '  Waiting for %s ' "$HEALTH_URL"
  i=0
  while [ $i -lt 60 ]; do
    if health_ok; then
      printf '\n'
      probe_port
      if [ "$PROBE_STATE" != "CURRENT" ]; then
        fail "The backend answering on port $PORT is not this copy of EVision (state $PROBE_STATE)."
        describe_port_owner; port_conflict_help; return 1
      fi
      ok "Backend health: OK (this folder, release ${PROBE_RELEASE})"
      check_backend_logins || return 1
      return 0
    fi
    if ! backend_pid >/dev/null && [ "$BACKEND_STATE" = "RUNNING" ]; then break; fi
    printf '.'; sleep 1; i=$((i + 1))
  done
  printf '\n'
  fail "Backend did not become healthy."
  say "    Inspect: logs/backend.log   (last lines below)"
  tail -n 20 "$BACKEND_LOG" 2>/dev/null | sed 's/^/    /'
  return 1
}

# Signs in with this folder's .env credentials (nothing is printed except OK / REJECTED).
check_backend_logins() {
  local line ext="" ku="" mall="" bus="" gov=""
  while IFS= read -r line; do
    case "$line" in
      LOGIN_OTHERCOMPANY=*) ext="${line#LOGIN_OTHERCOMPANY=}" ;;
      LOGIN_KU=*) ku="${line#LOGIN_KU=}" ;;
      LOGIN_MALL=*) mall="${line#LOGIN_MALL=}" ;;
      LOGIN_BUS_STATION=*) bus="${line#LOGIN_BUS_STATION=}" ;;
      LOGIN_GOV_AGENCY=*) gov="${line#LOGIN_GOV_AGENCY=}" ;;
    esac
  done < <("$PY" "$ROOT/scripts/launcher_backend_check.py" --port "$PORT" --login-check 2>/dev/null)
  if [ "$ext" = "OK" ] && [ "$ku" = "OK" ] && [ "$mall" = "OK" ] && [ "$bus" = "OK" ] && [ "$gov" = "OK" ]; then
    ok "Sign-in check: Khalifa University OK · External Research OK · Mall OK · Bus Station OK · Government Agency OK (credentials from this folder's .env)"
    return 0
  fi
  fail "Sign-in check failed: Khalifa University ${ku:-ERROR} · External Research ${ext:-ERROR} · Mall ${mall:-ERROR} · Bus Station ${bus:-ERROR} · Government Agency ${gov:-ERROR}"
  say "    The backend rejected this folder's .env credentials. It was probably started before .env changed."
  say "    Fix: ./EVision.command restart   (credentials and databases are not regenerated or reset)"
  return 1
}

SIMULATOR_STATE="RUNNING"
start_simulator() {
  local pid other
  step "simulator"
  SIMULATOR_STATE="RUNNING"
  if pid="$(simulator_pid)"; then
    ok "Simulator already running (PID $pid)"; return 0
  fi
  other="$(find_other_simulator)"
  if [ -n "$other" ]; then
    warn "A simulator service is already running (PID $other) outside this launcher — not starting a duplicate."
    SIMULATOR_STATE="RUNNING (started outside this launcher; ./EVision.command stop will not stop it)"
    return 0
  fi
  # The simulator must talk to THIS backend (same port), whatever EVISION_API_BASE an older shell exported.
  EVISION_API_BASE="http://127.0.0.1:${PORT}" \
    launch_detached "$SIMULATOR_PID_FILE" "$SIMULATOR_LOG" "$PY" "$ROOT/simulator/team1_simulator_service.py" --organization OTHERCOMPANY
  sleep 3
  if pid="$(simulator_pid)"; then
    ok "Simulator running (PID $pid) — External Research only; log: logs/simulator.log"
  else
    fail "Simulator exited immediately. Inspect logs/simulator.log (last lines below)."
    tail -n 15 "$SIMULATOR_LOG" 2>/dev/null | sed 's/^/    /'
    return 1
  fi
}

MALL_SIM_STATE="NOT STARTED"
mall_sim_pid() { pid_alive "$MALL_SIM_PID_FILE" "mall_simulator_service.py"; }
start_mall_simulator() {
  local pid
  step "Legacy Mall simulator (retired v20 fictional site — isolated test utility)"
  MALL_SIM_STATE="RUNNING"
  if pid="$(mall_sim_pid)"; then ok "Mall simulator already running (PID $pid)"; return 0; fi
  case "$DB_MALL_DB" in READY|EMPTY) ;; *) warn "Mall database not available — Mall simulator not started"; MALL_SIM_STATE="NOT STARTED (evision_mall unavailable)"; return 0 ;; esac
  EVISION_API_BASE="http://127.0.0.1:${PORT}" \
    launch_detached "$MALL_SIM_PID_FILE" "$MALL_SIM_LOG" "$PY" "$ROOT/simulator/mall_simulator_service.py" --api-base "http://127.0.0.1:${PORT}"
  sleep 2
  if pid="$(mall_sim_pid)"; then
    ok "Legacy Mall simulator running (PID $pid) — hidden legacy tenant only, not the Mall workspace; log: logs/mall_simulator.log"
    [ "$DB_MALL_DB" = "EMPTY" ] && say "    First start: generating the simulated history in the background (watch logs/mall_simulator.log)."
  else
    fail "Mall simulator exited immediately. Inspect logs/mall_simulator.log"; tail -n 15 "$MALL_SIM_LOG" 2>/dev/null | sed 's/^/    /'
    MALL_SIM_STATE="FAILED — see logs/mall_simulator.log"; return 1
  fi
}

# --------------------------------------------------------------- summaries --
# print_credentials [--hide-passwords]: the start summary hides passwords (its output is often copied into logs or
# reports); ./EVision.command credentials shows them on request.
print_credentials() {
  local ku_email ku_pass ext_email ext_pass mall_email mall_pass bus_email bus_pass gov_email gov_pass
  ku_email="$(env_value KU_LOGIN_EMAIL)"; ku_pass="$(env_value KU_LOGIN_PASSWORD)"
  ext_email="$(env_value OTHERCOMPANY_LOGIN_EMAIL)"; ext_pass="$(env_value OTHERCOMPANY_LOGIN_PASSWORD)"
  mall_email="$(env_value MALL_LOGIN_EMAIL)"; mall_pass="$(env_value MALL_LOGIN_PASSWORD)"
  bus_email="$(env_value BUS_STATION_LOGIN_EMAIL)"; bus_pass="$(env_value BUS_STATION_LOGIN_PASSWORD)"
  gov_email="$(env_value GOV_AGENCY_LOGIN_EMAIL)"; gov_pass="$(env_value GOV_AGENCY_LOGIN_PASSWORD)"
  if [ "${1:-}" = "--hide-passwords" ]; then
    [ -n "$bus_pass" ] && bus_pass="(hidden — run ./EVision.command credentials)"
    [ -n "$gov_pass" ] && gov_pass="(hidden — run ./EVision.command credentials)"
    [ -n "$ku_pass" ] && ku_pass="(hidden — run ./EVision.command credentials)"
    [ -n "$ext_pass" ] && ext_pass="(hidden — run ./EVision.command credentials)"
    [ -n "$mall_pass" ] && mall_pass="(hidden — run ./EVision.command credentials)"
  fi
  say ""
  say "${BOLD}Khalifa University login${RESET}  (sign-in selector: Khalifa University)"
  say "  ${ku_email:-<not set>}"
  say "  Password: ${ku_pass:-<not set>}"
  say ""
  say "${BOLD}External Research login${RESET}  (sign-in selector: External Research)"
  say "  ${ext_email:-<not set>}"
  say "  Password: ${ext_pass:-<not set>}"
  say ""
  say "${BOLD}Mall login${RESET}  (sign-in selector: Mall)"
  say "  ${mall_email:-<not set>}"
  say "  Password: ${mall_pass:-<not set>}"
  say ""
  say "${BOLD}Bus Station login${RESET}  (sign-in selector: Bus Station)"
  say "  ${bus_email:-<not set>}"
  say "  Password: ${bus_pass:-<not set>}"
  say ""
  say "${BOLD}Government Agency login${RESET}  (sign-in selector: Government Agency)"
  say "  ${gov_email:-<not set>}"
  say "  Password: ${gov_pass:-<not set>}"
  say "${DIM}  Local development credentials from .env — not production secrets. Do not commit .env.${RESET}"
}

write_server_urls() {
  local ip="$1"
  mkdir -p "$RUNTIME_DIR"
  {
    echo "# Written by EVision.command on $(date '+%Y-%m-%d %H:%M:%S'). Not read by the app automatically."
    echo "SIMULATOR_URL=http://127.0.0.1:${PORT}"
    echo "IPAD_URL=${ip:+http://${ip}:${PORT}}"
  } > "$RUNTIME_DIR/server_urls.env"
  if [ -n "$ip" ] && [ $IS_MAC -eq 1 ] && command -v pbcopy >/dev/null 2>&1; then
    printf 'http://%s:%s' "$ip" "$PORT" | pbcopy && COPIED_IPAD_URL=1
  fi
}

# ---------------------------------------------------------------- commands --
cmd_start() {
  if [ -f "$ROOT/PUBLIC_DISTRIBUTION" ] && [ ! -f "$ROOT/data/historical/jiaxing_ev_charging/Dataset.zip" ]; then
    fail "Download the external Jiaxing Dataset.zip first; see docs/DATA_SETUP.md. Campus data is not included."
    return 1
  fi
  local host="0.0.0.0" with_sim=1 with_xcode=1 with_browser=1 legacy_mall=0 arg ip sim_state xcode_state
  for arg in "$@"; do
    case "$arg" in
      --no-simulator) with_sim=0 ;;
      --no-xcode) with_xcode=0 ;;
      --no-browser) with_browser=0 ;;
      --local-only) host="127.0.0.1" ;;
      --legacy-mall-sim) legacy_mall=1 ;;
      *) fail "Unknown option: $arg"; cmd_help; return 64 ;;
    esac
  done
  say "${BOLD}EVision${RESET} — starting from $ROOT"
  mkdir -p "$RUNTIME_DIR" "$LOG_DIR"
  ensure_venv || return 1
  ensure_postgres || return 1
  ensure_credentials || return 1
  ensure_databases || return 1
  if [ $legacy_mall -eq 1 ]; then export EVISION_LEGACY_MALL_SIM=1; else unset EVISION_LEGACY_MALL_SIM; fi
  ensure_ku_lab
  start_backend "$host" || return 1
  start_ku_precompute
  sim_state="NOT STARTED (--no-simulator)"
  if [ $with_sim -eq 1 ]; then
    if start_simulator; then sim_state="$SIMULATOR_STATE"; else sim_state="FAILED — see logs/simulator.log"; fi
    if [ $legacy_mall -eq 1 ]; then start_mall_simulator || true; else MALL_SIM_STATE="NOT STARTED (retired; use --legacy-mall-sim for the isolated legacy utility)"; fi
  else
    MALL_SIM_STATE="NOT STARTED (--no-simulator)"
  fi
  ip=""; [ "$host" = "0.0.0.0" ] && ip="$(lan_ip)"
  COPIED_IPAD_URL=0
  write_server_urls "$ip"
  xcode_state="not opened (--no-xcode)"
  if [ $with_xcode -eq 1 ]; then
    if [ $IS_MAC -eq 1 ] && [ -d "$XCODE_PROJECT" ]; then
      open "$XCODE_PROJECT" && xcode_state="OPENED"
    else
      xcode_state="not opened (Xcode is only available on macOS)"
    fi
  fi
  if [ $with_browser -eq 1 ] && [ $IS_MAC -eq 1 ]; then open "$HEALTH_URL" >/dev/null 2>&1; fi

  say ""
  say "${GREEN}${BOLD}EVision is ready.${RESET}"
  say ""
  say "Backend: $BACKEND_STATE"
  say "PostgreSQL: RUNNING"
  say "External Research DB: $([ "$DB_EXTERNAL_DB" = "READY" ] && echo READY || echo "NOT INITIALISED")"
  say "KU Model Lab: $KU_LAB_STATE"
  say "Simulator: $sim_state"
  say "Legacy Mall simulator: $MALL_SIM_STATE"
  say "Workspaces: Khalifa University · External Research · Mall · Bus Station · Government Agency"
  print_credentials --hide-passwords
  say ""
  say "Xcode project: $xcode_state"
  say ""
  say "Simulator URL:"
  say "  http://127.0.0.1:${PORT}"
  say ""
  say "Physical iPad URL:"
  if [ "$host" != "0.0.0.0" ]; then
    say "  not available (--local-only binds 127.0.0.1)"
  elif [ -n "$ip" ]; then
    say "  http://${ip}:${PORT}"
    [ "$COPIED_IPAD_URL" = "1" ] && say "${DIM}  (copied to the clipboard — Universal Clipboard can paste it on the iPad)${RESET}"
    say "${DIM}  Enter it on the iPad sign-in screen → Server connection. Mac and iPad must share the Wi-Fi;${RESET}"
    say "${DIM}  allow Local Network on the iPad and incoming connections for Python on the Mac.${RESET}"
  else
    say "  Wi-Fi IP not found — connect the Mac to Wi-Fi, then run ./EVision.command status"
  fi
  say ""
  say "Logs:"
  say "  logs/backend.log"
  say "  logs/simulator.log"
  say "  logs/ku_lab.log"
  say ""
  say "Stop EVision: ./EVision.command stop   (or double-click EVision.command again for the menu)"
  [ "$host" = "0.0.0.0" ] && say "${DIM}The backend listens on all network interfaces; use it on a trusted network only.${RESET}"
  return 0
}

cmd_stop() {
  say "${BOLD}Stopping EVision${RESET} (PostgreSQL is left running)"
  stop_process "Simulator" "$SIMULATOR_PID_FILE" "team1_simulator_service.py"
  stop_process "Mall simulator" "$MALL_SIM_PID_FILE" "mall_simulator_service.py"
  stop_process "KU forecast precompute" "$KU_LAB_PID_FILE" "init_ku_lab.py"
  stop_process "Backend" "$BACKEND_PID_FILE" "uvicorn app.main:app"
}

cmd_status() {
  local pid ip
  add_postgres_paths
  say "${BOLD}EVision status${RESET}"
  if postgres_ready; then ok "PostgreSQL: RUNNING"; else fail "PostgreSQL: NOT RUNNING"; fi
  if pid="$(backend_pid)"; then ok "Backend: RUNNING (PID $pid)"; else warn "Backend: NOT RUNNING (no live PID in .runtime/backend.pid)"; fi
  if health_ok; then ok "Backend health: OK  $(curl -fsS --max-time 3 "$HEALTH_URL" 2>/dev/null)"; else warn "Backend health: NOT RESPONDING at $HEALTH_URL"; fi
  if pid="$(simulator_pid)"; then ok "Simulator: RUNNING (PID $pid)"; else warn "Simulator: NOT RUNNING"; fi
  if pid="$(mall_sim_pid)"; then ok "Legacy Mall simulator: RUNNING (PID $pid) — retired v20 test utility, not the Mall workspace"; else say "  Legacy Mall simulator: not started (retired in v21.0; the Mall workspace uses recorded historical sessions)"; fi
  if [ -x "$PY" ] && postgres_ready; then
    read_db_state
    say "  Database readiness: evision_ku=${DB_KU_DB:-unknown} · evision_othercompany=${DB_EXTERNAL_DB:-unknown}${DB_EXTERNAL_LAST_IMPORT:+ (import $DB_EXTERNAL_LAST_IMPORT)} · evision_security=${DB_SECURITY_DB:-unknown} · evision_mall_history=${DB_HIST_MALL:-unknown} (${DB_N_MALL:-0}) · evision_bus_station=${DB_HIST_BUS:-unknown} (${DB_N_BUS:-0}) · evision_government_agency=${DB_HIST_GOV:-unknown} (${DB_N_GOV:-0}) · evision_platform=${DB_PLATFORM:-unknown}"
    say "  KU Model Lab: ${DB_KU_LAB:-unknown}${DB_KU_LAB_VINTAGES:+ ($DB_KU_LAB_VINTAGES forecast vintages stored)}"
    if ku_lab_pid >/dev/null; then say "  KU forecast precompute: RUNNING (logs/ku_lab.log)"; fi
  else
    warn "Database readiness: not checked (no .venv or PostgreSQL not running)"
  fi
  ip="$(lan_ip)"
  say "  Simulator URL: http://127.0.0.1:${PORT}"
  if [ -n "$ip" ]; then say "  Physical iPad URL: http://${ip}:${PORT}"; else say "  Physical iPad URL: Wi-Fi IP not found"; fi
  say "  Logs: logs/backend.log · logs/simulator.log"
}

cmd_logs() {
  mkdir -p "$LOG_DIR"; touch "$BACKEND_LOG" "$SIMULATOR_LOG"
  if [ "${1:-}" = "--open" ] && [ $IS_MAC -eq 1 ]; then
    open -a Console "$BACKEND_LOG" "$SIMULATOR_LOG"; return 0
  fi
  say "Following logs/backend.log and logs/simulator.log — press Ctrl+C to stop following (EVision keeps running)."
  tail -n 40 -F "$BACKEND_LOG" "$SIMULATOR_LOG"
}

cmd_reset_external() {
  say ""
  say "${RED}${BOLD}RESET EXTERNAL RESEARCH${RESET}"
  say "  This DROPS and recreates ${BOLD}evision_othercompany${RESET} only, then re-imports the Team 1 handoff."
  say "  All External Research data (imports, replay state, simulator hours, Team 2 planning runs) is deleted."
  say "  ${BOLD}evision_ku is never touched${RESET}: the reset script refuses it and fingerprints it before and after."
  if ! interactive; then fail "reset-external must be run in an interactive Terminal (it asks for confirmation)."; return 1; fi
  confirm "Continue to the guarded reset script?" "N" || { say "  Cancelled. Nothing was changed."; return 0; }
  ensure_venv || return 1
  ensure_postgres || return 1
  say "  Stopping the simulator and backend so nothing writes during the reset…"
  cmd_stop
  # The existing script asks you to TYPE the database name before it does anything.
  if bash "$ROOT/scripts/reset_othercompany_for_team1.sh" --import; then
    ok "External Research reset and re-imported"
    if confirm "Start EVision again now?" "Y"; then cmd_start; fi
  else
    fail "Reset did not complete (nothing is reset unless the script reports Done)."
    return 1
  fi
}

cmd_credentials() {
  ensure_venv >/dev/null 2>&1 || true
  [ -x "$PY" ] && "$PY" "$ROOT/scripts/configure_local_auth.py" > /dev/null 2>&1
  print_credentials
}

cmd_menu() {
  local choice
  say "${BOLD}EVision is already running.${RESET}"
  cmd_status
  say ""
  say "  1) Status        2) Restart        3) Stop"
  say "  4) Credentials   5) Follow logs    6) Open Xcode project"
  say "  7) Reset External Research (evision_othercompany only)"
  say "  Return) Close"
  printf '  Choose: '
  read -r choice
  case "$choice" in
    1) cmd_status ;;
    2) cmd_stop; cmd_start ;;
    3) cmd_stop ;;
    4) cmd_credentials ;;
    5) cmd_logs ;;
    6) [ $IS_MAC -eq 1 ] && open "$XCODE_PROJECT" ;;
    7) cmd_reset_external ;;
    *) say "  Closed. EVision keeps running in the background." ;;
  esac
}

cmd_help() {
  sed -n '3,23p' "$0" | sed 's/^# \{0,1\}//'
}

# -------------------------------------------------------------------- main --
command="${1:-}"
[ $# -gt 0 ] && shift
status=0
case "$command" in
  "")
    # Double-click from Finder (no arguments).
    EVISION_LAUNCHED_FROM_FINDER=1
    if backend_pid >/dev/null && interactive; then cmd_menu; else cmd_start; fi
    status=$? ;;
  start) cmd_start "$@"; status=$? ;;
  stop) cmd_stop; status=$? ;;
  restart) cmd_stop; cmd_start "$@"; status=$? ;;
  status) cmd_status; status=$? ;;
  credentials) cmd_credentials; status=$? ;;
  logs) cmd_logs "$@"; status=$? ;;
  reset-external) cmd_reset_external; status=$? ;;
  menu) cmd_menu; status=$? ;;
  -h|--help|help) cmd_help ;;
  *) fail "Unknown command: $command"; cmd_help; status=64 ;;
esac
if [ $status -ne 0 ]; then
  say ""
  case "$command" in
    ""|start|restart) fail "EVision did not start completely (exit $status). Backend log: logs/backend.log · Simulator log: logs/simulator.log" ;;
    *) fail "'${command}' did not complete (exit $status)." ;;
  esac
fi
pause_if_double_clicked
exit $status

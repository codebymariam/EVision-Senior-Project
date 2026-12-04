#!/usr/bin/env bash
# Safely reset ONLY the External Research database (evision_othercompany).
#
#   bash scripts/reset_othercompany_for_team1.sh            # asks you to type the name
#   bash scripts/reset_othercompany_for_team1.sh --import   # reset, then import Team 1 handoff
#   bash scripts/reset_othercompany_for_team1.sh --yes --import   # non-interactive
#
# What it does:
#   1. Refuses unless OTHERCOMPANY_DATABASE_URL names exactly evision_othercompany.
#   2. Refuses evision_ku explicitly, and refuses if KU and OTHERCOMPANY URLs match.
#   3. Checks PostgreSQL is reachable.
#   4. Takes a READ-ONLY fingerprint of evision_ku (if reachable).
#   5. Drops and recreates evision_othercompany (and nothing else).
#   6. Creates the EVision schema with NO demo/seed rows.
#   7. Optionally runs scripts/import_team1_handoff.py.
#   8. Re-fingerprints evision_ku and confirms it is unchanged.
#
# It never runs DROP/DELETE/UPDATE against evision_ku.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

ALLOWED_TARGET="evision_othercompany"
PROTECTED_DB="evision_ku"
RUN_IMPORT=0
ASSUME_YES=0
for argument in "$@"; do
  case "$argument" in
    --import) RUN_IMPORT=1 ;;
    --yes) ASSUME_YES=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "Unknown option: $argument" >&2; exit 64 ;;
  esac
done

fail() { echo "ERROR: $*" >&2; exit 1; }
say() { echo "[reset-external-research] $*"; }

PYTHON="${EVISION_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  if [[ -x .venv/bin/python ]]; then PYTHON=".venv/bin/python"; else fail "Missing .venv. Run ./setup_mac.sh first."; fi
fi
[[ -f .env ]] || fail "Missing .env. Run ./setup_mac.sh (or copy .env.example to .env) first."

TARGET_NAME="$("$PYTHON" scripts/_reset_helper.py target-name)" || fail "Could not read OTHERCOMPANY_DATABASE_URL"
KU_NAME="$("$PYTHON" scripts/_reset_helper.py ku-name)" || fail "Could not read KU_DATABASE_URL"

say "Target database from OTHERCOMPANY_DATABASE_URL: '${TARGET_NAME}'"
if [[ "$TARGET_NAME" == "$PROTECTED_DB" || "$TARGET_NAME" == *"$PROTECTED_DB"* ]]; then
  fail "REFUSED: the target is the protected KU database (${TARGET_NAME}). Nothing was changed."
fi
if [[ "$TARGET_NAME" != "$ALLOWED_TARGET" ]]; then
  fail "REFUSED: target must be exactly '${ALLOWED_TARGET}', got '${TARGET_NAME}'. Nothing was changed."
fi
if [[ "$KU_NAME" == "$TARGET_NAME" ]]; then
  fail "REFUSED: KU_DATABASE_URL and OTHERCOMPANY_DATABASE_URL name the same database. Nothing was changed."
fi

say "Checking PostgreSQL is reachable ..."
"$PYTHON" scripts/_reset_helper.py check >/dev/null || fail "PostgreSQL is not reachable. Start Postgres.app and retry. Nothing was changed."

mkdir -p var
KU_BEFORE="var/ku_fingerprint_before_reset.json"
KU_FINGERPRINT=0
if "$PYTHON" scripts/db_fingerprint.py --which KU --out "$KU_BEFORE" >/dev/null 2>&1; then
  KU_FINGERPRINT=1
  say "Recorded read-only fingerprint of ${KU_NAME} -> ${KU_BEFORE}"
else
  say "WARNING: could not fingerprint ${KU_NAME} (it may not exist yet). Continuing; KU is never touched."
fi

if [[ "$ASSUME_YES" -ne 1 ]]; then
  echo
  echo "This will DELETE ALL DATA in '${ALLOWED_TARGET}' (External Research) and recreate it empty."
  echo "'${PROTECTED_DB}' will NOT be touched. Stop the backend and simulator service first."
  read -r -p "Type ${ALLOWED_TARGET} to continue: " CONFIRM
  [[ "$CONFIRM" == "$ALLOWED_TARGET" ]] || fail "Confirmation did not match. Nothing was changed."
fi

say "Dropping and recreating ${ALLOWED_TARGET} ..."
"$PYTHON" scripts/_reset_helper.py recreate || fail "Drop/create failed. ${PROTECTED_DB} was not touched."

say "Creating EVision schema (no demo rows) ..."
"$PYTHON" scripts/init_othercompany_schema.py || fail "Schema creation failed."

# The simulator model cache belongs to the old database contents.
if [[ -f var/team1_simulator/quantile_model.joblib ]]; then
  rm -f var/team1_simulator/quantile_model.joblib
  say "Removed stale simulator model cache (it referred to the old External Research data)."
fi

if [[ "$RUN_IMPORT" -eq 1 ]]; then
  say "Importing Team 1 handoff ..."
  "$PYTHON" scripts/import_team1_handoff.py --report-json var/team1_import_report.json || fail "Import failed (database was reset; rerun the importer after fixing the error)."
else
  say "Skipped import. Run: $PYTHON scripts/import_team1_handoff.py"
fi

if [[ "$KU_FINGERPRINT" -eq 1 ]]; then
  "$PYTHON" scripts/db_fingerprint.py --which KU --compare "$KU_BEFORE" || fail "KU fingerprint changed. If a KU logger or the backend wrote KU data during the reset this is expected; otherwise investigate. The reset script itself never connects to evision_ku for writing."
fi
say "Done. External Research is clean; start the backend, then the simulator service."

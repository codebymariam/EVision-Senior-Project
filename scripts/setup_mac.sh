#!/usr/bin/env bash
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

PYTHON="${PYTHON:-$(command -v python3.12 || command -v python3 || true)}"
if [[ -z "$PYTHON" ]]; then
  echo "Python 3 was not found. Install Python 3.12 (brew install python@3.12), then rerun this script." >&2
  exit 1
fi
if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "Python 3.11+ is required (3.12 recommended: brew install python@3.12, then PYTHON=python3.12 ./setup_mac.sh)." >&2
  "$PYTHON" --version >&2
  exit 1
fi
echo "Using $("$PYTHON" --version) at $PYTHON"

if [[ ! -d .venv ]]; then
  "$PYTHON" -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example."
else
  echo "Keeping the existing .env."
fi

.venv/bin/python scripts/configure_local_auth.py

echo "Setup complete. Next: bash scripts/setup_databases.sh, then bash scripts/reset_othercompany_for_team1.sh --import (see README)."

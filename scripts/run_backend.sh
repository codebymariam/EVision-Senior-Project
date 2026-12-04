#!/usr/bin/env bash
# Start the EVision FastAPI backend.
#   bash start_backend.sh          # 127.0.0.1:8000 (Mac + iOS Simulator only)
#   bash start_backend.sh --lan    # 0.0.0.0:8000 so a physical iPad on the same Wi-Fi can connect
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"
HOST="${EVISION_BACKEND_HOST:-127.0.0.1}"
PORT="${EVISION_BACKEND_PORT:-8000}"
for argument in "$@"; do
  case "$argument" in
    --lan) HOST="0.0.0.0" ;;
    *) echo "Unknown option: $argument" >&2; exit 64 ;;
  esac
done
if [[ ! -x .venv/bin/uvicorn ]]; then
  echo "Missing .venv. Run ./setup_mac.sh first." >&2
  exit 1
fi
if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example."
fi
.venv/bin/python scripts/configure_local_auth.py
if [[ "$HOST" == "0.0.0.0" ]]; then
  LAN_IP="$( (ipconfig getifaddr en0 || ipconfig getifaddr en1) 2>/dev/null || true)"
  echo "Backend listening on all interfaces. On the iPad use: http://${LAN_IP:-<MAC_LAN_IP>}:${PORT}"
  echo "Only use --lan on a trusted network; macOS may ask to allow incoming connections for Python."
fi
exec .venv/bin/uvicorn app.main:app --reload --host "$HOST" --port "$PORT"

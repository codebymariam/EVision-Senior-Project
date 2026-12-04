#!/usr/bin/env bash
set -euo pipefail

if ! command -v createdb >/dev/null 2>&1 || ! command -v psql >/dev/null 2>&1; then
  echo "PostgreSQL command-line tools were not found. Start/install PostgreSQL (Postgres.app or Homebrew) and try again." >&2
  exit 1
fi

ensure_database() {
  local name="$1"
  if createdb "$name" 2>/dev/null; then
    echo "Created database: $name"
    return
  fi
  if psql -lqt 2>/dev/null | cut -d '|' -f 1 | tr -d ' ' | grep -Fxq "$name"; then
    echo "Database already exists: $name"
    return
  fi
  echo "Could not create or find database '$name'. Check that PostgreSQL is running and your local role can create databases." >&2
  exit 1
}

ensure_database evision_ku
ensure_database evision_othercompany
ensure_database evision_mall
ensure_database evision_security
ensure_database evision_mall_history
ensure_database evision_bus_station
ensure_database evision_government_agency
ensure_database evision_platform
echo "All isolated databases are ready (KU, External Research, legacy Mall simulator, Security monitoring, Mall / Bus Station / Government Agency history, platform). Starting the backend creates any missing EVision tables."

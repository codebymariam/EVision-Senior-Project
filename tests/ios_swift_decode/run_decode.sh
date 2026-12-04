#!/usr/bin/env bash
# Decode live backend JSON with the iPad app's REAL Swift models (Models.swift +
# ResearchModels.swift + KUModels.swift + KUEvidenceModels.swift are Foundation-only, so they compile with any Swift 5.9+
# toolchain, including Linux and the Mac command line).
#   1) start EVision (./EVision.command start), 2) SWIFTC=swiftc bash tests/ios_swift_decode/run_decode.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
APP="$ROOT/ios/EVIntelligence/EVIntelligence"
PY="${PYTHON:-$ROOT/.venv/bin/python}"
"$PY" "$HERE/capture_fixtures.py"
"$PY" "$HERE/generate_main.py"
"${SWIFTC:-swiftc}" -swift-version 5 "$APP/Models.swift" "$APP/ResearchModels.swift" "$APP/KUModels.swift" "$APP/KUEvidenceModels.swift" "$APP/SiteModels.swift" "$APP/KUTransferModels.swift" "$APP/OperationsModels.swift" "$APP/ForecastInsightModels.swift" "$APP/MallModels.swift" "$APP/InfrastructureModels.swift" "$APP/SecurityModels.swift" "$APP/PlatformModels.swift" "$HERE/main.swift" -o "$HERE/.decodetest"
"$HERE/.decodetest" "$HERE/fixtures"

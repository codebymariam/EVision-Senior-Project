#!/usr/bin/env bash
# Linux-only, best-effort Swift type-check of the iPad app against API stubs.
#
# Real SwiftUI/Charts/UIKit do not exist on Linux, so stubs/*.swift declare the
# subset of those APIs the app uses (iOS 17 SDK shapes). The app sources are
# then type-checked with a real Swift compiler in Swift 5 language mode.
# This catches wrong model/property names, optional misuse, type mismatches,
# missing imports, bad builder syntax and wrong argument labels. It does NOT
# replace an Xcode build: stubs can be looser or stricter than Apple's SDK.
#
#   SWIFTC=/path/to/swiftc bash tests/ios_typecheck/run_typecheck.sh
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HERE/../../ios/EVIntelligence/EVIntelligence"
SWIFTC="${SWIFTC:-swiftc}"
WORK="$(mktemp -d)"; MODS="$WORK/mods"; COPY="$WORK/app"; mkdir -p "$MODS" "$COPY"
cp -R "$APP/." "$COPY/"
# Linux Foundation difference only: waitsForConnectivity is read-only there.
sed -i.bak 's/^\(\s*\)\(.*\.waitsForConnectivity = .*\)$/\1\/\/ LINUX-CHECK: \2/' "$COPY/APIClient.swift" && rm -f "$COPY/APIClient.swift.bak"
echo '@_exported import FoundationNetworking' > "$WORK/LinuxCompat.swift"
for module in UIKit Combine SwiftUI Charts; do
  "$SWIFTC" -swift-version 5 -parse-as-library -emit-module -module-name "$module" -I "$MODS" \
    -o "$MODS/$module.swiftmodule" "$HERE/stubs/$module.swift" || { echo "stub $module failed"; exit 2; }
done
find "$COPY" -name '*.swift' | sort > "$WORK/files.txt"
# shellcheck disable=SC2046
"$SWIFTC" -swift-version 5 -typecheck -parse-as-library -I "$MODS" \
  -Xfrontend -warn-long-expression-type-checking=400 \
  $(cat "$WORK/files.txt") "$WORK/LinuxCompat.swift" 2>&1 | tee "$WORK/out.txt" | grep -E "error:|warning:" | grep -v "/stubs/" || true
errors=$(grep -c " error: " "$WORK/out.txt")
echo "Swift files: $(wc -l < "$WORK/files.txt" | tr -d ' ') · errors: $errors"
[ "$errors" -eq 0 ] && echo "RESULT: PASS (type-check against stubs; XCODE BUILD REQUIRED ON MAC)" || echo "RESULT: FAIL"
[ "$errors" -eq 0 ]

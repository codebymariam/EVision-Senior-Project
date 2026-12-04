#!/usr/bin/env python3
"""Check that live API JSON satisfies the SwiftUI app's Codable models.

Swift cannot be compiled on Linux, so this parses the Swift model files
(ResearchModels.swift, Models.swift), derives each struct's required
(non-optional) JSON keys and value shapes, then fetches every endpoint the
iPad app uses and verifies the responses would decode. It is a contract
test, not a substitute for building the app in Xcode.

Run with the backend up and External Research data imported:
    python tests/ios_contract_check.py
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from _api_client import Api, save_evidence  # noqa: E402

SWIFT = [ROOT / "ios/EVIntelligence/EVIntelligence/ResearchModels.swift", ROOT / "ios/EVIntelligence/EVIntelligence/Models.swift"]
PRIMITIVES = {"String": str, "Int": int, "Double": (int, float), "Bool": bool}


def parse_structs():
    text = "\n".join(path.read_text(encoding="utf-8") for path in SWIFT)
    structs = {}
    # crude brace-matching struct extraction (nested structs supported by name)
    for match in re.finditer(r"struct (\w+)(?:<[^>]*>)?\s*:\s*[^{]*\{", text):
        name = match.group(1)
        start = match.end()
        depth = 1
        index = start
        while depth and index < len(text):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
            index += 1
        body = text[start:index - 1]
        # remove nested struct/enum bodies to only keep this struct's own properties
        own = body
        while True:
            nested = re.search(r"(struct|enum) \w+[^{]*\{", own)
            if not nested:
                break
            s_index = nested.end()
            depth = 1
            j = s_index
            while depth and j < len(own):
                if own[j] == "{":
                    depth += 1
                elif own[j] == "}":
                    depth -= 1
                j += 1
            own = own[:nested.start()] + own[j:]
        props = []
        for prop in re.finditer(r"^\s*(let|var) (\w+): ([^=\n{]+?)(\s*=\s*[^\n]+)?$", own, re.M):
            kind, pname, ptype, default = prop.groups()
            if "{" in prop.group(0):
                continue
            props.append((pname, ptype.strip(), default is not None))
        keys = {}
        coding = re.search(r"enum CodingKeys: String, CodingKey \{(.*?)\}", body, re.S)
        if coding:
            for case in re.finditer(r"case ([^\n]+)", coding.group(1)):
                for item in case.group(1).split(","):
                    item = item.strip()
                    if "=" in item:
                        swift_name, raw = [part.strip() for part in item.split("=", 1)]
                        keys[swift_name] = raw.strip('"')
                    elif item:
                        keys[item] = item
        structs.setdefault(name, {"props": props, "keys": keys})
    return structs


STRUCTS = parse_structs()
ALIASES = {"JSONValue": "ANY", "ExplanationValue": "ANY"}


def check(value, swift_type, path, errors):
    swift_type = swift_type.strip()
    optional = swift_type.endswith("?")
    base = swift_type[:-1] if optional else swift_type
    if value is None:
        if not optional:
            errors.append(f"{path}: null for non-optional {swift_type}")
        return
    base = ALIASES.get(base, base)
    if base == "ANY":
        return
    if base.startswith("[") and base.endswith("]"):
        inner = base[1:-1]
        depth, split_at = 0, None
        for position, char in enumerate(inner):
            if char == "[":
                depth += 1
            elif char == "]":
                depth -= 1
            elif char == ":" and depth == 0:
                split_at = position
                break
        if split_at is not None:
            value_type = inner[split_at + 1:].strip()
            if not isinstance(value, dict):
                errors.append(f"{path}: expected object for {swift_type}")
                return
            for key, item in value.items():
                check(item, value_type, f"{path}.{key}", errors)
        else:
            if not isinstance(value, list):
                errors.append(f"{path}: expected array for {swift_type}")
                return
            for position, item in enumerate(value[:50]):
                check(item, inner, f"{path}[{position}]", errors)
        return
    if base in PRIMITIVES:
        expected = PRIMITIVES[base]
        if base == "Double" and isinstance(value, bool):
            errors.append(f"{path}: bool for Double")
        elif base == "Int" and (isinstance(value, bool) or not isinstance(value, int)):
            errors.append(f"{path}: {type(value).__name__} for Int")
        elif not isinstance(value, expected):
            errors.append(f"{path}: {type(value).__name__} for {base}")
        return
    struct = STRUCTS.get(base.split(".")[-1])
    if struct is None:
        return  # unknown type (enum etc.)
    if not isinstance(value, dict):
        errors.append(f"{path}: expected object for {base}")
        return
    for pname, ptype, has_default in struct["props"]:
        raw = struct["keys"].get(pname, pname) if struct["keys"] else pname
        if struct["keys"] and pname not in struct["keys"]:
            continue  # not decoded (e.g. computed or default-only)
        if raw not in value:
            if not ptype.endswith("?") and not has_default:
                errors.append(f"{path}.{raw}: missing required key for {base}")
            continue
        check(value[raw], ptype, f"{path}.{raw}", errors)


def main() -> int:
    api = Api()
    checks = []
    zone = api.ok(api.get("/api/v1/research/urbanev/options"))["zones"][0]
    origin = api.ok(api.get("/api/v1/research/urbanev/options"))["origins"][0]
    runs = api.ok(api.get("/api/v1/research/planning/runs", dataset_id="URBANEV", limit=1))
    endpoints = [
        ("/api/v1/research/context", {}, "ResearchContext"),
        ("/api/v1/research/acn/reconstructions", {}, "[AcnReconstruction]"),
        ("/api/v1/research/acn/replay/state", {"reconstruction": "ACN_constrained"}, "ReplayState"),
        ("/api/v1/research/acn/replay/frame", {"reconstruction": "ACN_constrained", "horizon": 24}, "AcnFrame"),
        ("/api/v1/research/acn/series", {"reconstruction": "ACN_constrained", "horizon": 6, "lookback_hours": 48}, "AcnSeries"),
        ("/api/v1/research/acn/evaluation", {"reconstruction": "ACN_constrained", "horizon": 1}, "ForecastEvaluation"),
        ("/api/v1/research/acn/offline-evaluation", {"reconstruction": "ACN_uniform"}, "OfflineEvaluation"),
        ("/api/v1/research/urbanev/options", {}, "UrbanEvOptions"),
        ("/api/v1/research/urbanev/record", {"zone": zone, "history_days": 14, "task": "h1", "origin": origin}, "UrbanEvRecord"),
        ("/api/v1/research/urbanev/series", {"zone": zone, "history_days": 14, "task": "peak24"}, "UrbanEvSeries"),
        ("/api/v1/research/urbanev/gate-summary", {"zone": zone, "history_days": 14}, "GateSummary"),
        ("/api/v1/research/urbanev/offline-evaluation", {"zone": zone, "history_days": 14, "task": "h1"}, "OfflineEvaluation"),
        ("/api/v1/research/scenarios/episodes", {"zone": zone, "history_days": 14}, "ScenarioEpisodeList"),
        ("/api/v1/research/scenarios/episodes/GATED_7", {}, "ScenarioEpisodeDetail"),
        ("/api/v1/research/passport", {}, "EvidencePassportDoc"),
        ("/api/v1/research/simulator/series", {"horizon": 1, "lookback_hours": 48}, "SimulatorSeries"),
        ("/api/v1/research/simulator/quarantine", {"limit": 50}, "[SimulatorQuarantineItem]"),
        ("/api/v1/research/planning/profiles", {}, "PlanningProfiles"),
        ("/api/v1/research/planning/runs", {"dataset_id": "SIMULATOR", "limit": 5}, "[DecisionRun]"),
        ("/api/v1/research/alerts/system", {}, "SystemAlerts"),
        ("/api/v1/team1/simulator/summary", {}, "Team1SimulatorSummary"),
        ("/api/v1/alerts", {"site_id": "OTHERCOMPANY_MAIN", "limit": 50}, "[SecurityAlert]"),
        ("/api/v1/quarantine", {"site_id": "OTHERCOMPANY_MAIN", "limit": 50}, "[QuarantinedMeasurement]"),
        ("/api/v1/health", {}, "HealthResponse"),
    ]
    if runs:
        endpoints.append((f"/api/v1/research/planning/runs/{runs[0]['decision_run_id']}/realized", {}, "RealizedOutcome"))
    ku = Api("KU")
    for path, params, swift_type in endpoints:
        response = api.get(path, **params)
        errors = []
        if response.status_code != 200:
            errors.append(f"HTTP {response.status_code}")
        else:
            check(response.json(), swift_type, swift_type, errors)
        checks.append({"endpoint": path, "swift_type": swift_type, "result": "PASS" if not errors else "FAIL", "errors": errors[:10]})
        print(f"  [{'PASS' if not errors else 'FAIL'}] {path} -> {swift_type}" + (f"  {errors[:3]}" if errors else ""))
    for path, swift_type in (("/api/v1/infrastructure/profile", "KUInfrastructureResponse"),
                             ("/api/v1/forecasts/latest", "Forecast?"),
                             ("/api/v1/measurements", "[Measurement]")):
        response = ku.get(path)
        errors = [] if response.status_code == 200 else [f"HTTP {response.status_code}"]
        if not errors:
            check(response.json(), swift_type, swift_type, errors)
        checks.append({"endpoint": f"KU {path}", "swift_type": swift_type, "result": "PASS" if not errors else "FAIL", "errors": errors[:10]})
        print(f"  [{'PASS' if not errors else 'FAIL'}] KU {path} -> {swift_type}" + (f"  {errors[:3]}" if errors else ""))
    passed = all(item["result"] == "PASS" for item in checks)
    save_evidence("ios_contract_check", {"structs_parsed": len(STRUCTS), "checks": checks, "result": "PASS" if passed else "FAIL",
                                          "scope": "JSON-shape compatibility with Swift Codable models; not an Xcode build."})
    print("RESULT:", "PASS" if passed else "FAIL", f"({len(STRUCTS)} Swift structs parsed)")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

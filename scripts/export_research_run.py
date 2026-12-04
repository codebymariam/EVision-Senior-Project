#!/usr/bin/env python3
"""Export Team 2 research runs (JSON bundle + flat CSV) for SDP-II analysis.

    python scripts/export_research_run.py                 # all datasets
    python scripts/export_research_run.py --dataset URBANEV

Writes var/exports/<timestamp>/evision_research_bundle.json and
evision_team2_decision_runs.csv. The bundle includes import runs, the
evidence passport checksum, every decision run with its assumptions and
parameter registry, and realized loss/regret where an outcome exists.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _api_client import PROJECT_ROOT, Api  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", choices=("URBANEV", "SIMULATOR"), default=None)
    args = parser.parse_args()
    api = Api()
    params = {"dataset_id": args.dataset} if args.dataset else {}
    bundle = api.ok(api.get("/api/v1/research/export/bundle", **params))
    csv_response = api.get("/api/v1/research/export/decision-runs.csv", **params)
    if csv_response.status_code != 200:
        raise SystemExit(f"CSV export failed: HTTP {csv_response.status_code}")
    folder = PROJECT_ROOT / "var" / "exports" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "evision_research_bundle.json").write_text(json.dumps(bundle, indent=2, default=str), encoding="utf-8")
    (folder / "evision_team2_decision_runs.csv").write_text(csv_response.text, encoding="utf-8")
    print(f"Exported {len(bundle['decision_runs'])} decision run(s) -> {folder}")
    print(f"bundle_sha256 {bundle['bundle_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

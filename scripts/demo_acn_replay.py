#!/usr/bin/env python3
"""Demo A — ACN Historical Replay with no future leakage (runs against the API).

  reset replay -> forecast displayed -> its actual hidden -> advance the replay
  clock -> actual released at available_at -> forecast error shown.

Writes evidence/runtime/demo_acn_replay.json. Requires the backend and a
completed Team 1 import. The replay clock is reset at the end.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _api_client import Api, Checks, save_evidence  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reconstruction", default="ACN_constrained")
    parser.add_argument("--horizon", type=int, default=1, choices=(1, 6, 24))
    args = parser.parse_args()
    api = Api()
    checks = Checks()
    rec, h = args.reconstruction, args.horizon
    control = lambda action, value=None: api.ok(api.post("/api/v1/research/acn/replay/control",
                                                        {"reconstruction": rec, "action": action, "value": value}))
    print(f"Demo A: ACN Historical Replay ({rec}, +{h}h target hour)")
    state = control("reset")
    checks.check("Replay reset to the first forecast origin", state["step_index"] == 0, state["replay_clock"])
    frame = api.ok(api.get("/api/v1/research/acn/replay/frame", reconstruction=rec, horizon=h))
    current = frame["horizons"][str(h)]["current"]
    checks.check("Forecast displayed at replay start", current is not None,
                 f"issued {current['issued_at']} target {current['target_end']} P50 {current['p50_kwh']:.2f} kWh")
    checks.check("Its actual is hidden (NOT YET AVAILABLE)", current["outcome"]["status"] == "NOT_YET_AVAILABLE",
                 f"available_at {current['outcome']['available_at']}")
    checks.check("No outcome of any horizon is released at start", frame["latest_known_observation"] is None)
    checks.check("ACN decisions are UNAVAILABLE (not ABSTAIN)", frame["decisions"]["trust_action"] == "UNAVAILABLE"
                 and frame["decisions"]["infrastructure_action"] == "UNAVAILABLE")
    record_id = current["record_id"]
    control("track", record_id)
    series = api.ok(api.get("/api/v1/research/acn/series", reconstruction=rec, horizon=h, lookback_hours=48))
    leaked = [p for p in series["forecast_points"] if p["actual_kwh"] is not None and p["actual_status"] != "RELEASED"]
    checks.check("Series exposes no unreleased actual", not leaked and all(p["actual_kwh"] is None for p in series["forecast_points"]))

    steps = 0
    frames = []
    while True:
        frame = api.ok(api.get("/api/v1/research/acn/replay/frame", reconstruction=rec, horizon=h))
        tracked = frame["tracked_forecast"]
        frames.append({"clock": frame["state"]["replay_clock"], "tracked_status": tracked["outcome"]["status"]})
        if tracked["outcome"]["status"] == "RELEASED":
            break
        checks_ok = tracked["outcome"].get("actual_kwh") is None
        if not checks_ok:
            checks.check("Actual stayed hidden before available_at", False)
            break
        control("next")
        steps += 1
        if steps > 30:
            break
    released = frame["tracked_forecast"]
    checks.check("Actual becomes available exactly when replay_clock >= available_at",
                 released["outcome"]["status"] == "RELEASED" and frame["state"]["replay_clock"] >= released["outcome"]["available_at"],
                 f"after {steps} 'Next hour' step(s); clock {frame['state']['replay_clock']} available_at {released['outcome']['available_at']}")
    checks.check("Hidden on every earlier frame", all(item["tracked_status"] == "NOT_YET_AVAILABLE" for item in frames[:-1]),
                 f"{len(frames) - 1} earlier frame(s) checked")
    outcome = released["outcome"]
    checks.check("Forecast error displayed", outcome.get("error_kwh") is not None,
                 f"P50 {released['p50_kwh']:.3f} kWh, actual {outcome['actual_kwh']:.3f} kWh, |error| {outcome['absolute_error_kwh']:.3f} kWh, label '{outcome['label']}'")
    evaluation = api.ok(api.get("/api/v1/research/acn/evaluation", reconstruction=rec, horizon=h))
    checks.check("Aggregate metrics withheld with too few matched pairs", evaluation["status"] == "INSUFFICIENT_MATCHED_OBSERVATIONS",
                 f"n={evaluation['n_matched']} < {evaluation['min_pairs_required']}")
    control("seek", 48)
    evaluation = api.ok(api.get("/api/v1/research/acn/evaluation", reconstruction=rec, horizon=h))
    checks.check("Aggregate metrics shown once enough matched pairs exist", evaluation["status"] == "OK",
                 f"n={evaluation['n_matched']} MAE {evaluation['mae_kwh']:.3f} kWh, coverage {evaluation['interval80_coverage']:.2f}")
    control("reset")
    control("speed", 2.0)
    control("play")
    import time
    time.sleep(2.2)
    playing = api.ok(api.get("/api/v1/research/acn/replay/state", reconstruction=rec))
    paused = control("pause")
    time.sleep(1.2)
    after_pause = api.ok(api.get("/api/v1/research/acn/replay/state", reconstruction=rec))
    checks.check("Play advances the replay clock at the selected speed (2x = 2 replay h/s)",
                 playing["is_playing"] and playing["step_index"] >= 4, f"step {playing['step_index']} after ~2.2 s")
    checks.check("Pause freezes the replay clock", after_pause["step_index"] == paused["step_index"] and not after_pause["is_playing"])
    control("speed", 1.0)
    control("track", None)
    control("reset")
    path = save_evidence(f"demo_acn_replay_{rec}_h{h}", {"reconstruction": rec, "horizon": h, "tracked_record": record_id,
                                             "frames": frames, "released": released, "checks": checks.items})
    print(f"Evidence: {path}")
    print("RESULT:", "PASS" if checks.all_passed else "FAIL")
    return 0 if checks.all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

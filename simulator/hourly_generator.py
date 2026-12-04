"""
live_logger_simulator.py
----------------------------------------------------------------------
Simulated data-logger feed -- a stand-in for the real KU logger while
procurement/installation is pending.

Produces one new hourly reading at a time, in the SAME schema used
throughout this project (timestamp_hour, energy_kwh) -- the same
columns as ACN_Hourly_constrained.csv, Norway_Hourly_constrained.csv,
and UrbanEV_Hourly_total.csv. That means the output of this script can
be fed straight into forecast_pipeline_v2.run_pipeline() or any other
downstream consumer (a dashboard, a database, whatever the team builds
around it) with no format translation.

The generated shape is not arbitrary noise. It follows the daily and
weekly charging pattern actually found in the ACN/Norway/UrbanEV
analysis: low overnight, a ramp through the morning, a sustained
daytime plateau, a taper in the evening, and weekends running lower
than weekdays. A small persistent "drift" term makes the level wander
slowly over time so it doesn't look like the exact same day repeating.

USAGE
  python live_logger_simulator.py                     catch up once, then exit
  python live_logger_simulator.py --loop               run forever, append every hour
  python live_logger_simulator.py --backfill-hours 72   seed 72h of history on first run
  python live_logger_simulator.py --csv other.csv --state other_state.json

Designed to be invoked on a schedule (cron / Task Scheduler / systemd
timer, once an hour) OR run continuously with --loop. Either way, every
invocation catches the file up to the current real hour and is safe to
re-run -- it never duplicates an hour that's already written.
"""

import argparse
import csv
import json
import os
import time
from datetime import datetime, timedelta, timezone

DEFAULT_CSV = "live_feed_hourly.csv"
DEFAULT_STATE = "live_feed_state.json"
DEFAULT_PEAK_KWH = 9.5
DEFAULT_BACKFILL_HOURS = 48
DRIFT_MIN, DRIFT_MAX = -1.5, 1.5

# relative charging intensity by hour of day (0-23) -- campus-style shape,
# calibrated to the daytime-peak pattern found in the real dataset analysis
HOUR_PROFILE = [
    0.15, 0.12, 0.10, 0.10, 0.12, 0.18,
    0.30, 0.55, 0.80, 0.95, 1.00, 1.00,
    0.98, 0.95, 0.92, 0.90, 0.88, 0.75,
    0.55, 0.40, 0.30, 0.25, 0.20, 0.17,
]


def _hour_seed(dt: datetime) -> int:
    """Integer seed unique to this calendar hour (hours since epoch)."""
    return int(dt.replace(minute=0, second=0, microsecond=0).timestamp() // 3600)


def _pseudo_random(seed: int) -> float:
    """
    Deterministic PRNG (mulberry32 port). Same seed always gives the same
    value, so re-running the script for an hour already written reproduces
    the same reading rather than a different random one each time.
    """
    seed = (seed + 0x6D2B79F5) & 0xFFFFFFFF
    t = seed
    t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
    t = (t ^ ((t + (((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF)) & 0xFFFFFFFF)) & 0xFFFFFFFF
    return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0


def next_drift(offset: float, dt: datetime) -> float:
    """One step of a small, bounded random walk -- persisted between runs."""
    r = _pseudo_random(_hour_seed(dt) + 13)
    stepped = offset + (r - 0.5) * 0.6
    return max(DRIFT_MIN, min(DRIFT_MAX, stepped))


def generate_reading(dt: datetime, drift_offset: float, peak_kwh: float = DEFAULT_PEAK_KWH) -> float:
    """The core algorithm: hour-of-day profile x weekday/weekend x noise x drift."""
    is_weekend = dt.weekday() >= 5  # Python: Mon=0 .. Sun=6
    base = HOUR_PROFILE[dt.hour] * (0.55 if is_weekend else 1.0) * peak_kwh
    seed = _hour_seed(dt)
    r1 = _pseudo_random(seed)
    r2 = _pseudo_random(seed + 99991)
    noise = ((r1 + r2) / 2 - 0.5) * base * 0.25
    return max(0.0, base + noise + drift_offset)


# ---------------------------------------------------------------------
# Persistence -- CSV of readings + a small JSON sidecar for the drift state
# (drift can't be re-derived from the CSV alone, since it's a running walk)
# ---------------------------------------------------------------------

def load_state(state_path: str) -> dict:
    if os.path.exists(state_path):
        with open(state_path, "r") as f:
            return json.load(f)
    return {"drift_offset": 0.0}


def save_state(state_path: str, state: dict):
    with open(state_path, "w") as f:
        json.dump(state, f)


def last_written_hour(csv_path: str):
    if not os.path.exists(csv_path):
        return None
    last = None
    with open(csv_path, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            last = row["timestamp_hour"]
    if last is None:
        return None
    return datetime.fromisoformat(last)


def append_rows(csv_path: str, rows: list):
    file_exists = os.path.exists(csv_path)
    with open(csv_path, "a", newline="") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["timestamp_hour", "energy_kwh"])
        for dt, val in rows:
            writer.writerow([dt.isoformat(), round(val, 2)])


def catch_up(csv_path: str, state_path: str, peak_kwh: float = DEFAULT_PEAK_KWH,
             backfill_hours: int = DEFAULT_BACKFILL_HOURS) -> int:
    """
    Bring the CSV up to the current real hour: generate and append every
    missing hour since the last row written (or seed `backfill_hours` of
    history if the file doesn't exist yet). Returns the number of rows added.
    Safe to call repeatedly -- never re-writes an hour already present.
    """
    now_hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    state = load_state(state_path)
    drift_offset = state.get("drift_offset", 0.0)

    last = last_written_hour(csv_path)
    if last is None:
        cursor = now_hour - timedelta(hours=backfill_hours - 1)
    else:
        cursor = last + timedelta(hours=1)

    rows = []
    while cursor <= now_hour:
        drift_offset = next_drift(drift_offset, cursor)
        value = generate_reading(cursor, drift_offset, peak_kwh)
        rows.append((cursor, value))
        cursor += timedelta(hours=1)

    if rows:
        append_rows(csv_path, rows)
        save_state(state_path, {"drift_offset": drift_offset})

    return len(rows)


def main():
    parser = argparse.ArgumentParser(description="Simulated hourly data-logger feed (placeholder for the real KU logger).")
    parser.add_argument("--csv", default=DEFAULT_CSV, help="Output CSV path (timestamp_hour, energy_kwh)")
    parser.add_argument("--state", default=DEFAULT_STATE, help="Sidecar JSON path for persisted drift state")
    parser.add_argument("--peak-kwh", type=float, default=DEFAULT_PEAK_KWH, help="Approximate peak hourly kWh")
    parser.add_argument("--backfill-hours", type=int, default=DEFAULT_BACKFILL_HOURS, help="Hours of history to seed on first run")
    parser.add_argument("--loop", action="store_true", help="Run forever, checking every --interval seconds for a new hour to append")
    parser.add_argument("--interval", type=int, default=60, help="Seconds between checks in --loop mode")
    args = parser.parse_args()

    added = catch_up(args.csv, args.state, args.peak_kwh, args.backfill_hours)
    print(f"[{datetime.now().isoformat(timespec='seconds')}] caught up: {added} row(s) added to {args.csv}")

    if not args.loop:
        return

    print(f"Running continuously, checking every {args.interval}s for a new hour...")
    try:
        while True:
            time.sleep(args.interval)
            added = catch_up(args.csv, args.state, args.peak_kwh, args.backfill_hours)
            if added:
                print(f"[{datetime.now().isoformat(timespec='seconds')}] {added} new row(s) appended")
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()

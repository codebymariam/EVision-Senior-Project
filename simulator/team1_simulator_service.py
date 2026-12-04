"""Continuous, restart-safe adapter from Alia's synthetic hourly feed to Team 1 forecasts.

This is a SIMULATED stream, not a KU logger. It writes to separate Team 1
simulator tables, persists drift with each hour, and deduplicates by site,
source and completed-hour timestamp. One simulated hour is emitted every
minute by default; use --tick-seconds 3600 for wall-clock hourly updates.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import logging
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

from app.team1_simulator_forecast import (  # noqa: E402
    DEFAULT_RETRAIN_EVERY_HOURS,
    MODEL_NAME,
    MODEL_VERSION,
    PROFILE_TIMEZONE,
    ForecastReadinessError,
    Team1QuantileForecaster,
)
from simulator.auth_client import API_BASE, login_headers, selected_organization, tenant_site_id  # noqa: E402


SOURCE_ID = "ALIA_LOGGER_SIMULATOR"
SOURCE_LABEL = "Alia unchanged hourly generator; UTC completed-hour adapter; Asia/Dubai profile setting"
SOURCE_ROOT = PROJECT_ROOT / "integrations" / "team1" / "alia_logger" / "source"
SEED_CSV = PROJECT_ROOT / "integrations" / "team1" / "alia_logger" / "results" / "run1" / "SYNTHETIC_completed_hours.csv"
MODEL_CACHE = PROJECT_ROOT / "var" / "team1_simulator" / "quantile_model.joblib"
HOUR = timedelta(hours=1)
PEAK_KWH = float(os.getenv("EVISION_TEAM1_PEAK_KWH", "9.5"))
RETRAIN_EVERY_HOURS = int(os.getenv("EVISION_TEAM1_RETRAIN_EVERY_HOURS", str(DEFAULT_RETRAIN_EVERY_HOURS)))


def _load_alia_generator():
    generator_path = SOURCE_ROOT / "live_logger_simulator.py"
    if not generator_path.is_file():
        raise FileNotFoundError(f"Alia generator not found: {generator_path}")
    spec = importlib.util.spec_from_file_location("evision_alia_simulator", generator_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load the supplied Alia simulator source")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ALIA = _load_alia_generator()


def _parse_aware_hour(text: str) -> datetime:
    stamp = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Simulator timestamps must include an explicit UTC offset")
    stamp = stamp.astimezone(timezone.utc)
    if any((stamp.minute, stamp.second, stamp.microsecond)):
        raise ValueError("Simulator timestamps must be completed-hour interval ends")
    return stamp


def build_bootstrap_rows(path: Path, site_id: str) -> list[dict]:
    """Replay the shipped synthetic sample and recover its persisted drift state."""
    if not path.is_file():
        raise FileNotFoundError(f"Team 1 seed feed not found: {path}")
    rows = []
    drift = 0.0
    previous = None
    zone = ZoneInfo(PROFILE_TIMEZONE)
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["timestamp_hour", "energy_kwh"]:
            raise ValueError("Seed feed must contain timestamp_hour, energy_kwh in that order")
        for source_row in reader:
            end = _parse_aware_hour(source_row["timestamp_hour"])
            if previous is not None and end - previous != HOUR:
                raise ValueError("Seed feed contains a missing or out-of-order completed hour")
            energy = float(source_row["energy_kwh"])
            if energy < 0 or not math.isfinite(energy):
                raise ValueError("Seed feed energy must be finite and nonnegative")
            interval_start = (end - HOUR).astimezone(zone)
            drift = ALIA.next_drift(drift, interval_start)
            reproduced = round(ALIA.generate_reading(interval_start, drift, PEAK_KWH), 2)
            if abs(reproduced - energy) > 0.011:
                raise ValueError(
                    f"Seed feed no longer matches the supplied Alia generator at {end.isoformat()}"
                )
            rows.append({
                "timestamp_hour": end.isoformat(),
                "energy_kwh": energy,
                "drift_offset": drift,
                "data_kind": "SYNTHETIC_LOGGER_SOFTWARE_CHECK",
                "data_source": "Alia synthetic software-test seed; historical bootstrap only",
            })
            previous = end
    if len(rows) < 168 + 14 * 24 + 24:
        raise ValueError("Seed feed is too short for the supplied weekly features and 14-day calibration window")
    return rows


def generate_next_hour(latest_record: dict) -> dict:
    """Create one new completed hour after the database's latest interval."""
    latest = _parse_aware_hour(latest_record["timestamp_hour"])
    drift = latest_record.get("drift_offset")
    if drift is None:
        raise ValueError("Latest simulator row has no persisted drift state; refusing a discontinuous restart")
    next_end = latest + HOUR
    interval_start = (next_end - HOUR).astimezone(ZoneInfo(PROFILE_TIMEZONE))
    next_drift = ALIA.next_drift(float(drift), interval_start)
    value = round(ALIA.generate_reading(interval_start, next_drift, PEAK_KWH), 2)
    return {
        "timestamp_hour": next_end.isoformat(),
        "energy_kwh": value,
        "drift_offset": next_drift,
        "data_kind": "SIMULATED_LOGGER_SERVICE",
        "data_source": SOURCE_LABEL,
    }


RETRY_DELAYS_SECONDS = (1, 2, 4)
MAX_CONSECUTIVE_FAILURES = int(os.getenv("EVISION_TEAM1_MAX_CONSECUTIVE_FAILURES", "10"))


def _site_control(client) -> dict | None:
    """Simulation clock set from the iPad (play / pause / step / speed / reset). None = backend without v18.4 routes."""
    try:
        return client.request("GET", "/api/v1/site/control", timeout=10)
    except Exception as exc:  # noqa: BLE001 — fall back to the fixed tick
        logging.debug("Site control unavailable (%s); using fixed tick", exc)
        return None


def wait_for_turn(client, tick_seconds: int, last_emit: float, last_generation):
    """Block until the next simulated hour is due.

    Returns (kind, seconds_per_hour, generation) with kind 'tick' (playing and due), 'step' (one stepped hour
    while paused) or 'reset' (the live part was rewound: refit and republish from the history end).
    """
    while True:
        ctl = _site_control(client)
        if ctl is None:
            remaining = tick_seconds - (time.monotonic() - last_emit)
            if remaining > 0:
                time.sleep(remaining)
            return "tick", float(tick_seconds), last_generation
        generation = ctl.get("reset_generation", 0)
        if last_generation is not None and generation != last_generation:
            return "reset", float(ctl["seconds_per_hour"]), generation
        if ctl.get("pending_steps", 0) > 0:
            return "step", float(ctl["seconds_per_hour"]), generation
        sph = float(ctl["seconds_per_hour"])
        if ctl.get("status") == "PLAYING" and time.monotonic() - last_emit >= sph:
            return "tick", sph, generation
        time.sleep(min(0.5, max(0.1, sph / 4)))


class SimulatedForecastFailure(RuntimeError):
    """Raised only by --fail-forecast-once to demonstrate visible failure handling."""


class EvisionApiClient:
    """Authenticated API client with bounded retry for transient failures.

    Retry policy (agreed setting proposed to Team 1): up to 3 retries with
    1 s / 2 s / 4 s back-off for connection errors and HTTP 5xx; 4xx responses
    are never retried (they are contract or validation errors).
    """

    def __init__(self, base_url: str = API_BASE, organization: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.organization = organization
        self.headers = login_headers(organization)

    def _send(self, method, path, params, payload, timeout):
        return requests.request(
            method,
            f"{self.base_url}{path}",
            params=params,
            json=payload,
            headers=self.headers,
            timeout=timeout,
        )

    def request(self, method: str, path: str, *, params=None, payload=None, timeout=30):
        last_error = None
        for attempt, delay in enumerate((0,) + RETRY_DELAYS_SECONDS):
            if delay:
                time.sleep(delay)
            try:
                response = self._send(method, path, params, payload, timeout)
                if response.status_code == 401:
                    self.headers = login_headers(self.organization)
                    response = self._send(method, path, params, payload, timeout)
                if response.status_code >= 500:
                    last_error = requests.HTTPError(f"HTTP {response.status_code} from {path}", response=response)
                    logging.warning("Transient backend error on %s (attempt %s): %s", path, attempt + 1, response.status_code)
                    continue
                response.raise_for_status()
                return response.json()
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = exc
                logging.warning("Backend unreachable on %s (attempt %s): %s", path, attempt + 1, exc)
        raise last_error


def _forecast_payload(site_id: str, result: dict, tick_seconds: int) -> dict:
    all_rows = result["forecasts"]
    return {
        "site_id": site_id,
        "source_id": SOURCE_ID,
        "origin": result["origin"],
        "issued_at": result["issued_at"],
        "model_run_id": result["model_run_id"],
        "model_name": result["model_name"],
        "model_version": result["model_version"],
        "calibration_method": all_rows[0]["calibration_method"],
        "training_origin": all_rows[0]["training_origin"],
        "fitted_at": all_rows[0]["fitted_at"],
        "data_source": SOURCE_LABEL,
        "expected_update_interval_seconds": tick_seconds,
        "forecasts": [
            {
                "horizon_hours": row["horizon_hours"],
                "target_hour_end": row["target_hour_end"],
                "p10_kwh": row["p10_kwh"],
                "p50_kwh": row["p50_kwh"],
                "p90_kwh": row["p90_kwh"],
                "interval80_lower_kwh": row["interval80_lower_kwh"],
                "interval80_upper_kwh": row["interval80_upper_kwh"],
                "training_rows": row["training_rows"],
                "calibration_rows": row["calibration_rows"],
                "last_fit_target": row["last_fit_target"],
                "last_calibration_target": row["last_calibration_target"],
            }
            for row in all_rows
        ],
    }


def _update_state(
    client: EvisionApiClient,
    site_id: str,
    status: str,
    tick_seconds: int,
    model: Team1QuantileForecaster | None = None,
    result: dict | None = None,
    last_error: str | None = None,
):
    payload = {
        "site_id": site_id,
        "source_id": SOURCE_ID,
        "service_status": status,
        "last_error": (last_error[:2000] if last_error else None),
        "tick_seconds": tick_seconds,
    }
    if result:
        payload["last_successful_update_at"] = result["issued_at"]
        payload["latest_origin"] = result["origin"]
    if model:
        payload["model_name"] = MODEL_NAME
        payload["model_version"] = MODEL_VERSION
        payload["model_run_id"] = model.model_run_id
        payload["last_trained_at"] = model.fitted_at
    try:
        client.request("PUT", "/api/v1/team1/simulator/state", payload=payload)
    except Exception as exc:
        logging.warning("Could not update simulator service status: %s", exc)


def _readings(client: EvisionApiClient, site_id: str) -> list[dict]:
    rows = client.request(
        "GET",
        "/api/v1/team1/simulator/hours",
        params={"site_id": site_id, "limit": 5000},
    )
    if not rows:
        raise ForecastReadinessError("No simulator history is available after bootstrap")
    return rows


def _load_or_fit_model(rows: list[dict], force_retrain: bool = False):
    latest = rows[-1]["timestamp_hour"]
    model = None
    if MODEL_CACHE.is_file() and not force_retrain:
        try:
            candidate = Team1QuantileForecaster.load(MODEL_CACHE)
            if not candidate.should_retrain(latest, RETRAIN_EVERY_HOURS):
                model = candidate
        except Exception as exc:
            logging.warning("Cached Team 1 model could not be reused; will refit: %s", exc)
    if model is None:
        model = Team1QuantileForecaster().fit(rows)
        model.save(MODEL_CACHE)
        logging.info(
            "Fitted %s %s at %s (retrain interval %sh)",
            MODEL_NAME,
            MODEL_VERSION,
            model.training_origin,
            RETRAIN_EVERY_HOURS,
        )
    return model


def process_latest(
    client: EvisionApiClient,
    site_id: str,
    tick_seconds: int,
    force_retrain: bool = False,
    simulate_failure: bool = False,
):
    rows = _readings(client, site_id)
    model = _load_or_fit_model(rows, force_retrain=force_retrain)
    if simulate_failure:
        raise SimulatedForecastFailure(
            f"SIMULATED FORECAST FAILURE (--fail-forecast-once) at origin {rows[-1]['timestamp_hour']}; "
            "no forecast was published for this hour"
        )
    result = model.predict(rows)
    stored = client.request(
        "POST",
        "/api/v1/team1/simulator/forecasts/batch",
        payload=_forecast_payload(site_id, result, tick_seconds),
    )
    logging.info(
        "Forecast update %s at simulated origin %s; horizons=%s",
        stored.get("status"),
        result["origin"],
        ",".join(str(row["horizon_hours"]) for row in result["forecasts"]),
    )
    # A restart can encounter an origin whose forecast batch was already stored.
    # Report the persisted issue time in that case; do not make an old forecast
    # look newly issued just because the worker restarted.
    persisted = stored.get("forecasts") or result["forecasts"]
    state_result = dict(result)
    if persisted:
        state_result["issued_at"] = persisted[0].get("issued_at", result["issued_at"])
        state_result["origin"] = persisted[0].get("origin", result["origin"])
    _update_state(client, site_id, "RUNNING", tick_seconds, model, state_result)
    # Return the PERSISTED issue time so later state updates (e.g. STOPPED on a
    # bounded run or restart) never make an old forecast look newly issued.
    return rows, model, state_result


def run(
    tick_seconds: int,
    max_hours: int = 0,
    bootstrap_only: bool = False,
    organization_override: str | None = None,
    fail_forecast_once: bool = False,
):
    if tick_seconds < 1:
        raise ValueError("tick_seconds must be at least one")
    if max_hours < 0:
        raise ValueError("max_hours must not be negative")
    organization = selected_organization(organization_override)
    site_id = tenant_site_id(organization)
    client = EvisionApiClient(organization=organization)
    _update_state(client, site_id, "STARTING", tick_seconds)
    model = result = None
    emitted = 0
    try:
        seed_rows = build_bootstrap_rows(SEED_CSV, site_id)
        bootstrap = client.request(
            "POST",
            "/api/v1/team1/simulator/hours/bootstrap",
            payload={
                "site_id": site_id,
                "source_id": SOURCE_ID,
                "rows": seed_rows,
            },
            timeout=60,
        )
        logging.info(
            "Bootstrap %s: %s inserted, %s duplicate of %s packaged synthetic hours",
            bootstrap.get("status"),
            bootstrap.get("inserted"),
            bootstrap.get("duplicates"),
            bootstrap.get("rows_received"),
        )
        rows, model, result = process_latest(client, site_id, tick_seconds)
        if bootstrap_only:
            _update_state(client, site_id, "STOPPED", tick_seconds, model, result)
            return

        consecutive_failures = 0
        pending_failure = fail_forecast_once
        last_tick_error = None
        last_emit = time.monotonic()
        # Bounded runs (--max-hours, acceptance demos) keep their fixed tick; only the continuous
        # service follows the iPad simulation clock (play / pause / step / speed / reset).
        follow_clock = max_hours == 0
        initial = _site_control(client) if follow_clock else None
        generation = initial.get("reset_generation", 0) if initial else None
        while max_hours == 0 or emitted < max_hours:
            if follow_clock:
                kind, seconds_per_hour, new_generation = wait_for_turn(client, tick_seconds, last_emit, generation)
            else:
                time.sleep(tick_seconds)
                kind, seconds_per_hour, new_generation = "tick", float(tick_seconds), generation
            tick_for_state = max(1, int(round(seconds_per_hour)))
            if kind == "reset":
                generation = new_generation
                logging.info("Simulation reset (generation %s): refitting from the end of the synthetic history", generation)
                try:
                    rows, model, result = process_latest(client, site_id, tick_for_state, force_retrain=True)
                except Exception as exc:  # noqa: BLE001
                    _update_state(client, site_id, "ERROR", tick_for_state, model, None, f"{type(exc).__name__}: {exc}")
                last_emit = time.monotonic()
                continue
            generation = new_generation
            last_emit = time.monotonic()
            tick_seconds_effective = tick_for_state
            try:
                if kind == "step":
                    client.request("POST", "/api/v1/site/control", payload={"action": "consume_step"})
                latest = _readings(client, site_id)[-1]
                new_record = generate_next_hour(latest)
                inserted = client.request(
                    "POST",
                    "/api/v1/team1/simulator/hours",
                    payload={
                        "site_id": site_id,
                        "source_id": SOURCE_ID,
                        "record": new_record,
                    },
                )
                logging.info(
                    "Completed simulated hour %s kWh at %s -> %s",
                    new_record["energy_kwh"],
                    new_record["timestamp_hour"],
                    inserted.get("validation_result", inserted.get("status")),
                )
                if inserted.get("status") == "quarantined":
                    logging.warning("Simulated hour quarantined: %s; no forecast issued from it", inserted.get("reasons"))
                    continue
                if inserted.get("inserted"):
                    emitted += 1
                rows, model, result = process_latest(
                    client, site_id, tick_seconds_effective, simulate_failure=pending_failure
                )
                consecutive_failures = 0
                last_tick_error = None
            except SimulatedForecastFailure as exc:
                pending_failure = False
                last_tick_error = str(exc)
                logging.error("%s", exc)
                _update_state(client, site_id, "ERROR", tick_seconds, model, None, str(exc))
            except (requests.RequestException, ForecastReadinessError, ValueError) as exc:
                consecutive_failures += 1
                last_tick_error = f"{type(exc).__name__}: {exc}"
                logging.error("Update failed (%s consecutive): %s", consecutive_failures, exc)
                _update_state(client, site_id, "ERROR", tick_seconds, model, None, f"{type(exc).__name__}: {exc}")
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    raise RuntimeError(f"Stopping after {consecutive_failures} consecutive failures") from exc
    except KeyboardInterrupt:
        logging.info("Simulator service stopped by operator")
        _update_state(client, site_id, "STOPPED", tick_seconds, model, result)
    except Exception as exc:
        _update_state(client, site_id, "ERROR", tick_seconds, model, result, str(exc))
        raise
    finally:
        if max_hours > 0 and emitted >= max_hours:
            if locals().get("last_tick_error"):
                # Keep the failure visible: a bounded run that ended on a failed
                # tick must not be reported as a clean stop.
                _update_state(client, site_id, "ERROR", tick_seconds, model, None, locals()["last_tick_error"])
            else:
                _update_state(client, site_id, "STOPPED", tick_seconds, model, result)


def main():
    default_tick = int(os.getenv("EVISION_TEAM1_SIMULATOR_TICK_SECONDS", "60"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tick-seconds", type=int, default=default_tick,
                        help="Real seconds per simulated completed hour; default 60")
    parser.add_argument("--max-hours", type=int, default=0,
                        help="Stop after emitting this many new simulated hours; 0 runs continuously")
    parser.add_argument(
        "--organization", choices=("OTHERCOMPANY",), default="OTHERCOMPANY",
        help="External Research tenant only (evision_othercompany); KU is protected",
    )
    parser.add_argument("--bootstrap-only", action="store_true",
                        help="Load/deduplicate the packaged history and publish its current forecast batch")
    parser.add_argument("--fail-forecast-once", action="store_true",
                        help="Acceptance test: make the first new hour's forecast fail visibly (state ERROR, no forecast)")
    args = parser.parse_args()
    if args.max_hours and args.bootstrap_only:
        parser.error("--max-hours and --bootstrap-only cannot be combined")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        run(args.tick_seconds, args.max_hours, args.bootstrap_only, args.organization, args.fail_forecast_once)
    except Exception as exc:
        logging.exception("Team 1 simulator service failed: %s", exc)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()

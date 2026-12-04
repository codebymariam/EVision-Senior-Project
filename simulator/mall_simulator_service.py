"""Mall Use Case (Simulated) — simulated charging-management system + forecasting worker.

Acts like a CSMS integration would: each simulated charger meter signs its completed-hour reading (v20.1: HMAC-SHA256,
Mohammed's schema 1.0) and sends it to the security gateway (POST /api/v1/security/device/measurements/batch); then the
completed hour (meter readings, sessions, site telemetry, availability events) is posted to POST /api/v1/mall/ingest/hours,
which stores a reading only if its signed packet was ACCEPTED. Then +1/+6/+24 h forecasts are issued for the site and each
charger. Device secrets are read from the backend-only file var/security/device_secrets.json (never from the iPad app).
Everything it produces is SIMULATED. It authenticates as the MALL tenant and never touches KU or External Research.

First start: generates ~105 days of reproducible history (bootstrap), stores an engine checkpoint, trains the models.
Then it follows the in-app clock (play / pause / step / speed / reset) and keeps the engine state checkpointed, so a
restart continues exactly where it stopped (accepted hours are never overwritten; repeats are idempotent duplicates).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

from app.mall import config as cfg  # noqa: E402
from app.mall.engine import ENGINE_VERSION, EngineParams, MallEngine, Prices  # noqa: E402
from app.team1_simulator_forecast import MODEL_NAME, MODEL_VERSION, ForecastReadinessError, Team1QuantileForecaster  # noqa: E402
from app.security import registry as sec_registry  # noqa: E402
from app.security.mall_link import signed_envelopes  # noqa: E402
from simulator.auth_client import login_headers  # noqa: E402

MODEL_DIR = PROJECT_ROOT / "var" / "mall" / "models"
RETRAIN_EVERY_HOURS = int(os.getenv("EVISION_MALL_RETRAIN_EVERY_HOURS", "24"))
DEFAULT_SPH = float(os.getenv("EVISION_MALL_SECONDS_PER_HOUR", "5"))
BOOTSTRAP_BATCH = 48
TARGETS = ("SITE",) + cfg.CHARGER_IDS


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.headers = login_headers("MALL", self.base)

    def call(self, method: str, path: str, *, params=None, payload=None, timeout=120):
        last = None
        for attempt, delay in enumerate((0, 1, 2, 4)):
            if delay:
                time.sleep(delay)
            try:
                r = requests.request(method, self.base + path, params=params, json=payload, headers=self.headers, timeout=timeout)
                if r.status_code == 401:
                    self.headers = login_headers("MALL", self.base)
                    r = requests.request(method, self.base + path, params=params, json=payload, headers=self.headers, timeout=timeout)
                if r.status_code >= 500:
                    last = requests.HTTPError(f"HTTP {r.status_code} from {path}")
                    continue
                if r.status_code >= 400:
                    raise RuntimeError(f"HTTP {r.status_code} from {path}: {r.text[:300]}")
                return r.json()
            except (requests.ConnectionError, requests.Timeout) as exc:
                last = exc
        raise last


def wire(pkt: dict) -> dict:
    """What the simulated CSMS reports: missing meter readings are simply absent."""
    out = dict(pkt)
    out["readings"] = [{k: r[k] for k in ("charger_id", "energy_kwh", "peak_kw")} for r in pkt["readings"] if not r["missing"]]
    out["source"] = cfg.SOURCE_ID
    return out


def sign_and_send(client: Client, raw_packets: list, generation: int, bootstrap: bool = False) -> dict:
    """Simulated meters sign their readings and send them to the security gateway (before the hour is ingested)."""
    envs = []
    for p in raw_packets:
        envs.extend(signed_envelopes(p, generation, sec_registry.client_credentials))
    counts: dict = {}
    for i in range(0, len(envs), 288):
        res = client.call("POST", "/api/v1/security/device/measurements/batch",
                          payload={"items": envs[i:i + 288], "bootstrap": bootstrap}, timeout=600)
        for k, v in res["counts"].items():
            counts[k] = counts.get(k, 0) + v
        bad = [r for r in res["results"] if r["verdict"] not in ("ACCEPTED", "ACCEPTED_FLAGGED", "DUPLICATE")]
        if bad:
            logging.warning("Security gateway quarantined %s signed reading(s): %s", len(bad), bad[:2])
    return counts


def generation_of(client: Client) -> int:
    return int(client.call("GET", "/api/v1/mall/control")["reset_generation"])


def prices(client: Client) -> Prices:
    s = client.call("GET", "/api/v1/mall/settings")
    return Prices.from_settings(s["values"], s["version"])


def state(client: Client, **kw):
    try:
        client.call("PUT", "/api/v1/mall/service-state", payload=kw)
    except Exception as exc:  # noqa: BLE001
        logging.warning("Could not update service state: %s", exc)


def checkpoint(client: Client, kind: str, eng: MallEngine):
    client.call("PUT", "/api/v1/mall/ingest/checkpoint", payload={"kind": kind, "hour_end": eng.clock.isoformat(), "state": eng.dump_state(),
                                                                  "params": eng.p.to_dict(), "engine_version": ENGINE_VERSION})


def load_engine(client: Client) -> MallEngine | None:
    cp = client.call("GET", "/api/v1/mall/ingest/checkpoint", params={"kind": "LATEST"})["checkpoint"]
    if not cp:
        return None
    return MallEngine.from_state(EngineParams(), cp["state"])


def bootstrap(client: Client) -> MallEngine:
    eng = MallEngine(EngineParams())
    pr = prices(client)
    total = cfg.HISTORY_DAYS * 24
    logging.info("Generating %s simulated hours of mall history (%s days)…", total, cfg.HISTORY_DAYS)
    state(client, status="BOOTSTRAPPING", engine_version=ENGINE_VERSION)
    batch = []
    gen = generation_of(client)
    for i in range(total):
        batch.append(eng.advance_hour(pr))
        if len(batch) == BOOTSTRAP_BATCH or i == total - 1:
            sign_and_send(client, batch, gen, bootstrap=True)
            res = client.call("POST", "/api/v1/mall/ingest/hours", payload={"packets": [wire(p) for p in batch], "bootstrap": True}, timeout=600)
            if res["rejected"]:
                bad = [r for r in res["results"] if r["status"] == "REJECTED"][:3]
                raise RuntimeError(f"Bootstrap packets rejected: {bad}")
            batch = []
            if (i + 1) % (24 * 10) == 0:
                logging.info("… %s / %s hours", i + 1, total)
    checkpoint(client, "BOOTSTRAP_END", eng)
    checkpoint(client, "LATEST", eng)
    logging.info("Mall history ready up to %s", eng.clock.isoformat())
    return eng


def forecast_all(client: Client, force_retrain: bool = False) -> dict:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    info, errors, latest_origin = {}, [], None
    for target in TARGETS:
        series = client.call("GET", "/api/v1/mall/series", params={"target": target})["records"]
        path = MODEL_DIR / f"{target}.joblib"
        model = None
        try:
            if path.is_file() and not force_retrain:
                cand = Team1QuantileForecaster.load(path)
                if series and not cand.should_retrain(series[-1]["timestamp_hour"], RETRAIN_EVERY_HOURS):
                    model = cand
            if model is None:
                model = Team1QuantileForecaster().fit(series)
                model.save(path)
                logging.info("Trained %s model (run %s) up to %s", target, model.model_run_id, model.training_origin)
            res = model.predict(series)
        except ForecastReadinessError as exc:
            errors.append(f"{target}: {exc}")
            continue
        rows = res["forecasts"]
        payload = {"target": target, "origin": res["origin"], "issued_at": res["issued_at"], "model_run_id": res["model_run_id"],
                   "model_name": MODEL_NAME, "model_version": MODEL_VERSION, "calibration_method": rows[0]["calibration_method"],
                   "training_origin": rows[0]["training_origin"], "fitted_at": rows[0]["fitted_at"],
                   "forecasts": [{k: r[k] for k in ("horizon_hours", "target_hour_end", "p10_kwh", "p50_kwh", "p90_kwh", "interval80_lower_kwh",
                                                     "interval80_upper_kwh", "training_rows", "calibration_rows")} for r in rows]}
        client.call("POST", "/api/v1/mall/forecasts/batch", payload=payload)
        info[target] = {"run_id": model.model_run_id, "trained_at": model.fitted_at, "training_origin": model.training_origin}
        latest_origin = res["origin"]
    return {"models": info, "errors": errors, "origin": latest_origin}


def run(base: str, max_hours: int = 0, bootstrap_only: bool = False):
    client = Client(base)
    state(client, status="STARTING", engine_version=ENGINE_VERSION, last_error=None)
    eng = load_engine(client)
    retrained_at_start = False
    if eng is None:
        eng = bootstrap(client)
        out = forecast_all(client, force_retrain=True)
        retrained_at_start = True
    else:
        logging.info("Resuming the mall simulation from %s", eng.clock.isoformat())
        out = forecast_all(client)
    state(client, status="RUNNING", last_success_at=datetime.now(timezone.utc).isoformat(), latest_hour=eng.clock.isoformat(),
          models=out["models"], last_error="; ".join(out["errors"]) or None)
    try:
        client.call("GET", "/api/v1/mall/expansion", timeout=600)     # warm the expansion-scenario cache
    except Exception as exc:  # noqa: BLE001
        logging.warning("Expansion scenarios not computed: %s", exc)
    if bootstrap_only:
        state(client, status="STOPPED")
        return
    ctl = client.call("GET", "/api/v1/mall/control")
    generation = ctl["reset_generation"]
    if ctl.get("seconds_per_hour") is None:
        client.call("POST", "/api/v1/mall/control", payload={"action": "speed", "seconds_per_hour": DEFAULT_SPH})
    last_emit = time.monotonic()
    emitted = 0
    since_retrain = 0 if retrained_at_start else None
    while max_hours == 0 or emitted < max_hours:
        ctl = client.call("GET", "/api/v1/mall/control")
        if ctl["reset_generation"] != generation:
            generation = ctl["reset_generation"]
            eng = load_engine(client)
            logging.info("Reset (generation %s): rewound to %s", generation, eng.clock.isoformat())
            out = forecast_all(client, force_retrain=True)
            state(client, status="RUNNING", last_success_at=datetime.now(timezone.utc).isoformat(), latest_hour=eng.clock.isoformat(), models=out["models"])
            continue
        due = ctl["pending_steps"] > 0 or (ctl["status"] == "PLAYING" and time.monotonic() - last_emit >= float(ctl["seconds_per_hour"]))
        if max_hours and not due:
            due = time.monotonic() - last_emit >= float(ctl["seconds_per_hour"])
        if not due:
            time.sleep(min(0.5, max(0.1, float(ctl["seconds_per_hour"]) / 4)))
            continue
        last_emit = time.monotonic()
        try:
            if ctl["pending_steps"] > 0:
                client.call("POST", "/api/v1/mall/control", payload={"action": "consume_step"})
            pkt = eng.advance_hour(prices(client))
            clock = ctl.get("simulated_clock")
            if clock and datetime.fromisoformat(pkt["hour_end"]) <= datetime.fromisoformat(clock):
                # restart after the hour was ingested but before the checkpoint: do not re-sign (a re-signed copy would be a
                # MESSAGE_ID_REUSE replay); the stored hour is kept and the engine state catches up.
                checkpoint(client, "LATEST", eng)
                continue
            sign_and_send(client, [pkt], generation)
            res = client.call("POST", "/api/v1/mall/ingest/hours", payload={"packets": [wire(pkt)]})
            r0 = res["results"][0]
            if r0["status"] == "REJECTED":
                raise RuntimeError(f"Hour {pkt['hour_end']} rejected: {r0['reasons']}")
            checkpoint(client, "LATEST", eng)
            emitted += 1
            out = forecast_all(client)
            if "SITE" in out["models"] and out["models"]["SITE"]["training_origin"] == pkt["hour_end"]:
                try:
                    client.call("GET", "/api/v1/mall/expansion", timeout=600)
                except Exception as exc:  # noqa: BLE001
                    logging.warning("Expansion scenarios not refreshed: %s", exc)
            state(client, status="RUNNING", last_success_at=datetime.now(timezone.utc).isoformat(), latest_hour=pkt["hour_end"],
                  models=out["models"], last_error="; ".join(out["errors"]) or None)
            excl = r0.get("security_excluded") or {}
            logging.info("Hour %s: %.1f kWh, %s sessions ended, %s lost; forecasts %s%s", pkt["hour_end"], pkt["site"]["energy_kwh"],
                         len(pkt["sessions_ended"]), len(pkt["unserved"]), ",".join(out["models"]) or "none",
                         f"; security excluded {sorted(excl)}" if excl else "")
        except Exception as exc:  # noqa: BLE001
            logging.error("Mall update failed: %s", exc)
            state(client, status="ERROR", last_error=f"{type(exc).__name__}: {exc}"[:1500])
            time.sleep(2)
    state(client, status="STOPPED")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--api-base", default=os.getenv("EVISION_API_BASE", "http://127.0.0.1:8000"))
    ap.add_argument("--max-hours", type=int, default=0, help="stop after this many new simulated hours (0 = run continuously)")
    ap.add_argument("--bootstrap-only", action="store_true", help="generate the history (if needed), train, forecast, then stop")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        run(a.api_base, a.max_hours, a.bootstrap_only)
    except KeyboardInterrupt:
        logging.info("Mall simulator stopped")


if __name__ == "__main__":
    main()

"""Read-only Smappee cloud integration. No dependency on existing KU research tables.

Five-minute samples use UTC interval-start timestamps and Wh as documented by
Smappee v3. Mapping is explicit; location-wide energy is never assumed to be EV
energy. Preview data never enters the live store or any forecasting pipeline.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEP = 300_000
HOUR = 3_600_000
BASE = "https://app1pub.smappee.net/dev/v3"
CAMPUSES = {"MAIN": "Main Campus", "SAN": "SAN Campus"}


class LoggerError(Exception):
    """Only safe, user-facing messages may be placed in this exception."""


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat().replace("+00:00", "Z")


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def load_config(path=None):
    p = Path(path or os.getenv("SMAPPEE_CONFIG", ROOT / "config/smappee.json"))
    if not p.exists():
        return {"enabled": False, "campuses": {}}
    try:
        c = json.loads(p.read_text())
        if not isinstance(c, dict) or type(c.get("enabled", False)) is not bool or not isinstance(c.get("campuses", {}), dict):
            raise ValueError()
        locations = []
        for campus, site in c.get("campuses", {}).items():
            if campus not in CAMPUSES or not isinstance(site, dict):
                raise ValueError()
            loc = site.get("service_location_id")
            if loc is not None:
                if type(loc) is not int or loc <= 0:
                    raise ValueError()
                locations.append(loc)
            seen = set()
            circuits = set()
            for circuit in site.get("circuits", []):
                ident = circuit["id"]
                if type(circuit.get("measurement_id")) is not int or circuit["measurement_id"] < 0:
                    raise ValueError()
                indices = circuit["consumption_indices"]
                if (not isinstance(ident, str) or not ident or ident in circuits or
                        not isinstance(circuit.get("label"), str) or not circuit["label"] or
                        not isinstance(indices, list) or not indices):
                    raise ValueError()
                circuits.add(ident)
                for index in indices:
                    if type(index) is not int or index < 0 or index > 255 or index in seen:
                        raise ValueError()
                    seen.add(index)
                limit = circuit.get("max_average_kw")
                if limit is not None and (type(limit) not in (float, int) or not math.isfinite(limit) or limit <= 0):
                    raise ValueError()
        if len(locations) != len(set(locations)):
            raise ValueError()
        return c
    except (ValueError, TypeError, KeyError, OSError):
        raise LoggerError("Logger configuration is invalid. Check the server setup file.") from None


def normalize(payload, campus, site, now_ms):
    """Return accepted interval/circuit values and safe rejection records.

    Null/missing phases are unavailable, not zero. The active array is used
    instead of the whole-site consumption field to avoid double counting.
    """
    if type(payload.get("serviceLocationId")) is not int or payload["serviceLocationId"] != site["service_location_id"]:
        raise LoggerError("The response belongs to a different Smappee location.")
    rows = payload.get("consumptions")
    if not isinstance(rows, list):
        raise LoggerError("Smappee returned an unsupported response format.")
    accepted, rejected = [], []
    for row in rows:
        if not isinstance(row, dict):
            rejected.append({"timestamp_ms": None, "circuit": "", "reason": "INVALID_RECORD"})
            continue
        ts = row.get("timestamp")
        valid_ts = type(ts) is int and 0 <= ts < 253402300800000 and ts % STEP == 0
        if not valid_ts or ts + STEP > now_ms:
            rejected.append({"timestamp_ms": ts if valid_ts else None, "circuit": "",
                             "reason": "INVALID_TIMESTAMP" if not valid_ts else "INCOMPLETE_INTERVAL"})
            continue
        active = row.get("active")
        for circuit in site["circuits"]:
            reason = None
            vals = []
            for index in circuit["consumption_indices"]:
                v = active[index] if isinstance(active, list) and index < len(active) else None
                if v is None:
                    reason = "MISSING_CHANNEL"
                    break
                try:
                    if type(v) not in (int, float):
                        raise ValueError()
                    number = float(v)
                    if not math.isfinite(number) or number < 0:
                        raise ValueError()
                except (OverflowError, ValueError):
                    reason = "INVALID_ENERGY"
                    break
                vals.append(number)
            try:
                energy = math.fsum(vals) / 1000 if reason is None else 0
            except OverflowError:
                energy, reason = 0, "INVALID_ENERGY"
            if not math.isfinite(energy):
                reason = "INVALID_ENERGY"
            limit = circuit.get("max_average_kw")
            if reason is None and limit is not None and energy * 12 > limit:
                reason = "ABOVE_CONFIGURED_LIMIT"
            if reason:
                rejected.append({"timestamp_ms": ts, "circuit": circuit["id"], "reason": reason})
            else:
                accepted.append({"campus": campus, "circuit": circuit["id"], "timestamp_ms": ts,
                                 "energy_kwh": energy, "average_kw": energy * 12,
                                 "source_hash": fingerprint({"location": payload["serviceLocationId"],
                                     "timestamp": ts, "indices": circuit["consumption_indices"], "wh": vals})})
    return accepted, rejected


def hourly(rows, circuits, start_ms, end_ms):
    """Only all 12 intervals of every configured circuit form a complete hour."""
    lookup = {(r["timestamp_ms"], r["circuit"]): r["energy_kwh"] for r in rows}
    result = []
    for start in range(start_ms, end_ms, HOUR):
        values = [lookup.get((ts, c["id"])) for ts in range(start, start + HOUR, STEP) for c in circuits]
        present = [v for v in values if v is not None]
        expected = 12 * len(circuits)
        complete = expected > 0 and len(present) == expected
        result.append({"timestamp": iso(start), "energy_kwh": math.fsum(present) if complete else None,
                       "complete": complete, "received": len(present), "expected": expected})
    return result


class Store:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv("SMAPPEE_STORE", ROOT / "var/smappee/readings.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS readings (
                    campus TEXT, mapping TEXT, circuit TEXT, timestamp_ms INTEGER,
                    energy_kwh REAL NOT NULL, source_hash TEXT NOT NULL,
                    PRIMARY KEY(campus,mapping,circuit,timestamp_ms));
                CREATE TABLE IF NOT EXISTS receipts (campus TEXT, mapping TEXT, circuit TEXT, timestamp_ms INTEGER, received_at REAL, PRIMARY KEY(campus,mapping,circuit,timestamp_ms));
                CREATE TABLE IF NOT EXISTS rejections (
                    campus TEXT, mapping TEXT, timestamp_ms INTEGER, circuit TEXT,
                    reason TEXT, seen_at REAL);
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS requests (at REAL);
            """)
        # Legacy samples have no original receipt timestamp; conservatively visible from migration.
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO receipts SELECT campus,mapping,circuit,timestamp_ms,? FROM readings", (time.time(),))
        self.path.chmod(0o600)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def get(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value)))

    def reserve_request(self, now):
        """Shared, persistent sliding-hour budget including auth/discovery/retries."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            blocked = db.execute("SELECT value FROM state WHERE key='blocked_until'").fetchone()
            if blocked and float(json.loads(blocked[0])) > now:
                raise LoggerError("Smappee asked us to wait. Stored readings remain available.")
            db.execute("DELETE FROM requests WHERE at<=?", (now - 3600,))
            if db.execute("SELECT COUNT(*) FROM requests").fetchone()[0] >= 18:
                raise LoggerError("Cloud request budget reached. Please wait before syncing again.")
            db.execute("INSERT INTO requests VALUES (?)", (now,))

    def claim_sync(self, campus, now):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            key = "attempt:" + campus
            row = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
            if row and now - json.loads(row[0]) < 900:
                return False
            db.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(now)))
            return True

    def ingest(self, campus, mapping, rows, rejected, now):
        inserted = duplicates = conflicts = 0
        with self.connect() as db:
            for r in rows:
                old = db.execute("SELECT source_hash FROM readings WHERE campus=? AND mapping=? AND circuit=? AND timestamp_ms=?",
                                 (campus, mapping, r["circuit"], r["timestamp_ms"])).fetchone()
                if old:
                    if old[0] == r["source_hash"]:
                        duplicates += 1
                    else:
                        conflicts += 1
                        rejected.append({"timestamp_ms": r["timestamp_ms"], "circuit": r["circuit"], "reason": "CONFLICTING_REVISION"})
                    continue
                db.execute("INSERT INTO readings VALUES (?,?,?,?,?,?)", (campus, mapping, r["circuit"],
                           r["timestamp_ms"], r["energy_kwh"], r["source_hash"]))
                db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?,?,?)", (campus, mapping, r["circuit"], r["timestamp_ms"], now))
                inserted += 1
            for r in rejected:
                db.execute("INSERT INTO rejections VALUES (?,?,?,?,?,?)", (campus, mapping,
                           r["timestamp_ms"], r["circuit"], r["reason"], now))
        return {"inserted": inserted, "duplicates": duplicates, "conflicts": conflicts, "rejected": len(rejected)}

    def rows(self, campus, mapping, start_ms):
        with self.connect() as db:
            return [dict(r) for r in db.execute("""SELECT r.* FROM readings r WHERE campus=? AND mapping=? AND timestamp_ms>=?
                AND NOT EXISTS (SELECT 1 FROM rejections q WHERE q.campus=r.campus AND q.mapping=r.mapping
                    AND q.circuit=r.circuit AND q.timestamp_ms=r.timestamp_ms AND q.reason='CONFLICTING_REVISION')
                ORDER BY timestamp_ms,circuit""",
                                               (campus, mapping, start_ms))]

    def receipt_times(self, campus, mapping):
        with self.connect() as db:
            return {(r[0], r[1]): r[2] for r in db.execute(
                "SELECT timestamp_ms,circuit,received_at FROM receipts WHERE campus=? AND mapping=?", (campus, mapping))}

    def latest(self, campus, mapping):
        with self.connect() as db:
            row = db.execute("""SELECT MAX(r.timestamp_ms) FROM readings r WHERE campus=? AND mapping=?
                AND NOT EXISTS (SELECT 1 FROM rejections q WHERE q.campus=r.campus AND q.mapping=r.mapping
                    AND q.circuit=r.circuit AND q.timestamp_ms=r.timestamp_ms AND q.reason='CONFLICTING_REVISION')""",
                (campus, mapping)).fetchone()
        return self.rows(campus, mapping, row[0]) if row and row[0] is not None else []


class CloudClient:
    def __init__(self, store, session=None, clock=time.time):
        if session is None:
            import requests
            session = requests.Session()
        self.session, self.store, self.clock = session, store, clock
        self.access_token = None
        self.expires = 0
        self.refresh_token = os.getenv("SMAPPEE_REFRESH_TOKEN")

    def ready(self):
        return bool(os.getenv("SMAPPEE_ACCESS_TOKEN") or
                    (os.getenv("SMAPPEE_CLIENT_ID") and os.getenv("SMAPPEE_CLIENT_SECRET") and
                     (self.refresh_token or (os.getenv("SMAPPEE_USERNAME") and os.getenv("SMAPPEE_PASSWORD")))))

    def request(self, method, path, **kwargs):
        self.store.reserve_request(self.clock())
        try:
            r = self.session.request(method, BASE + path, timeout=(5, 20), allow_redirects=False, **kwargs)
        except Exception:
            raise LoggerError("Smappee could not be reached. Check the server internet connection.") from None
        if r.status_code == 429:
            try:
                wait = max(900, min(86400, int(r.headers.get("Retry-After", "3600"))))
            except (ValueError, TypeError):
                wait = 3600
            self.store.set("blocked_until", self.clock() + wait)
            raise LoggerError("Smappee requested a pause. Automatic sync will retry later.")
        if r.status_code in (401, 403):
            self.access_token = None
            self.expires = 0
            raise LoggerError("Smappee access was refused. Check the server credentials and location permissions.")
        if r.status_code != 200:
            raise LoggerError("Smappee returned an error. Stored readings remain available.")
        try:
            value = r.json()
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, TypeError):
            raise LoggerError("Smappee returned an unsupported response format.") from None

    def token(self):
        if os.getenv("SMAPPEE_ACCESS_TOKEN"):
            return os.environ["SMAPPEE_ACCESS_TOKEN"]
        if self.access_token and self.clock() < self.expires:
            return self.access_token
        if not self.ready():
            raise LoggerError("Awaiting Smappee API credentials on the server.")
        data = {"client_id": os.environ["SMAPPEE_CLIENT_ID"], "client_secret": os.environ["SMAPPEE_CLIENT_SECRET"]}
        if self.refresh_token:
            data.update(grant_type="refresh_token", refresh_token=self.refresh_token)
        else:
            data.update(grant_type="password", username=os.environ["SMAPPEE_USERNAME"], password=os.environ["SMAPPEE_PASSWORD"])
        result = self.request("POST", "/oauth2/token", data=data)
        try:
            token = result["access_token"]
            duration = float(result.get("expires_in", 36000))
            if not isinstance(token, str) or not token or not math.isfinite(duration) or duration <= 0:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise LoggerError("Smappee did not return a valid access token.") from None
        self.access_token = token
        self.expires = self.clock() + max(0, duration - 60)
        # Kept in memory only. Re-supply a current refresh token after restart,
        # or use the password grant if the vendor permits it for this account.
        self.refresh_token = result.get("refresh_token") or self.refresh_token
        return token

    def get(self, path, **params):
        return self.request("GET", path, headers={"Authorization": "Bearer " + self.token()}, params=params)


class LoggerService:
    def __init__(self, config_path=None, store=None, client=None, clock=time.time):
        self.config_path = config_path
        self.store = store or Store()
        self.clock = clock
        self.client = client or CloudClient(self.store, clock=clock)
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None

    def configuration(self, campus):
        c = load_config(self.config_path)
        site = c.get("campuses", {}).get(campus, {})
        # A mapping change starts a new evidence stream, never mixes old circuits.
        mapping = fingerprint(site)
        ready = bool(c.get("enabled") and site.get("service_location_id") and site.get("circuits")
                     and site.get("coverage_confirmed") is True and site.get("timestamp_convention_confirmed") is True)
        return site, mapping, ready

    def sync(self, campus):
        if campus not in CAMPUSES:
            raise LoggerError("Choose Main or SAN Campus.")
        with self.lock:
            site, mapping, ready = self.configuration(campus)
            if not ready or not self.client.ready():
                raise LoggerError("Awaiting connection: configure API access and confirm the monitored circuits on the server.")
            now = self.clock()
            if not self.store.claim_sync(campus, now):
                return {"message": "Sync is scheduled every 15 minutes. Showing stored readings."}
            try:
                loc = site["service_location_id"]
                config = self.client.get(f"/servicelocation/{loc}/meteringconfiguration")
                self.verify_mapping(config, site)
                end = int(now * 1000) // STEP * STEP
                key = f"cursor:{campus}:{mapping}"
                cursor = self.store.get(key, end - 23 * HOUR)
                # One bounded daily page per poll. Overlap one hour for delayed uploads.
                start = max(0, cursor - HOUR)
                finish = min(end, start + 24 * HOUR)
                payload = self.client.get(f"/servicelocation/{loc}/consumption", aggregation=1, **{"from": start, "to": finish})
                accepted, rejected = normalize(payload, campus, site, int(now * 1000))
                # Reject anything outside the exact closed-open request interval.
                valid = []
                for row in accepted:
                    if start <= row["timestamp_ms"] < finish:
                        valid.append(row)
                    else:
                        rejected.append({"timestamp_ms": row["timestamp_ms"], "circuit": row["circuit"], "reason": "OUTSIDE_REQUEST_WINDOW"})
                counts = self.store.ingest(campus, mapping, valid, rejected, now)
                self.store.set(key, finish)
                self.store.set(f"sync:{campus}:{mapping}", now)
                self.store.set(f"error:{campus}:{mapping}", None)
                return {"message": "Sync completed. Only validated readings were stored.", **counts}
            except LoggerError as exc:
                self.store.set(f"error:{campus}:{mapping}", str(exc))
                raise

    @staticmethod
    def verify_mapping(payload, site):
        if payload.get("serviceLocationId") != site["service_location_id"]:
            raise LoggerError("Smappee metering configuration belongs to another location.")
        try:
            # All phases of one selected measurement must be represented exactly.
            # Mixing a parent GRID channel with its SUBCIRCUIT would double count.
            selected = {i for c in site["circuits"] for i in c["consumption_indices"]}
            matching = []
            for circuit in site["circuits"]:
                matches = [m for m in payload["measurements"] if m["id"] == circuit["measurement_id"]]
                if len(matches) != 1:
                    raise ValueError()
                measure = matches[0]
                indices = [c["consumptionIndex"] for c in measure["channels"]]
                if sorted(indices) != sorted(circuit["consumption_indices"]):
                    raise ValueError()
                matching.append(measure["type"])
            if "GRID" in matching and len(matching) > 1:
                raise ValueError()
            if not selected:
                raise ValueError()
        except (TypeError, KeyError, ValueError):
            raise LoggerError("The configured circuits do not match Smappee. Confirm the channel mapping before importing.") from None

    def status(self, campus, preview=False):
        now = self.clock()
        end = int(now * 1000) // HOUR * HOUR
        start = end - 24 * HOUR
        site, mapping, ready = self.configuration(campus)
        if preview:
            site = {"service_location_id": 900001 if campus == "MAIN" else 900002,
                    "circuits": [{"id": "sample-circuit", "label": "Sample monitored circuit", "consumption_indices": [0, 1, 2]}]}
            sample = {"serviceLocationId": site["service_location_id"], "consumptions": []}
            for ts in range(start, end, STEP):
                # Deterministic synthetic pattern, including one deliberately missing hour.
                if start + 5 * HOUR <= ts < start + 6 * HOUR:
                    continue
                wh = (70 if campus == "MAIN" else 45) + 20 * (1 + math.sin(ts / HOUR))
                sample["consumptions"].append({"timestamp": ts, "active": [wh, wh, wh]})
            rows, _ = normalize(sample, campus, site, int(now * 1000))
            latest_rows = rows
            state, label, message = "TEST_DATA", "Test data preview", "Synthetic sample readings. No physical logger is connected by this preview."
            last_sync = None
            error = None
        else:
            rows = self.store.rows(campus, mapping, start)
            latest_rows = rows or self.store.latest(campus, mapping)
            last_sync = self.store.get(f"sync:{campus}:{mapping}")
            error = self.store.get(f"error:{campus}:{mapping}")
            if not ready or not self.client.ready():
                state, label, message = "AWAITING_CONNECTION", "Awaiting connection", "Software is ready for setup. API access, campus mapping and commissioning remain to be confirmed."
            elif error:
                state, label, message = "CONNECTION_ERROR", "Connection needs attention", error
            elif not latest_rows:
                state, label, message = "AWAITING_READINGS", "Awaiting readings", "Connection configured. No validated readings are available in the last 24 hours."
            else:
                latest_end = max(r["timestamp_ms"] for r in latest_rows) + STEP
                if now * 1000 - latest_end > 30 * 60_000:
                    state, label, message = "DATA_DELAYED", "Data delayed", "The latest stored measurement is over 30 minutes old. Missing readings are not zero demand."
                else:
                    state, label, message = "RECEIVING", "Receiving measurements", "Validated readings are arriving from Smappee cloud. Coverage is limited to the configured circuits."
        circuits = site.get("circuits", [])
        window_rows = [r for r in rows if start <= r["timestamp_ms"] < end]
        hours = hourly(window_rows, circuits, start, end)
        complete = sum(h["complete"] for h in hours)
        latest_ms = max((r["timestamp_ms"] for r in latest_rows), default=None)
        latest_values = [r["energy_kwh"] for r in latest_rows if r["timestamp_ms"] == latest_ms]
        latest_complete = len(latest_values) == len(circuits) and bool(circuits)
        expected = len(circuits) * 12 * 24
        with self.store.connect() as db:
            rejects = 0 if preview else db.execute("""SELECT COUNT(*) FROM rejections WHERE campus=? AND mapping=?
                AND (timestamp_ms>=? OR (timestamp_ms IS NULL AND seen_at>=?))""",
                (campus, mapping, start, start / 1000)).fetchone()[0]
        return {"campus": campus, "campus_name": CAMPUSES[campus], "timezone": "Asia/Dubai",
                "state": state, "status_label": label, "message": message,
                "source_label": "TEST DATA — SYNTHETIC" if preview else "SMAPPEE CLOUD — CONFIGURED CIRCUITS ONLY",
                "is_test_data": preview, "configured": ready and self.client.ready(),
                "last_sync": iso(int(last_sync * 1000)) if last_sync else None,
                "last_reading": iso(latest_ms + STEP) if latest_ms is not None else None,
                "latest_average_kw": math.fsum(latest_values) * 12 if latest_complete else None,
                "energy_kwh": math.fsum(r["energy_kwh"] for r in window_rows) if window_rows else None,
                "window_label": "Last 24 completed hours · received intervals only",
                "complete_hours": complete, "missing_intervals": max(0, expected - len(window_rows)),
                "rejected_records": rejects,
                "circuits": [{"id": c["id"], "label": c["label"]} for c in circuits], "hours": hours,
                "forecast_status": "Not connected to forecasting. Hourly data quality and a new model require validation.",
                "poll_interval_minutes": 15}

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        def run():
            while not self.stop_event.is_set():
                for campus in CAMPUSES:
                    try:
                        _, _, ready = self.configuration(campus)
                        if ready and self.client.ready():
                            self.sync(campus)
                    except LoggerError:
                        pass  # Safe status is exposed by the API; no credentials logged.
                    except Exception:
                        # Keep unrelated EVision modules running on integration failure.
                        pass
                self.stop_event.wait(60)
        self.thread = threading.Thread(target=run, name="smappee-readonly-sync", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)


def build_smappee_router(decode_token, service=None):
    from fastapi import APIRouter, Depends, Header, HTTPException, Query
    holder = [service]

    def get_service():
        if holder[0] is None:
            holder[0] = LoggerService()
        return holder[0]

    @asynccontextmanager
    async def lifespan(app):
        get_service().start()
        try:
            yield
        finally:
            get_service().stop()

    router = APIRouter(prefix="/api/v1/ku/logger", tags=["ku-smappee"], lifespan=lifespan)

    def ku_auth(authorization: str | None = Header(default=None)):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Login required")
        identity = decode_token(authorization[7:])
        if identity.get("organization") != "KU":
            raise HTTPException(403, "Campus logger measurements are available only in the KU workspace.")

    @router.get("/status", dependencies=[Depends(ku_auth)])
    def status(campus: str = Query("MAIN", pattern="^(MAIN|SAN)$"), preview: bool = False):
        try:
            return get_service().status(campus, preview)
        except LoggerError as exc:
            raise HTTPException(503, str(exc)) from None

    @router.post("/sync", dependencies=[Depends(ku_auth)])
    def sync(campus: str = Query("MAIN", pattern="^(MAIN|SAN)$")):
        try:
            return get_service().sync(campus)
        except LoggerError as exc:
            raise HTTPException(409, str(exc)) from None

    return router

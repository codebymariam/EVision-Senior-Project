"""SQLite persistence. All state-changing decisions share one write transaction."""
import contextlib
import sqlite3
import threading
from pathlib import Path


class Store:
    def __init__(self, path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(path), timeout=30, check_same_thread=False,
                                          isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS state (
                device_id TEXT NOT NULL, stream_id TEXT NOT NULL,
                last_sequence INTEGER NOT NULL,
                PRIMARY KEY(device_id, stream_id)
            );
            CREATE TABLE IF NOT EXISTS accepted (
                id INTEGER PRIMARY KEY, packet_json TEXT NOT NULL,
                site_id TEXT NOT NULL, stream_id TEXT NOT NULL,
                source_epoch REAL NOT NULL, received_epoch REAL NOT NULL,
                received_at_utc TEXT NOT NULL, trust_score REAL NOT NULL,
                anomaly_score REAL, data_origin TEXT NOT NULL,
                UNIQUE(site_id, stream_id, source_epoch)
            );
            CREATE INDEX IF NOT EXISTS accepted_timeline
                ON accepted(site_id, stream_id, source_epoch);
            CREATE TABLE IF NOT EXISTS quarantine (
                id INTEGER PRIMARY KEY, packet_json TEXT NOT NULL,
                received_at_utc TEXT NOT NULL, reasons_json TEXT NOT NULL,
                trust_score REAL NOT NULL, anomaly_score REAL,
                data_origin TEXT
            );
            CREATE TABLE IF NOT EXISTS envelopes (
                device_id TEXT NOT NULL, stream_id TEXT NOT NULL,
                message_id TEXT NOT NULL, sequence INTEGER NOT NULL,
                digest TEXT NOT NULL, disposition TEXT NOT NULL,
                record_id TEXT NOT NULL, trust_score REAL NOT NULL,
                anomaly_score REAL, data_origin TEXT,
                PRIMARY KEY(device_id, stream_id, message_id),
                UNIQUE(device_id, stream_id, sequence)
            );
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY, received_at_utc TEXT NOT NULL,
                status TEXT NOT NULL, reasons_json TEXT NOT NULL,
                device_id TEXT, stream_id TEXT, message_id TEXT,
                record_id TEXT, trust_score REAL NOT NULL,
                anomaly_score REAL, data_origin TEXT
            );
        """)

    @contextlib.contextmanager
    def transaction(self):
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                self.connection.execute("COMMIT")
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise

    def close(self):
        with self.lock:
            self.connection.close()

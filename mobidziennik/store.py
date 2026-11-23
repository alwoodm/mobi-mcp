"""Generic SQLite store: cached snapshots, first-seen records, small meta values (ADR-0002)."""

import sqlite3
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_VERSION = 1
SCHEMA = (
    """CREATE TABLE snapshots (
        section TEXT NOT NULL, scope TEXT NOT NULL, fetched_at TEXT NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY (section, scope))""",
    """CREATE TABLE records (
        section TEXT NOT NULL, record_id TEXT NOT NULL, first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (section, record_id))""",
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("Pass a timezone-aware time to the store.")
    # Fixed width, so text order in SQL matches time order.
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


class Store:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            path = Path(path)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.touch(mode=0o600)
            path.chmod(0o600)  # touch keeps the mode of an existing file
        self._lock = threading.Lock()
        # Autocommit mode first: the schema needs an explicit BEGIN IMMEDIATE, and WAL
        # cannot be switched on inside a transaction.
        self._conn = sqlite3.connect(path, check_same_thread=False, autocommit=True)
        # Lock before reading the version, so two processes never both create the schema.
        self._conn.execute("BEGIN IMMEDIATE")
        version: int = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self._conn.close()
            raise RuntimeError(
                f"The store at {path} has schema version {version}, newer than this "
                f"program ({SCHEMA_VERSION}). Update mobi-mcp or use another MOBI_DATA_DIR."
            )
        if version == 0:
            for statement in SCHEMA:
                self._conn.execute(statement)
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._conn.execute("COMMIT")
        # Switching a new file to WAL fails at once, without the busy timeout, while another
        # connection holds a lock; once the file is WAL this is a no-op.
        for attempt in range(20):
            try:
                self._conn.execute("PRAGMA journal_mode = WAL")
                break
            except sqlite3.OperationalError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
        self._conn.autocommit = False

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def save_snapshot(self, section: str, scope: str, payload_json: str, now: datetime) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?, ?)",
                (section, scope, _iso(now), payload_json),
            )

    def load_snapshot(self, section: str, scope: str) -> tuple[str, datetime] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload, fetched_at FROM snapshots WHERE section = ? AND scope = ?",
                (section, scope),
            ).fetchone()
            self._conn.commit()  # end the read, or this connection keeps an old WAL snapshot
        return None if row is None else (row[0], datetime.fromisoformat(row[1]))

    def upsert_records(self, section: str, records: dict[str, str], now: datetime) -> None:
        seen = _iso(now)
        with self._lock, self._conn:
            self._conn.executemany(
                """INSERT INTO records VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (section, record_id)
                DO UPDATE SET last_seen = excluded.last_seen, payload = excluded.payload""",
                [(section, rid, seen, seen, payload) for rid, payload in records.items()],
            )

    def record(self, section: str, record_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM records WHERE section = ? AND record_id = ?",
                (section, record_id),
            ).fetchone()
            self._conn.commit()
        return None if row is None else row[0]

    def records(self, section: str) -> dict[str, str]:
        """Every record of the section: ID to payload."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT record_id, payload FROM records WHERE section = ? ORDER BY record_id",
                (section,),
            ).fetchall()
            self._conn.commit()
        return dict(rows)

    def records_first_seen_since(self, section: str, since: datetime) -> list[str]:
        """Payloads first seen strictly after `since`, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM records WHERE section = ? AND first_seen > ?"
                " ORDER BY first_seen, record_id",
                (section, _iso(since)),
            ).fetchall()
            self._conn.commit()
        return [row[0] for row in rows]

    def get_meta(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            self._conn.commit()
        return None if row is None else row[0]

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

# MIGRATIONS[n] takes a store from version n to n + 1.
MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """CREATE TABLE snapshots (
        section TEXT NOT NULL, scope TEXT NOT NULL, fetched_at TEXT NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY (section, scope))""",
        """CREATE TABLE records (
        section TEXT NOT NULL, record_id TEXT NOT NULL, first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (section, record_id))""",
        "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    ),
    (
        """CREATE TABLE oauth_clients (
            client_id TEXT PRIMARY KEY, metadata TEXT NOT NULL, created TEXT NOT NULL)""",
        # Only the SHA-256 of a token is kept; the raw value exists only in the response.
        """CREATE TABLE oauth_tokens (
            token_hash TEXT PRIMARY KEY,
            kind TEXT NOT NULL CHECK (kind IN ('access', 'refresh', 'code')),
            client_id TEXT NOT NULL, scopes TEXT NOT NULL, expires_at TEXT NOT NULL,
            code_challenge TEXT, redirect_uri TEXT, redirect_explicit INTEGER, resource TEXT,
            refresh_hash TEXT)""",
        # An access token ends with the refresh token issued beside it (RFC 7009 2.1).
        "CREATE INDEX oauth_tokens_refresh ON oauth_tokens (refresh_hash)",
    ),
)
SCHEMA_VERSION = len(MIGRATIONS)
MAX_OAUTH_CLIENTS = 100


@dataclass(frozen=True)
class TokenRow:
    """One issued OAuth token or authorization code; `scopes` is space-separated."""

    kind: str
    client_id: str
    scopes: str
    expires_at: datetime
    code_challenge: str | None = None
    redirect_uri: str | None = None
    redirect_explicit: bool = False
    resource: str | None = None
    refresh_hash: str | None = None  # access tokens: the refresh token issued with them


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
        for statement in (s for step in MIGRATIONS[version:] for s in step):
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

    def save_oauth_client(self, client_id: str, metadata_json: str, now: datetime) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO oauth_clients VALUES (?, ?, ?)",
                (client_id, metadata_json, _iso(now)),
            )
            # Registration needs no sign-in, so the table must not grow without bound:
            # beyond the newest MAX_OAUTH_CLIENTS, a client without a token is dropped.
            self._conn.execute(
                """DELETE FROM oauth_clients
                WHERE client_id NOT IN (SELECT client_id FROM oauth_tokens)
                AND client_id NOT IN (
                    SELECT client_id FROM oauth_clients
                    ORDER BY created DESC, rowid DESC LIMIT ?)""",
                (MAX_OAUTH_CLIENTS,),
            )

    def oauth_client(self, client_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT metadata FROM oauth_clients WHERE client_id = ?", (client_id,)
            ).fetchone()
            self._conn.commit()
        return None if row is None else row[0]

    def save_oauth_token(self, token_hash: str, row: TokenRow) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO oauth_tokens VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    token_hash,
                    row.kind,
                    row.client_id,
                    row.scopes,
                    _iso(row.expires_at),
                    row.code_challenge,
                    row.redirect_uri,
                    row.redirect_explicit,
                    row.resource,
                    row.refresh_hash,
                ),
            )

    def oauth_token(self, token_hash: str, kind: str, now: datetime) -> TokenRow | None:
        """The token of that kind, if it exists and has not expired at `now`."""
        with self._lock:
            row = self._conn.execute(
                "SELECT kind, client_id, scopes, expires_at, code_challenge, redirect_uri,"
                " redirect_explicit, resource, refresh_hash FROM oauth_tokens"
                " WHERE token_hash = ? AND kind = ? AND expires_at > ?",
                (token_hash, kind, _iso(now)),
            ).fetchone()
            self._conn.commit()
        if row is None:
            return None
        k, client_id, scopes, expires, challenge, redirect, explicit, resource, refresh = row
        return TokenRow(
            k,
            client_id,
            scopes,
            datetime.fromisoformat(expires),
            challenge,
            redirect,
            bool(explicit),
            resource,
            refresh,
        )

    def take_oauth_token(self, token_hash: str, kind: str, now: datetime) -> bool:
        """Delete a live token and the access tokens issued with it; False if another caller
        took it first or it expired."""
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "DELETE FROM oauth_tokens WHERE token_hash = ? AND kind = ? AND expires_at > ?",
                (token_hash, kind, _iso(now)),
            )
            if cursor.rowcount == 1:
                self._conn.execute("DELETE FROM oauth_tokens WHERE refresh_hash = ?", (token_hash,))
        return cursor.rowcount == 1

    def delete_oauth_token(self, token_hash: str) -> None:
        """Delete a token and the access tokens issued with it."""
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM oauth_tokens WHERE token_hash = ? OR refresh_hash = ?",
                (token_hash, token_hash),
            )

    def delete_expired_oauth_tokens(self, now: datetime) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM oauth_tokens WHERE expires_at <= ?", (_iso(now),))

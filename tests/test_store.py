import sqlite3
import stat
import sys
import threading
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone

import pytest

from mobidziennik.store import MIGRATIONS, Store, TokenRow

V1_SCHEMA = MIGRATIONS[0]

T0 = datetime(2026, 11, 23, 8, 0, tzinfo=UTC)


@pytest.fixture
def store() -> Iterator[Store]:
    store = Store(":memory:")
    yield store
    store.close()


def test_snapshot_roundtrip_and_overwrite(store: Store) -> None:
    assert store.load_snapshot("grades", "all") is None

    store.save_snapshot("grades", "all", '{"v": 1}', T0)
    assert store.load_snapshot("grades", "all") == ('{"v": 1}', T0)

    later = T0 + timedelta(minutes=30)
    store.save_snapshot("grades", "all", '{"v": 2}', later)
    assert store.load_snapshot("grades", "all") == ('{"v": 2}', later)
    assert store.load_snapshot("grades", "week=2026-11-23") is None


def test_times_are_stored_as_utc(store: Store) -> None:
    warsaw = timezone(timedelta(hours=1))
    store.save_snapshot("grades", "all", "{}", T0.astimezone(warsaw))
    loaded = store.load_snapshot("grades", "all")
    assert loaded is not None
    assert loaded[1] == T0
    assert loaded[1].tzinfo == UTC


def test_naive_time_is_rejected(store: Store) -> None:
    with pytest.raises(ValueError, match="timezone"):
        store.save_snapshot("grades", "all", "{}", datetime(2026, 11, 23))  # noqa: DTZ001


def test_first_seen_is_kept_on_second_upsert(store: Store) -> None:
    store.upsert_records("grades", {"g1": '"old"'}, T0)
    later = T0 + timedelta(hours=1)
    store.upsert_records("grades", {"g1": '"new"', "g2": '"two"'}, later)

    assert store.records_first_seen_since("grades", T0 - timedelta(seconds=1)) == [
        '"new"',
        '"two"',
    ]
    assert store.records_first_seen_since("grades", T0) == ['"two"']
    row = store._conn.execute(  # pyright: ignore[reportPrivateUsage]
        "SELECT first_seen, last_seen FROM records WHERE section = ? AND record_id = ?",
        ("grades", "g1"),
    ).fetchone()
    assert [datetime.fromisoformat(t) for t in row] == [T0, later]


def test_records_first_seen_since_filters_by_time(store: Store) -> None:
    for hour, record_id in enumerate(["a", "b", "c"]):
        store.upsert_records("messages", {record_id: f'"{record_id}"'}, T0 + timedelta(hours=hour))
    store.upsert_records("grades", {"a": '"grade"'}, T0 + timedelta(hours=5))

    assert store.records_first_seen_since("messages", T0) == ['"b"', '"c"']
    assert store.records_first_seen_since("messages", T0 + timedelta(hours=2)) == []
    assert store.records_first_seen_since("messages", T0 - timedelta(days=7)) == [
        '"a"',
        '"b"',
        '"c"',
    ]


def test_meta_roundtrip(store: Store) -> None:
    assert store.get_meta("last_overview") is None
    store.set_meta("last_overview", "x")
    store.set_meta("last_overview", "y")
    assert store.get_meta("last_overview") == "y"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_file_is_created_with_mode_0600(tmp_path) -> None:
    path = tmp_path / "data" / "mobi.sqlite"
    store = Store(path)
    store.save_snapshot("grades", "all", "{}", T0)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert store._conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)  # pyright: ignore[reportPrivateUsage]
    store.close()


def test_schema_version_is_set_and_reopen_keeps_data(tmp_path) -> None:
    path = tmp_path / "mobi.sqlite"
    first = Store(path)
    first.save_snapshot("grades", "all", '{"v": 1}', T0)
    first.upsert_records("grades", {"g1": '"one"'}, T0)
    first.set_meta("k", "v")
    first.close()

    with closing(sqlite3.connect(path)) as raw:
        assert raw.execute("PRAGMA user_version").fetchone() == (2,)

    second = Store(path)
    assert second.load_snapshot("grades", "all") == ('{"v": 1}', T0)
    assert second.records_first_seen_since("grades", T0 - timedelta(seconds=1)) == ['"one"']
    assert second.get_meta("k") == "v"
    second.close()


def test_version_1_store_is_migrated_and_keeps_its_data(tmp_path) -> None:
    path = tmp_path / "mobi.sqlite"
    with closing(sqlite3.connect(path)) as raw:
        for statement in V1_SCHEMA:
            raw.execute(statement)
        raw.execute("INSERT INTO meta VALUES ('k', 'v')")
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    store = Store(path)
    assert store.get_meta("k") == "v"
    store.save_oauth_client("c1", "{}", T0)
    assert store.oauth_client("c1") == "{}"
    store.close()
    with closing(sqlite3.connect(path)) as raw:
        assert raw.execute("PRAGMA user_version").fetchone() == (2,)


def test_token_rows_expire_and_are_taken_once(store: Store) -> None:
    row = TokenRow("code", "c1", "", T0 + timedelta(minutes=5), code_challenge="ch")
    store.save_oauth_token("h1", row)
    store.save_oauth_token("h2", TokenRow("access", "c1", "", T0 - timedelta(seconds=1)))
    assert store.oauth_token("h1", "code", T0) == row
    assert store.oauth_token("h1", "access", T0) is None  # kind must match
    assert store.oauth_token("h1", "code", T0 + timedelta(minutes=5)) is None  # expired
    assert store.take_oauth_token("h1", "code", T0)
    assert not store.take_oauth_token("h1", "code", T0)
    store.delete_expired_oauth_tokens(T0)
    assert store._conn.execute("SELECT count(*) FROM oauth_tokens").fetchone() == (0,)  # pyright: ignore[reportPrivateUsage]


def test_taking_or_deleting_a_refresh_token_removes_its_access_token(store: Store) -> None:
    later = T0 + timedelta(hours=1)
    for refresh in ("r1", "r2"):
        store.save_oauth_token(refresh, TokenRow("refresh", "c1", "", later))
        store.save_oauth_token(
            f"a-{refresh}", TokenRow("access", "c1", "", later, refresh_hash=refresh)
        )
    assert store.take_oauth_token("r1", "refresh", T0)
    store.delete_oauth_token("r2")
    assert store.oauth_token("a-r1", "access", T0) is None
    assert store.oauth_token("a-r2", "access", T0) is None


def test_newer_schema_version_is_refused(tmp_path) -> None:
    path = tmp_path / "mobi.sqlite"
    with closing(sqlite3.connect(path)) as raw:
        raw.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="newer"):
        Store(path)


def test_two_stores_on_one_file_see_each_others_writes(tmp_path) -> None:
    path = tmp_path / "mobi.sqlite"
    a, b = Store(path), Store(path)
    a.save_snapshot("grades", "all", '"v1"', T0)
    assert a.load_snapshot("grades", "all") == ('"v1"', T0)
    assert a.records_first_seen_since("grades", T0) == []
    assert a.get_meta("k") is None

    b.save_snapshot("grades", "all", '"v2"', T0)
    b.upsert_records("grades", {"g1": '"one"'}, T0 + timedelta(hours=1))
    b.set_meta("k", "b")

    assert a.load_snapshot("grades", "all") == ('"v2"', T0)
    assert a.records_first_seen_since("grades", T0) == ['"one"']
    assert a.get_meta("k") == "b"
    a.set_meta("k", "a")  # would fail with "database is locked" on a stale read snapshot
    assert b.get_meta("k") == "a"
    a.close()
    b.close()


def test_stores_opening_a_new_file_at_once_all_start(tmp_path) -> None:
    path = tmp_path / "mobi.sqlite"
    barrier = threading.Barrier(8)
    errors: list[Exception] = []

    def open_store() -> None:
        barrier.wait()
        try:
            Store(path).close()
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=open_store) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []


def test_old_clients_without_a_token_are_dropped_past_the_cap(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mobidziennik.store.MAX_OAUTH_CLIENTS", 2)
    store.save_oauth_client("signed-in", "{}", T0)
    store.save_oauth_token("h", TokenRow("access", "signed-in", "", T0 + timedelta(hours=1)))
    for n in range(4):
        store.save_oauth_client(f"c{n}", "{}", T0 + timedelta(minutes=n + 1))
    kept = [c for c in ("signed-in", "c0", "c1", "c2", "c3") if store.oauth_client(c)]
    assert kept == ["signed-in", "c2", "c3"]

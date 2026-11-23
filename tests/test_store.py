import os
import sqlite3
import stat
import sys
import threading
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone

import pytest

from mobidziennik.store import Store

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
        store.save_snapshot("grades", "all", "{}", datetime(2026, 11, 23))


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
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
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
        assert raw.execute("PRAGMA user_version").fetchone() == (1,)

    second = Store(path)
    assert second.load_snapshot("grades", "all") == ('{"v": 1}', T0)
    assert second.records_first_seen_since("grades", T0 - timedelta(seconds=1)) == ['"one"']
    assert second.get_meta("k") == "v"
    second.close()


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

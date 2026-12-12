import errno
import os
import re
import sqlite3
import stat

import pytest

from koalixcrm.upgrade_safeguard import snapshot, sqlite_adapter
from koalixcrm.upgrade_safeguard.common import SnapshotError, SnapshotExistsError

from .helpers import V1_14_MIGRATIONS, make_database

NAME = re.compile(r"koalix\.sqlite3\.v1\.14-backup-\d{8}T\d{6}Z\.sqlite3$")


@pytest.fixture
def populated(file_database):
    make_database(file_database, V1_14_MIGRATIONS)
    return file_database


def _files(connection):
    return sorted(os.listdir(os.path.dirname(connection.settings_dict["NAME"])))


def test_snapshot_is_created_verified_and_named(populated):
    created = snapshot.create_snapshot(populated)
    assert NAME.search(created.location)
    assert os.path.dirname(created.location) == os.path.dirname(populated.settings_dict["NAME"])
    copy = sqlite3.connect(created.location)
    try:
        assert copy.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert copy.execute("SELECT count(*) FROM crm_contact").fetchone()[0] == 3
        assert copy.execute("SELECT name FROM crm_contact WHERE id = 1").fetchone()[0] == "Müller"
        assert copy.execute("SELECT count(*) FROM django_migrations").fetchone()[0] == 2
    finally:
        copy.close()
    assert [f for f in _files(populated) if f.endswith(".partial")] == []


def test_snapshot_takes_the_file_mode_of_the_source(populated):
    source = populated.settings_dict["NAME"]
    populated.ensure_connection()
    os.chmod(source, 0o640)
    created = snapshot.create_snapshot(populated)
    assert stat.S_IMODE(os.stat(created.location).st_mode) == 0o640


def test_existing_file_of_same_name_is_never_overwritten(populated, monkeypatch):
    monkeypatch.setattr(sqlite_adapter, "_utc_timestamp", lambda: "20260101T000000Z")
    target = populated.settings_dict["NAME"] + ".v1.14-backup-20260101T000000Z.sqlite3"
    with open(target, "wb") as handle:
        handle.write(b"precious")
    with pytest.raises(SnapshotExistsError):
        snapshot.create_snapshot(populated)
    with open(target, "rb") as handle:
        assert handle.read() == b"precious"
    assert [f for f in _files(populated) if f.endswith(".partial")] == []


def test_each_snapshot_is_a_new_file(populated, monkeypatch):
    stamps = iter(["20260101T000000Z", "20260101T000001Z"])
    monkeypatch.setattr(sqlite_adapter, "_utc_timestamp", lambda: next(stamps))
    first = snapshot.create_snapshot(populated)
    second = snapshot.create_snapshot(populated)
    assert first.location != second.location
    assert len(snapshot.find_snapshots(populated)) == 2


def test_failed_verification_leaves_no_partial_and_no_snapshot(populated, monkeypatch):
    def fail(source, target):
        raise SnapshotError("boom")

    monkeypatch.setattr(sqlite_adapter, "_verify", fail)
    with pytest.raises(SnapshotError):
        snapshot.create_snapshot(populated)
    assert snapshot.find_snapshots(populated) == []
    assert [f for f in _files(populated) if ".v1.14-backup-" in f] == []


def test_row_count_mismatch_is_detected(populated):
    populated.ensure_connection()
    target = sqlite3.connect(":memory:")
    try:
        populated.connection.backup(target)
        target.execute("DELETE FROM crm_contact WHERE id = 3")
        with pytest.raises(SnapshotError, match="crm_contact"):
            sqlite_adapter._verify(populated.connection, target)
    finally:
        target.close()


def test_unwritable_target_is_a_snapshot_error_without_leftovers(populated, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(sqlite_adapter.os, "link", fail)
    with pytest.raises(SnapshotError, match="No space left"):
        snapshot.create_snapshot(populated)
    assert [f for f in _files(populated) if ".v1.14-backup-" in f] == []


def test_error_names_the_skip_value(populated, monkeypatch):
    monkeypatch.setattr(sqlite_adapter.os, "link", lambda *a: (_ for _ in ()).throw(OSError("denied")))
    with pytest.raises(SnapshotError, match="KOALIXCRM_V1_SNAPSHOT=skip"):
        snapshot.create_snapshot(populated)


def test_find_and_delete_use_the_prefix_and_keep_the_database(populated, monkeypatch):
    base = populated.settings_dict["NAME"]
    monkeypatch.setattr(sqlite_adapter, "_utc_timestamp", lambda: "20260101T000000Z")
    snapshot.create_snapshot(populated)
    other = base.replace("koalix", "other") + ".v1.14-backup-1.sqlite3"
    open(other, "wb").close()
    open(base + ".v1.14-backup-2.sqlite3.partial", "wb").close()
    open(base + ".v1.14-backup-3.txt", "wb").close()
    assert len(snapshot.find_snapshots(populated)) == 1
    removed = snapshot.delete_snapshots(populated)
    assert len(removed) == 2  # the snapshot and the leftover partial
    assert os.path.exists(base) and os.path.exists(other)
    assert os.path.exists(base + ".v1.14-backup-3.txt")
    assert snapshot.find_snapshots(populated) == []


def test_in_memory_names_have_no_snapshot(settings):
    from django.db.utils import ConnectionHandler

    for name in (":memory:", "", "file:memdb1?mode=memory&cache=shared"):
        handler = ConnectionHandler({"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": name}})
        conn = handler["default"]
        assert snapshot.find_snapshots(conn) == []
        with pytest.raises(SnapshotError):
            snapshot.create_snapshot(conn)


def test_unsupported_vendor():
    class Other:
        vendor = "mysql"

    assert snapshot.is_supported(Other()) is False
    assert snapshot.find_snapshots(Other()) == []
    assert snapshot.delete_snapshots(Other()) == []
    with pytest.raises(SnapshotError, match="mysql"):
        snapshot.create_snapshot(Other())


def _no_hard_links(monkeypatch, code=errno.EPERM):
    def fail(*args, **kwargs):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(sqlite_adapter.os, "link", fail)


@pytest.mark.parametrize("code", [errno.EPERM, errno.ENOTSUP, errno.EXDEV])
def test_filesystem_without_hard_links_falls_back_to_reservation(populated, monkeypatch, code):
    _no_hard_links(monkeypatch, code)
    created = snapshot.create_snapshot(populated)
    assert NAME.search(created.location)
    copy = sqlite3.connect(created.location)
    try:
        assert copy.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert copy.execute("SELECT count(*) FROM crm_contact").fetchone()[0] == 3
    finally:
        copy.close()
    assert [f for f in _files(populated) if f.endswith(".partial")] == []
    assert len(snapshot.find_snapshots(populated)) == 1


def test_fallback_never_overwrites_an_existing_file(populated, monkeypatch):
    _no_hard_links(monkeypatch)
    monkeypatch.setattr(sqlite_adapter, "_utc_timestamp", lambda: "20260101T000000Z")
    target = populated.settings_dict["NAME"] + ".v1.14-backup-20260101T000000Z.sqlite3"
    with open(target, "wb") as handle:
        handle.write(b"precious")
    # the existence check before the copy is bypassed: the race is the point
    monkeypatch.setattr(sqlite_adapter.os.path, "lexists", lambda path: False)
    with pytest.raises(SnapshotExistsError):
        snapshot.create_snapshot(populated)
    with open(target, "rb") as handle:
        assert handle.read() == b"precious"
    assert [f for f in _files(populated) if f.endswith(".partial")] == []


def test_fallback_failure_removes_reserved_name_and_partial(populated, monkeypatch):
    _no_hard_links(monkeypatch)

    def fail(*args, **kwargs):
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr(sqlite_adapter.os, "replace", fail)
    with pytest.raises(SnapshotError, match="I/O error"):
        snapshot.create_snapshot(populated)
    assert [f for f in _files(populated) if ".v1.14-backup-" in f] == []


def test_hard_link_name_collision_is_reported_without_fallback(populated, monkeypatch):
    def collide(*args, **kwargs):
        raise FileExistsError(errno.EEXIST, "exists")

    monkeypatch.setattr(sqlite_adapter.os, "link", collide)
    reserved = []
    monkeypatch.setattr(sqlite_adapter, "_publish_by_reservation", lambda *a: reserved.append(a))
    with pytest.raises(SnapshotExistsError):
        snapshot.create_snapshot(populated)
    assert reserved == []


def test_same_second_start_keeps_first_snapshot_and_leaves_no_partial(populated, monkeypatch):
    monkeypatch.setattr(sqlite_adapter, "_utc_timestamp", lambda: "20260101T000000Z")
    first = snapshot.create_snapshot(populated)
    with pytest.raises(SnapshotExistsError):
        snapshot.create_snapshot(populated)
    assert os.path.exists(first.location)
    assert [f for f in _files(populated) if f.endswith(".partial")] == []


def test_colliding_partial_of_another_process_is_never_removed(populated, monkeypatch):
    monkeypatch.setattr(sqlite_adapter, "_utc_timestamp", lambda: "20260101T000000Z")
    monkeypatch.setattr(sqlite_adapter, "_partial_token", lambda: "1-same")
    other = populated.settings_dict["NAME"] + ".v1.14-backup-20260101T000000Z.sqlite3.1-same.partial"
    with open(other, "wb") as handle:
        handle.write(b"other process")
    with pytest.raises(SnapshotError, match="another snapshot run") as info:
        snapshot.create_snapshot(populated)
    assert not isinstance(info.value, SnapshotExistsError)
    with open(other, "rb") as handle:
        assert handle.read() == b"other process"


def test_partial_names_differ_per_call():
    assert sqlite_adapter._partial_token() != sqlite_adapter._partial_token()


def test_find_incomplete_lists_only_partials_of_the_pattern(populated):
    name = populated.settings_dict["NAME"]
    mine = name + ".v1.14-backup-20260101T000000Z.sqlite3.9-ab.partial"
    for path in (mine, name + ".other.partial", name + ".v1.14-backup-20260101T000000Z.sqlite3"):
        open(path, "wb").close()
    assert [s.location for s in sqlite_adapter.find_incomplete_snapshots(populated)] == [mine]
    assert [s.location for s in sqlite_adapter.find_snapshots(populated)] == [
        name + ".v1.14-backup-20260101T000000Z.sqlite3"
    ]
    assert mine in sqlite_adapter.delete_snapshots(populated)
    assert not os.path.exists(mine)

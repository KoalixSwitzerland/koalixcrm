"""SQLite snapshot: online backup of the open connection into a new file."""

from __future__ import annotations

import errno
import os
import secrets
import sqlite3
import stat
from datetime import datetime, timezone

from . import messages
from .common import Snapshot, SnapshotError, SnapshotExistsError

SNAPSHOT_INFIX = ".v1.14-backup-"
SNAPSHOT_SUFFIX = ".sqlite3"
PARTIAL_SUFFIX = ".partial"

# errno values of "this filesystem cannot create hard links here".
_LINK_UNSUPPORTED = frozenset(
    code
    for code in (
        errno.EPERM,
        errno.ENOTSUP,
        errno.EOPNOTSUPP,
        errno.EXDEV,
        errno.ENOSYS,
        errno.EMLINK,
        getattr(errno, "EACCES", None),
    )
    if code is not None
)


def database_path(connection) -> str | None:
    """Absolute path of the database file, or None for non-file names."""
    name = connection.settings_dict.get("NAME")
    if name is None:
        return None
    name = str(name)
    if name == "" or name == ":memory:" or name.startswith("file:"):
        return None
    return os.path.abspath(name)


def _scan(connection, suffix: str) -> list[Snapshot]:
    path = database_path(connection)
    if path is None:
        return []
    directory, base = os.path.split(path)
    prefix = base + SNAPSHOT_INFIX
    found: list[Snapshot] = []
    try:
        entries = list(os.scandir(directory))
    except FileNotFoundError:
        return []
    for entry in sorted(entries, key=lambda e: e.name):
        if entry.name == base or entry.is_dir(follow_symlinks=False):
            continue
        if entry.name.startswith(prefix) and entry.name.endswith(suffix):
            found.append(Snapshot(location=entry.path, size_bytes=entry.stat(follow_symlinks=False).st_size))
    return found


def find_snapshots(connection) -> list[Snapshot]:
    return _scan(connection, SNAPSHOT_SUFFIX)


def find_incomplete_snapshots(connection) -> list[Snapshot]:
    """Leftover ``*.partial`` files of aborted snapshot runs."""
    return _scan(connection, PARTIAL_SUFFIX)


def delete_snapshots(connection) -> list[str]:
    removed = []
    for snapshot in find_snapshots(connection) + find_incomplete_snapshots(connection):
        os.remove(snapshot.location)
        removed.append(snapshot.location)
    return removed


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _partial_token() -> str:
    """Unique per call, so two starts never share a partial file."""
    return f"{os.getpid()}-{secrets.token_hex(4)}"


def create_snapshot(connection) -> Snapshot:
    path = database_path(connection)
    if path is None:
        raise SnapshotError(messages.snapshot_failed_message("the database is not a file"))
    final = f"{path}{SNAPSHOT_INFIX}{_utc_timestamp()}{SNAPSHOT_SUFFIX}"
    partial = f"{final}.{_partial_token()}{PARTIAL_SUFFIX}"
    if os.path.lexists(final):
        raise SnapshotExistsError(messages.snapshot_exists_message(final))
    created = False
    try:
        try:
            _create_partial_file(partial)
            created = True
            _write_partial(connection, path, partial)
            _publish(partial, final)
        finally:
            # Only a partial file this call created is removed.
            if created:
                _remove_quietly(partial)
    except SnapshotError:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise SnapshotError(messages.snapshot_failed_message(f"{type(exc).__name__}: {exc}")) from exc
    return Snapshot(location=final, size_bytes=os.path.getsize(final))


def _create_partial_file(partial: str) -> None:
    # Exclusive creation with owner-only rights; the source rights are applied
    # once the content is complete.
    try:
        os.close(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError as exc:
        raise SnapshotError(
            messages.snapshot_failed_message(f"another snapshot run is writing '{partial}'")
        ) from exc


def _write_partial(connection, source_path: str, partial: str) -> None:
    source_mode = stat.S_IMODE(os.stat(source_path).st_mode)
    connection.ensure_connection()
    source = connection.connection
    target = sqlite3.connect(partial)
    try:
        source.backup(target)
        target.commit()
        _verify(source, target)
    finally:
        target.close()
    os.chmod(partial, source_mode)
    fd = os.open(partial, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _tables(db: sqlite3.Connection) -> list[str]:
    rows = db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]


def _count(db: sqlite3.Connection, table: str) -> int:
    quoted = '"' + table.replace('"', '""') + '"'
    return db.execute(f"SELECT count(*) FROM {quoted}").fetchone()[0]


def _verify(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    result = target.execute("PRAGMA integrity_check").fetchall()
    if result != [("ok",)]:
        raise SnapshotError(messages.snapshot_failed_message("the copy fails the integrity check"))
    source_tables = _tables(source)
    if source_tables != _tables(target):
        raise SnapshotError(messages.snapshot_failed_message("the tables of the copy differ from the source"))
    for table in source_tables:
        if _count(source, table) != _count(target, table):
            raise SnapshotError(
                messages.snapshot_failed_message(f"the row count of table '{table}' differs from the source")
            )


def _publish(partial: str, final: str) -> None:
    """Give the verified partial file its final name without ever replacing a file.

    A hard link is atomic and fails when the name exists. Some filesystems do
    not support hard links (for example bind mounts of Docker Desktop); there
    the final name is reserved exclusively first and only that reserved, empty
    file is replaced by the partial file.
    """
    try:
        os.link(partial, final)
        return
    except FileExistsError as exc:
        raise SnapshotExistsError(messages.snapshot_exists_message(final)) from exc
    except OSError as exc:
        if exc.errno not in _LINK_UNSUPPORTED:
            raise
    _publish_by_reservation(partial, final)


def _publish_by_reservation(partial: str, final: str) -> None:
    try:
        os.close(os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError as exc:
        raise SnapshotExistsError(messages.snapshot_exists_message(final)) from exc
    try:
        os.replace(partial, final)
    except BaseException:
        _remove_quietly(final)
        raise


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass

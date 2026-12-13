"""Snapshot facade: picks the adapter by ``connection.vendor``.

Status, reminder, existence check and deletion all use ``find_snapshots``.
"""

from __future__ import annotations

import logging

from django.db import DEFAULT_DB_ALIAS, connections

from . import messages, postgresql_adapter, sqlite_adapter
from .common import Snapshot, SnapshotError

logger = logging.getLogger("koalixcrm.upgrade_safeguard")

_ADAPTERS = {"sqlite": sqlite_adapter, "postgresql": postgresql_adapter}


def _connection(connection):
    return connection or connections[DEFAULT_DB_ALIAS]


def _adapter(connection):
    return _ADAPTERS.get(connection.vendor)


def is_supported(connection=None) -> bool:
    return _adapter(_connection(connection)) is not None


def create_snapshot(connection=None) -> Snapshot:
    connection = _connection(connection)
    adapter = _adapter(connection)
    if adapter is None:
        raise SnapshotError(messages.snapshot_failed_message(messages.snapshot_unsupported_message(connection.vendor)))
    return adapter.create_snapshot(connection)


def find_snapshots(connection=None) -> list[Snapshot]:
    connection = _connection(connection)
    adapter = _adapter(connection)
    return adapter.find_snapshots(connection) if adapter else []


def find_incomplete_snapshots(connection=None) -> list[Snapshot]:
    connection = _connection(connection)
    adapter = _adapter(connection)
    finder = getattr(adapter, "find_incomplete_snapshots", None)
    return finder(connection) if finder else []


def delete_snapshots(connection=None) -> list[str]:
    connection = _connection(connection)
    adapter = _adapter(connection)
    return adapter.delete_snapshots(connection) if adapter else []


def warn_snapshot_skipped() -> None:
    logger.warning(messages.snapshot_skipped_warning())


def remind_if_snapshot_exists(connection=None) -> None:
    """One WARNING while a snapshot exists; a failed check never raises."""
    try:
        snapshots = find_snapshots(connection)
        if snapshots:
            logger.warning(messages.reminder_message(s.location for s in snapshots))
    except Exception as exc:
        logger.warning(messages.reminder_failed_message(type(exc).__name__))

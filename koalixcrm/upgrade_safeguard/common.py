"""Shared exceptions and value types of the upgrade safeguard."""

from __future__ import annotations

from dataclasses import dataclass


class UpgradeSafeguardError(Exception):
    """Base class; the message is the complete text shown to the operator."""


class ClassificationError(UpgradeSafeguardError):
    """The migration log can neither be read nor established as missing."""


class UpgradeFromOlderVersionError(UpgradeSafeguardError):
    """The database predates 1.14.x."""


class GateRefusedError(UpgradeSafeguardError):
    """The backup confirmation is missing or wrong."""


class SnapshotError(UpgradeSafeguardError):
    """The snapshot cannot be created or verified."""


class SnapshotExistsError(SnapshotError):
    """A snapshot with the same identity exists and is never overwritten."""


@dataclass(frozen=True)
class Snapshot:
    """Location and extent of an existing snapshot (never its content)."""

    location: str
    size_bytes: int | None = None
    table_count: int | None = None

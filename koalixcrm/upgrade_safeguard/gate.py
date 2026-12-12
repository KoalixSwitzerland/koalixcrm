"""Gate: the operator's backup confirmation, compared exactly on every run."""

from __future__ import annotations

import os
from collections.abc import Mapping

from . import messages
from .common import GateRefusedError


def is_backup_confirmed(environ: Mapping[str, str] | None = None) -> bool:
    environ = os.environ if environ is None else environ
    return environ.get(messages.BACKUP_CONFIRMED_VARIABLE) == messages.BACKUP_CONFIRMED_VALUE


def require_backup_confirmation(environ: Mapping[str, str] | None = None) -> None:
    if not is_backup_confirmed(environ):
        raise GateRefusedError(messages.refusal_message())


def is_snapshot_skipped(environ: Mapping[str, str] | None = None) -> bool:
    """Exact comparison; every other value counts like a missing value."""
    environ = os.environ if environ is None else environ
    return environ.get(messages.SNAPSHOT_VARIABLE) == messages.SNAPSHOT_SKIP_VALUE

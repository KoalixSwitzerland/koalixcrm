# -*- coding: utf-8 -*-
"""A transaction that reads before it writes.

SQLite refuses a write at once ("database is locked") when another connection
has written since the transaction read. Taking the write lock at the start
makes the second writer wait instead. Other databases lock by row.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from django.db import connection, transaction
from django.db.models import F

from koalixcrm.core.models.workspace import Workspace


@contextmanager
def write_transaction() -> Iterator[None]:
    """``transaction.atomic()`` for a transaction that will write; also a decorator."""
    with transaction.atomic():
        if connection.vendor == 'sqlite':
            # Matches no row; the statement alone takes the lock.
            Workspace._base_manager.filter(pk=0).update(name=F('name'))
        yield

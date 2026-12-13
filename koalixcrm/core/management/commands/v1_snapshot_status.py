# -*- coding: utf-8 -*-
"""Show whether a snapshot of the 1.14 data exists. Read only; exit code 0."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from koalixcrm.upgrade_safeguard import messages, snapshot
from koalixcrm.upgrade_safeguard.common import UpgradeSafeguardError


class Command(BaseCommand):
    help = "Show location and extent of the snapshot of the 1.14 data, if one exists."

    def handle(self, *args: Any, **options: Any) -> None:
        if not snapshot.is_supported(connection):
            self.stdout.write(messages.status_unsupported_message(connection.vendor))
            return
        try:
            found = snapshot.find_snapshots(connection)
            incomplete = snapshot.find_incomplete_snapshots(connection)
        except (UpgradeSafeguardError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        if not found and not incomplete:
            self.stdout.write(messages.status_none_message())
            return
        for item in incomplete:
            self.stdout.write(messages.status_incomplete_line(item.location, item.size_bytes or 0))
        for item in found:
            if item.table_count is not None:
                self.stdout.write(messages.status_postgresql_line(item.location, item.table_count))
            else:
                self.stdout.write(messages.status_sqlite_line(item.location, item.size_bytes or 0))

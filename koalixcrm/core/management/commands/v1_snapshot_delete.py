# -*- coding: utf-8 -*-
"""Delete the snapshot of the 1.14 data. Only this command ever deletes it."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection

from koalixcrm.upgrade_safeguard import messages, snapshot
from koalixcrm.upgrade_safeguard.common import UpgradeSafeguardError


class Command(BaseCommand):
    help = "Delete the snapshot of the 1.14 data; requires --confirm-delete."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            messages.DELETE_FLAG,
            action="store_true",
            dest="confirm_delete",
            help="Confirm that the snapshot is deleted.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if not snapshot.is_supported(connection):
            self.stdout.write(messages.status_unsupported_message(connection.vendor))
            return
        try:
            found = snapshot.find_snapshots(connection)
            if not found:
                self.stdout.write(messages.status_none_message())
                return
            if not options["confirm_delete"]:
                raise CommandError(messages.delete_requires_flag_message(s.location for s in found))
            removed = snapshot.delete_snapshots(connection)
        except (UpgradeSafeguardError, OSError, DatabaseError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(messages.deleted_message(removed))

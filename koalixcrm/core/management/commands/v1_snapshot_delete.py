# -*- coding: utf-8 -*-
"""Delete the snapshot of the 1.14 data. Only this command ever deletes it."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection

from koalixcrm.upgrade_safeguard import classification, messages, snapshot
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
            found = snapshot.find_snapshots(connection) + snapshot.find_incomplete_snapshots(connection)
            if not found:
                self.stdout.write(messages.status_none_message())
                return
            if not options["confirm_delete"]:
                raise CommandError(messages.delete_requires_flag_message(s.location for s in found))
            self._warn_if_not_v2()
            removed = snapshot.delete_snapshots(connection)
        except (UpgradeSafeguardError, OSError, DatabaseError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(messages.deleted_message(removed))

    def _warn_if_not_v2(self) -> None:
        try:
            state = classification.classify(connection)
        except UpgradeSafeguardError:
            label = "unknown"
        else:
            if state is classification.State.V2:
                return
            label = state.value
        self.stderr.write(self.style.WARNING(messages.delete_before_v2_warning(label)))

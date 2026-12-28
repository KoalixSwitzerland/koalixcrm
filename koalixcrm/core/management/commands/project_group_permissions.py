# -*- coding: utf-8 -*-
"""Set the permissions of the groups from their roles in workspaces."""
from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from koalixcrm.core.role_projection import project_groups


class Command(BaseCommand):
    help = 'Set the permissions of the groups from their roles in workspaces.'

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument('--dry-run', action='store_true', help='Show the changes and write nothing.')

    def handle(self, *args: Any, dry_run: bool = False, **options: Any) -> None:
        changes = project_groups(dry_run=dry_run)
        for change in changes:
            self.stdout.write(change.group)
            for name in change.added:
                self.stdout.write(f'  + {name}')
            for name in change.removed:
                self.stdout.write(f'  - {name}')
        verb = 'would change' if dry_run else 'changed'
        self.stdout.write(f'{len(changes)} group(s) {verb}.')

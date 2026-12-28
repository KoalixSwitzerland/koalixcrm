# -*- coding: utf-8 -*-
"""The permissions an app gives to each role, written as a table of entity x role.

Every app has a module ``permission_policy`` holding one :class:`PolicyTable`.
``koalixcrm.core.role_policy`` collects them.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

from koalixcrm.core.models.access import Role
from koalixcrm.core.role_policy import SYSTEM

#: The order of the role columns of every table.
COLUMNS: tuple[str, ...] = (
    Role.ADMIN, Role.SALES, Role.PURCHASING, Role.WAREHOUSE, Role.ACCOUNTING,
    Role.PRODUCT_DATA, Role.PROJECT_MANAGER, Role.EMPLOYEE, Role.VIEWER,
)


@dataclass(frozen=True)
class Level:
    actions: tuple[str, ...]
    #: The actions reach only the rows that belong to the user.
    own_rows: bool = False


V = Level(('view', 'add', 'change', 'delete'))
B = Level(('view', 'add', 'change'))
N = Level(('view', 'add'))
L = Level(('view',))
NO = Level(())


def own(level: Level) -> Level:
    """Level E: ``level``, on own rows only."""
    return replace(level, own_rows=True)


@dataclass(frozen=True)
class Row:
    models: tuple[str, ...]
    levels: tuple[Level, ...]
    #: Rows worked out from other rows, which they follow.
    calculated: bool = False

    def level_of(self, role: str) -> Level:
        return self.levels[COLUMNS.index(role)] if role in COLUMNS else NO

    def codenames(self, role: str) -> set[str]:
        return {f'{action}_{model.lower()}' for model in self.models for action in self.level_of(role).actions}


def row(models: str, *levels: Level) -> Row:
    """One entity: the model class names, space separated, and one level per column."""
    if len(levels) != len(COLUMNS):
        raise ValueError(f'Expected {len(COLUMNS)} levels for {models}, got {len(levels)}.')
    return Row(tuple(models.split()), levels)


def calculated(models: str, *levels: Level) -> Row:
    """A row of :func:`row` for models holding calculated rows."""
    return replace(row(models, *levels), calculated=True)


def lines_of(models: str, *documents: Row) -> Row:
    """Models holding the lines of ``documents``. A role that reads one of the
    documents reads its lines, one that changes it may also add and delete them."""
    levels = []
    for role in COLUMNS:
        actions = {action for document in documents for action in document.level_of(role).actions}
        levels.append(V if 'change' in actions else L if 'view' in actions else NO)
    return row(models, *levels)


class PolicyTable:
    def __init__(self, *rows: Row, system: Iterable[str] = ()) -> None:
        self.rows = rows
        #: Codenames of the service account of our own services.
        self.system = frozenset(system)

    def model_names(self) -> list[str]:
        """Every model named by a row, in lower case, repetitions included."""
        return [model.lower() for entry in self.rows for model in entry.models]

    def calculated_model_names(self) -> set[str]:
        return {model.lower() for entry in self.rows if entry.calculated for model in entry.models}

    def permissions_for_role(self, role: str) -> set[str]:
        if role == SYSTEM:
            return set(self.system)
        return {codename for entry in self.rows for codename in entry.codenames(role)}

    def own_rows_for_role(self, role: str) -> set[str]:
        """The part of :meth:`permissions_for_role` that reaches own rows only."""
        return {
            codename for entry in self.rows if entry.level_of(role).own_rows
            for codename in entry.codenames(role)
        }

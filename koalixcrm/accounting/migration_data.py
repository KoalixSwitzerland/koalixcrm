# -*- coding: utf-8 -*-
"""The data steps of the migrations that give the books a workspace.

The functions get the historical models and the database alias; they import no
model of their own.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

#: The models whose rows get a workspace.
BOOKKEEPING_MODELS = (
    'Account', 'AccountingPeriod', 'Booking', 'ProductCategory',
    'ProductCategoryAssignment', 'TaxAccountAssignment',
)

#: Where a row of the books says which workspace it belongs to.
_REFERENCES = (
    ('Booking', 'booking_reference__workspace', 'bookings of invoices'),
    ('ProductCategoryAssignment', 'product_type__workspace', 'category assignments of products'),
    ('AccountingPeriod', 'template_set_balance_sheet__workspace', 'periods with a balance sheet template'),
    ('AccountingPeriod', 'template_profit_loss_statement__workspace', 'periods with a profit and loss template'),
)

#: The account types as the first versions stored them, and what they are called since.
_OLD_ACCOUNT_TYPES = {'earnings': 'E', 'spendings': 'S', 'liabilities': 'L', 'assets': 'A'}


class AmbiguousWorkspace(RuntimeError):
    """The books refer to more than one workspace, so they cannot get one."""


def target_workspace_id(apps: Any, alias: str) -> int | None:
    """The one workspace all existing rows of the books go to, or ``None``
    when there are none. Changes nothing except that it may create the
    default workspace."""
    if not any(apps.get_model('accounting', name).objects.using(alias).exists() for name in BOOKKEEPING_MODELS):
        return None

    found: dict[int, list[str]] = {}
    for model_name, path, label in _REFERENCES:
        rows = apps.get_model('accounting', model_name).objects.using(alias).filter(**{f'{path}__isnull': False})
        by_workspace: dict[int, list[str]] = {}
        for pk, workspace_id in rows.order_by('pk').values_list('pk', f'{path}_id'):
            by_workspace.setdefault(workspace_id, []).append(str(pk))
        for workspace_id, pks in by_workspace.items():
            found.setdefault(workspace_id, []).append(f'{label}: {", ".join(pks)}')

    if len(found) > 1:
        listing = '; '.join(f'workspace {key} has {", ".join(found[key])}' for key in sorted(found))
        raise AmbiguousWorkspace(
            'The accounting refers to more than one workspace and cannot be assigned to one. '
            f'Nothing was changed. {listing}. Remove the references into all but one workspace and migrate again.')
    if found:
        return next(iter(found))
    workspace, _created = apps.get_model('core', 'Workspace').objects.using(alias).get_or_create(
        name='Default Workspace', defaults={'is_active': True})
    return workspace.pk


def check_target_workspace(apps: Any, schema_editor: Any) -> None:
    """Stops before the first change when there is no single target."""
    target_workspace_id(apps, schema_editor.connection.alias)


def assign_workspace(apps: Any, schema_editor: Any) -> None:
    alias = schema_editor.connection.alias
    workspace_id = target_workspace_id(apps, alias)
    if workspace_id is None:
        return
    for name in BOOKKEEPING_MODELS:
        apps.get_model('accounting', name).objects.using(alias).filter(workspace__isnull=True).update(
            workspace_id=workspace_id)


def classify_bookings(apps: Any, schema_editor: Any) -> None:
    """Says what each booking with a document reference books."""
    bookings = apps.get_model('accounting', 'Booking').objects.using(schema_editor.connection.alias)
    referring = bookings.filter(booking_reference__isnull=False, entry_kind='')
    referring.filter(to_account__is_open_interest_account=True).update(entry_kind='document')
    referring.filter(from_account__is_open_interest_account=True, entry_kind='').update(entry_kind='payment')
    for pk, invoice_id in referring.filter(entry_kind='').order_by('pk').values_list('pk', 'booking_reference_id'):
        logger.warning(
            'Booking %s refers to invoice %s but touches no open interest account; it gets no entry kind '
            'and does not lock the invoice.', pk, invoice_id)


def keep_one_open_interest_account(apps: Any, schema_editor: Any) -> None:
    """Keeps the flag on the account with the smallest number in each workspace.
    Runs after the classification of the bookings, which reads the flag."""
    accounts = apps.get_model('accounting', 'Account').objects.using(schema_editor.connection.alias)
    kept: set[int] = set()
    for account in accounts.filter(is_open_interest_account=True).order_by('account_number', 'pk'):
        if account.workspace_id not in kept:
            kept.add(account.workspace_id)
            continue
        accounts.filter(pk=account.pk).update(is_open_interest_account=False)
        logger.warning(
            'Account %s (id %s) is no longer an open interest account: a workspace has one.',
            account.account_number, account.pk)


def shorten_account_types(apps: Any, schema_editor: Any) -> None:
    """Gives accounts that still carry a written-out type the letter the
    accounting looks for. No earlier migration did, and SQLite does not enforce
    the length of the column."""
    accounts = apps.get_model('accounting', 'Account').objects.using(schema_editor.connection.alias)
    for old, new in _OLD_ACCOUNT_TYPES.items():
        accounts.filter(account_type=old).update(account_type=new)
    for pk, number, kind in accounts.exclude(account_type__in=_OLD_ACCOUNT_TYPES.values()).order_by(
            'pk').values_list('pk', 'account_number', 'account_type'):
        logger.warning('Account %s (id %s) has the unknown type "%s"; choose one in the admin.', number, pk, kind)

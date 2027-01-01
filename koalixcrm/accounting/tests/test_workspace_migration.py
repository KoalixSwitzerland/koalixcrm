"""The migrations that give the books a workspace: where existing rows go, what
the bookings are classified as and which open interest account stays."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.db import connection

from koalixcrm.accounting import migration_data
from koalixcrm.core.models.workspace import Workspace

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]


@pytest.mark.django_db
def test_without_books_nothing_is_assigned_and_no_workspace_appears():
    before = Workspace.objects.count()

    assert migration_data.target_workspace_id(apps, 'default') is None
    assert Workspace.objects.count() == before


@pytest.mark.django_db
def test_books_without_any_reference_go_to_the_default_workspace():
    from koalixcrm.accounting.tests.factories.account_factory import StandardAccountFactory

    StandardAccountFactory(workspace=Workspace.objects.create(name='Elsewhere'))

    target = migration_data.target_workspace_id(apps, 'default')

    assert Workspace.objects.get(pk=target).name == 'Default Workspace'


@pytest.mark.skipif(connection.vendor != 'sqlite', reason='only SQLite keeps a value longer than the column')
@pytest.mark.django_db
def test_written_out_account_types_become_letters(caplog):
    from koalixcrm.accounting.document_booking import payment_accounts
    from koalixcrm.accounting.models import Account
    from koalixcrm.accounting.tests.factories.account_factory import StandardAccountFactory

    workspace = Workspace.objects.create(name='Old books')
    stored = {1000: 'assets', 3000: 'earnings', 4000: 'spendings', 2000: 'liabilities', 1010: 'A', 9000: '?'}
    for number, kind in stored.items():
        account = StandardAccountFactory(workspace=workspace, account_number=number, is_open_interest_account=False)
        with connection.cursor() as cursor:
            cursor.execute('UPDATE accounting_account SET account_type = %s WHERE id = %s', [kind, account.pk])
    assert [a.account_number for a in payment_accounts(workspace.pk)] == [1010]

    migration_data.shorten_account_types(apps, SimpleNamespace(connection=connection))

    assert dict(Account._base_manager.filter(workspace=workspace).values_list('account_number', 'account_type')) == {
        1000: 'A', 3000: 'E', 4000: 'S', 2000: 'L', 1010: 'A', 9000: '?'}
    assert {a.account_number for a in payment_accounts(workspace.pk)} == {1000, 1010}
    assert [r.getMessage() for r in caplog.records if 'unknown type' in r.getMessage()] == [
        f'Account 9000 (id {account.pk}) has the unknown type "?"; choose one in the admin.']


# The migration itself runs in a process of its own, on a database file, as an
# operator runs it.
SCRIPT = """
import datetime
import logging

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from koalixcrm.accounting import migration_data
from koalixcrm.accounting.models import (
    Account, AccountingPeriod, Booking, ProductCategory, TaxAccountAssignment)
from koalixcrm.core.models.tax import Tax
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.products.models import Product

logging.getLogger(migration_data.__name__).addHandler(logging.StreamHandler())


class _old_books:
    # Rows as version 1.14 and the first releases of 2 kept them.

    def __init__(self, old):
        self.old = old
        workspaces = old.get_model('core', 'Workspace').objects
        self.workspace = workspaces.create(name='Books')
        self.other = workspaces.create(name='Other')
        user = old.get_model('auth', 'User').objects.create(username='keeper')
        currency = old.get_model('core', 'Currency').objects.create(
            description='Franc', short_name='CHF', rounding='0.05')
        contract = old.get_model('contract_object_management', 'Contract').objects.create(
            workspace=self.workspace, description='c', default_currency=currency, last_modified_by=user)
        party = old.get_model('contacts', 'Party').objects.create(
            workspace=self.workspace, display_name='Customer', last_modified_by=user)
        unit = old.get_model('core', 'Unit').objects.create(description='piece', short_name='pc')
        self.tax = old.get_model('core', 'Tax').objects.create(name='VAT', tax_rate='7.7')
        self.products = [old.get_model('products', 'Product').objects.create(
            workspace=workspace, title='p', kind='TRADING_GOOD', base_uom=unit, tax_class=self.tax)
            for workspace in (self.workspace, self.other)]
        self.invoice = old.get_model('contract_object_management', 'Invoice').objects.create(
            party=party,
            workspace=self.workspace, contract=contract, currency=currency, staff=user, last_modified_by=user,
            payable_until=datetime.date(2018, 1, 31), status='C')
        open_late = self.account(1200, open_interest=True)
        old.get_model('accounting', 'TaxAccountAssignment').objects.create(tax=self.tax, passiva_account=open_late)
        open_first = self.account(1100, open_interest=True)
        bank = self.account(1020)
        revenue = self.account(3000, kind='earnings')
        period = old.get_model('accounting', 'AccountingPeriod').objects.create(
            title='2018', begin=datetime.date(2018, 1, 1), end=datetime.date(2018, 12, 31))
        old.get_model('accounting', 'ProductCategory').objects.create(
            title='goods', profit_account=revenue, loss_account=bank)
        bookings = old.get_model('accounting', 'Booking').objects
        for description, source, target, reference in (
                ('invoice', revenue, open_late, self.invoice), ('payment', open_first, bank, self.invoice),
                ('neither', revenue, bank, self.invoice), ('by hand', bank, revenue, None)):
            bookings.create(
                description=description, from_account=source, to_account=target, amount=10,
                booking_reference=reference, booking_date=datetime.datetime(2018, 6, 1, tzinfo=datetime.timezone.utc),
                accounting_period=period, staff=user, last_modified_by=user)

    def account(self, number, kind='A', open_interest=False):
        return self.old.get_model('accounting', 'Account').objects.create(
            account_number=number, title=str(number), account_type=kind, is_open_interest_account=open_interest,
            is_open_reliabilities_account=False, is_product_inventory_activa=False,
            is_a_customer_payment_account=False)

    def template(self, workspace):
        # A period of the books whose template belongs to the workspace.
        template = self.old.get_model('djangoUserExtension', 'DocumentTemplate').objects.create(
            workspace=workspace, title='balance', xsl_file='x.xsl')
        return self.old.get_model('accounting', 'AccountingPeriod').objects.create(
            title='other', begin=datetime.date(2019, 1, 1), end=datetime.date(2019, 12, 31),
            template_set_balance_sheet=template)


call_command('migrate', verbosity=0)
call_command('migrate', 'accounting', '0005_protect_referenced_rows', verbosity=0)
books = _old_books(MigrationExecutor(connection)._create_project_state(with_applied_migrations=True).apps)

# References into two workspaces: stop before any change.
second_template = books.template(books.other)
try:
    call_command('migrate', verbosity=0)
    raise AssertionError('migrated although the books refer to two workspaces')
except migration_data.AmbiguousWorkspace as error:
    assert f'workspace {books.workspace.pk} has bookings of invoices' in str(error), error
    assert f'workspace {books.other.pk} has periods with a balance sheet template' in str(error), error
with connection.cursor() as cursor:
    columns = {c.name for c in connection.introspection.get_table_description(cursor, 'accounting_account')}
assert 'workspace_id' not in columns, columns

second_template.delete()
call_command('migrate', verbosity=0)

for model in (Account, AccountingPeriod, Booking, ProductCategory):
    assert set(model._base_manager.values_list('workspace_id', flat=True)) == {books.workspace.pk}, model
assert dict(Booking._base_manager.values_list('description', 'entry_kind')) == {
    'invoice': 'document', 'payment': 'payment', 'neither': '', 'by hand': ''}
assert set(Booking._base_manager.exclude(description='by hand').values_list('booking_reference_id', flat=True)) \\
    == {books.invoice.pk}
assert list(Account._base_manager.filter(is_open_interest_account=True).values_list(
    'account_number', flat=True)) == [1100]
assert Account._base_manager.count() == 4
assert set(Account._base_manager.filter(account_number=3000).values_list('account_type', flat=True)) == {'E'}

# Every workspace has the tax rate, and its rows refer to its own one.
workspaces = list(Workspace.objects.order_by('pk'))
taxes = {tax.workspace_id: tax for tax in Tax._base_manager.all()}
assert len(taxes) == len(workspaces) == Tax._base_manager.count(), taxes
assert {(tax.name, str(tax.tax_rate)) for tax in taxes.values()} == {('VAT', '7.70')}
assert taxes[workspaces[0].pk].pk == books.tax.pk
for product in Product._base_manager.all():
    assert product.tax_class == taxes[product.workspace_id], product
assert TaxAccountAssignment._base_manager.get().tax == taxes[books.workspace.pk]
print('migrated')
"""

SETTINGS = """
from projectsettings.settings.development_docker_sqlite_settings import *

DATABASES['default']['NAME'] = {database!r}
"""


def test_existing_books_get_one_workspace(tmp_path):
    (tmp_path / 'books_settings.py').write_text(SETTINGS.format(database=str(tmp_path / 'books.sqlite3')))
    environment = {
        **os.environ,
        'DJANGO_SETTINGS_MODULE': 'books_settings',
        'PYTHONPATH': os.pathsep.join([str(tmp_path), str(REPO_ROOT)]),
    }

    done = subprocess.run(
        [sys.executable, '-m', 'django', 'shell', '-c', SCRIPT], cwd=REPO_ROOT, env=environment,
        capture_output=True, text=True, timeout=300)

    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-4000:]
    assert 'migrated' in done.stdout
    assert 'touches no open interest account' in done.stderr
    assert 'Account 1200' in done.stderr

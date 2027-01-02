# -*- coding: utf-8 -*-
"""The upgrade of existing stock rows to the movement rules.

Runs in a process of its own with a database on disk; with
``KOALIXCRM_CONCURRENCY_POSTGRES=1`` and the ``SQL_*`` variables of an empty
database on PostgreSQL instead of SQLite.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest

from koalixcrm.accounting.tests.test_concurrent_booking import SETTINGS

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]

SCRIPT = """
import uuid

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

call_command('migrate', interactive=False, verbosity=0)
call_command('migrate', 'stock', '0005_delete_movementreasoncodeextension', verbosity=0)
old = MigrationExecutor(connection)._create_project_state(with_applied_migrations=True).apps


def create(label, **fields):
    return old.get_model(*label.split('.')).objects.create(**fields)


workspace = create('core.Workspace', name='Old')
kg = create('core.Unit', description='kilogram', short_name='kg')
gram = create('core.Unit', description='gram', short_name='g')
tax = create('core.Tax', name='VAT', tax_rate='8.1', workspace=workspace)
product = create('products.Product', workspace=workspace, title='p', kind='TRADING_GOOD', base_uom=kg,
                 tax_class=tax)
variant = create('products.ProductVariant', workspace=workspace, product=product, sku='OLD')
here, there = (create('stock.Location', workspace=workspace, location_type='WAREHOUSE', code=code, name=code)
               for code in ('A', 'B'))
serial = create('stock.SerialUnit', workspace=workspace, variant=variant, serial_number='1', global_uid='UID-1')


def movement(step, qty, source=None, destination=None, **fields):
    return create(
        'stock.StockMovement', workspace=workspace, event_type='OBJECT_EVENT', business_step=step,
        occurred_at=timezone.now(), product=product, variant=variant, qty=qty, source_location=source,
        destination_location=destination, idempotency_key=uuid.uuid4(), **fields)


received = movement('receiving', 10, destination=here)
loss = movement('adjustment', -2, destination=here)
surplus = movement('adjustment', 3, source=here)
backwards = movement('shipping', -1, source=there, destination=here)
nothing = movement('shipping', 0, source=here)
transfer = movement('shipping', 4, source=here, destination=there)
mirror = movement('returning', 4, destination=here, source=there, compensates=transfer)
second = movement('returning', 4, destination=here, source=there, compensates=transfer)
unlike = movement('adjustment', 1, destination=here, compensates=received)


def on_hand(location, qty, unit=kg, **fields):
    return create('stock.OnHandRecord', workspace=workspace, variant=variant, location=location,
                  qty_on_hand=qty, uom=unit, **fields)


# The old constraint did not see two rows with the same empty fields as equal.
first_row, second_row = on_hand(here, 5), on_hand(here, 2, unit=gram)
serial_here, serial_there = on_hand(here, 1, serial_unit=serial), on_hand(there, 1, serial_unit=serial)
create('stock.StockBalance', workspace=workspace, variant=variant, location=here, qty_on_hand=7, uom=gram)

try:
    call_command('migrate', 'stock', verbosity=0)
except RuntimeError as error:
    assert 'UID-1' in str(error), error
    assert 'record %s' % serial_there.pk in str(error), error
else:
    raise AssertionError('a serial unit in two places must stop the migration')
Movement = old.get_model('stock', 'StockMovement')
assert Movement.objects.get(pk=loss.pk).qty == -2, 'nothing is changed when the migration stops'
old.get_model('stock', 'OnHandRecord').objects.filter(pk=serial_there.pk).delete()

call_command('migrate', verbosity=0)

from koalixcrm.stock.models import OnHandRecord, StockBalance, StockMovement


def stored(row):
    row = StockMovement._base_manager.get(pk=row.pk)
    return row.qty, row.qty_base, row.uom_id, row.source_location_id, row.destination_location_id


assert stored(received) == (10, 10, kg.pk, None, here.pk), stored(received)
assert stored(loss) == (2, 2, kg.pk, here.pk, None), stored(loss)
assert stored(surplus) == (3, 3, kg.pk, None, here.pk), stored(surplus)
assert stored(backwards) == (1, 1, kg.pk, here.pk, there.pk), stored(backwards)
assert stored(nothing)[:2] == (None, None), stored(nothing)
assert [StockMovement._base_manager.get(pk=row.pk).compensates_id for row in (mirror, second, unlike)] == [
    transfer.pk, None, None]
rows = OnHandRecord._base_manager.filter(serial_unit__isnull=True)
assert list(rows.values_list('pk', 'qty_on_hand', 'uom_id')) == [(first_row.pk, 7, kg.pk)], list(rows.values())
assert list(StockBalance._base_manager.values_list('uom_id', flat=True)) == [kg.pk]
print('upgraded')
"""


@pytest.mark.back_end_tests
def test_existing_stock_rows_are_brought_to_the_rules(tmp_path):
    (tmp_path / 'migration_settings.py').write_text(SETTINGS.format(database=str(tmp_path / 'db.sqlite3')))
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='migration_settings',
               PYTHONPATH=os.pathsep.join([str(tmp_path), str(REPO_ROOT)]))

    result = subprocess.run(
        [sys.executable, 'manage.py', 'shell', '-c', SCRIPT], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
        timeout=600)

    assert result.stdout.rstrip().endswith('upgraded'), result.stdout + result.stderr[-6000:]

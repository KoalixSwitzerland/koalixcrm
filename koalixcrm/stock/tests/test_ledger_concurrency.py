# -*- coding: utf-8 -*-
"""Two connections post at once: nothing is lost, booked twice or placed twice.

Runs in a process of its own with a database on disk. With
``KOALIXCRM_CONCURRENCY_POSTGRES=1`` and the ``SQL_*`` variables of an empty
database it runs on PostgreSQL instead of SQLite.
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
import threading
import time
import uuid

from django.core.management import call_command
from django.db import connection

call_command('migrate', interactive=False, verbosity=0)
from django.utils import timezone

from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.products.models.product import Product
from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.stock.models.location import Location
from koalixcrm.stock.models.on_hand_record import OnHandRecord
from koalixcrm.stock.models.serial_unit import SerialUnit
from koalixcrm.stock.models.stock_balance import StockBalance
from koalixcrm.stock.models.stock_movement import StockMovement
from koalixcrm.stock.services import movement_posting

workspace = Workspace.objects.create(name='Race', is_active=True)
unit, tax = StandardUnitFactory(), StandardTaxFactory(workspace=workspace)
product = Product._base_manager.create(
    workspace=workspace, title='p', kind='TRADING_GOOD', base_uom=unit, tax_class=tax)
variant = ProductVariant._base_manager.create(workspace=workspace, product=product, sku='RACE')
serialised = ProductVariant._base_manager.create(
    workspace=workspace, product=product, sku='SERIAL', tracking_mode='SERIAL')
serial = SerialUnit._base_manager.create(workspace=workspace, variant=serialised, serial_number='1')
here, there = (Location._base_manager.create(
    workspace=workspace, location_type='WAREHOUSE', code=code, name=code) for code in ('A', 'B'))

# The second writer comes while the first one has read and not yet written.
complete = movement_posting._complete


def slow_complete(values, ws):
    found = complete(values, ws)
    time.sleep(1)
    return found


movement_posting._complete = slow_complete


def post(**fields):
    fields.setdefault('variant', variant)
    return movement_posting.post_movement(
        workspace=workspace, event_type='OBJECT_EVENT', business_step='receiving', occurred_at=timezone.now(),
        **fields)


def at_once(*calls):
    outcomes = [None] * len(calls)

    def run(index):
        try:
            outcomes[index] = calls[index]().pk
        except Exception as error:
            outcomes[index] = type(error).__name__
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(index,)) for index in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    return outcomes


def one_refused(outcomes):
    assert sorted(type(outcome).__name__ for outcome in outcomes) == ['int', 'str'], outcomes
    assert 'ValidationError' in outcomes, outcomes


receive = lambda: post(destination_location=here, qty=1)
outcomes = at_once(receive, receive)
assert all(isinstance(outcome, int) for outcome in outcomes), outcomes
assert list(OnHandRecord._base_manager.values_list('qty_on_hand', flat=True)) == [2]
assert StockBalance._base_manager.get(variant=variant).qty_on_hand == 2

key = uuid.uuid4()
keyed = lambda: post(destination_location=here, qty=1, idempotency_key=key)
outcomes = at_once(keyed, keyed)
assert outcomes[0] == outcomes[1] and isinstance(outcomes[0], int), outcomes
assert OnHandRecord._base_manager.get(variant=variant).qty_on_hand == 3

original = StockMovement._base_manager.get(pk=outcomes[0])
reverse = lambda: movement_posting.post_movement(
    workspace=workspace, occurred_at=timezone.now(), compensates=original)
one_refused(at_once(reverse, reverse))
assert OnHandRecord._base_manager.get(variant=variant).qty_on_hand == 2

one_refused(at_once(*[
    lambda location=location: post(destination_location=location, qty=1, variant=serialised, serial_unit=serial)
    for location in (here, there)]))
assert OnHandRecord._base_manager.filter(serial_unit=serial).count() == 1
print('consistent:', movement_posting.rebuild_from_log(workspace=workspace)['consistent'])
"""


@pytest.mark.back_end_tests
def test_postings_of_two_connections(tmp_path):
    (tmp_path / 'concurrency_settings.py').write_text(SETTINGS.format(database=str(tmp_path / 'db.sqlite3')))
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='concurrency_settings',
               PYTHONPATH=os.pathsep.join([str(tmp_path), str(REPO_ROOT)]))

    result = subprocess.run(
        [sys.executable, 'manage.py', 'shell', '-c', SCRIPT], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
        timeout=600)

    assert result.stdout.rstrip().endswith('consistent: True'), result.stdout + result.stderr[-6000:]

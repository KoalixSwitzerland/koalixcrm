# -*- coding: utf-8 -*-
"""Two connections at once: overlapping prices are not both written.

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

from django.core.management import call_command
from django.db import connection

call_command('migrate', interactive=False, verbosity=0)
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from rest_framework.test import APIClient

from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.core.models.currency import Currency
from koalixcrm.products.models.product import Product
from koalixcrm.products.models.product_price import ProductPrice
from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.services import price_rules
from koalixcrm.products.views import product_price_view_set

settings.ALLOWED_HOSTS = ['testserver']
user = User.objects.create_superuser('writer')
workspace = Workspace.objects.create(name='Race', is_active=True)
unit, tax = StandardUnitFactory(), StandardTaxFactory(workspace=workspace)
currency = Currency.objects.create(description='Franc', short_name='CHF', rounding='0.05')
product = Product._base_manager.create(
    workspace=workspace, title='p', kind='TRADING_GOOD', base_uom=unit, tax_class=tax)
variant = ProductVariant._base_manager.create(workspace=workspace, product=product, sku='RACE')

# The second writer comes while the first one has checked and not yet written.
price_errors = product_price_view_set.price_errors


def slow_errors(price):
    found = price_errors(price)
    time.sleep(1)
    return found


product_price_view_set.price_errors = slow_errors
outcomes = [None, None]


def post(index):
    client = APIClient()
    client.force_authenticate(user=user)
    client.raise_request_exception = False
    try:
        response = client.post(
            '/koalixcrm_products/api/v1/%s/product-prices/' % workspace.pk,
            {'variant': variant.pk, 'price': '1', 'unit': unit.pk, 'currency': currency.pk}, format='json')
        outcomes[index] = response.status_code
    finally:
        connection.close()


def at_once(task):
    threads = [threading.Thread(target=task, args=(index,)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)


at_once(post)
assert sorted(outcomes) == [201, 400], outcomes
assert ProductPrice._base_manager.count() == 1

# The same in the admin; both forms have read before either writes.
ProductPrice._base_manager.all().delete()
price_rules.price_errors = lambda price, ignored=(): slow_errors(price)
clients = [Client(raise_request_exception=False) for _index in range(2)]
for client in clients:
    client.force_login(user)
    session = client.session
    session['active_workspace_id'] = workspace.pk
    session.save()


def add_in_admin(index):
    try:
        outcomes[index] = clients[index].post('/admin/products/productprice/add/', {
            'variant': variant.pk, 'price': '1', 'unit': unit.pk, 'currency': currency.pk}).status_code
    finally:
        connection.close()


at_once(add_in_admin)
assert sorted(outcomes) == [200, 302], outcomes
assert ProductPrice._base_manager.count() == 1
print('one price')
"""


@pytest.mark.back_end_tests
def test_two_connections_write_one_of_two_overlapping_prices(tmp_path):
    (tmp_path / 'concurrency_settings.py').write_text(SETTINGS.format(database=str(tmp_path / 'db.sqlite3')))
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='concurrency_settings',
               PYTHONPATH=os.pathsep.join([str(tmp_path), str(REPO_ROOT)]))

    result = subprocess.run(
        [sys.executable, 'manage.py', 'shell', '-c', SCRIPT], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
        timeout=600)

    assert result.stdout.rstrip().endswith('one price'), result.stdout + result.stderr[-6000:]

# -*- coding: utf-8 -*-
"""Two connections at once: a SKU is given once, and a product keeps a variant.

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
from rest_framework.test import APIClient

from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.products.models.product import Product
from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.serializers.product_serializer import ProductJSONSerializer
from koalixcrm.products.services import minimum_variant
from koalixcrm.products.views import product_variant_view_set
from koalixcrm.shared import rejected_writes

settings.ALLOWED_HOSTS = ['testserver']
user = User.objects.create_superuser('writer')
workspace = Workspace.objects.create(name='Race', is_active=True)
unit, tax = StandardUnitFactory(), StandardTaxFactory(workspace=workspace)


def product(title):
    return Product._base_manager.create(
        workspace=workspace, title=title, kind='TRADING_GOOD', base_uom=unit, tax_class=tax)


def url(suffix=''):
    return '/koalixcrm_products/api/v1/%s/product-variants/%s' % (workspace.pk, suffix)


def at_once(*tasks):
    outcomes = [None] * len(tasks)

    def run(index, task):
        try:
            outcomes[index] = task()
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=item) for item in enumerate(tasks)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    return outcomes


def request(method, suffix='', payload=None):
    def send():
        client = APIClient()
        client.force_authenticate(user=user)
        client.raise_request_exception = False
        response = getattr(client, method)(url(suffix), payload, format='json')
        return response.status_code, getattr(response, 'data', None)
    return send


# Both requests have checked the SKU before either writes it.
checked = threading.Barrier(2)
first_check = threading.local()
violations = rejected_writes.violations


def violations_then_wait(row, client_fields):
    found = violations(row, client_fields)
    if not getattr(first_check, 'done', False):
        first_check.done = True
        checked.wait(30)
    return found


rejected_writes.violations = violations_then_wait
one, two = product('one'), product('two')
outcomes = at_once(request('post', payload={'product': one.pk, 'sku': 'SAME'}),
                   request('post', payload={'product': two.pk, 'sku': 'SAME'}))
rejected_writes.violations = violations
assert sorted(status for status, _data in outcomes) == [201, 400], outcomes
assert [list(data) for status, data in outcomes if status == 400] == [['sku']], outcomes
assert ProductVariant._base_manager.filter(sku='SAME').count() == 1

# The two variants of a product are deleted at once: one stays.
three = product('three')
rows = [ProductVariant._base_manager.create(workspace=workspace, product=three, sku=sku) for sku in ('a', 'b')]
has_variant = product_variant_view_set.has_variant


def slow_has_variant(product_id):
    result = has_variant(product_id)
    time.sleep(1)
    return result


product_variant_view_set.has_variant = slow_has_variant
outcomes = at_once(*[request('delete', '%s/' % row.pk) for row in rows])
assert sorted(status for status, _data in outcomes) == [204, 400], outcomes
assert ProductVariant._base_manager.filter(product=three).count() == 1

# Two writers give a product without a variant one variant.
four = product('four')
looked = minimum_variant.has_variant


def slow_look(product_id):
    result = looked(product_id)
    time.sleep(1)
    return result


minimum_variant.has_variant = slow_look
at_once(*[lambda: minimum_variant.ensure_variant(four)] * 2)
assert ProductVariant._base_manager.filter(product=four).count() == 1

# Two products are created at once: each request has read before either writes.
create = ProductJSONSerializer.create


def slow_create(self, validated_data):
    time.sleep(1)
    return create(self, validated_data)


ProductJSONSerializer.create = slow_create


def create_product(title):
    def send():
        client = APIClient()
        client.force_authenticate(user=user)
        client.raise_request_exception = False
        response = client.post(
            '/koalixcrm_products/api/v1/%s/products/' % workspace.pk,
            {'title': title, 'kind': 'TRADING_GOOD', 'base_uom': {'id': unit.pk}, 'tax_class': {'id': tax.pk}},
            format='json')
        return response.status_code
    return send


assert at_once(create_product('five'), create_product('six')) == [201, 201]
print('one of each')
"""


@pytest.mark.back_end_tests
def test_two_connections_keep_skus_unique_and_a_variant_per_product(tmp_path):
    (tmp_path / 'concurrency_settings.py').write_text(SETTINGS.format(database=str(tmp_path / 'db.sqlite3')))
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='concurrency_settings',
               PYTHONPATH=os.pathsep.join([str(tmp_path), str(REPO_ROOT)]))

    result = subprocess.run(
        [sys.executable, 'manage.py', 'shell', '-c', SCRIPT], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
        timeout=600)

    assert result.stdout.rstrip().endswith('one of each'), result.stdout + result.stderr[-6000:]

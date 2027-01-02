# -*- coding: utf-8 -*-
"""The upgrade of existing products: one variant each, SKUs and GTINs that are
unique in their workspace."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest

pytestmark = pytest.mark.back_end_tests

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]

# The migrations run in a process of their own, on a database file, as an
# operator runs them.
SCRIPT = """
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


def state():
    return MigrationExecutor(connection)._create_project_state(with_applied_migrations=True).apps


call_command('migrate', 'products', '0011_stage3_pricing_sourcing_service_passport', verbosity=0)
old = state()
workspaces = old.get_model('core', 'Workspace').objects
first, second = workspaces.create(name='First'), workspaces.create(name='Second')
unit = old.get_model('core', 'Unit').objects.create(description='piece', short_name='pc')
currency = old.get_model('core', 'Currency').objects.create(description='Franc', short_name='CHF', rounding='0.05')
Tax = old.get_model('core', 'Tax')
own = {'workspace': first} if any(f.name == 'workspace' for f in Tax._meta.fields) else {}
tax = Tax.objects.create(name='VAT', tax_rate='8.1', **own)
Product = old.get_model('products', 'Product')
Variant = old.get_model('products', 'ProductVariant')


def product(number, workspace=first, price=None):
    row = Product.objects.create(
        workspace=workspace, title='p', kind='TRADING_GOOD', base_uom=unit, tax_class=tax,
        product_type_identifier=number)
    if price:
        old.get_model('products', 'ProductPrice').objects.create(
            workspace=workspace, product_type=row, price=price, currency=currency, unit=unit)
    return row


twin_one, twin_two = product('A-1'), product('A-1', price=5)
elsewhere = product('A-1', workspace=second)
priced = product('B-1', price=7)
unnumbered = product(None)
long = product('L' * 200, price=9)
manual = product('M-1')
for sku, gtin in (('KEEP', '4006381333931'), ('KEEP', '04006381333931'), ('', '123'), ('OTHER', '')):
    Variant.objects.create(workspace=first, product=manual, sku=sku, gtin=gtin)

Family = old.get_model('products', 'ProductFamily')
families = [Family.objects.create(workspace=workspace, name=name) for workspace, name in (
    (first, 'Bread'), (first, 'Bread'), (first, 'Bread (2)'), (second, 'Bread'), (first, 'F' * 200),
    (first, 'F' * 200))]

call_command('migrate', 'products', '0012_backfill_productprice_variant', verbosity=0)
Variant = state().get_model('products', 'ProductVariant')
assert max(len(sku) for sku in Variant.objects.values_list('sku', flat=True)) <= 200

call_command('migrate', verbosity=0)

from koalixcrm.products.models import Product, ProductPrice, ProductVariant
from koalixcrm.products.models.product_family import ProductFamily

names = [ProductFamily._base_manager.get(pk=family.pk).name for family in families]
assert names == ['Bread', 'Bread (3)', 'Bread (2)', 'Bread', 'F' * 200, 'F' * 196 + ' (2)'], names


def skus(row):
    return list(ProductVariant._base_manager.filter(product_id=row.pk).order_by('pk').values_list('sku', flat=True))


assert skus(twin_one) == ['A-1'], skus(twin_one)
assert skus(twin_two) == ['A-1-2'], skus(twin_two)
assert skus(elsewhere) == ['A-1']
assert skus(priced) == ['B-1']
assert skus(unnumbered) == ['PRODUCT-%s' % unnumbered.pk]
assert skus(long) == ['L' * 200]
assert skus(manual) == ['KEEP', 'M-1', 'M-1-2', 'OTHER'], skus(manual)
assert list(ProductVariant._base_manager.filter(product_id=manual.pk).order_by('pk').values_list(
    'gtin', flat=True)) == ['04006381333931', None, None, None]
assert [Product._base_manager.get(pk=row.pk).product_type_identifier for row in (twin_one, twin_two)] == ['A-1'] * 2
assert ProductPrice._base_manager.count() == 3
for price in ProductPrice._base_manager.all():
    assert price.variant.product_id in (twin_two.pk, priced.pk, long.pk)
print('IDS', twin_one.pk, twin_two.pk, elsewhere.pk, first.pk)
"""

SETTINGS = """
from projectsettings.settings.development_docker_sqlite_settings import *

DATABASES['default']['NAME'] = {database!r}
"""


def test_existing_products_get_unique_variant_identifiers(tmp_path):
    (tmp_path / 'variant_settings.py').write_text(SETTINGS.format(database=str(tmp_path / 'v.sqlite3')))
    environment = {
        **os.environ,
        'DJANGO_SETTINGS_MODULE': 'variant_settings',
        'PYTHONPATH': os.pathsep.join([str(tmp_path), str(REPO_ROOT)]),
    }

    done = subprocess.run(
        [sys.executable, '-m', 'django', 'shell', '-c', SCRIPT], cwd=REPO_ROOT, env=environment,
        capture_output=True, text=True, timeout=300)

    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-4000:]
    twin_one, twin_two, elsewhere, workspace = done.stdout.split('IDS ')[1].split()
    listed = [line for line in done.stdout.splitlines() if 'Duplicate product number' in line]
    assert listed == [
        f"  Duplicate product number: workspace {workspace}, product {twin_one}, number 'A-1', SKU 'A-1'",
        f"  Duplicate product number: workspace {workspace}, product {twin_two}, number 'A-1', SKU 'A-1-2'",
    ], done.stdout
    assert 'GTIN emptied' in done.stdout
    assert elsewhere

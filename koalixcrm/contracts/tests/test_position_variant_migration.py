# -*- coding: utf-8 -*-
"""The upgrade of existing positions: each one with a product gets the variant
of that product, and nothing else of it changes."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest

from koalixcrm.products.tests.test_variant_migration import SETTINGS

pytestmark = pytest.mark.back_end_tests

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]

SCRIPT = """
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

call_command('migrate', 'contract_object_management', '0020_position_calculated_tax_class', verbosity=0)
old = MigrationExecutor(connection)._create_project_state(with_applied_migrations=True).apps
workspace = old.get_model('core', 'Workspace').objects.create(name='First')
unit = old.get_model('core', 'Unit').objects.create(description='piece', short_name='pc')
Tax = old.get_model('core', 'Tax')
own = {'workspace': workspace} if any(f.name == 'workspace' for f in Tax._meta.fields) else {}
tax = Tax.objects.create(name='VAT', tax_rate='8.1', **own)
Product = old.get_model('products', 'Product')
product = Product.objects.create(workspace=workspace, title='p', kind='TRADING_GOOD', base_uom=unit, tax_class=tax)
Position = old.get_model('contract_object_management', 'Position')
common = {'overwrite_product_price': False, 'quantity': 2, 'position_price_per_unit': '7.25',
          'last_calculated_price': '14.50', 'last_calculated_tax': '1.17', 'last_pricing_date': '2019-03-04'}
with_product = Position.objects.create(position_number=1, product_type=product, **common)
without = Position.objects.create(position_number=2, **common)

call_command('migrate', verbosity=0)

from koalixcrm.contracts.models.commercial_document_position import Position
from koalixcrm.products.models import ProductVariant

variant = ProductVariant._base_manager.get(product_id=product.pk)
assert Position._base_manager.get(pk=with_product.pk).variant_id == variant.pk
assert Position._base_manager.get(pk=without.pk).variant_id is None
for row in Position._base_manager.all():
    stored = (str(row.position_price_per_unit), str(row.last_calculated_price), str(row.last_calculated_tax),
              str(row.last_pricing_date))
    assert stored == ('7.25', '14.50', '1.17', '2019-03-04'), stored
print('done')
"""


def test_existing_positions_get_the_variant_of_their_product(tmp_path):
    (tmp_path / 'position_settings.py').write_text(SETTINGS.format(database=str(tmp_path / 'p.sqlite3')))
    environment = {
        **os.environ,
        'DJANGO_SETTINGS_MODULE': 'position_settings',
        'PYTHONPATH': os.pathsep.join([str(tmp_path), str(REPO_ROOT)]),
    }

    done = subprocess.run(
        [sys.executable, '-m', 'django', 'shell', '-c', SCRIPT], cwd=REPO_ROOT, env=environment,
        capture_output=True, text=True, timeout=300)

    assert done.stdout.rstrip().endswith('done'), done.stdout[-3000:] + done.stderr[-4000:]

# -*- coding: utf-8 -*-
"""CR-2c: drop `account_activa` / `account_passiva` from `core.Tax`.

The linkage between a Tax and its accounting accounts now lives on
`accounting.TaxAccountAssignment`. When `koalixcrm.accounting` is installed,
the migration `accounting.0003_tax_and_category_assignments` runs before
this one (via `run_before`) and copies existing values across. When it is
not installed, the columns are never created and there is nothing to drop.
"""
from django.db import migrations

from koalixcrm.migration_utils import if_installed


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0006_pdf_export_process_workspace'),
    ]

    operations = if_installed(
        'koalixcrm.accounting',
        migrations.RemoveField(
            model_name='tax',
            name='account_activa',
        ),
        migrations.RemoveField(
            model_name='tax',
            name='account_passiva',
        ),
    )

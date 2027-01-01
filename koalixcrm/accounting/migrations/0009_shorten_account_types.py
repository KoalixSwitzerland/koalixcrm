# -*- coding: utf-8 -*-
"""Accounts from the first versions carry their type written out ("assets"
instead of "A"). Such an account is offered neither for a payment nor for a
product category."""
from django.db import migrations

from koalixcrm.accounting import migration_data


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0008_require_workspace"),
    ]

    operations = [
        migrations.RunPython(migration_data.shorten_account_types, migrations.RunPython.noop),
    ]

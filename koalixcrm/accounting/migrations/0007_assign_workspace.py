# -*- coding: utf-8 -*-
"""Second step: every existing row of the books gets its workspace. Then the
bookings are classified and, after that, one open interest account is kept."""
from django.db import migrations

from koalixcrm.accounting import migration_data
from koalixcrm.migration_utils import RunPythonCheckingConstraints


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0006_workspace_columns"),
    ]

    operations = [
        RunPythonCheckingConstraints(migration_data.assign_workspace, migrations.RunPython.noop),
        RunPythonCheckingConstraints(migration_data.classify_bookings, migrations.RunPython.noop),
        RunPythonCheckingConstraints(migration_data.keep_one_open_interest_account, migrations.RunPython.noop),
    ]

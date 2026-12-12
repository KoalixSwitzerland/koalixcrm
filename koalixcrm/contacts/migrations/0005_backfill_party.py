"""Data migration: legacy contacts -> Party data model.

Implements Forward / reverse
logic lives in `koalixcrm.contacts.backfill` so it's callable from tests
and management commands — migration filenames start with a digit and are
not valid Python identifiers for direct import.

See ADR 0001 in KoalixSwitzerland/koalixcrm_system and issue #393.
"""
from django.db import migrations

from koalixcrm.contacts.backfill import align_legacy_supplier_column, forwards, reverse


class Migration(migrations.Migration):

    dependencies = [
        ('contacts', '0004_party_data_model'),
    ]

    operations = [
        migrations.RunPython(align_legacy_supplier_column, migrations.RunPython.noop),
        migrations.RunPython(forwards, reverse),
    ]

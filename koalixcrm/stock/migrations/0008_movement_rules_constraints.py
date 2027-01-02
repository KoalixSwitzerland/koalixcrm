# -*- coding: utf-8 -*-
"""One on-hand row per stock key (an empty value equals another empty one),
one row per serial unit, one reversal per movement."""
import django.db.models.functions.comparison
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("stock", "0007_movement_rules_data"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="onhandrecord",
            name="uniq_onhandrecord_key",
        ),
        migrations.AddConstraint(
            model_name="onhandrecord",
            constraint=models.UniqueConstraint(
                models.F("workspace"),
                models.F("variant"),
                models.F("location"),
                django.db.models.functions.comparison.Coalesce(
                    "batch", models.Value(0), output_field=models.BigIntegerField()
                ),
                django.db.models.functions.comparison.Coalesce(
                    "serial_unit",
                    models.Value(0),
                    output_field=models.BigIntegerField(),
                ),
                models.F("owner_type"),
                django.db.models.functions.comparison.Coalesce(
                    "owner_party",
                    models.Value(0),
                    output_field=models.BigIntegerField(),
                ),
                name="uniq_onhandrecord_key",
            ),
        ),
        migrations.AddConstraint(
            model_name="onhandrecord",
            constraint=models.UniqueConstraint(
                fields=("serial_unit",), name="uniq_onhandrecord_serial_unit"
            ),
        ),
        migrations.AddConstraint(
            model_name="stockmovement",
            constraint=models.UniqueConstraint(
                fields=("compensates",), name="uniq_stockmovement_compensates"
            ),
        ),
    ]

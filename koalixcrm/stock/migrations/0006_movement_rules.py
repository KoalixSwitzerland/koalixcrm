# -*- coding: utf-8 -*-
"""Quantity in the base unit and cost of a stock movement. The existing rows
are brought to the new rules by the next migration, the constraints follow
in the one after it."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("contacts", "0017_protect_referenced_rows"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0015_tax_per_workspace"),
        ("products", "0019_variant_unique_identifiers"),
        ("stock", "0005_delete_movementreasoncodeextension"),
    ]

    operations = [
        migrations.AddField(
            model_name="stockmovement",
            name="cost_currency",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="core.currency",
                verbose_name="Cost Currency",
            ),
        ),
        migrations.AddField(
            model_name="stockmovement",
            name="qty_base",
            field=models.DecimalField(
                blank=True,
                decimal_places=4,
                editable=False,
                help_text="Converted when the movement is posted and never again.",
                max_digits=18,
                null=True,
                verbose_name="Quantity In The Base Unit",
            ),
        ),
        migrations.AddField(
            model_name="stockmovement",
            name="unit_cost",
            field=models.DecimalField(
                blank=True,
                decimal_places=4,
                max_digits=18,
                null=True,
                verbose_name="Unit Cost Per Base Unit",
            ),
        ),
        migrations.AlterField(
            model_name="stockmovement",
            name="qty",
            field=models.DecimalField(
                blank=True,
                decimal_places=4,
                help_text="Greater than zero. Null = quantity-less lifecycle event.",
                max_digits=18,
                null=True,
                verbose_name="Quantity",
            ),
        ),
    ]

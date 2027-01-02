# -*- coding: utf-8 -*-
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("contract_object_management", "0020_position_calculated_tax_class"),
        ("products", "0019_variant_unique_identifiers"),
    ]

    operations = [
        migrations.AddField(
            model_name="position",
            name="variant",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="products.productvariant",
                verbose_name="Product Variant",
            ),
        ),
    ]

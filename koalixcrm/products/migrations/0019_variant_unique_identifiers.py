# -*- coding: utf-8 -*-
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("products", "0018_variant_identifiers"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="productvariant",
            constraint=models.UniqueConstraint(fields=["workspace", "sku"], name="productvariant_unique_sku"),
        ),
        migrations.AddConstraint(
            model_name="productvariant",
            constraint=models.UniqueConstraint(fields=["workspace", "gtin"], name="productvariant_unique_gtin"),
        ),
    ]

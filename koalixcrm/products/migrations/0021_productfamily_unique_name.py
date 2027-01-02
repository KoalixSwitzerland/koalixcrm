# -*- coding: utf-8 -*-
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("products", "0020_productfamily_names"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="productfamily",
            constraint=models.UniqueConstraint(fields=["workspace", "name"], name="productfamily_unique_name"),
        ),
    ]

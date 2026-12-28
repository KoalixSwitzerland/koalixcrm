# -*- coding: utf-8 -*-
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [('stock', '0004_protect_referenced_rows')]

    operations = [migrations.DeleteModel(name='MovementReasonCodeExtension')]

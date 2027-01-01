# -*- coding: utf-8 -*-
"""The template for credit notes and its field in the template set."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('djangoUserExtension', '0007_protect_referenced_rows'),
    ]

    operations = [
        migrations.CreateModel(
            name='CreditNoteTemplate',
            fields=[
                ('documenttemplate_ptr', models.OneToOneField(auto_created=True, on_delete=django.db.models.deletion.CASCADE, parent_link=True, primary_key=True, serialize=False, to='djangoUserExtension.documenttemplate')),
            ],
            options={
                'verbose_name': 'Credit note template',
                'verbose_name_plural': 'Credit note templates',
            },
            bases=('djangoUserExtension.documenttemplate',),
        ),
        migrations.AddField(
            model_name='templateset',
            name='credit_note_template',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='djangoUserExtension.creditnotetemplate', verbose_name='Credit note template'),
        ),
    ]

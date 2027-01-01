# -*- coding: utf-8 -*-
"""Tax rates belong to a workspace. Until now all workspaces shared them, so
each keeps every rate: the first workspace the row itself, the others a copy."""
import django.db.models.deletion
from django.db import migrations, models

from koalixcrm.migration_utils import RunPythonCheckingConstraints, if_installed

#: The models that refer to a tax rate and have a workspace of their own.
_REFERENCES = (('products', 'Product', 'tax_class'), ('accounting', 'TaxAccountAssignment', 'tax'))


def one_tax_rate_per_workspace(apps, schema_editor):
    alias = schema_editor.connection.alias
    taxes = apps.get_model('core', 'Tax').objects.using(alias)
    if not taxes.exists():
        return
    workspaces = apps.get_model('core', 'Workspace').objects.using(alias)
    ids = list(workspaces.order_by('pk').values_list('pk', flat=True))
    if not ids:
        ids = [workspaces.create(name='Default Workspace', is_active=True).pk]
    references = []
    for app, model, field in _REFERENCES:
        try:
            references.append((apps.get_model(app, model).objects.using(alias), field))
        except LookupError:
            continue  # an app that is not installed
    for tax in list(taxes.order_by('pk')):
        taxes.filter(pk=tax.pk).update(workspace_id=ids[0])
        for workspace_id in ids[1:]:
            copy = taxes.create(name=tax.name, tax_rate=tax.tax_rate, workspace_id=workspace_id)
            for rows, field in references:
                rows.filter(workspace_id=workspace_id, **{field: tax.pk}).update(**{field: copy.pk})


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0014_role_values'),
        *if_installed('koalixcrm.products', ('products', '0017_protect_referenced_rows')),
        *if_installed('koalixcrm.accounting', ('accounting', '0009_shorten_account_types')),
    ]

    operations = [
        migrations.AddField(
            model_name='tax',
            name='workspace',
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workspace'),
        ),
        RunPythonCheckingConstraints(one_tax_rate_per_workspace, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='tax',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workspace'),
        ),
    ]

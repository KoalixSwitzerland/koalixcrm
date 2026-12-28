# -*- coding: utf-8 -*-
from django.db import migrations, models

from koalixcrm.migration_utils import RunPythonCheckingConstraints

REMOVED_ROLES = ('editor', 'commenter', 'line_manager')


def removed_roles_to_viewer(apps, schema_editor) -> None:
    """One row per group, workspace and role has to remain."""
    rows = apps.get_model('core', 'RoleInWorkspace').objects.using(schema_editor.connection.alias)
    for row in rows.filter(role__in=REMOVED_ROLES).order_by('pk'):
        if rows.filter(group_id=row.group_id, workspace_id=row.workspace_id, role='viewer').exists():
            row.delete()
        else:
            row.role = 'viewer'
            row.save(update_fields=['role'])


class Migration(migrations.Migration):

    dependencies = [('core', '0013_workspace_oidc_tenant')]

    operations = [
        RunPythonCheckingConstraints(removed_roles_to_viewer, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='roleinworkspace',
            name='role',
            field=models.CharField(
                choices=[
                    ('admin', 'Admin'), ('sales', 'Sales'), ('purchasing', 'Purchasing'),
                    ('warehouse', 'Warehouse'), ('accounting', 'Accounting'), ('product_data', 'Product Data'),
                    ('project_manager', 'Project Management'), ('employee', 'Employee'), ('viewer', 'Viewer'),
                ],
                max_length=64, verbose_name='Role'),
        ),
    ]

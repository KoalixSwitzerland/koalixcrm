# -*- coding: utf-8 -*-
"""Gives families that share a name in a workspace names of their own: the
first one keeps it, the others get " (2)", " (3)" and so on."""
from django.db import migrations

_NAME_LENGTH = 200


def rename_duplicates(apps, schema_editor):
    ProductFamily = apps.get_model("products", "ProductFamily")
    rows = list(ProductFamily._base_manager.order_by("workspace_id", "pk").values_list("pk", "workspace_id", "name"))
    taken = {(workspace_id, name) for _pk, workspace_id, name in rows}
    seen = set()
    for pk, workspace_id, name in rows:
        if (workspace_id, name) not in seen:
            seen.add((workspace_id, name))
            continue
        number, new_name = 1, name
        while (workspace_id, new_name) in taken:
            number += 1
            suffix = f" ({number})"
            new_name = name[:_NAME_LENGTH - len(suffix)] + suffix
        taken.add((workspace_id, new_name))
        ProductFamily._base_manager.filter(pk=pk).update(name=new_name)
        print(f"\n  Product family renamed: workspace {workspace_id}, family {pk}, {name!r} is now {new_name!r}")


class Migration(migrations.Migration):

    dependencies = [
        ("products", "0019_variant_unique_identifiers"),
    ]

    operations = [
        migrations.RunPython(rename_duplicates, migrations.RunPython.noop),
    ]

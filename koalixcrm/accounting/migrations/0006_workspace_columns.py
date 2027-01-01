# -*- coding: utf-8 -*-
"""First of three steps that give the books a workspace: the new columns, still
empty, and the new table. Stops before any change when the existing books cannot
get one workspace."""
import django.db.models.deletion
from django.db import migrations, models

from koalixcrm.accounting.migration_data import check_target_workspace
from koalixcrm.migration_utils import RunPythonCheckingConstraints


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0005_protect_referenced_rows"),
        ("contract_object_management", "0019_protect_referenced_rows"),
        ("core", "0014_role_values"),
        ("djangoUserExtension", "0007_protect_referenced_rows"),
        ("products", "0017_protect_referenced_rows"),
    ]

    operations = [
        RunPythonCheckingConstraints(check_target_workspace, migrations.RunPython.noop),
        migrations.AddField(
            model_name="account",
            name="workspace",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.workspace"
            ),
        ),
        migrations.AddField(
            model_name="accountingperiod",
            name="workspace",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.workspace"
            ),
        ),
        migrations.AddField(
            model_name="booking",
            name="workspace",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.workspace"
            ),
        ),
        migrations.AddField(
            model_name="productcategory",
            name="workspace",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.workspace"
            ),
        ),
        migrations.AddField(
            model_name="productcategoryassignment",
            name="workspace",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.workspace"
            ),
        ),
        migrations.AddField(
            model_name="taxaccountassignment",
            name="workspace",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.workspace"
            ),
        ),
        migrations.AddField(
            model_name="booking",
            name="credit_note_reference",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="contract_object_management.creditnote",
                verbose_name="Credit Note Reference",
            ),
        ),
        migrations.AddField(
            model_name="booking",
            name="entry_kind",
            field=models.CharField(
                blank=True,
                choices=[("document", "Document"), ("payment", "Payment"), ("refund", "Refund")],
                default="",
                editable=False,
                max_length=10,
                verbose_name="Entry kind",
            ),
        ),
        migrations.CreateModel(
            name="AccountingSettings",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "booking_currency",
                    models.ForeignKey(
                        help_text="Cannot be changed once a document, a payment or a refund is booked.",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="core.currency",
                        verbose_name="Booking Currency",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.workspace"
                    ),
                ),
            ],
            options={
                "verbose_name": "Accounting settings",
                "verbose_name_plural": "Accounting settings",
                "ordering": ["pk"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("workspace",),
                        name="accounting_one_settings_per_workspace",
                        violation_error_message="This workspace already has its accounting settings.",
                    ),
                ],
            },
        ),
    ]

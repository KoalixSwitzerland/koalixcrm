# -*- coding: utf-8 -*-
"""Third step: every row has a workspace now. Makes the column required, adds
the constraints and protects accounts and categories that are in use."""
import django.core.validators
import django.db.models.deletion
from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0007_assign_workspace"),
    ]

    operations = [
        migrations.AlterField(
            model_name='account',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workspace'),
        ),
        migrations.AlterField(
            model_name='accountingperiod',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workspace'),
        ),
        migrations.AlterField(
            model_name='booking',
            name='amount',
            field=models.DecimalField(decimal_places=2, max_digits=20, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))], verbose_name='Amount'),
        ),
        migrations.AlterField(
            model_name='booking',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workspace'),
        ),
        migrations.AlterField(
            model_name='productcategory',
            name='loss_account',
            field=models.ForeignKey(limit_choices_to={'account_type': 'S'}, on_delete=django.db.models.deletion.PROTECT, related_name='db_loss_account', to='accounting.account', verbose_name='Loss Account'),
        ),
        migrations.AlterField(
            model_name='productcategory',
            name='profit_account',
            field=models.ForeignKey(limit_choices_to={'account_type': 'E'}, on_delete=django.db.models.deletion.PROTECT, related_name='db_profit_account', to='accounting.account', verbose_name='Profit Account'),
        ),
        migrations.AlterField(
            model_name='productcategory',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workspace'),
        ),
        migrations.AlterField(
            model_name='productcategoryassignment',
            name='category',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='product_type_assignments', to='accounting.productcategory', verbose_name='Accounting Product Category'),
        ),
        migrations.AlterField(
            model_name='productcategoryassignment',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workspace'),
        ),
        migrations.AlterField(
            model_name='taxaccountassignment',
            name='activa_account',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='tax_account_assignments_as_activa', to='accounting.account', verbose_name='Activa Account'),
        ),
        migrations.AlterField(
            model_name='taxaccountassignment',
            name='passiva_account',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='tax_account_assignments_as_passiva', to='accounting.account', verbose_name='Passiva Account'),
        ),
        migrations.AlterField(
            model_name='taxaccountassignment',
            name='tax',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='account_assignments', to='core.tax', verbose_name='Tax'),
        ),
        migrations.AlterField(
            model_name='taxaccountassignment',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workspace'),
        ),
        migrations.AddConstraint(
            model_name='account',
            constraint=models.UniqueConstraint(condition=models.Q(('is_open_interest_account', True)), fields=('workspace',), name='accounting_one_open_interest_account', violation_error_message='There may only be one open intrests account in the system'),
        ),
        migrations.AddConstraint(
            model_name='booking',
            constraint=models.CheckConstraint(condition=models.Q(('booking_reference__isnull', True), ('credit_note_reference__isnull', True), _connector='OR'), name='accounting_booking_one_document'),
        ),
        migrations.AddConstraint(
            model_name='taxaccountassignment',
            constraint=models.UniqueConstraint(fields=('workspace', 'tax'), name='accounting_one_tax_assignment', violation_error_message='This tax rate already has its accounts.'),
        ),
    ]

# -*- coding: utf-8 -*-
"""Delete protection: deleting a row must not take with it, or rewrite, rows
that stand on their own -- documents, bookings, hours, stock history, the
assignments of master data and the data of a workspace.

This module is the complete list of the protected relations. The behaviour
over REST and in the admin is in ``contracts/tests/test_delete_protection_api.py``
and ``accounting/tests/test_delete_protection.py``.
"""
from __future__ import annotations

import pytest
from django.apps import apps
from django.contrib.auth.models import User
from django.db import models

from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel
from koalixcrm.shared.tests.tenant_objects import Tenant, exists, make_workspace

_PROTECTED = """
contract_object_management.CommercialDocumentPosition product_type unit variant
products.Product base_uom tax_class product_family
products.BomItem unit alternative_component
products.Price unit currency
core.Unit is_a_fraction_of
reporting.Agreement unit task resource costs type status
contract_object_management.CommercialDocument currency staff last_modified_by template_set contract derived_from_commercial_document
contract_object_management.Contract default_currency staff last_modified_by default_template_set
djangoUserExtension.UserExtension default_currency default_template_set user
reporting.Project default_currency project_manager last_modified_by default_template_set project_status
accounting.Booking staff last_modified_by booking_reference from_account to_account accounting_period
reporting.HumanResource user
reporting.Work human_resource task reporting_period
djangoUserExtension.TemplateSet invoice_template quotation_template despatch_advice_template
djangoUserExtension.TemplateSet payment_reminder_template sales_order_template purchase_order_template
djangoUserExtension.TemplateSet profit_loss_statement_template balance_sheet_statement_template
djangoUserExtension.TemplateSet monthly_project_summary_template work_report_template
accounting.AccountingPeriod template_set_balance_sheet template_profit_loss_statement
subscriptions.Subscription contract subscription_type
contract_object_management.CommercialDocumentAddressAssignment address
contract_object_management.CommercialDocumentPhoneAssignment phone_number
contract_object_management.CommercialDocumentEmailAssignment email
contract_object_management.ContractAddressAssignment address
contract_object_management.ContractPhoneAssignment phone_number
contract_object_management.ContractEmailAssignment email
stock.StockMovement handling_unit created_by uom cost_currency
stock.GoodsReceipt created_by
stock.OnHandRecord handling_unit uom
products.ProductAttributeString attribute_definition
products.ProductAttributeInt attribute_definition
products.ProductAttributeDecimal attribute_definition
products.ProductAttributeBool attribute_definition
products.ProductAttributeEnum attribute_definition
products.ProductAttributeReference attribute_definition
products.AttributeSetDefault attribute_definition
products.ProductClassification classification_node
products.ClassificationNode classification parent
products.AttributeSet classification_node product_family
reporting.Task status
reporting.ReportingPeriod status
reporting.Resource resource_manager resource_type
reporting.Estimation resource status
reporting.GenericProjectLink last_modified_by
reporting.GenericTaskLink last_modified_by
reporting.GenericProjectLink project_link_type
reporting.GenericTaskLink task_link_type
"""


def _relations() -> list[tuple[str, str]]:
    rows = [line.split() for line in _PROTECTED.strip().splitlines()]
    return [(label, field) for label, *fields in rows for field in fields]


def _workspace_scoped_models() -> list[str]:
    hybrid = {'products.AttributeDefinition', 'products.AttributeGroup'}
    scoped = {m._meta.label for m in apps.get_models() if issubclass(m, WorkspaceScopedModel)}
    return sorted(scoped | hybrid)


def _on_delete(label: str, field: str):
    return apps.get_model(label)._meta.get_field(field).remote_field.on_delete


def _unprotected(relations: list[tuple[str, str]]) -> list[str]:
    return [f'{label}.{field}: {_on_delete(label, field).__name__}'
            for label, field in relations if _on_delete(label, field) is not models.PROTECT]


def test_relations_are_protected():
    assert _unprotected(_relations()) == []


def test_workspace_cannot_take_its_data_with_it():
    assert _unprotected([(label, 'workspace') for label in _workspace_scoped_models()]) == []


def test_product_outlives_the_user_who_changed_it():
    field = apps.get_model('products.Product')._meta.get_field('last_modified_by')

    assert field.null
    assert field.remote_field.on_delete is models.SET_NULL, field.remote_field.on_delete.__name__


# ---------------------------------------------------------------------------
# behaviour
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('model', ['Location', 'Product', 'Party', 'Contract', 'Project', 'AttributeDefinition'])
def test_workspace_with_data_cannot_be_deleted(db, model):
    tenant = Tenant(make_workspace('Workspace A'), 'own')
    row = tenant[model]

    with pytest.raises(models.ProtectedError):
        tenant.workspace.delete()

    assert Workspace.objects.filter(pk=tenant.workspace.pk).exists()
    assert exists(row)


def test_empty_workspace_can_be_deleted(db):
    workspace = make_workspace('Empty')

    workspace.delete()

    assert not Workspace.objects.filter(name='Empty').exists()


@pytest.mark.parametrize('model', ['Contract', 'CommercialDocument', 'Project', 'HumanResource'])
def test_user_with_data_cannot_be_deleted(db, model):
    tenant = Tenant(make_workspace('Workspace A'), 'own')
    row = tenant[model]
    field = {'Contract': 'staff', 'CommercialDocument': 'staff', 'Project': 'project_manager',
             'HumanResource': 'user'}[model]
    user = getattr(row, field)
    user = getattr(user, 'user', user)  # HumanResource.user is the UserExtension

    with pytest.raises(models.ProtectedError):
        user.delete()

    assert User.objects.filter(pk=user.pk).exists()
    assert exists(row)

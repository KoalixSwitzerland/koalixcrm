# -*- coding: utf-8 -*-
"""Deleting a row that others depend on is refused: 409 over REST with the
names and counts of the blocking objects, and nothing is lost.

The list of protected relations is in ``shared/tests/test_delete_protection.py``.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

import pytest
from django.contrib.auth.models import User
from django.db import connection

from koalixcrm.contracts.models.commercial_document import (
    CommercialDocumentAddressAssignment,
    CommercialDocumentEmailAssignment,
    CommercialDocumentPhoneAssignment,
)
from koalixcrm.contracts.tests.factories.commercial_document_position_factory import (
    StandardCommercialDocumentPositionFactory,
)
from koalixcrm.core.const.party import ASSIGNMENT_PURPOSE_CHOICES
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.products.models.choices import ProductKind
from koalixcrm.products.tests.factories.bill_of_materials_factory import (
    StandardBillOfMaterialsFactory,
    StandardBomItemFactory,
)
from koalixcrm.products.tests.factories.product_type_factory import StandardProductTypeFactory
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    api_client,
    exists,
    make_member,
    make_workspace,
    route_for,
    stored,
)
from koalixcrm.stock.models.choices import GoodsReceiptStatus, ProductionOrderStatus
from koalixcrm.stock.tests.factories.production_order_factory import StandardProductionOrderFactory
from koalixcrm.stock.tests.factories.stock_movement_factory import StandardStockMovementFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('all_role_rights')]


@pytest.fixture
def own(db):
    return Tenant(make_workspace('Workspace A'), 'own')


@pytest.fixture
def zulu(db):
    """A second workspace; its marker must never show up in an answer to A."""
    return Tenant(make_workspace('Workspace Zulu'), 'zulu')


@pytest.fixture
def member(own):
    return api_client(make_member(own.workspace))


@pytest.fixture
def superuser(db):
    return api_client(User.objects.create_superuser('root', 'root@example.com', 'x'))


def _delete(client: Any, workspace: Any, row: Any, model: str | None = None) -> Any:
    return client.delete(route_for(model or type(row).__name__).url(workspace, row.pk))


def _assert_refused(response: Any, *names: str) -> None:
    """409 whose body names at least one of the blocking models."""
    assert response.status_code == 409, f'{response.status_code}: {response.content[:300]}'
    body = re.sub(r'[\s_\-]', '', response.content.decode().lower())
    assert any(name in body for name in names), body


def _values(data: Any) -> list[Any]:
    if isinstance(data, dict):
        return [v for value in data.values() for v in _values(value)]
    if isinstance(data, list):
        return [v for value in data for v in _values(value)]
    return [data]


# ---------------------------------------------------------------------------
# products
# ---------------------------------------------------------------------------

def test_delete_product_used_in_invoice_is_refused(own, member):
    product = own['Product']
    invoice = own['Invoice'].commercialdocument_ptr
    positions = [
        own.make(StandardCommercialDocumentPositionFactory, commercial_document=invoice,
                 product_type=product, position_number=number)
        for number in (1, 2, 3)
    ]

    response = _delete(member, own.workspace, product)

    _assert_refused(response, 'position')
    assert any(re.search(r'\b3\b', str(value)) for value in _values(json.loads(response.content))), \
        response.content
    assert exists(product) and all(exists(position) for position in positions)


def _product_in_stock(t: Tenant) -> tuple[Any, Any]:
    return t['Product'], t['StockMovement']


def _product_on_hand(t: Tenant) -> tuple[Any, Any]:
    return t['Product'], t['OnHandRecord']


def _product_in_production(t: Tenant) -> tuple[Any, Any]:
    product = t.make(StandardProductTypeFactory, product_type_identifier=f'MADE-{t.tag}',
                     kind=ProductKind.MANUFACTURED_GOOD, title='Made')
    bom = t.make(StandardBillOfMaterialsFactory, product=product)
    return product, t.make(StandardProductionOrderFactory, bill_of_materials=bom)


def _product_as_component(t: Tenant) -> tuple[Any, Any]:
    item = t['BomItem']
    return item.component_product, item


@pytest.mark.parametrize('setup, names', [
    (_product_in_stock, ('stockmovement', 'onhandrecord', 'stockbalance')),
    (_product_on_hand, ('onhandrecord',)),
    (_product_in_production, ('productionorder',)),
    (_product_as_component, ('bomitem', 'billofmaterial', 'bomline')),
], ids=['stock-movement', 'on-hand', 'production-order', 'bom-component'])
def test_delete_used_product_is_refused(own, member, setup, names):
    product, blocker = setup(own)

    response = _delete(member, own.workspace, product, 'Product')

    _assert_refused(response, *names)
    assert exists(product) and exists(blocker)


def test_unused_product_is_deleted_with_its_own_parts(own, member):
    product = own['Product']
    parts = [own[name] for name in (
        'ProductVariant', 'ProductPrice', 'ProductAttributeString', 'UnitOfMeasureConversion',
        'ProductTranslation', 'ProductMedia', 'ProductSupply', 'ProductClassification', 'ProductPassport',
    )]

    response = _delete(member, own.workspace, product, 'Product')

    assert response.status_code == 204, f'{response.status_code}: {response.content[:300]}'
    assert not exists(product)
    assert [part for part in parts if exists(part)] == []
    # A database with deferred constraints refuses the commit otherwise.
    connection.check_constraints()


def test_unused_product_is_deleted_with_its_bill_of_materials(own, member):
    product = own.make(StandardProductTypeFactory, product_type_identifier='UNUSED-BOM',
                       kind=ProductKind.MANUFACTURED_GOOD, title='Assembly')
    bom = own.make(StandardBillOfMaterialsFactory, product=product)
    component = own.make(StandardProductTypeFactory, product_type_identifier='UNUSED-COMP',
                         kind=ProductKind.RAW_MATERIAL, title='Component')
    item = own.make(StandardBomItemFactory, bill_of_materials=bom, component_product=component)

    response = _delete(member, own.workspace, product, 'Product')

    assert response.status_code == 204, f'{response.status_code}: {response.content[:300]}'
    assert not exists(bom) and not exists(item)
    assert exists(component)


# ---------------------------------------------------------------------------
# master data used by other rows
# ---------------------------------------------------------------------------

def _assignment(t: Tenant, model: Any, **kwargs: Any) -> Any:
    return t.create(model, document=t['CommercialDocument'], purpose=ASSIGNMENT_PURPOSE_CHOICES[0][0], **kwargs)


def _address(t: Tenant):
    return t['Address'], _assignment(t, CommercialDocumentAddressAssignment, address=t['Address'])


def _phone(t: Tenant):
    return t['PhoneNumber'], _assignment(t, CommercialDocumentPhoneAssignment, phone_number=t['PhoneNumber'])


def _email(t: Tenant):
    return t['PartyEmail'], _assignment(t, CommercialDocumentEmailAssignment, email=t['PartyEmail'])


def _predecessor(t: Tenant):
    quotation = t['Quotation']
    invoice = t['Invoice']
    invoice.derived_from_commercial_document = stored(quotation).commercialdocument_ptr
    invoice.save()
    return quotation, invoice


def _referenced(blocker: str, *path: str) -> Callable[[Tenant], tuple[Any, Any]]:
    def setup(t: Tenant) -> tuple[Any, Any]:
        row = t[blocker]
        target = stored(row)
        for attribute in path:
            target = getattr(target, attribute)
        return target, row
    return setup


def _family_of_product(t: Tenant):
    family, product = t['ProductFamily'], t['Product']
    product.product_family = family
    product.save()
    return family, product


def _family_of_attribute_set(t: Tenant):
    family, attribute_set = t['ProductFamily'], t['AttributeSet']
    type(attribute_set)._base_manager.filter(pk=attribute_set.pk).update(product_family=family)
    return family, attribute_set


def _handling_unit(t: Tenant):
    unit = t['HandlingUnit']
    movement = t.make(StandardStockMovementFactory, variant=t['ProductVariant'],
                      destination_location=t['Location'], handling_unit=unit)
    return unit, movement


_DOCUMENT = ('document', 'invoice', 'quotation', 'order', 'advice', 'reminder', 'creditnote')

#: id -> (REST model of the deleted row, setup, names of the blocking model)
_MASTER_DATA: dict[str, tuple[str, Callable, tuple[str, ...]]] = {
    'unit-of-position': ('Unit', _referenced('CommercialDocumentPosition', 'unit'), ('position',)),
    'unit-of-product': ('Unit', _referenced('Product', 'base_uom'), ('product',)),
    'tax': ('Tax', _referenced('Product', 'tax_class'), ('product',)),
    'currency': ('Currency', _referenced('CommercialDocument', 'currency'), _DOCUMENT + ('contract',)),
    'currency-of-price': ('Currency', _referenced('ProductPrice', 'currency'), ('price',)),
    'address': ('Address', _address, ('assignment',)),
    'phone': ('PhoneNumber', _phone, ('assignment',)),
    'email': ('PartyEmail', _email, ('assignment',)),
    'predecessor-document': ('Quotation', _predecessor, _DOCUMENT),
    'contract': ('Contract', _referenced('CommercialDocument', 'contract'), _DOCUMENT),
    'party-of-document': ('Party', _referenced('CommercialDocument', 'party'), _DOCUMENT + ('contract',)),
    'product-family-of-product': ('ProductFamily', _family_of_product, ('product',)),
    'product-family-of-attribute-set': ('ProductFamily', _family_of_attribute_set, ('attributeset',)),
    'attribute-definition': (
        'AttributeDefinition', _referenced('ProductAttributeString', 'attribute_definition'), ('attribute',)),
    'classification-node': (
        'ClassificationNode', _referenced('ProductClassification', 'classification_node'),
        ('classification',)),
    'classification': (
        'Classification', _referenced('ProductClassification', 'classification_node', 'classification'),
        ('classification',)),
    'handling-unit': ('HandlingUnit', _handling_unit, ('stockmovement', 'onhandrecord')),
    'task-status': ('TaskStatus', _referenced('Task', 'status'), ('task',)),
    'project-status': ('ProjectStatus', _referenced('Project', 'project_status'), ('project',)),
    'task-with-hours': ('Task', _referenced('Work', 'task'), ('work',)),
    'period-with-hours': ('ReportingPeriod', _referenced('Work', 'reporting_period'), ('work',)),
}


_GLOBAL = {'Unit', 'Tax', 'Currency', 'ClassificationNode', 'Classification', 'TaskStatus', 'ProjectStatus'}


@pytest.mark.parametrize('case', list(_MASTER_DATA))
def test_delete_master_data_used_elsewhere_is_refused(own, member, superuser, case):
    model, setup, names = _MASTER_DATA[case]
    target, blocker = setup(own)
    client = superuser if model in _GLOBAL else member

    response = _delete(client, own.workspace, target, model)

    _assert_refused(response, *names)
    assert exists(target) and exists(blocker)


def test_refusal_of_shared_data_shows_no_data_of_another_workspace(own, zulu, superuser):
    unit = zulu['CommercialDocumentPosition'].unit

    response = _delete(superuser, own.workspace, unit, 'Unit')

    _assert_refused(response, 'position', 'product')
    assert 'zulu' not in response.content.decode().lower(), response.content
    assert exists(unit)


def test_refusal_caused_by_another_workspace_shows_none_of_its_data(own, zulu, member):
    """A movement stored in B that still refers to a location of A."""
    location = own['Location']
    movement = zulu.make(StandardStockMovementFactory, variant=zulu['ProductVariant'],
                         destination_location=location)

    response = _delete(member, own.workspace, location, 'Location')

    _assert_refused(response, 'stockmovement')
    assert 'zulu' not in response.content.decode().lower(), response.content
    assert exists(location) and exists(movement)


# ---------------------------------------------------------------------------
# completed stock processes
# ---------------------------------------------------------------------------

_PROCESSES = {
    'GoodsReceipt': (GoodsReceiptStatus.COMPLETED, GoodsReceiptStatus.DRAFT),
    'ProductionOrder': (ProductionOrderStatus.COMPLETED, ProductionOrderStatus.DRAFT),
}


@pytest.mark.parametrize('model', sorted(_PROCESSES))
def test_completed_process_cannot_be_deleted(own, member, model):
    row = own[model]
    type(row)._base_manager.filter(pk=row.pk).update(status=_PROCESSES[model][0])

    response = _delete(member, own.workspace, row, model)

    assert response.status_code == 409, f'{response.status_code}: {response.content[:300]}'
    assert exists(row)


@pytest.mark.parametrize('model', sorted(_PROCESSES))
def test_draft_process_can_be_deleted(own, member, model):
    row = own[model]
    assert stored(row).status == _PROCESSES[model][1]

    assert _delete(member, own.workspace, row, model).status_code == 204
    assert not exists(row)


# ---------------------------------------------------------------------------
# users and workspaces: no REST route, the admin deletes them
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('model, field', [
    ('Project', 'project_manager'), ('HumanResource', 'user'), ('Contract', 'staff'),
    ('CommercialDocument', 'staff'),
])
def test_admin_cannot_delete_a_user_with_data(admin_client, own, model, field):
    row = own[model]
    user = getattr(row, field)
    user = getattr(user, 'user', user)  # HumanResource.user is the UserExtension

    admin_client.post(f'/admin/auth/user/{user.pk}/delete/', {'post': 'yes'})

    assert User.objects.filter(pk=user.pk).exists()
    assert exists(row)


@pytest.mark.parametrize('model', ['Location', 'Product', 'Party', 'Project', 'Contract'])
def test_admin_cannot_delete_a_workspace_with_data(admin_client, own, model):
    row = own[model]

    admin_client.post(f'/admin/core/workspace/{own.workspace.pk}/delete/', {'post': 'yes'})

    assert Workspace.objects.filter(pk=own.workspace.pk).exists()
    assert exists(row)

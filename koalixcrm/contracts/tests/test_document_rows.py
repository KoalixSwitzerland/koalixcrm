# -*- coding: utf-8 -*-
"""Rows of a document follow the rights on the document itself.

A warehouse worker changes despatch advices, reads quotations and contracts and
has nothing to do with invoices, but holds the model rights on positions.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.contracts.tests.factories.commercial_document_position_factory import (
    StandardCommercialDocumentPositionFactory,
)
from koalixcrm.core.models.access import Role
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    admin_client,
    api_client,
    make_workspace,
    role_user,
)

pytestmark = pytest.mark.django_db

KINDS = ('DespatchAdvice', 'Quotation', 'Invoice', 'CommercialDocument')


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Rows'), 'a')


@pytest.fixture
def positions(tenant):
    """One position per kind of document, ``CommercialDocument`` having none."""
    return {
        kind: tenant.make(StandardCommercialDocumentPositionFactory, commercial_document=tenant[kind],
                          product_type=tenant['Product'])
        for kind in KINDS
    }


@pytest.fixture
def warehouse(tenant):
    return role_user(tenant.workspace, Role.WAREHOUSE)


def _url(tenant, resource, pk=None):
    path = f'/koalixcrm_contracts/api/v1/{tenant.workspace.pk}/{resource}/'
    return path if pk is None else f'{path}{pk}/'


def _positions(tenant, pk=None):
    return _url(tenant, 'commercial-document-positions', pk)


def _ids(response):
    data = response.json()
    return {row['id'] for row in data.get('results', data) if 'id' in row}


def test_only_positions_of_readable_documents_are_listed_and_read(tenant, positions, warehouse):
    client = api_client(warehouse)

    response = client.get(_positions(tenant))

    assert response.status_code == 200, response.content
    assert _ids(response) == {positions['DespatchAdvice'].pk, positions['Quotation'].pk}
    assert client.get(_positions(tenant, positions['Quotation'].pk)).status_code == 200
    assert client.get(_positions(tenant, positions['Invoice'].pk)).status_code == 404
    assert client.get(_positions(tenant, positions['CommercialDocument'].pk)).status_code == 404


@pytest.mark.parametrize(('kind', 'status'), [('DespatchAdvice', 200), ('Quotation', 403), ('Invoice', 404)])
def test_a_position_is_changed_only_with_a_changeable_document(tenant, positions, warehouse, kind, status):
    response = api_client(warehouse).patch(
        _positions(tenant, positions[kind].pk), {'description': 'new'}, format='json')

    assert response.status_code == status, response.content


@pytest.mark.parametrize(('kind', 'status'), [('DespatchAdvice', 204), ('Quotation', 403), ('Invoice', 404)])
def test_a_position_is_deleted_only_with_a_changeable_document(tenant, positions, warehouse, kind, status):
    response = api_client(warehouse).delete(_positions(tenant, positions[kind].pk))

    assert response.status_code == status, response.content
    assert CommercialDocumentPosition._base_manager.filter(pk=positions[kind].pk).exists() == (status != 204)


@pytest.mark.parametrize('kind', ['Quotation', 'Invoice', 'CommercialDocument'])
def test_a_position_is_not_moved_to_a_document_that_cannot_be_changed(tenant, positions, warehouse, kind):
    position = positions['DespatchAdvice']

    response = api_client(warehouse).patch(
        _positions(tenant, position.pk), {'commercial_document': tenant[kind].pk}, format='json')

    assert response.status_code == 403, response.content
    position.refresh_from_db()
    assert position.commercial_document_id == tenant['DespatchAdvice'].pk


@pytest.mark.parametrize(('kind', 'status'), [('DespatchAdvice', 201), ('Quotation', 403), ('Invoice', 403)])
def test_a_position_is_added_only_to_a_changeable_document(tenant, positions, warehouse, kind, status):
    payload = {
        'commercial_document': tenant[kind].pk, 'position_number': 7, 'quantity': '1',
        'unit': StandardUnitFactory().pk, 'product_type': tenant['Product'].pk,
        'overwrite_product_price': False,
    }

    response = api_client(warehouse).post(_positions(tenant), payload, format='json')

    assert response.status_code == status, response.content


def test_pdfs_are_listed_only_for_readable_documents(tenant, warehouse):
    from koalixcrm.contracts.models.commercial_document_media import CommercialDocumentS3Media

    media = {
        kind: tenant.create(CommercialDocumentS3Media, commercial_document=tenant[kind],
                            s3_url=f's3://bucket/{kind}.pdf')
        for kind in ('Quotation', 'Invoice')
    }

    rest = api_client(warehouse).get(_url(tenant, 'commercial-document-media'))
    page = admin_client(warehouse).get(
        reverse('admin:contract_object_management_commercialdocuments3media_changelist'))

    assert _ids(rest) == {media['Quotation'].pk}
    assert [row.pk for row in page.context['cl'].result_list] == [media['Quotation'].pk]


def test_the_contract_page_lists_pdfs_of_readable_documents_only(tenant, warehouse, monkeypatch):
    from koalixcrm.contracts.admin import contract_admin
    from koalixcrm.contracts.models.commercial_document_media import CommercialDocumentS3Media

    for kind in ('Quotation', 'Invoice'):
        tenant.create(CommercialDocumentS3Media, commercial_document=tenant[kind], s3_url=f's3://bucket/{kind}.pdf')
    listed = []
    monkeypatch.setattr(contract_admin, 'download_link_html', lambda media: listed.append(media) or 'link')

    response = admin_client(warehouse).get(
        reverse('admin:contract_object_management_contract_change', args=[tenant['Contract'].pk]))

    assert response.status_code == 200
    assert [media.commercial_document_id for media in listed] == [tenant['Quotation'].pk]


def _inline_rights(response):
    return {
        formset.opts.model.__name__: (formset.has_add_permission, formset.has_change_permission)
        for formset in response.context['inline_admin_formsets']
    }


@pytest.mark.parametrize(('kind', 'changeable'), [('DespatchAdvice', True), ('Quotation', False)])
def test_the_inlines_of_a_document_ask_for_the_right_on_the_document(tenant, warehouse, kind, changeable):
    url = reverse(f'admin:contract_object_management_{kind.lower()}_change', args=[tenant[kind].pk])

    response = admin_client(warehouse).get(url)

    assert response.status_code == 200
    assert _inline_rights(response)['CommercialDocumentPosition'] == (changeable, changeable)


@pytest.mark.parametrize(('role', 'changeable'), [(Role.SALES, True), (Role.WAREHOUSE, False)])
def test_the_rows_of_a_contract_ask_for_the_right_on_the_contract(tenant, role, changeable):
    url = reverse('admin:contract_object_management_contract_change', args=[tenant['Contract'].pk])

    response = admin_client(role_user(tenant.workspace, role)).get(url)

    assert _inline_rights(response)['ContractAddressAssignment'] == (changeable, changeable)

# -*- coding: utf-8 -*-
"""Every position with a product names one variant of that product."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse

from koalixcrm.accounting import document_booking
from koalixcrm.accounting.tests.bookkeeping import Books
from koalixcrm.contracts.models.calculations import Calculations
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.contracts.models.contract import Contract
from koalixcrm.contracts.models.credit_note import CreditNote
from koalixcrm.contracts.models.despatch_advice import DespatchAdvice
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.contracts.models.payment_reminder import PaymentReminder
from koalixcrm.contracts.models.purchase_order import PurchaseOrder
from koalixcrm.contracts.models.quotation import Quotation
from koalixcrm.contracts.models.sales_order import SalesOrder
from koalixcrm.core.tests.factories.currency_factory import StandardCurrencyFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.products.models.product_price import ProductPrice
from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.shared.tests.admin_forms import add_inline_row, form_errors, inline_prefix, page_data
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, api_client, make_workspace

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]

SEVERAL = 'several variants'
FOREIGN = 'does not belong to the product'


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Variants'), 'v')


@pytest.fixture
def root(admin_user):
    return admin_user


@pytest.fixture
def api(root):
    return api_client(root)


def _variant(tenant, product, sku):
    return ProductVariant._base_manager.create(workspace=tenant.workspace, product=product, sku=sku)


def _product(tenant, tag, *skus):
    product = Tenant(tenant.workspace, tag)['Product']
    ProductVariant._base_manager.filter(product=product).delete()
    return product, [_variant(tenant, product, sku) for sku in skus]


@pytest.fixture
def single(tenant):
    product, (variant,) = _product(tenant, 'one', 'ONE')
    return product, variant


@pytest.fixture
def double(tenant):
    product, (small, large) = _product(tenant, 'two', 'SMALL', 'LARGE')
    return product, small, large


def _url(tenant, pk=None):
    path = f'/koalixcrm_contracts/api/v1/{tenant.workspace.pk}/commercial-document-positions/'
    return path if pk is None else f'{path}{pk}/'


def _payload(tenant, **values):
    return {'commercial_document': tenant['Quotation'].pk, 'position_number': 1, 'quantity': '1',
            'overwrite_product_price': True, 'position_price_per_unit': '10', **values}


def _stored(pk):
    return CommercialDocumentPosition._base_manager.get(pk=pk)


def _position(tenant, api, **values):
    response = api.post(_url(tenant), _payload(tenant, **values), format='json')
    assert response.status_code == 201, response.content
    return _stored(response.data['id'])


def _refused(response, text):
    assert response.status_code == 400, response.content
    assert list(response.data) == ['variant'], response.data
    assert text in str(response.data['variant']), response.data


def test_the_only_variant_is_set(tenant, api, single):
    product, variant = single

    assert _position(tenant, api, product_type=product.pk).variant_id == variant.pk


def test_a_variant_has_to_be_chosen_among_several(tenant, api, double):
    product, _small, large = double
    number = CommercialDocumentPosition._base_manager.count()

    _refused(api.post(_url(tenant), _payload(tenant, product_type=product.pk), format='json'), SEVERAL)

    assert CommercialDocumentPosition._base_manager.count() == number
    assert _position(tenant, api, product_type=product.pk, variant=large.pk).variant_id == large.pk


def test_a_variant_of_another_product_is_refused(tenant, api, single, double):
    product, variant = single

    _refused(api.post(_url(tenant), _payload(tenant, product_type=product.pk, variant=double[1].pk), format='json'),
             FOREIGN)


def test_a_variant_of_another_workspace_is_refused_at_the_variant(tenant, api, single):
    other = Tenant(make_workspace('Elsewhere'), 'x')
    foreign = _variant(other, other['Product'], 'FOREIGN')

    response = api.post(_url(tenant), _payload(tenant, product_type=single[0].pk, variant=foreign.pk), format='json')

    assert response.status_code == 400 and list(response.data) == ['variant'], response.content
    assert 'FOREIGN' not in str(response.data)


def test_a_foreign_product_is_answered_by_the_workspace_check_only(tenant, api):
    other = Tenant(make_workspace('Elsewhere'), 'x')
    _variant(other, other['Product'], 'X2')

    response = api.post(_url(tenant), _payload(tenant, product_type=other['Product'].pk), format='json')

    assert response.status_code == 400 and list(response.data) == ['product_type'], response.content


def test_a_position_without_product_has_no_variant(tenant, api, single):
    response = api.post(_url(tenant), _payload(tenant, variant=single[1].pk), format='json')

    _refused(response, 'without a product')
    assert _position(tenant, api).variant_id is None


def test_a_change_of_the_product_drops_the_stored_variant(tenant, api, single, double):
    product, small, large = double
    position = _position(tenant, api, product_type=single[0].pk)

    _refused(api.patch(_url(tenant, position.pk), {'product_type': product.pk}, format='json'), SEVERAL)
    _refused(api.put(_url(tenant, position.pk), _payload(tenant, product_type=product.pk, variant=single[1].pk),
                     format='json'), SEVERAL)
    assert _stored(position.pk).variant_id == single[1].pk
    response = api.patch(_url(tenant, position.pk), {'product_type': product.pk, 'variant': large.pk}, format='json')
    assert response.status_code == 200, response.content
    _refused(api.patch(_url(tenant, position.pk), {'variant': None}, format='json'), SEVERAL)
    assert api.patch(_url(tenant, position.pk), {'description': 'kept'}, format='json').status_code == 200
    assert _stored(position.pk).variant_id == large.pk

    response = api.patch(_url(tenant, position.pk), {'product_type': single[0].pk}, format='json')
    assert response.status_code == 200, response.content
    assert _stored(position.pk).variant_id == single[1].pk


def test_without_the_product_the_variant_goes(tenant, api, single):
    position = _position(tenant, api, product_type=single[0].pk)

    response = api.patch(_url(tenant, position.pk), {'product_type': None}, format='json')

    assert response.status_code == 200, response.content
    assert _stored(position.pk).variant_id is None


def test_a_used_variant_is_not_deleted(tenant, api, double):
    product, small, _large = double
    _position(tenant, api, product_type=product.pk, variant=small.pk)

    response = api.delete(
        f'/koalixcrm_products/api/v1/{tenant.workspace.pk}/product-variants/{small.pk}/')

    assert response.status_code == 409, response.content
    assert ProductVariant._base_manager.filter(pk=small.pk).exists()


DOCUMENTS = (Quotation, SalesOrder, Invoice, CreditNote, DespatchAdvice, PaymentReminder, PurchaseOrder)


@pytest.mark.parametrize('document_class', DOCUMENTS, ids=lambda cls: cls.__name__)
def test_derived_documents_keep_the_variant(tenant, double, document_class, monkeypatch):
    # Which template the new document gets is not the subject here.
    monkeypatch.setattr(Contract, 'get_template_set', lambda contract, document: None)
    product, _small, large = double
    source = tenant['Quotation']
    CommercialDocumentPosition._base_manager.filter(commercial_document=source.pk).delete()
    tenant.create(CommercialDocumentPosition, commercial_document_id=source.pk, position_number=1, quantity=1,
                  product_type=product, variant=large, overwrite_product_price=True, position_price_per_unit=1)
    cycle = tenant['CustomerBillingCycle']
    type(source.party)._base_manager.filter(pk=source.party_id).update(default_billing_cycle=cycle)
    source = Quotation._base_manager.get(pk=source.pk)

    derived = document_class()
    derived.contract = source.contract
    derived.create_from_reference(source)

    copies = CommercialDocumentPosition._base_manager.filter(commercial_document=derived.pk)
    assert [copy.variant_id for copy in copies] == [large.pk]


def test_the_variant_of_a_booked_document_stays(root, api):
    books = Books()
    category, tax = books.category(3000), books.tax('0.00', None)
    product = books.product(category, tax)
    first = product.variants.get()
    second = _variant(books.tenant, product, 'SECOND')
    invoice = books.invoice([(product, '1', '100')])
    position = CommercialDocumentPosition._base_manager.get(commercial_document=invoice.pk)
    CommercialDocumentPosition._base_manager.filter(pk=position.pk).update(variant=first)
    document_booking.book_invoice(invoice, root)

    response = api.patch(_url(books.tenant, position.pk), {'variant': second.pk}, format='json')

    assert response.status_code == 409, response.content
    assert _stored(position.pk).variant_id == first.pk


def test_the_calculation_prices_the_variant_of_the_position(tenant, double):
    product, small, large = double
    unit, currency = StandardUnitFactory(), StandardCurrencyFactory()
    for variant, price in ((small, '2'), (large, '5')):
        tenant.create(ProductPrice, variant=variant, price=Decimal(price), unit=unit, currency=currency)
    document = tenant['Quotation']
    CommercialDocumentPosition._base_manager.filter(commercial_document=document.pk).delete()
    position = tenant.create(
        CommercialDocumentPosition, commercial_document_id=document.pk, position_number=1, quantity=1,
        product_type=product, variant=large, unit=unit, overwrite_product_price=False)
    type(document)._base_manager.filter(pk=document.pk).update(currency=currency)
    document = type(document)._base_manager.get(pk=document.pk)

    Calculations.calculate_document_price(document, date.today())
    assert _stored(position.pk).position_price_per_unit == Decimal('5.00')

    # No price of the other variant stands in.
    ProductPrice._base_manager.filter(variant=large).delete()
    with pytest.raises(product.NoPriceFound) as refusal:
        Calculations.calculate_document_price(document, date.today() + timedelta(days=1))
    assert 'LARGE' in str(refusal.value)

    CommercialDocumentPosition._base_manager.filter(pk=position.pk).update(variant=None)
    with pytest.raises(CommercialDocumentPosition.NoPriceFound) as refusal:
        Calculations.calculate_document_price(document, date.today())
    assert SEVERAL in str(refusal.value)


# --- Django admin -------------------------------------------------------------------------------------------------

@pytest.fixture
def admin(tenant, root):
    client = admin_client(root)
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()
    return client


def _page(tenant):
    return reverse('admin:contract_object_management_quotation_change', args=[tenant['Quotation'].pk])


def _add(tenant, admin, **values):
    CommercialDocumentPosition._base_manager.filter(commercial_document=tenant['Quotation'].pk).delete()
    values = {'position_number': 1, 'quantity': '1', 'overwrite_product_price': 'on',
              'position_price_per_unit': '10', **values}
    response = add_inline_row(admin, _page(tenant), CommercialDocumentPosition, **values)
    rows = list(CommercialDocumentPosition._base_manager.filter(commercial_document=tenant['Quotation'].pk))
    return response, rows


def _variant_errors(response):
    for inline in response.context['inline_admin_formsets']:
        if inline.formset.model is CommercialDocumentPosition:
            return [str(error) for form in inline.formset.forms for error in form.errors.get('variant', [])]
    return []


def test_admin_sets_the_only_variant(tenant, admin, single):
    response, rows = _add(tenant, admin, product_type=single[0].pk)

    assert response.status_code == 302, form_errors(response)
    assert [row.variant_id for row in rows] == [single[1].pk]


@pytest.mark.parametrize(('values', 'text'), [
    (lambda single, double: {'product_type': double[0].pk}, SEVERAL),
    (lambda single, double: {'product_type': single[0].pk, 'variant': double[1].pk}, FOREIGN),
    (lambda single, double: {'variant': double[1].pk}, 'without a product'),
], ids=['none-chosen', 'other-product', 'no-product'])
def test_admin_refuses_at_the_variant(tenant, admin, single, double, values, text):
    response, rows = _add(tenant, admin, **values(single, double))

    assert response.status_code == 200 and not rows
    assert any(text in error for error in _variant_errors(response)), form_errors(response)


def test_admin_change_of_the_product_drops_the_stored_variant(tenant, admin, single, double):
    _response, (row,) = _add(tenant, admin, product_type=single[0].pk)
    prefix, _rows = inline_prefix(admin, _page(tenant), CommercialDocumentPosition)

    # The form still sends the variant of the former product.
    data = page_data(admin, _page(tenant))
    data[f'{prefix}-0-product_type'] = double[0].pk
    response = admin.post(_page(tenant), data)
    assert any(SEVERAL in error for error in _variant_errors(response)), form_errors(response)

    data = page_data(admin, _page(tenant))
    data[f'{prefix}-0-product_type'] = ''
    response = admin.post(_page(tenant), data)
    assert response.status_code == 302, form_errors(response)
    assert _stored(row.pk).variant_id is None


def test_admin_offers_only_products_and_variants_of_the_workspace(tenant, admin, single):
    other = Tenant(make_workspace('Elsewhere'), 'x')
    type(other['Product'])._base_manager.filter(pk=other['Product'].pk).update(title='FOREIGN-PRODUCT')
    _variant(other, other['Product'], 'FOREIGN-SKU')

    response = admin.get(_page(tenant))

    assert b'ONE' in response.content and b'FOREIGN-SKU' not in response.content
    assert b'FOREIGN-PRODUCT' not in response.content

"""Positions and paragraphs of a document get its workspace (#490), and a new
document can be made from another one in the cases that used to fail."""
from __future__ import annotations

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from koalixcrm.contacts.models.party import Party
from koalixcrm.contracts.models.commercial_document import (
    CommercialDocument,
    TextParagraphInCommercialDocument,
)
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.contracts.models.credit_note import CreditNote
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.contracts.models.payment_reminder import PaymentReminder
from koalixcrm.djangoUserExtension.models import TextParagraphInDocumentTemplate
from koalixcrm.djangoUserExtension.models.document_template import DocumentTemplate
from koalixcrm.shared.tests.admin_forms import add_inline_row, form_errors, inline_prefix, page_data
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Documents'), 'd')


@pytest.fixture
def client(admin_user, tenant):
    client = admin_client(admin_user)
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()
    return client


@pytest.fixture
def quotation(tenant):
    """A quotation with a position, in a contract whose templates have a paragraph."""
    quotation = tenant['Quotation']
    tenant['CommercialDocumentPosition']
    template_set = tenant['TemplateSet']
    for name in ('quotation', 'invoice', 'payment_reminder'):
        setattr(template_set, f'{name}_template_id', tenant[_TEMPLATES[name]].pk)
    template_set.save()
    tenant.create(TextParagraphInDocumentTemplate, document_template=DocumentTemplate._base_manager.get(
        pk=tenant['InvoiceTemplate'].pk), purpose='BS', text_paragraph='Dear customer')
    return quotation


_TEMPLATES = {'quotation': 'QuotationTemplate', 'invoice': 'InvoiceTemplate',
              'payment_reminder': 'PaymentReminderTemplate'}


def _action(client, document, action):
    name = type(document).__name__.lower()
    return client.post(reverse(f'admin:contract_object_management_{name}_changelist'),
                       {'action': action, '_selected_action': [document.pk]}, follow=True)


def _messages(response):
    return ' '.join(str(message) for message in get_messages(response.wsgi_request))


def test_position_added_in_the_inline_gets_the_workspace(client, tenant, quotation):
    url = reverse('admin:contract_object_management_quotation_change', args=[quotation.pk])

    response = add_inline_row(
        client, url, CommercialDocumentPosition, position_number=20, quantity='1', unit=tenant_unit(tenant),
        overwrite_product_price='on', position_price_per_unit='10', description='new one')

    assert response.status_code == 302, form_errors(response)
    position = CommercialDocumentPosition._base_manager.get(description='new one')
    assert position.workspace_id == tenant.workspace.pk


def tenant_unit(tenant):
    from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory

    return StandardUnitFactory().pk


def test_invoice_from_quotation_copies_positions_and_paragraphs(client, tenant, quotation):
    _set_billing_cycle(tenant)

    response = _action(client, quotation, 'create_invoice')

    assert response.status_code == 200, response.content[:300]
    invoice = Invoice._base_manager.get(derived_from_commercial_document_id=quotation.pk)
    for model in (CommercialDocumentPosition, TextParagraphInCommercialDocument):
        rows = model._base_manager.filter(commercial_document_id=invoice.pk)
        assert [row.workspace_id for row in rows] == [tenant.workspace.pk], model.__name__


@pytest.mark.parametrize(('action', 'source_model', 'model'), [
    ('create_invoice', 'Contract', Invoice),
    ('create_payment_reminder', 'Invoice', PaymentReminder),
])
def test_a_party_without_billing_cycle_is_reported(client, tenant, quotation, action, source_model, model):
    source = tenant[source_model]
    Party._base_manager.filter(pk__in=[quotation.party_id, getattr(source, 'party_id', None)]).update(
        default_billing_cycle=None)
    Party._base_manager.filter(pk=tenant['Party'].pk).update(default_billing_cycle=None)
    existing = model._base_manager.count()

    response = _action(client, source, action)

    assert response.status_code == 200
    assert 'billing cycle' in _messages(response)
    assert model._base_manager.count() == existing


def test_payment_reminder_from_invoice(client, tenant, quotation):
    invoice = tenant['Invoice']
    _set_billing_cycle(tenant)

    response = _action(client, invoice, 'create_payment_reminder')

    assert response.status_code == 200
    assert PaymentReminder._base_manager.filter(derived_from_commercial_document_id=invoice.pk).count() == 1, \
        _messages(response)


def test_credit_note_from_invoice(client, tenant, quotation):
    invoice = tenant['Invoice']
    count = CommercialDocument._base_manager.count()

    response = _action(client, invoice, 'create_credit_note_from_invoice')

    assert response.status_code == 200
    credit_note = CreditNote._base_manager.get()
    assert credit_note.corrects_invoice_id == invoice.pk
    assert credit_note.template_set_id is None
    assert CommercialDocument._base_manager.count() == count + 1


def _set_billing_cycle(tenant):
    Party._base_manager.filter(pk=tenant['Party'].pk).update(
        default_billing_cycle=tenant['CustomerBillingCycle'])


def test_position_added_with_a_new_document_gets_the_workspace(client, tenant, quotation):
    """#490 as reported: the parent does not exist yet when the form is sent."""
    url = reverse('admin:contract_object_management_quotation_add')
    prefix, _ = inline_prefix(client, url, CommercialDocumentPosition)
    data = page_data(client, url)
    data.update({'contract': quotation.contract_id, 'party': quotation.party_id, 'currency': quotation.currency_id,
                 'valid_until': '2030-01-01', 'status': 'I', f'{prefix}-TOTAL_FORMS': 1})
    data.update({f'{prefix}-0-{name}': value for name, value in {
        'position_number': 10, 'quantity': '1', 'unit': tenant_unit(tenant), 'overwrite_product_price': 'on',
        'position_price_per_unit': '10', 'description': 'first'}.items()})

    response = client.post(url, data)

    assert response.status_code == 302, form_errors(response)
    position = CommercialDocumentPosition._base_manager.get(description='first')
    assert position.workspace_id == tenant.workspace.pk

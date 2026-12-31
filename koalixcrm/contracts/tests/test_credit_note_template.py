"""A new credit note gets the credit note template of the contract's template set."""
from __future__ import annotations

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from koalixcrm.contracts.models.commercial_document import TextParagraphInCommercialDocument
from koalixcrm.contracts.models.credit_note import CreditNote
from koalixcrm.core.models.pdf_export_process import PDFExportProcess
from koalixcrm.djangoUserExtension.models import CreditNoteTemplate, TextParagraphInDocumentTemplate
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Credit'), 'credit')


def _template(tenant, title='credit'):
    return tenant.create(CreditNoteTemplate, title=title, xsl_file='x.xsl', fop_config_file='x.xml', logo='x.jpg')


def _client(user, tenant):
    client = admin_client(user)
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()
    return client


def _new_credit_note(source):
    credit_note = CreditNote()
    credit_note.create_from_reference(source)
    return credit_note


@pytest.mark.parametrize('source', ['Contract', 'Invoice'])
def test_a_new_credit_note_gets_the_template_and_its_paragraphs(tenant, source):
    template = _template(tenant)
    TextParagraphInDocumentTemplate.objects.create(
        workspace=tenant.workspace, document_template=template.documenttemplate_ptr, purpose='BS',
        text_paragraph='thank you')
    contract = tenant['Contract']
    contract.default_template_set.credit_note_template = template
    contract.default_template_set.save()
    original = tenant[source]

    credit_note = _new_credit_note(original)

    assert credit_note.template_set.pk == template.pk
    assert [p.text_paragraph for p in TextParagraphInCommercialDocument._base_manager.filter(
        commercial_document=credit_note.pk)] == ['thank you']


@pytest.mark.parametrize('with_set', [True, False])
def test_without_a_template_the_credit_note_has_none_and_is_not_printed(admin_user, tenant, with_set):
    contract = tenant['Contract']
    if not with_set:
        contract.default_template_set = None
        contract.save()
    credit_note = _new_credit_note(contract)
    client = _client(admin_user, tenant)

    response = client.post(reverse('admin:contract_object_management_creditnote_changelist'), {
        'action': 'create_pdf_async', '_selected_action': [credit_note.pk]}, follow=True)

    assert credit_note.template_set is None
    assert 'Template-set missing' in ' '.join(str(m) for m in get_messages(response.wsgi_request))
    assert not PDFExportProcess._base_manager.exists()


def test_the_template_set_offers_the_templates_of_its_workspace(admin_user, tenant):
    own = _template(tenant)
    _template(Tenant(make_workspace('Other'), 'other'), 'other')
    client = _client(admin_user, tenant)

    page = client.get(reverse('admin:djangoUserExtension_templateset_add'))

    field = page.context['adminform'].form.fields['credit_note_template']
    assert list(field.queryset) == [own]

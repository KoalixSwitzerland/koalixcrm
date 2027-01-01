"""The subscription actions of the contract and of the subscription list."""
from __future__ import annotations

import pytest
from django.urls import reverse

from koalixcrm.contacts.models.party import Party
from koalixcrm.contracts.models.contract import Contract
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace
from koalixcrm.subscriptions.models.subscription import Subscription

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Subscriptions'), 's')


@pytest.fixture
def client(admin_user, tenant):
    client = admin_client(admin_user)
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()
    return client


def test_create_subscription_from_contract(client, tenant):
    contract = tenant['Contract']

    response = client.post(reverse('admin:contract_object_management_contract_changelist'),
                           {'action': 'create_subscription', '_selected_action': [contract.pk]}, follow=True)

    assert response.status_code == 200
    assert Subscription.objects.get().contract_id == contract.pk


def test_create_invoice_from_subscription(client, tenant):
    subscription = tenant['Subscription']
    Party._base_manager.filter(pk=tenant['Party'].pk).update(
        default_billing_cycle=tenant['CustomerBillingCycle'])
    template_set = tenant['TemplateSet']
    template_set.invoice_template_id = tenant['InvoiceTemplate'].pk
    template_set.save()

    response = client.post(reverse('admin:subscriptions_subscription_changelist'),
                           {'action': 'create_invoice', '_selected_action': [subscription.pk]}, follow=True)

    assert response.status_code == 200
    invoice = Invoice._base_manager.get()
    assert (invoice.contract_id, invoice.workspace_id) == (subscription.contract_id, tenant.workspace.pk)

    others = Tenant(tenant.workspace, 'second')['Subscription']
    Party._base_manager.update(default_billing_cycle=tenant['CustomerBillingCycle'])
    for contract_id in (subscription.contract_id, others.contract_id):
        Contract._base_manager.filter(pk=contract_id).update(default_template_set=template_set)
    Invoice._base_manager.all().delete()

    client.post(reverse('admin:subscriptions_subscription_changelist'),
                {'action': 'create_invoice', '_selected_action': [subscription.pk, others.pk]}, follow=True)

    assert sorted(Invoice._base_manager.values_list('contract_id', flat=True)) == sorted(
        [subscription.contract_id, others.contract_id])

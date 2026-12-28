"""Sales orders have the nested representation of the other documents."""
from __future__ import annotations

import pytest

from koalixcrm.shared.tests.tenant_objects import Tenant, api_client, make_workspace, route_for

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.mark.parametrize('model', ['Invoice', 'Quotation', 'PurchaseOrder', 'SalesOrder', 'DespatchAdvice',
                                   'PaymentReminder', 'CreditNote'])
def test_nested(admin_user, model):
    tenant = Tenant(make_workspace('Nested'), 'n')
    document = tenant[model]

    response = api_client(admin_user).get(route_for(model).url(tenant.workspace, document.pk) + 'nested/')

    assert response.status_code == 200, response.content[:300]
    assert response.json()['type'] == model

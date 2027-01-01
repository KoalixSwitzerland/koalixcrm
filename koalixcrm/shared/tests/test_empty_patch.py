"""An empty ``PATCH`` changes nothing and is answered on every writable detail route.

The test walks the URL configuration, so a view set added later is covered
without anybody listing it.
"""
from __future__ import annotations

import pytest

from koalixcrm.accounting.models import ProductCategory
from koalixcrm.accounting.tests.factories.booking_factory import StandardBookingFactory
from koalixcrm.contacts.models.party_role import PartyRole
from koalixcrm.products.tests.factories.classification_factory import (
    StandardClassificationFactory,
    StandardClassificationNodeFactory,
)
from koalixcrm.reporting.tests.factories.project_link_type_factory import RelatedToProjectLinkTypeFactory
from koalixcrm.reporting.tests.factories.task_link_type_factory import RelatedToTaskLinkTypeFactory
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    api_client,
    has_builder,
    make_workspace,
    workspace_routes,
)
from koalixcrm.stock.models.movement_reason_code import MovementReasonCode

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


def test_empty_patch(admin_user):
    tenant = Tenant(make_workspace('patch'), 'patch')
    client = api_client(admin_user)
    booking = StandardBookingFactory()
    ProductCategory.objects.create(title='patch', profit_account=booking.from_account, loss_account=booking.to_account)
    # Rows of the shared tables, and the role a product supply requires.
    for factory in (StandardClassificationFactory, StandardClassificationNodeFactory,
                    RelatedToProjectLinkTypeFactory, RelatedToTaskLinkTypeFactory):
        factory()
    MovementReasonCode.objects.create(code='patch', label_de='Grund', label_en='Reason')
    tenant.create(PartyRole, party=tenant['Party'], role_type='supplier', valid_from='2020-01-01')
    routes = [r for r in workspace_routes(detail=True) if 'patch' in dict(r.actions)]
    assert routes
    failed = []
    for route in routes:
        name = route.model.__name__
        row = tenant[name] if has_builder(name) else route.model._base_manager.first()
        if row is None:
            failed.append(f'{name}: no row')
            continue
        response = client.patch(route.url(tenant.workspace, row.pk), {}, format='json')
        # 405: stock movements and balances are not changed by hand.
        if response.status_code not in (200, 405):
            failed.append(f'{route.app}/{route.resource}: {response.status_code} {response.content[:100]}')
    assert not failed, '\n'.join(failed)

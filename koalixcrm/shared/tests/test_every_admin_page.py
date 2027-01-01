"""List, add and change page of every registered admin class open, and every
action an admin class names exists.

The tests walk ``admin.site``, so a model registered later is covered without
anybody listing it.
"""
from __future__ import annotations

import pytest
from django.contrib import admin
from django.test import RequestFactory
from django.urls import reverse

from koalixcrm.accounting.models import ProductCategory, ProductCategoryAssignment, TaxAccountAssignment
from koalixcrm.accounting.tests.factories.booking_factory import StandardBookingFactory
from koalixcrm.core.models.oidc_tenant import OidcTenant
from koalixcrm.core.models.service_account_grant import ServiceAccountGrant
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.reporting.tests.factories.agreement_status_factory import AgreedAgreementStatusFactory
from koalixcrm.reporting.tests.factories.agreement_type_factory import StandardAgreementTypeFactory
from koalixcrm.reporting.tests.factories.estimation_status_factory import StartedEstimationStatusFactory
from koalixcrm.reporting.tests.factories.project_link_type_factory import RelatedToProjectLinkTypeFactory
from koalixcrm.reporting.tests.factories.task_link_type_factory import RelatedToTaskLinkTypeFactory
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    admin_client,
    has_builder,
    make_member,
    make_workspace,
)
from koalixcrm.stock.models.movement_reason_code import MovementReasonCode

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


def _registered() -> list:
    return sorted(admin.site._registry.items(), key=lambda item: item[0]._meta.label)


def test_every_named_action_exists(admin_user):
    request = RequestFactory().get('/admin/')
    request.user = admin_user
    missing = [
        f'{type(model_admin).__name__}.actions: {name}'
        for _, model_admin in _registered()
        for name in model_admin.actions or []
        if model_admin.get_action(name) is None
    ]
    assert not missing, '\n'.join(missing)


def _rows_without_workspace(tenant: Tenant) -> None:
    """One row of each registered model that ``Tenant`` cannot build."""
    booking = StandardBookingFactory()
    category = ProductCategory.objects.create(
        title='pages', profit_account=booking.from_account, loss_account=booking.to_account)
    ProductCategoryAssignment.objects.create(product_type=tenant['Product'], category=category)
    TaxAccountAssignment.objects.create(tax=StandardTaxFactory(), activa_account=booking.to_account)
    make_member(tenant.workspace, username='pages-member')
    OidcTenant.objects.create(alias='pages', issuer='https://idp.example.com/pages')
    ServiceAccountGrant.objects.create(user=tenant.user('service'))
    MovementReasonCode.objects.create(code='pages', label_de='Grund', label_en='Reason')
    for factory in (AgreedAgreementStatusFactory, StandardAgreementTypeFactory, StartedEstimationStatusFactory,
                    RelatedToProjectLinkTypeFactory, RelatedToTaskLinkTypeFactory):
        factory()


def test_every_admin_page_opens(admin_user, settings):
    # The PDF export list signs a download link; the SQLite test settings name no bucket.
    settings.S3_MEDIA_BUCKET = 'test-bucket'
    tenant = Tenant(make_workspace('pages'), 'pages')
    client = admin_client(admin_user)
    client.raise_request_exception = False
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()
    _rows_without_workspace(tenant)

    rows = {model: tenant[model.__name__] for model, _ in _registered() if has_builder(model.__name__)}
    failed = []
    for model, _ in _registered():
        name = f'admin:{model._meta.app_label}_{model._meta.model_name}'
        urls = [reverse(f'{name}_changelist'), reverse(f'{name}_add')]
        row = rows.get(model) or model._base_manager.first()
        if row is not None:
            urls.append(reverse(f'{name}_change', args=[row.pk]))
        else:
            failed.append(f'{model._meta.label}: no row to open')
        for url in urls:
            response = client.get(url, follow=True)
            # 403: nothing is added to calculated models.
            if response.status_code not in (200, 403):
                failed.append(f'{url}: {response.status_code} {response.context and response.context.get("exception")}')
    assert not failed, '\n'.join(failed)

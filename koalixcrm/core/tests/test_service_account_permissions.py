# -*- coding: utf-8 -*-
"""Every call of our own services works for the service account, others do not."""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock

import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from koalixcrm.accounting.models.accounting_period import AccountingPeriod
from koalixcrm.core.models.service_account_grant import ServiceAccountGrant
from koalixcrm.shared.tests.tenant_objects import Tenant, make_workspace

pytestmark = pytest.mark.django_db

API = '/koalixcrm_{app}/api/v1/{workspace}/{path}'


@pytest.fixture
def tenant():
    return Tenant(make_workspace('A'), 'a')


def _accounting_period(tenant):
    return AccountingPeriod.objects.create(
        workspace=tenant.workspace, title='2026', begin=datetime.date(2026, 1, 1), end=datetime.date(2026, 12, 31))


@pytest.fixture
def client():
    user = User.objects.create_user(username='worker')
    ServiceAccountGrant.objects.create(user=user)
    client = APIClient()
    client.force_authenticate(user=user)
    client.raise_request_exception = False
    return client


@pytest.mark.parametrize('app, resource, model, suffix', [
    ('core', 'pdf-export-processes', 'PDFExportProcess', ''),
    ('core', 'document-templates', 'DocumentTemplate', ''),
    ('core', 'user-extensions', 'UserExtension', ''),
    ('contracts', 'invoices', 'Invoice', 'nested/'),
    ('contracts', 'quotations', 'Quotation', 'nested/'),
    ('contracts', 'sales-orders', 'SalesOrder', ''),
    ('contracts', 'despatch-advices', 'DespatchAdvice', 'nested/'),
    ('contracts', 'credit-notes', 'CreditNote', 'nested/'),
    ('contracts', 'payment-reminders', 'PaymentReminder', 'nested/'),
    ('contracts', 'purchase-orders', 'PurchaseOrder', 'nested/'),
    ('accounting', 'accounting-periods', 'AccountingPeriod', 'report-data/'),
    ('reporting', 'projects', 'Project', 'report-data/'),
    ('reporting', 'reporting-periods', 'ReportingPeriod', 'report-data/'),
    ('reporting', 'human-resources', 'HumanResource', 'work-report-data/'),
])
def test_read(client, tenant, monkeypatch, app, resource, model, suffix):
    # Report data uploads charts and signs download links.
    storage = MagicMock()
    storage.generate_presigned_url.return_value = 'https://storage.example/file'
    monkeypatch.setattr('boto3.client', lambda *args, **kwargs: storage)
    row = _accounting_period(tenant) if model == 'AccountingPeriod' else tenant[model]
    path = f'{resource}/{row.pk}/{suffix}'

    response = client.get(API.format(app=app, workspace=tenant.workspace.pk, path=path))

    assert response.status_code == 200, response.content[:500]


def test_writes(client, tenant):
    pdf = API.format(app='core', workspace=tenant.workspace.pk, path=f'pdf-export-processes/{tenant["PDFExportProcess"].pk}/')
    media = API.format(app='contracts', workspace=tenant.workspace.pk, path='commercial-document-media/')

    assert client.patch(pdf, {'status': 'processing'}, format='json').status_code == 200
    # Allowed, and refused only for what is missing in the empty body.
    assert client.post(media, {}, format='json').status_code == 400


@pytest.mark.parametrize('method, app, path', [
    ('get', 'contracts', 'contracts/'),
    ('post', 'contracts', 'invoices/'),
    ('get', 'contacts', 'parties/'),
    ('get', 'products', 'products/'),
    ('post', 'reporting', 'projects/'),
])
def test_other_calls_are_refused(client, tenant, method, app, path):
    response = getattr(client, method)(API.format(app=app, workspace=tenant.workspace.pk, path=path))

    assert response.status_code == 403

# -*- coding: utf-8 -*-
"""The browsable API offers no rows to pick from."""
from __future__ import annotations

import re

import pytest

from koalixcrm.core.models.access import Role
from koalixcrm.shared.tests.tenant_objects import Tenant, api_client, make_workspace, role_user

pytestmark = pytest.mark.django_db


def _select_boxes(page: str) -> set[str]:
    """The names of the select boxes, without the content type of the raw data form."""
    return set(re.findall(r'<select[^>]*name="([^"]+)"', page)) - {'_content_type'}


def test_a_form_does_not_list_documents_the_user_may_not_read():
    workspace = make_workspace('A')
    order = Tenant(workspace, 'a')['PurchaseOrder']
    client = api_client(role_user(workspace, Role.SALES))
    url = f'/koalixcrm_contracts/api/v1/{workspace.pk}/commercial-document-media/'

    response = client.get(url, HTTP_ACCEPT='text/html')

    page = response.content.decode()
    assert response.status_code == 200
    assert f'<option value="{order.pk}"' not in page
    assert _select_boxes(page) == set()
    # The raw data form stays.
    assert 'name="_content"' in page


@pytest.mark.parametrize('route', ['invoices', 'quotations', 'contracts'])
def test_no_list_offers_a_select_box(route):
    workspace = make_workspace('A')
    Tenant(workspace, 'a')['Invoice']
    client = api_client(role_user(workspace, Role.ADMIN))

    response = client.get(f'/koalixcrm_contracts/api/v1/{workspace.pk}/{route}/', HTTP_ACCEPT='text/html')

    assert response.status_code == 200
    assert _select_boxes(response.content.decode()) == set()

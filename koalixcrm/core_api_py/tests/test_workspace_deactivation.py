"""A superuser can deactivate a workspace in the admin, as the upgrade guide asks."""
from __future__ import annotations

import pytest
from django.urls import reverse

from koalixcrm.shared.tests.admin_forms import form_errors, page_data
from koalixcrm.shared.tests.tenant_objects import admin_client, make_workspace

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


def test_workspace_form_deactivates(admin_user):
    workspace = make_workspace('Old')
    client = admin_client(admin_user)
    url = reverse('admin:core_workspace_change', args=[workspace.pk])
    data = page_data(client, url)
    assert data.pop('is_active', None) == 'on'

    response = client.post(url, data)

    assert response.status_code == 302, form_errors(response)
    workspace.refresh_from_db()
    assert not workspace.is_active

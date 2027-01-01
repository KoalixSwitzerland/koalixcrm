"""A callback from an outdated login attempt leads back to the login."""
from __future__ import annotations

from unittest import mock

import pytest
from authlib.integrations.base_client.errors import MismatchingStateError
from django.urls import reverse

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def stale_oauth():
    """An ``oidc`` client that does not know the state of the callback."""
    oauth = mock.MagicMock()
    oauth.oidc.authorize_access_token.side_effect = MismatchingStateError()
    with mock.patch('koalixcrm.auth.oidc_views.oauth', oauth):
        yield oauth


CALLBACK = ('oauth-callback', {'provider': 'oidc'})


def _call_back(client):
    return client.get(reverse(CALLBACK[0], kwargs=CALLBACK[1]), {'state': 'old', 'code': 'x'})


def test_outdated_callback_goes_back_to_the_login(client, stale_oauth):
    response = _call_back(client)

    assert response.status_code == 302
    assert response['Location'] == reverse('login-selection')


def test_a_second_mismatch_right_away_does_not_loop(client, stale_oauth):
    _call_back(client)

    response = _call_back(client)

    assert response.status_code == 400
    assert reverse('login-selection') in response.content.decode()

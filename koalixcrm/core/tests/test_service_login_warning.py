# -*- coding: utf-8 -*-
"""A service without its grant is refused later on; the log says what to do."""
from __future__ import annotations

import logging

import jwt
import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIRequestFactory

from koalixcrm.auth import m2m_authentication
from koalixcrm.core.models.service_account_grant import ServiceAccountGrant

pytestmark = pytest.mark.django_db

ISSUER = 'https://issuer.example.com'
CLIENT = 'pdf-worker'


@pytest.fixture
def log_in(settings, monkeypatch):
    settings.CELERY_WORKER_M2M_OIDC_ISSUER = ISSUER
    settings.CELERY_WORKER_M2M_CLIENT_ID = CLIENT
    claims = {'iss': ISSUER, 'azp': CLIENT}
    # Only the signature check needs the identity provider.
    monkeypatch.setattr(m2m_authentication, 'validate_jwt', lambda *args, **kwargs: claims)
    token = jwt.encode(claims, 'x' * 32, algorithm='HS256')

    def authenticate():
        request = APIRequestFactory().get('/', HTTP_AUTHORIZATION=f'Bearer {token}')
        return m2m_authentication.CeleryWorkerM2MAuthentication().authenticate(request)[0]

    return authenticate


def test_a_service_without_grant_is_named_in_the_log(log_in, caplog):
    with caplog.at_level(logging.WARNING, logger=m2m_authentication.__name__):
        user = log_in()

    assert user.username == CLIENT
    assert not ServiceAccountGrant.objects.filter(user=user).exists()
    assert CLIENT in caplog.text
    assert 'grant_service_account' in caplog.text


def test_a_service_with_grant_leaves_no_warning(log_in, caplog):
    ServiceAccountGrant.objects.create(user=User.objects.create_user(username=CLIENT))

    with caplog.at_level(logging.WARNING, logger=m2m_authentication.__name__):
        log_in()

    assert caplog.text == ''

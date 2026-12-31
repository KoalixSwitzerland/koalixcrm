from __future__ import annotations

import logging
from typing import Any

import jwt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.http import HttpRequest
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .oidc_utils import get_token_auth_header, validate_jwt

logger = logging.getLogger(__name__)
UserModel = get_user_model()


class CeleryWorkerM2MAuthentication(BaseAuthentication):
    """
    Authenticates M2M clients (Client Credentials Grant) via a JWT.

    Validates the token against CELERY_WORKER_M2M_OIDC_ISSUER and maps
    the client_id claim to a Django service user by username.
    """

    def authenticate_header(self, request: HttpRequest) -> str:
        """Advertise the scheme so DRF answers 401 rather than 403.

        ``APIView.handle_exception`` downgrades ``NotAuthenticated`` to 403
        when the *first* configured authenticator returns no
        ``WWW-Authenticate`` header — and this class is first. Without this,
        an unauthenticated call to a workspace route was answered 403, which
        REQ-0028 AC-7 rules out.
        """
        return 'Bearer realm="api"'

    def authenticate(self, request: HttpRequest) -> tuple[AbstractBaseUser, dict[str, Any]] | None:
        token = get_token_auth_header(request)
        if not token:
            return None

        try:
            jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            return None

        try:
            authority_url = getattr(settings, 'CELERY_WORKER_M2M_OIDC_ISSUER', None)
            if not authority_url:
                return None

            # Check if this token was issued by the M2M authority
            try:
                unverified_claims = jwt.decode(
                    token, algorithms=["RS256"],
                    options={"verify_signature": False},
                )
                if unverified_claims.get('iss') != authority_url:
                    return None

                # Verify client identity matches M2M client
                m2m_client_id = getattr(settings, 'CELERY_WORKER_M2M_CLIENT_ID', None)
                token_azp = unverified_claims.get('azp')
                token_client_id = unverified_claims.get('client_id')
                if m2m_client_id and token_azp != m2m_client_id and token_client_id != m2m_client_id:
                    return None
            except jwt.PyJWTError:
                return None

            # Full signature validation
            payload = validate_jwt(token, authority_url=authority_url, client_id=None)

            client_id = payload.get('client_id') or payload.get('azp')
            if not client_id:
                raise AuthenticationFailed(
                    "M2M token is missing client identifier (checked 'client_id' and 'azp' claims)."
                )

            # Map M2M client to a Django service user by username
            try:
                user = UserModel.objects.get(username=client_id)
            except UserModel.DoesNotExist:
                # Auto-provision a service user for this M2M client
                user = UserModel.objects.create_user(
                    username=client_id,
                    email=f'{client_id}@m2m.local',
                    is_active=True,
                )
                logger.info(f"Auto-provisioned M2M service user: {client_id}")

            if not user.is_active:
                raise AuthenticationFailed('This service account is disabled.')

            from koalixcrm.core.auth_backends import is_cached_service_account
            if not is_cached_service_account(user):
                logger.warning(
                    "The user %s of the service has no service account grant, so most of its calls are "
                    "refused and PDF exports stay pending. Run: manage.py grant_service_account", client_id)

            # WorkspaceContextMiddleware runs before DRF auth, so it sees
            # AnonymousUser on M2M requests and leaves active_workspace=None.
            # Fix it up here now that we know the authenticated service user,
            # so workspace-scoped viewsets (Invoice, Quotation, ...) can
            # filter their querysets.
            if getattr(request, 'active_workspace', None) is None:
                from koalixcrm.core.access import user_workspaces
                ws = user_workspaces(user).order_by('pk').first()
                if ws is not None:
                    request.active_workspace = ws

            return (user, payload)

        except AuthenticationFailed:
            raise
        except Exception as e:
            logger.error(f"Unexpected error during M2M authentication: {e}", exc_info=True)
            raise AuthenticationFailed("M2M token authentication failed.")

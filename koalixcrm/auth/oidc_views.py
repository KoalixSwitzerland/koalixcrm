from __future__ import annotations

import logging
import urllib.parse
from typing import Any

from authlib.integrations.base_client.errors import MismatchingStateError
from authlib.integrations.django_client import OAuth
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.views import LogoutView
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

logger = logging.getLogger(__name__)

SUPPORTED_PROVIDERS = ['oidc']

#: Marks that the browser was just sent back to the login, so that a state that
#: never matches ends on a page instead of in a redirect loop.
_RETRY_COOKIE = 'koalixcrm_login_retry'
_RETRY_SECONDS = 60

# Register OAuth providers
oauth = OAuth()

if getattr(settings, 'ADMIN_OIDC_ISSUER', None):
    oauth.register(
        name='oidc',
        server_metadata_url=f'{settings.ADMIN_OIDC_ISSUER.rstrip("/")}/.well-known/openid-configuration',
        client_id=settings.ADMIN_OIDC_CLIENT_ID,
        client_secret=getattr(settings, 'ADMIN_OIDC_CLIENT_SECRET', None),
        client_kwargs={
            'scope': 'openid profile email',
            'code_challenge_method': 'S256',
            'token_endpoint_auth_method': 'client_secret_post',
        },
    )


def _build_absolute_url(request: HttpRequest, path: str) -> str:
    """Build an absolute URL using SITE_URL if available, otherwise from the request."""
    site_url = getattr(settings, 'SITE_URL', '')
    if site_url:
        return f"{site_url.rstrip('/')}{path}"
    return request.build_absolute_uri(path)


def _safe_next(request: HttpRequest, url: str) -> str:
    """Return ``url`` if it is a same-host path or absolute http(s) URL, else an empty string.

    Bare tokens (``foo``, ``admin:index``, ``@host``) are rejected because
    ``redirect()`` would resolve them as view names, and values with CR/LF
    are rejected because they cannot be put into a ``Location`` header.
    """
    if not url or '\r' in url or '\n' in url:
        return ''
    # Django's check runs first: it returns False (instead of raising) for
    # URLs that urlsplit() cannot parse, such as 'http://[x'.
    if not url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return ''
    if url.startswith('/') or urllib.parse.urlsplit(url).scheme in ('http', 'https'):
        return url
    return ''


class LoginSelectionView(View):
    """
    Admin login view. Redirects to the OIDC provider when configured;
    otherwise falls back to Django's built-in admin login form so that
    local development and e2e tests work without a live Keycloak.
    """
    def get(self, request: HttpRequest) -> HttpResponseBase:
        next_url = _safe_next(request, request.GET.get('next', ''))

        if request.user.is_authenticated:
            if next_url:
                return redirect(next_url)
            if request.user.is_staff:
                return redirect('admin:index')
            return redirect('/')

        if hasattr(oauth, 'oidc'):
            oidc_url = reverse('oauth-login', kwargs={'provider': 'oidc'})
            if next_url:
                oidc_url += '?' + urllib.parse.urlencode({'next': next_url})
            return redirect(oidc_url)

        from django.contrib.admin.sites import site as _admin_site
        from django.contrib.auth.views import LoginView
        return LoginView.as_view(
            template_name='admin/login.html',
            extra_context={
                **_admin_site.each_context(request),
                'title': _admin_site.site_header,
            },
        )(request)

    def post(self, request: HttpRequest) -> HttpResponseBase:
        # Delegate credential POSTs to the fallback admin login form when
        # OIDC isn't configured; the authlib flow doesn't use POST.
        if hasattr(oauth, 'oidc'):
            return redirect('login-selection')
        from django.contrib.admin.sites import site as _admin_site
        from django.contrib.auth.views import LoginView
        return LoginView.as_view(
            template_name='admin/login.html',
            extra_context={
                **_admin_site.each_context(request),
                'title': _admin_site.site_header,
            },
        )(request)


class OAuthLoginView(View):
    """
    Initiates the OAuth flow for a specific provider.
    """
    def get(self, request: HttpRequest, provider: str) -> HttpResponseBase:
        if provider not in SUPPORTED_PROVIDERS:
            return HttpResponse(f'Unsupported provider: {provider}', status=400)

        if request.user.is_authenticated:
            return redirect(_safe_next(request, request.GET.get('next', '')) or '/admin/')

        next_url = _safe_next(request, request.GET.get('next', ''))
        if next_url:
            request.session['login_next_url'] = next_url

        callback_path = reverse('oauth-callback', kwargs={'provider': provider})
        redirect_uri = _build_absolute_url(request, callback_path)
        logger.info(f"OAuth redirect_uri: {redirect_uri}")

        try:
            oauth_client = getattr(oauth, provider)
        except AttributeError:
            logger.error(f"OAuth provider '{provider}' is not registered.")
            return HttpResponse(
                f'OAuth provider "{provider}" is not configured.',
                status=500
            )

        return oauth_client.authorize_redirect(request, redirect_uri)


class OAuthCallbackView(View):
    """
    Handles the OAuth callback. Exchanges authorization code for tokens,
    creates/links the user, and redirects to the admin.
    """
    def get(self, request: HttpRequest, provider: str) -> HttpResponseBase:
        if provider not in SUPPORTED_PROVIDERS:
            return HttpResponse(f'Unsupported provider: {provider}', status=400)

        try:
            oauth_client = getattr(oauth, provider)
            token_data = oauth_client.authorize_access_token(request)

            user_info = self._extract_user_info(provider, token_data)

            if not user_info or not user_info.get('email'):
                logger.error(f"Failed to extract user info from {provider}")
                return HttpResponse('Authentication failed: no user info.', status=401)

            user = authenticate(request=request, provider=provider, user_info=user_info)

            if user is None:
                logger.error(f"authenticate() returned None for {user_info.get('email')}")
                return HttpResponse('Authentication failed.', status=401)

            if not user.is_active:
                return HttpResponse('User account is not active.', status=403)

            login(request, user)

            request.session['auth_provider'] = provider
            request.session['user_email'] = user.email

            next_url = _safe_next(request, request.session.pop('login_next_url', None) or '')

            if next_url and '/admin' in next_url and not user.is_staff:
                logout(request)
                return HttpResponse('Access denied: Admin privileges required.', status=403)

            if next_url:
                return redirect(next_url)

            if user.is_staff:
                return redirect('admin:index')

            return redirect('/')

        except MismatchingStateError:
            # The callback belongs to an outdated login: an old tab, the back
            # button, or a session that expired in the meantime.
            logger.warning(f"OAuth callback of {provider} with an outdated state")
            return self._back_to_login(request)
        except Exception as e:
            logger.error(f"OAuth callback error: {type(e).__name__}: {e}", exc_info=True)
            return HttpResponse(f"Authentication error: {type(e).__name__}: {e}", status=500)

    def _back_to_login(self, request: HttpRequest) -> HttpResponseBase:
        login_url = reverse('login-selection')
        if _RETRY_COOKIE in request.COOKIES:
            return HttpResponse(
                format_html('The login could not be completed. <a href="{}">Log in again</a>.', login_url),
                status=400)
        response = redirect(login_url)
        response.set_cookie(_RETRY_COOKIE, '1', max_age=_RETRY_SECONDS, httponly=True, samesite='Lax',
                            secure=request.is_secure())
        return response

    def _extract_user_info(self, provider: str, token_data: dict[str, Any]) -> dict[str, Any] | None:
        """Extract user info from OIDC token data."""
        try:
            userinfo = token_data.get('userinfo')
            if userinfo and userinfo.get('email'):
                return self._normalize_claims(userinfo)

            try:
                oauth_client = getattr(oauth, provider)
                userinfo = oauth_client.userinfo(token=token_data)
                if userinfo and userinfo.get('email'):
                    return self._normalize_claims(userinfo)
            except Exception as e:
                logger.warning(f"Userinfo endpoint call failed: {e}")

            id_token = token_data.get('id_token')
            if id_token:
                import base64
                import json
                payload_b64 = id_token.split('.')[1]
                payload_b64 += '=' * (4 - len(payload_b64) % 4)
                claims = json.loads(base64.urlsafe_b64decode(payload_b64))
                if claims.get('email'):
                    return self._normalize_claims(claims)

        except Exception as e:
            logger.error(f"Error extracting user info: {e}", exc_info=True)
        return None

    def _normalize_claims(self, claims: dict[str, Any]) -> dict[str, Any]:
        return {
            'sub': claims.get('sub'),
            # Carried through for the group sync's issuer check (koalixcrm#430).
            'iss': claims.get('iss'),
            'email': claims.get('email'),
            'given_name': claims.get('given_name', ''),
            'family_name': claims.get('family_name', ''),
            'cognito:groups': claims.get('cognito:groups', []),
            'groups': claims.get('groups', []),
            'realm_access': claims.get('realm_access', {}),
        }


class MultiProviderLogoutView(LogoutView):
    """
    Logout with federated OIDC end_session_endpoint support.
    """
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        logout(request)

        next_url = request.GET.get('next', '')
        # Only a plain relative path may be appended to the site URL; anything
        # else (e.g. '@host', absolute or scheme-relative URLs) is dropped.
        if next_url and next_url.startswith('/') and _safe_next(request, next_url):
            post_logout_uri = _build_absolute_url(request, next_url)
        else:
            login_url = reverse('login-selection')
            post_logout_uri = _build_absolute_url(request, login_url)

        client_id = getattr(settings, 'ADMIN_OIDC_CLIENT_ID', '')

        issuer = getattr(settings, 'ADMIN_OIDC_ISSUER', None)
        if issuer:
            try:
                from .oidc_utils import get_oidc_discovery
                config = get_oidc_discovery(issuer)
                end_session_endpoint = config.get('end_session_endpoint') if config else None
                if end_session_endpoint:
                    params = {'post_logout_redirect_uri': post_logout_uri}
                    if client_id:
                        params['client_id'] = client_id
                    url = f'{end_session_endpoint}?{urllib.parse.urlencode(params)}'
                    return redirect(url)
            except Exception as e:
                logger.warning(f"Failed to discover end_session_endpoint: {e}")

        return redirect('login-selection')

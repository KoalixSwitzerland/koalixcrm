"""Every action of every view set can be called through its URL.

Both tests walk the URL configuration, so an action added later is covered
without anybody listing it.
"""
from __future__ import annotations

import inspect
import re

import pytest

from koalixcrm.reporting.services import chart_storage
from koalixcrm.shared.tests.tenant_objects import (
    GLOBAL_MODELS,
    Tenant,
    api_client,
    has_builder,
    make_workspace,
    workspace_url_patterns,
)

#: The actions every ``ModelViewSet`` has, which are tested with their rows.
_STANDARD = {'list', 'retrieve', 'create', 'update', 'partial_update', 'destroy'}


def _handlers() -> list[tuple[str, type, str, str]]:
    """``(path, view class, HTTP method, handler name)`` below a workspace."""
    handlers = []
    for path, pattern in workspace_url_patterns():
        view = getattr(pattern.callback, 'cls', None) or getattr(pattern.callback, 'view_class', None)
        if view is None:
            continue
        actions = getattr(pattern.callback, 'actions', None)
        if actions is None:
            actions = {method: method for method in view.http_method_names
                       if method not in ('options', 'head') and hasattr(view, method)}
        handlers.extend((path, view, method, name) for method, name in actions.items())
    return handlers


def _url_arguments(path: str) -> dict[str, object]:
    names = re.findall(r'<(?:\w+:)?(\w+)>', path)
    return {name: 1 for name in names}


@pytest.mark.back_end_tests
def test_every_handler_accepts_the_arguments_of_its_url():
    refused = []
    for path, view, method, name in _handlers():
        try:
            inspect.signature(getattr(view, name)).bind(None, None, **_url_arguments(path))
        except TypeError as error:
            refused.append(f'{view.__name__}.{name} ({method} {path}): {error}')
    assert not refused, '\n'.join(refused)


def _custom_actions() -> list[tuple[str, type, str, str]]:
    return [h for h in _handlers() if h[3] not in _STANDARD and hasattr(h[1], 'get_extra_actions')]


@pytest.mark.back_end_tests
@pytest.mark.django_db
def test_no_action_ends_in_a_server_error(admin_user, monkeypatch):
    # The project report stores a chart, and there is no object storage here.
    monkeypatch.setattr(chart_storage, 'upload_project_cost_overview_svg', lambda project: 'http://storage/chart.svg')
    tenant = Tenant(make_workspace('actions'), 'actions')
    client = api_client(admin_user)
    failed = []
    actions = _custom_actions()
    assert actions
    for path, view, method, name in actions:
        url = '/' + path.replace('<int:workspace_id>', str(tenant.workspace.pk))
        if '(?P<pk>' in url:
            model = view.queryset.model.__name__
            # Accounting has no workspaces and no tenant rows: the request is answered with 404.
            assert has_builder(model) or model in GLOBAL_MODELS, f'no builder for {model}'
            pk = tenant[model].pk if has_builder(model) else 0
            url = url.replace('(?P<pk>[^/.]+)', str(pk))
        url = url.replace('/^', '/').rstrip('$')
        assert '(' not in url, f'unresolved URL {url}'
        response = getattr(client, method)(url)
        if response.status_code >= 500:
            failed.append(f'{method.upper()} {url} ({view.__name__}.{name}): {response.status_code}')
    assert not failed, '\n'.join(failed)

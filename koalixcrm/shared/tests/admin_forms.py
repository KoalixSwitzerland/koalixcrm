# -*- coding: utf-8 -*-
"""Submit an admin page the way a browser does: everything it shows, plus changes."""
from __future__ import annotations

from typing import Any


def _value(bound_field: Any) -> Any:
    value = bound_field.value()
    if value is None or value is False:
        return None
    if value is True:
        return 'on'
    return value


def _fields(form: Any) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for name in form.fields:
        bound = form[name]
        value = _value(bound)
        if value is None:
            continue
        widgets = getattr(bound.field.widget, 'widgets', None)
        if widgets and isinstance(value, str) is False and hasattr(value, 'date'):
            data[f'{bound.html_name}_0'] = value.date().isoformat()
            data[f'{bound.html_name}_1'] = value.time().isoformat()
        else:
            data[bound.html_name] = value
        # A field with a changing default sends what it showed, to tell a change from none.
        if bound.field.show_hidden_initial:
            data[bound.html_initial_name] = value
    return data


def page_data(client: Any, url: str) -> dict[str, Any]:
    """The values an unchanged submit of the admin page at ``url`` sends."""
    response = client.get(url)
    assert response.status_code == 200, f'{url}: {response.status_code}'
    data = _fields(response.context['adminform'].form)
    for inline in response.context['inline_admin_formsets']:
        management = inline.formset.management_form
        data.update({management[name].html_name: management[name].value() for name in management.fields})
        for form in inline.formset.forms:
            data.update(_fields(form))
    return data


def inline_prefix(client: Any, url: str, model: type) -> tuple[str, int]:
    """Prefix of the inline of ``model`` and the number of rows it has already."""
    for inline in client.get(url).context['inline_admin_formsets']:
        if inline.formset.model is model:
            return inline.formset.prefix, inline.formset.initial_form_count()
    raise AssertionError(f'no inline of {model.__name__} on {url}')


def add_inline_row(client: Any, url: str, model: type, **values: Any) -> Any:
    """Submit the admin page with one new row in the inline of ``model``."""
    prefix, rows = inline_prefix(client, url, model)
    data = page_data(client, url)
    data[f'{prefix}-TOTAL_FORMS'] = rows + 1
    data.update({f'{prefix}-{rows}-{name}': value for name, value in values.items()})
    return client.post(url, data)


def form_errors(response: Any) -> str:
    """Why a submit was not accepted."""
    if response.status_code != 200:
        return ''
    errors = [str(response.context['adminform'].form.errors)]
    errors += [str(inline.formset.errors) + str(inline.formset.non_form_errors())
               for inline in response.context['inline_admin_formsets']]
    return ' '.join(errors)

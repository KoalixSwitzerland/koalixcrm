# -*- coding: utf-8 -*-
"""An employee keeps the own working times only; the broadest role wins."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory
from django.urls import reverse
from django.utils.translation import gettext as _

from koalixcrm.core.managers.workspace_aware import workspace_context
from koalixcrm.core.models.access import Role
from koalixcrm.core.models.pdf_export_process import PDFExportProcess
from koalixcrm.djangoUserExtension.tests.factories.user_extension_factory import (
    StandardUserExtensionFactory,
)
from koalixcrm.reporting.models.work import Work
from koalixcrm.reporting.tests.factories.human_resource_factory import StandardHumanResourceFactory
from koalixcrm.reporting.tests.factories.work_factory import StandardWorkFactory
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    admin_client,
    api_client,
    make_workspace,
    role_user,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Time'), 'a')


def _person(tenant, *roles):
    """A user with ``roles`` who is a human resource with one working time."""
    user = role_user(tenant.workspace, *roles)
    extension = tenant.make(StandardUserExtensionFactory, user=user, default_template_set=tenant['TemplateSet'])
    resource = tenant.make(StandardHumanResourceFactory, user=extension, resource_manager=tenant['ResourceManager'])
    work = tenant.make(StandardWorkFactory, human_resource=resource, task=tenant['Task'],
                       reporting_period=tenant['ReportingPeriod'])
    return user, resource, work


@pytest.fixture
def employee(tenant):
    return _person(tenant, Role.EMPLOYEE)


@pytest.fixture
def colleague(tenant):
    """The working time of somebody else."""
    return tenant['Work']


def _url(tenant, resource, pk=None):
    path = f'/koalixcrm_reporting/api/v1/{tenant.workspace.pk}/{resource}/'
    return path if pk is None else f'{path}{pk}/'


def _ids(response):
    data = response.json()
    return {row['id'] for row in data.get('results', data)}


def _payload(tenant, resource):
    return {
        'human_resource': {'id': resource.pk},
        'reporting_period': {'id': tenant['ReportingPeriod'].pk},
        'task': {'id': tenant['Task'].pk},
        'date': '2018-05-02', 'worked_hours': '2.00', 'short_description': 's', 'description': 'd',
    }


def test_rest_shows_and_changes_own_working_times_only(tenant, employee, colleague):
    user, resource, work = employee
    client = api_client(user)

    assert _ids(client.get(_url(tenant, 'works'))) == {work.pk}
    assert client.get(_url(tenant, 'works', colleague.pk)).status_code == 404
    assert client.delete(_url(tenant, 'works', colleague.pk)).status_code == 404
    assert Work._base_manager.filter(pk=colleague.pk).exists()
    assert client.delete(_url(tenant, 'works', work.pk)).status_code == 204


def test_rest_writes_working_times_for_oneself_only(tenant, employee, colleague):
    user, resource, work = employee
    client = api_client(user)

    refused = client.post(_url(tenant, 'works'), _payload(tenant, colleague.human_resource), format='json')
    moved = client.put(_url(tenant, 'works', work.pk), _payload(tenant, colleague.human_resource), format='json')
    created = client.post(_url(tenant, 'works'), _payload(tenant, resource), format='json')

    assert refused.status_code == 403, refused.content
    assert moved.status_code == 403, moved.content
    assert created.status_code == 201, created.content
    work.refresh_from_db()
    assert work.human_resource_id == resource.pk


@pytest.mark.parametrize('role', [Role.ADMIN, Role.PROJECT_MANAGER])
def test_a_role_without_restriction_lifts_it(tenant, colleague, role):
    user, resource, work = _person(tenant, Role.EMPLOYEE, role)

    assert _ids(api_client(user).get(_url(tenant, 'works'))) == {work.pk, colleague.pk}


def test_reading_all_does_not_let_change_all(tenant, colleague):
    user, resource, work = _person(tenant, Role.EMPLOYEE, Role.ACCOUNTING)
    client = api_client(user)
    pages = admin_client(user)

    assert _ids(client.get(_url(tenant, 'works'))) == {work.pk, colleague.pk}
    assert client.delete(_url(tenant, 'works', colleague.pk)).status_code == 404
    page = pages.get(reverse('admin:reporting_work_change', args=[colleague.pk]))
    assert page.context['has_change_permission'] is False
    pages.post(reverse('admin:reporting_work_changelist'),
               {'action': 'delete_selected', '_selected_action': [colleague.pk], 'post': 'yes'})
    pages.post(reverse('admin:reporting_work_changelist'),
               {'action': 'delete_work', '_selected_action': [colleague.pk]})
    assert Work._base_manager.filter(pk=colleague.pk).exists()


def test_admin_lists_and_offers_own_rows_only(tenant, employee, colleague):
    user, resource, work = employee
    client = admin_client(user)

    listed = client.get(reverse('admin:reporting_work_changelist'))
    add = client.get(reverse('admin:reporting_work_add'))
    task = client.get(reverse('admin:reporting_task_change', args=[tenant['Task'].pk]))

    assert [row.pk for row in listed.context['cl'].result_list] == [work.pk]
    assert [r.pk for r in add.context['adminform'].form.fields['human_resource'].queryset] == [resource.pk]
    inline = next(f for f in task.context['inline_admin_formsets'] if f.opts.model is Work)
    assert [row.pk for row in inline.formset.get_queryset()] == [work.pk]
    assert client.get(reverse('admin:reporting_work_change', args=[colleague.pk])).status_code == 302


@pytest.mark.parametrize(('role', 'sees_all'), [(Role.SALES, False), (Role.ADMIN, True)])
def test_pdf_jobs_are_own_ones_except_for_the_admin(tenant, role, sees_all, monkeypatch):
    # Creating a job sends it to the queue.
    monkeypatch.setattr('boto3.client', lambda *args, **kwargs: MagicMock())
    user = role_user(tenant.workspace, role)
    own = tenant.create(PDFExportProcess, source_model='Invoice', source_id=1, triggered_by=user)
    other = tenant.create(PDFExportProcess, source_model='Invoice', source_id=2)
    expected = {own.pk, other.pk} if sees_all else {own.pk}

    rest = api_client(user).get(f'/koalixcrm_core/api/v1/{tenant.workspace.pk}/pdf-export-processes/')
    page = admin_client(user).get(reverse('admin:core_pdfexportprocess_changelist'))

    assert rest.status_code == 200, rest.content
    assert _ids(rest) == expected
    assert {row.pk for row in page.context['cl'].result_list} == expected


TIME_TRACKING = '/koalixcrm/crm/reporting/time_tracking/'


def test_time_tracking_needs_the_right_to_record(tenant, employee):
    viewer, _resource, _work = _person(tenant, Role.VIEWER)

    assert admin_client(employee[0]).get(TIME_TRACKING).status_code == 200
    assert admin_client(viewer).get(TIME_TRACKING).status_code == 403


@pytest.mark.parametrize(('role', 'offered'), [(Role.EMPLOYEE, True), (Role.VIEWER, False)])
def test_the_menu_offers_time_tracking_with_the_right_only(tenant, role, offered):
    from koalixcrm.core.managers.workspace_aware import (
        activate_workspace,
        deactivate_workspace,
        request_context,
    )
    from projectsettings.dashboard import CustomIndexDashboard

    request = RequestFactory().get('/admin/')
    request.user = role_user(tenant.workspace, role)
    activate_workspace(tenant.workspace)
    try:
        with request_context():
            titles = [link['title'] for link in CustomIndexDashboard._work_links({'request': request})]
    finally:
        deactivate_workspace()

    assert (_('Time Tracking') in titles) == offered


def _submit(client, tenant, *entries):
    """Post the time tracking page with one form per ``(work, changes)``."""
    data = {'post': 'yes', 'save': 'save', 'from_date': '2018-01-01', 'to_date': '2018-12-31',
            'original_from_date': '2018-01-01', 'original_to_date': '2018-12-31',
            'form-TOTAL_FORMS': len(entries), 'form-INITIAL_FORMS': len(entries),
            'form-MIN_NUM_FORMS': 0, 'form-MAX_NUM_FORMS': 60}
    for index, (work, changes) in enumerate(entries):
        values = {'project': tenant['Project'].pk, 'task': tenant['Task'].pk,
                  'datetime_start_0': '2018-05-01', 'datetime_start_1': '08:00:00',
                  'datetime_stop_0': '2018-05-01', 'datetime_stop_1': '09:00:00',
                  'description': 'changed', 'work_id': work.pk, **changes}
        data.update({f'form-{index}-{name}': value for name, value in values.items()})
    return client.post(TIME_TRACKING, data)


@pytest.fixture
def bookable(tenant):
    period = tenant['ReportingPeriod']
    period.begin, period.end = '2018-01-01', '2018-12-31'
    period.save()
    return tenant


def _second_work(tenant, resource):
    return tenant.make(StandardWorkFactory, human_resource=resource, task=tenant['Task'],
                       reporting_period=tenant['ReportingPeriod'])


@pytest.mark.parametrize(('roles', 'status'), [
    ((Role.PROJECT_MANAGER,), 403),
    ((Role.PROJECT_MANAGER, Role.EMPLOYEE), 200),
])
def test_a_submit_is_written_as_a_whole_or_not_at_all(bookable, roles, status):
    user, resource, work = _person(bookable, *roles)
    second = _second_work(bookable, resource)

    response = _submit(admin_client(user), bookable, (work, {}), (second, {'DELETE': 'on'}))

    assert response.status_code == status
    work.refresh_from_db()
    assert (work.description == 'changed') is (status == 200)
    assert Work._base_manager.filter(pk=second.pk).exists() is (status == 403)


def test_a_refused_row_takes_the_others_with_it(bookable, colleague):
    user, resource, work = _person(bookable, Role.EMPLOYEE)

    response = _submit(admin_client(user), bookable, (work, {}), (colleague, {}))

    assert response.status_code == 403
    work.refresh_from_db()
    assert work.description != 'changed'


@pytest.mark.parametrize(('role', 'offered'), [(Role.EMPLOYEE, True), (Role.PROJECT_MANAGER, False)])
def test_deleting_is_offered_to_who_may_delete(bookable, role, offered):
    user, _resource, _work = _person(bookable, role)

    response = admin_client(user).post(TIME_TRACKING, {
        'post': 'yes', 'save': 'save', 'from_date': '2018-01-01', 'to_date': '2018-12-31',
        'original_from_date': '2018-01-01', 'original_to_date': '2018-12-31',
        'form-TOTAL_FORMS': 0, 'form-INITIAL_FORMS': 0, 'form-MIN_NUM_FORMS': 0, 'form-MAX_NUM_FORMS': 60})

    assert response.status_code == 200
    assert ('-DELETE"' in response.content.decode()) is offered


def test_a_bulk_deletion_refuses_the_rows_of_others(tenant, employee, colleague, rf):
    """Also when the queryset does not come from the change list, which is narrowed already."""
    user, _resource, own_work = employee
    request = rf.post('/')
    request.user = user
    rows = Work._base_manager.filter(pk__in=[own_work.pk, colleague.pk])

    with workspace_context(tenant.workspace), pytest.raises(PermissionDenied):
        admin.site._registry[Work].delete_queryset(request, rows)

    assert rows.count() == 2

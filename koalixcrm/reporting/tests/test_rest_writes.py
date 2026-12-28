"""Writing works, agreements, resources and resource managers over REST."""
from __future__ import annotations

import datetime
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from koalixcrm.reporting.models.agreement import Agreement
from koalixcrm.reporting.models.reporting_period import ReportingPeriod
from koalixcrm.reporting.models.reporting_period_status import ReportingPeriodStatus
from koalixcrm.reporting.models.resource import Resource
from koalixcrm.reporting.models.resource_manager import ResourceManager
from koalixcrm.reporting.models.work import Work
from koalixcrm.reporting.serializers.agreement_serializer import AgreementJSONSerializer
from koalixcrm.reporting.tests.factories.agreement_status_factory import AgreedAgreementStatusFactory
from koalixcrm.shared.tests.tenant_objects import Tenant, api_client, make_workspace, route_for

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]

UTC = datetime.timezone.utc


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Writes'), 'w')


@pytest.fixture
def client(admin_user):
    return api_client(admin_user)


def _url(tenant, model, row=None):
    return route_for(model, detail=row is not None).url(tenant.workspace, getattr(row, 'pk', None))


def _timed(work):
    Work._base_manager.filter(pk=work.pk).update(
        worked_hours=None, start_time=datetime.datetime(2018, 5, 1, 8, tzinfo=UTC),
        stop_time=datetime.datetime(2018, 5, 1, 9, tzinfo=UTC))
    return work


def test_patch_work(tenant, client):
    work = tenant['Work']

    response = client.patch(_url(tenant, 'Work', work), {'short_description': 'new'}, format='json')

    assert response.status_code == 200, response.content[:300]
    stored = Work._base_manager.get(pk=work.pk)
    assert (stored.short_description, stored.task_id, stored.human_resource_id, stored.worked_hours) == (
        'new', work.task_id, work.human_resource_id, Decimal('1.50'))


def test_work_with_start_and_stop_is_read_and_sent_back(tenant, client):
    url = _url(tenant, 'Work', _timed(tenant['Work']))

    read = client.get(url)
    assert read.status_code == 200, read.content[:300]
    response = client.put(url, read.json(), format='json')

    assert response.status_code == 200, response.content[:600]
    assert response.json()['start_time'] == read.json()['start_time']


def test_put_work_writes_start_and_stop(tenant, client):
    work = tenant['Work']
    url = _url(tenant, 'Work', work)
    data = client.get(url).json()
    data.update(worked_hours=None, start_time='2018-05-01T08:00:00Z', stop_time='2018-05-01T10:00:00Z')

    response = client.put(url, data, format='json')

    assert response.status_code == 200, response.content[:600]
    assert Work._base_manager.get(pk=work.pk).effort_hours() == 2


@pytest.mark.parametrize('payload', [
    {'start_time': '2018-05-01T08:00:00Z'},
    {'start_time': '2018-05-01T08:00:00Z', 'stop_time': '2018-05-01T09:00:00Z'},
])
def test_work_keeps_one_way_of_giving_the_time(tenant, client, payload):
    work = tenant['Work']

    response = client.patch(_url(tenant, 'Work', work), payload, format='json')

    assert response.status_code == 400, response.content[:300]


def test_agreement_takes_the_status_whatever_the_type(tenant):
    agreement = tenant['Agreement']
    status = AgreedAgreementStatusFactory()
    data = {name: getattr(agreement, name) for name in ('workspace', 'amount', 'date_from', 'date_until')}
    data.update({name: {'id': getattr(agreement, f'{name}_id')} for name in ('task', 'resource', 'unit', 'costs')})
    data.update(type={'title': 'no id'}, status={'id': status.pk})
    saved = MagicMock()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Agreement, 'save', lambda self, *args, **kwargs: saved(self.status_id))
        AgreementJSONSerializer().create(data)

    saved.assert_called_once_with(status.pk)


def test_post_and_put_resource(tenant, client):
    manager = tenant['ResourceManager']
    resource_type = tenant['Resource'].resource_type
    payload = {'resource_type': {'id': resource_type.pk}, 'resource_manager': {'id': manager.pk}}

    created = client.post(_url(tenant, 'Resource'), payload, format='json')

    assert created.status_code == 201, created.content[:600]
    row = Resource._base_manager.get(pk=created.json()['id'])
    assert (row.workspace_id, row.resource_manager_id, row.resource_type_id) == (
        tenant.workspace.pk, manager.pk, resource_type.pk)

    other = tenant.create(ResourceManager, user=manager.user)
    changed = client.put(_url(tenant, 'Resource', row),
                         dict(payload, resource_manager={'id': other.pk}), format='json')
    assert changed.status_code == 200, changed.content[:600]
    assert Resource._base_manager.get(pk=row.pk).resource_manager_id == other.pk


def test_post_and_patch_resource_manager(tenant, client):
    extension = tenant['UserExtension']

    created = client.post(_url(tenant, 'ResourceManager'), {'user': {'id': extension.pk}}, format='json')

    assert created.status_code == 201, created.content[:600]
    row = ResourceManager._base_manager.get(pk=created.json()['id'])
    assert (row.workspace_id, row.user_id) == (tenant.workspace.pk, extension.pk)
    patched = client.patch(_url(tenant, 'ResourceManager', row), {}, format='json')
    assert patched.status_code == 200, patched.content[:300]


def test_resource_refuses_a_foreign_manager(tenant, client):
    foreign = Tenant(make_workspace('Other'), 'o')['ResourceManager']
    resource_type = tenant['Resource'].resource_type
    count = Resource._base_manager.count()

    response = client.post(_url(tenant, 'Resource'), {
        'resource_type': {'id': resource_type.pk}, 'resource_manager': {'id': foreign.pk}}, format='json')

    assert response.status_code == 400, response.content[:300]
    assert Resource._base_manager.count() == count


def _closed_period(tenant):
    work = tenant['Work']
    period = work.reporting_period
    status = ReportingPeriodStatus.objects.create(title='done', is_done=True)
    open_period = tenant.create(
        ReportingPeriod, project=period.project, title='open', begin=period.begin, end=period.end)
    ReportingPeriod._base_manager.filter(pk=period.pk).update(status=status)
    return work, period, open_period


@pytest.mark.parametrize('payload', ['move', {'short_description': 'new'}, {}])
def test_work_of_a_closed_period_stays_as_it_is(tenant, client, payload):
    work, period, open_period = _closed_period(tenant)
    if payload == 'move':
        payload = {'reporting_period': {'id': open_period.pk}}
    before = Work._base_manager.values().get(pk=work.pk)

    response = client.patch(_url(tenant, 'Work', work), payload, format='json')

    assert response.status_code == 400, response.content[:300]
    assert Work._base_manager.values().get(pk=work.pk) == before


def test_work_is_not_moved_into_a_closed_period(tenant, client):
    work, period, open_period = _closed_period(tenant)
    Work._base_manager.filter(pk=work.pk).update(reporting_period=open_period)

    patched = client.patch(_url(tenant, 'Work', work), {'reporting_period': {'id': period.pk}}, format='json')
    data = client.get(_url(tenant, 'Work', work)).json()
    data['reporting_period'] = {'id': period.pk}
    posted = client.post(_url(tenant, 'Work'), data, format='json')

    assert (patched.status_code, posted.status_code) == (400, 400)
    assert Work._base_manager.get().reporting_period_id == open_period.pk


def test_work_of_a_closed_period_is_not_deleted(tenant, client):
    work, _period, _open = _closed_period(tenant)

    response = client.delete(_url(tenant, 'Work', work))

    assert response.status_code == 400, response.content[:300]
    assert Work._base_manager.filter(pk=work.pk).exists()


def test_work_in_a_period_without_status_can_be_written(tenant, client):
    work = tenant['Work']
    ReportingPeriod._base_manager.filter(pk=work.reporting_period_id).update(status=None)

    response = client.patch(_url(tenant, 'Work', work), {'short_description': 'new'}, format='json')

    assert response.status_code == 200, response.content[:300]


@pytest.mark.parametrize('relation', ['human_resource', 'reporting_period', 'task'])
def test_post_work_with_an_empty_relation_is_refused(tenant, client, relation):
    work = tenant['Work']
    data = client.get(_url(tenant, 'Work', work)).json()
    data[relation] = {}

    response = client.post(_url(tenant, 'Work'), data, format='json')

    assert response.status_code == 400, response.content[:300]
    assert Work._base_manager.count() == 1


def test_work_does_not_stop_before_it_starts(tenant, client):
    work = tenant['Work']

    response = client.patch(_url(tenant, 'Work', work), {
        'worked_hours': None, 'start_time': '2018-05-01T10:00:00Z', 'stop_time': '2018-05-01T08:00:00Z'},
        format='json')

    assert response.status_code == 400, response.content[:300]
    assert Work._base_manager.get(pk=work.pk).start_time is None


@pytest.mark.parametrize('relation', ['resource_type', 'resource_manager'])
def test_post_resource_with_an_empty_relation_is_refused(tenant, client, relation):
    row = tenant['Resource']
    payload = {'resource_type': {'id': row.resource_type_id}, 'resource_manager': {'id': row.resource_manager_id}}
    payload[relation] = {}
    count = Resource._base_manager.count()

    response = client.post(_url(tenant, 'Resource'), payload, format='json')

    assert response.status_code == 400, response.content[:300]
    assert Resource._base_manager.count() == count

"""«Create project» on a document that may already have one."""
from __future__ import annotations

import pytest
from django.contrib.contenttypes.models import ContentType
from django.contrib.messages import get_messages
from django.urls import reverse

from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.core.exceptions import ProjectNotUnique
from koalixcrm.core.managers.workspace_aware import workspace_context
from koalixcrm.reporting.models.generic_project_link import GenericProjectLink
from koalixcrm.reporting.models.generic_task_link import GenericTaskLink
from koalixcrm.reporting.models.project import Project
from koalixcrm.reporting.models.task import Task
from koalixcrm.reporting.views.create_task import CreateTaskView
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Twice'), 't')


def _create(admin_user, tenant, document):
    with workspace_context(tenant.workspace):
        return CreateTaskView.create_project_from_document(admin_user, document)


def _add_position(tenant, document, description, number=20):
    return tenant.create(
        CommercialDocumentPosition, commercial_document_id=document.pk, position_number=number, quantity=1,
        description=description, overwrite_product_price=True, position_price_per_unit=1)


def _tasks():
    return sorted((task.project_id, task.title) for task in Task._base_manager.all())


def _remove_positions(document):
    CommercialDocumentPosition._base_manager.filter(commercial_document_id=document.pk).delete()


def test_a_second_call_leaves_what_exists_and_adds_the_new_position(admin_user, tenant):
    quotation = tenant['Quotation']
    position = tenant['CommercialDocumentPosition']
    first = _create(admin_user, tenant, quotation)
    Task._base_manager.update(title='edited by a user')
    Project._base_manager.update(project_name='renamed')
    CommercialDocumentPosition._base_manager.filter(pk=position.pk).update(description='changed')
    _add_position(tenant, quotation, 'added later')

    second = _create(admin_user, tenant, quotation)

    assert second.pk == first.pk
    assert Project._base_manager.get().project_name == 'renamed'
    assert _tasks() == [(first.pk, 'added later'), (first.pk, 'edited by a user')]


def test_a_document_without_positions_gets_one_project(admin_user, tenant):
    quotation = tenant['Quotation']

    first = _create(admin_user, tenant, quotation)
    second = _create(admin_user, tenant, quotation)

    assert second.pk == first.pk
    assert Project._base_manager.count() == 1


@pytest.mark.parametrize('made_before_project_links', [False, True])
def test_replaced_positions_go_into_the_same_project(admin_user, tenant, made_before_project_links):
    quotation = tenant['Quotation']
    _add_position(tenant, quotation, 'old')
    first = _create(admin_user, tenant, quotation)
    if made_before_project_links:
        GenericProjectLink._base_manager.all().delete()
    _remove_positions(quotation)
    _add_position(tenant, quotation, 'new')

    second = _create(admin_user, tenant, quotation)

    assert second.pk == first.pk
    assert _tasks() == [(first.pk, 'new'), (first.pk, 'old')]


@pytest.mark.parametrize('linked_to', ['position', 'document'])
def test_a_task_linked_by_hand_does_not_choose_the_project(admin_user, tenant, linked_to):
    quotation = tenant['Quotation']
    position = _add_position(tenant, quotation, 'mine')
    other = tenant['Task']
    target = position if linked_to == 'position' else quotation
    model = CommercialDocumentPosition if linked_to == 'position' else target.commercialdocument_ptr.__class__
    tenant.create(GenericTaskLink, task=other, content_type=ContentType.objects.get_for_model(model),
                  object_id=target.pk, last_modified_by=admin_user)

    project = _create(admin_user, tenant, quotation)

    assert project.pk != other.project_id
    assert Task._base_manager.get(pk=other.pk).title == other.title


def test_two_linked_projects_are_refused(admin_user, tenant):
    quotation = tenant['Quotation']
    _create(admin_user, tenant, quotation)
    link = GenericProjectLink._base_manager.get()
    tenant.create(GenericProjectLink, project=tenant['Project'], content_type=link.content_type,
                  object_id=link.object_id, last_modified_by=admin_user)
    count = Project._base_manager.count()

    with pytest.raises(ProjectNotUnique):
        _create(admin_user, tenant, quotation)

    assert Project._base_manager.count() == count


def test_a_position_without_description_gets_a_task(admin_user, tenant):
    quotation = tenant['Quotation']
    _add_position(tenant, quotation, None, number=30)
    client = admin_client(admin_user)
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()

    response = client.post(reverse('admin:contract_object_management_quotation_changelist'),
                           {'action': 'create_project', '_selected_action': [quotation.pk]}, follow=True)

    assert response.status_code == 200, [str(m) for m in get_messages(response.wsgi_request)]
    assert [title for _project, title in _tasks()] == ['Position 30']


def test_a_failure_leaves_no_half_made_project(admin_user, tenant, monkeypatch):
    quotation = tenant['Quotation']
    _add_position(tenant, quotation, 'one')

    def fail(*args, **kwargs):
        raise RuntimeError('database gone')

    monkeypatch.setattr(CreateTaskView, 'create_task_from_commercial_document_position', fail)

    with pytest.raises(RuntimeError):
        _create(admin_user, tenant, quotation)

    assert not Project._base_manager.exists()

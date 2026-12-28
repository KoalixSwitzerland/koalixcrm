# -*- coding: utf-8 -*-
"""
Tests for CR-9: WorkspaceAwareManager, workspace_context, WorkspaceContextMiddleware,
WorkspaceScopedModelAdmin.save_model, and PDFExportProcess workspace scoping.
"""

import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory
from django.urls import reverse

from koalixcrm.core.managers.workspace_aware import (
    WorkspaceAwareManager,
    WorkspaceContextMissing,
    activate_workspace,
    deactivate_workspace,
    get_active_workspace,
    workspace_context,
)
from koalixcrm.core.models.access import RoleInWorkspace
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.djangoUserExtension.models.document_template import DocumentTemplate, InvoiceTemplate
from koalixcrm.products.models.attribute_definition import AttributeDefinition
from koalixcrm.products.models.attribute_group import AttributeGroup
from koalixcrm.products.models.attribute_set import AttributeSet, AttributeSetGroup
from koalixcrm.products.models.attribute_set_default import AttributeSetDefault
from koalixcrm.products.models.attribute_validation_rule import AttributeValidationRule
from koalixcrm.products.models.bill_of_materials import BillOfMaterials
from koalixcrm.products.models.bom_item import BomItem
from koalixcrm.products.models.choices import AttributeScope, ProductKind
from koalixcrm.products.models.product import Product
from koalixcrm.products.models.product_attribute_reference import ProductAttributeReference
from koalixcrm.products.models.product_attribute_string import ProductAttributeString
from koalixcrm.products.tests.factories.attribute_definition_factory import StandardAttributeDefinitionFactory
from koalixcrm.products.tests.factories.attribute_group_factory import StandardAttributeGroupFactory
from koalixcrm.products.tests.factories.product_type_factory import StandardProductTypeFactory
from koalixcrm.shared.tests.tenant_objects import (
    UNCONFINED_MODELS,
    Tenant,
    make_member,
    make_workspace,
    reaches_workspace,
)
from koalixcrm.shared.workspace_guard import foreign_references

pytestmark = pytest.mark.usefixtures('all_role_rights')

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def ws_a(db):
    return Workspace.objects.create(name='Workspace A', is_active=True)


@pytest.fixture
def ws_b(db):
    return Workspace.objects.create(name='Workspace B', is_active=True)


@pytest.fixture(autouse=True)
def clean_context():
    """Ensure context variable is cleared between tests."""
    deactivate_workspace()
    yield
    deactivate_workspace()


# ---------------------------------------------------------------------------
# 1. WorkspaceAwareManager.get_queryset — with / without context
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestWorkspaceAwareManagerGetQueryset:

    def test_unscoped_when_no_active_workspace(self, ws_a, ws_b):
        """Without an active workspace, manager returns unfiltered queryset."""
        qs = Workspace.objects.all()
        pks = list(qs.values_list('pk', flat=True))
        assert ws_a.pk in pks
        assert ws_b.pk in pks

    def test_scoped_when_active_workspace_set(self, ws_a, ws_b):
        """
        WorkspaceAwareManager on a workspace-scoped model filters by active workspace.
        We use PDFExportProcess directly for this.
        """
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess

        proc_a = PDFExportProcess.objects.create(
            workspace=ws_a,
            source_model='TestModel',
            source_id=1,
        )
        proc_b = PDFExportProcess.objects.create(
            workspace=ws_b,
            source_model='TestModel',
            source_id=2,
        )

        activate_workspace(ws_a)
        qs = PDFExportProcess.objects.all()
        pks = list(qs.values_list('pk', flat=True))
        assert proc_a.pk in pks
        assert proc_b.pk not in pks


# ---------------------------------------------------------------------------
# 2. raise_on_missing_context=True branch
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestRaiseOnMissingContext:

    def test_raises_when_no_context_and_flag_true(self):
        class StrictManager(WorkspaceAwareManager):
            raise_on_missing_context = True

        # Bind manager to PDFExportProcess temporarily
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess
        manager = StrictManager()
        manager.model = PDFExportProcess
        manager.auto_created = True
        manager._db = None
        manager._hints = {}

        with pytest.raises(WorkspaceContextMissing):
            manager.get_queryset()

    def test_no_raise_when_context_set(self, ws_a):
        class StrictManager(WorkspaceAwareManager):
            raise_on_missing_context = True

        from koalixcrm.core.models.pdf_export_process import PDFExportProcess
        manager = StrictManager()
        manager.model = PDFExportProcess
        manager.auto_created = True
        manager._db = None
        manager._hints = {}

        activate_workspace(ws_a)
        # Should not raise
        qs = manager.get_queryset()
        assert qs is not None


# ---------------------------------------------------------------------------
# 3. workspace_context() context manager
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestWorkspaceContextManager:

    def test_activates_workspace_inside_block(self, ws_a):
        assert get_active_workspace() is None
        with workspace_context(ws_a):
            assert get_active_workspace() == ws_a

    def test_deactivates_workspace_after_block(self, ws_a):
        with workspace_context(ws_a):
            pass
        assert get_active_workspace() is None

    def test_restores_previous_context_after_nested_exit(self, ws_a, ws_b):
        activate_workspace(ws_a)
        with workspace_context(ws_b):
            assert get_active_workspace() == ws_b
        assert get_active_workspace() == ws_a

    def test_deactivates_on_exception(self, ws_a):
        try:
            with workspace_context(ws_a):
                raise ValueError('oops')
        except ValueError:
            pass
        assert get_active_workspace() is None


# ---------------------------------------------------------------------------
# 4. WorkspaceContextMiddleware via RequestFactory
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestWorkspaceContextMiddleware:

    def _make_request(self, user, session_data=None):
        factory = RequestFactory()
        request = factory.get('/')
        request.user = user
        request.session = dict(session_data or {})
        return request

    def _run_middleware(self, request):
        from koalixcrm.core.middleware.workspace_context import (
            WorkspaceContextMiddleware,
        )

        responses = []

        def get_response(req):
            # Capture active workspace inside the view.
            from koalixcrm.core.managers.workspace_aware import get_active_workspace
            responses.append(get_active_workspace())
            return object()

        mw = WorkspaceContextMiddleware(get_response)
        mw(request)
        return responses[0] if responses else None

    def test_single_workspace_auto_activates(self, ws_a):
        from django.contrib.auth.models import Group

        from koalixcrm.core.models.access import Role, RoleInWorkspace

        user = User.objects.create_user(username='u_single', password='pass', is_staff=True)
        group = Group.objects.create(name=f'koalixcrm:{ws_a.pk}:g_single')
        user.groups.add(group)
        RoleInWorkspace.objects.create(group=group, workspace=ws_a, role=Role.VIEWER)

        request = self._make_request(user)
        active_in_view = self._run_middleware(request)

        assert active_in_view == ws_a
        assert request.active_workspace == ws_a
        assert request.session.get('active_workspace_id') == ws_a.pk

    def test_multiple_workspaces_picks_lowest_pk(self, ws_a, ws_b):
        from django.contrib.auth.models import Group

        from koalixcrm.core.models.access import Role, RoleInWorkspace

        user = User.objects.create_user(username='u_multi', password='pass', is_staff=True)
        for workspace in (ws_a, ws_b):
            group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:viewer')
            user.groups.add(group)
            RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.VIEWER)

        request = self._make_request(user)
        active_in_view = self._run_middleware(request)

        expected = ws_a if ws_a.pk < ws_b.pk else ws_b
        assert active_in_view == expected

    def test_no_workspaces_sets_none(self):
        user = User.objects.create_user(username='u_none', password='pass', is_staff=True)
        request = self._make_request(user)
        active_in_view = self._run_middleware(request)

        assert active_in_view is None
        assert request.active_workspace is None

    def test_session_workspace_id_used_when_valid(self, ws_a, ws_b):
        from django.contrib.auth.models import Group

        from koalixcrm.core.models.access import Role, RoleInWorkspace

        user = User.objects.create_user(username='u_session', password='pass', is_staff=True)
        for workspace in (ws_a, ws_b):
            group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:viewer')
            user.groups.add(group)
            RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.VIEWER)

        request = self._make_request(user, {'active_workspace_id': ws_b.pk})
        active_in_view = self._run_middleware(request)

        assert active_in_view == ws_b

    def test_unauthenticated_request_skipped(self):
        from django.contrib.auth.models import AnonymousUser

        from koalixcrm.core.middleware.workspace_context import (
            WorkspaceContextMiddleware,
        )

        called_with = []

        def get_response(req):
            called_with.append(getattr(req, 'active_workspace', 'NOT_SET'))
            return object()

        mw = WorkspaceContextMiddleware(get_response)
        factory = RequestFactory()
        request = factory.get('/')
        request.user = AnonymousUser()
        request.session = {}
        mw(request)

        # Middleware sets active_workspace=None on every request (including
        # anonymous) so viewsets can rely on the attribute always existing.
        assert called_with[0] is None


# ---------------------------------------------------------------------------
# 5. WorkspaceScopedModelAdmin.save_model — mismatched workspace raises
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestWorkspaceScopedModelAdminSaveModel:

    def _make_admin(self, model_class):
        from django.contrib.admin import ModelAdmin, site

        from koalixcrm.core.admin.workspace_scoped_admin import (
            WorkspaceScopedModelAdmin,
        )

        class ScopedAdmin(WorkspaceScopedModelAdmin, ModelAdmin):
            pass

        return ScopedAdmin(model_class, site)

    def test_save_assigns_workspace_when_none(self, ws_a):
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess

        admin = self._make_admin(PDFExportProcess)

        user = User.objects.create_user(username='u_save', password='pass', is_staff=True)
        factory = RequestFactory()
        request = factory.get('/')
        request.user = user
        request.active_workspace = ws_a

        obj = PDFExportProcess(source_model='Invoice', source_id=42)
        assert obj.workspace_id is None

        # We override super().save_model to avoid DB write in this unit test.
        from unittest.mock import patch
        with patch.object(type(admin).__mro__[-3], 'save_model', lambda *a, **k: None):
            admin.save_model(request, obj, None, False)

        assert obj.workspace_id == ws_a.id

    def test_save_raises_on_mismatched_workspace(self, ws_a, ws_b):
        from django.core.exceptions import PermissionDenied

        from koalixcrm.core.models.pdf_export_process import PDFExportProcess

        admin = self._make_admin(PDFExportProcess)

        user = User.objects.create_user(username='u_mismatch', password='pass', is_staff=True)
        factory = RequestFactory()
        request = factory.get('/')
        request.user = user
        request.active_workspace = ws_a  # active = ws_a

        obj = PDFExportProcess(source_model='Invoice', source_id=1)
        obj.workspace_id = ws_b.id  # but obj belongs to ws_b

        with pytest.raises(PermissionDenied):
            admin.save_model(request, obj, None, False)

    def test_superuser_cannot_save_into_another_workspace(self, ws_a, ws_b, admin_user):
        from django.core.exceptions import PermissionDenied

        from koalixcrm.core.models.pdf_export_process import PDFExportProcess

        admin_obj = self._make_admin(PDFExportProcess)

        request = RequestFactory().get('/')
        request.user = admin_user
        request.active_workspace = ws_a

        obj = PDFExportProcess(source_model='Invoice', source_id=1)
        obj.workspace_id = ws_b.id

        with pytest.raises(PermissionDenied):
            admin_obj.save_model(request, obj, None, False)


# ---------------------------------------------------------------------------
# 6. PDFExportProcess is workspace-scoped
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestPDFExportProcessWorkspaceScoped:

    def test_create_and_filter(self, ws_a, ws_b):
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess

        proc_a = PDFExportProcess.objects.create(
            workspace=ws_a,
            source_model='Invoice',
            source_id=10,
        )
        PDFExportProcess.objects.create(
            workspace=ws_b,
            source_model='Invoice',
            source_id=20,
        )

        activate_workspace(ws_a)
        qs = PDFExportProcess.objects.all()
        assert proc_a.pk in list(qs.values_list('pk', flat=True))

    def test_workspace_field_exists(self, ws_a):
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess

        proc = PDFExportProcess.objects.create(
            workspace=ws_a,
            source_model='Quotation',
            source_id=5,
        )
        proc.refresh_from_db()
        assert proc.workspace_id == ws_a.pk

    def test_visible_to_returns_correct_rows(self, ws_a, ws_b):
        from django.contrib.auth.models import Group

        from koalixcrm.core.models.access import Role, RoleInWorkspace
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess

        user = User.objects.create_user(username='u_visible', password='pass')
        group = Group.objects.create(name=f'koalixcrm:{ws_a.pk}:g_visible')
        user.groups.add(group)
        RoleInWorkspace.objects.create(group=group, workspace=ws_a, role=Role.VIEWER)

        proc_a = PDFExportProcess.objects.create(
            workspace=ws_a, source_model='M', source_id=1
        )
        proc_b = PDFExportProcess.objects.create(
            workspace=ws_b, source_model='M', source_id=2
        )

        visible = PDFExportProcess.objects.visible_to(user)
        pks = list(visible.values_list('pk', flat=True))
        assert proc_a.pk in pks
        assert proc_b.pk not in pks


# ---------------------------------------------------------------------------
# 7. Admin: every workspace-scoped model, seen by staff users
# ---------------------------------------------------------------------------

_CONFINED_ADMIN_MODELS = sorted(
    (model for model in admin.site._registry
     if reaches_workspace(model) and model.__name__ not in UNCONFINED_MODELS),
    key=lambda model: model._meta.label,
)


def _admin_url(model, view, *args):
    return reverse(f'admin:{model._meta.app_label}_{model._meta.model_name}_{view}', args=args)


def _listed(response):
    """Primary keys the changelist shows; a refusal or redirect shows none."""
    if response.status_code in (302, 403):
        return set()
    assert response.status_code == 200
    return {row.pk for row in response.context['cl'].result_list}


@pytest.fixture
def two_tenants(db, settings):
    # Read by the export changelist; only the service settings define it.
    settings.S3_MEDIA_BUCKET = 'media'
    return (
        Tenant(make_workspace('Workspace A'), 'own'),
        Tenant(make_workspace('Workspace B'), 'foreign'),
    )


@pytest.fixture
def member_of_a(client, two_tenants):
    user = make_member(two_tenants[0].workspace, username='staff', is_staff=True)
    client.force_login(user)
    return client


def test_admin_models_were_found():
    assert len(_CONFINED_ADMIN_MODELS) > 30


@pytest.mark.django_db
@pytest.mark.parametrize('model', _CONFINED_ADMIN_MODELS, ids=lambda model: model._meta.label)
def test_admin_is_confined_to_the_workspace(client, two_tenants, model):
    """A new admin page fails here until it has a builder and is confined, or
    is named in ``UNCONFINED_MODELS``."""
    own, foreign = two_tenants
    own_row, foreign_row = own[model.__name__], foreign[model.__name__]
    changelist = _admin_url(model, 'changelist')
    failures = []

    client.force_login(make_member(username='nowhere', is_staff=True))
    if _listed(client.get(changelist)) & {own_row.pk, foreign_row.pk}:
        failures.append('staff without a workspace sees rows')

    client.force_login(make_member(own.workspace, username='staff', is_staff=True))
    listed = _listed(client.get(changelist))
    if foreign_row.pk in listed:
        failures.append('member of A sees a row of B')
    # The own row is there, so that an empty list cannot pass this test.
    if own_row.pk not in listed:
        failures.append('member of A does not see the own row')
    if client.get(_admin_url(model, 'change', foreign_row.pk)).status_code == 200:
        failures.append('member of A opens a row of B')

    assert not failures, failures


@pytest.mark.django_db
@pytest.mark.parametrize('model_name', ['Location', 'Product', 'Contract', 'AttributeSet'])
def test_revoked_role_ends_admin_access(member_of_a, two_tenants, model_name):
    own = two_tenants[0]
    row = own[model_name]
    url = _admin_url(type(row), 'changelist')
    assert row.pk in _listed(member_of_a.get(url))

    RoleInWorkspace.objects.filter(workspace=own.workspace).delete()

    assert _listed(member_of_a.get(url)) == set()
    assert member_of_a.get(_admin_url(type(row), 'change', row.pk)).status_code != 200


# ---------------------------------------------------------------------------
# 8. Admin: inline rows and choice fields
# ---------------------------------------------------------------------------

def _inline_formset(prefix, rows):
    data = {
        f'{prefix}-TOTAL_FORMS': str(len(rows)),
        f'{prefix}-INITIAL_FORMS': '0',
        f'{prefix}-MIN_NUM_FORMS': '0',
        f'{prefix}-MAX_NUM_FORMS': '1000',
    }
    for index, row in enumerate(rows):
        data.update({f'{prefix}-{index}-{name}': value for name, value in row.items()})
    return data


def _form_errors(response):
    if response.status_code != 200:
        return None
    return (response.context['adminform'].form.errors,
            [formset.formset.errors for formset in response.context['inline_admin_formsets']])


@pytest.fixture(params=['member', 'superuser'])
def editor(request, client, two_tenants):
    """The admin client of a member of A, and of a superuser working in A."""
    if request.param == 'member':
        client.force_login(make_member(two_tenants[0].workspace, username='staff', is_staff=True))
    else:
        client.force_login(User.objects.create_superuser('root', 'root@example.com', 'x'))
        session = client.session
        session['active_workspace_id'] = two_tenants[0].workspace.pk
        session.save()
    client.raise_request_exception = False
    return client


@pytest.mark.django_db
def test_attribute_set_inline_rows_get_the_active_workspace(editor, two_tenants):
    own = two_tenants[0]
    data = {
        'workspace': own.workspace.pk, 'name': 'Created set', 'description': '',
        'classification_node': '', 'kind': '', 'product_family': '',
        **_inline_formset('set_groups', []),
        **_inline_formset('defaults', [
            {'attribute_definition': own['AttributeDefinition'].pk, 'default_value': '"text"'}]),
        **_inline_formset('validation_rules', [
            {'key': 'rule', 'name': 'Rule', 'order': '0', 'is_active': 'on', 'condition': '{"a": 1}',
             'then': '{"b": 2}'}]),
    }

    response = editor.post(_admin_url(AttributeSet, 'add'), data)

    assert response.status_code == 302, _form_errors(response)
    created = AttributeSet._base_manager.get(name='Created set')
    for model in (AttributeSetDefault, AttributeValidationRule):
        rows = model._base_manager.filter(attribute_set=created)
        assert [row.workspace_id for row in rows] == [own.workspace.pk], model.__name__


@pytest.mark.django_db
def test_bill_of_materials_inline_rows_get_the_active_workspace(editor, two_tenants):
    own = two_tenants[0]
    product = own.make(StandardProductTypeFactory, product_type_identifier='INLINE-BOM', title='Assembly',
                       kind=ProductKind.MANUFACTURED_GOOD)
    component = own.make(StandardProductTypeFactory, product_type_identifier='INLINE-COMP', title='Component')
    data = {
        'workspace': own.workspace.pk, 'product': product.pk, 'name': 'Created bom', 'description': '',
        'version': '1',
        **_inline_formset('items', [
            {'component_product': component.pk, 'quantity': '1', 'unit': StandardUnitFactory().pk,
             'scrap_pct': '', 'alternative_component': '', 'default_component_variant': ''}]),
    }

    response = editor.post(_admin_url(BillOfMaterials, 'add'), data)

    assert response.status_code == 302, _form_errors(response)
    items = BomItem._base_manager.filter(bill_of_materials__product=product)
    assert [item.workspace_id for item in items] == [own.workspace.pk]


def _offered(response, inline_model, field):
    if inline_model is None:
        queryset = response.context['adminform'].form.fields[field].queryset
    else:
        formset = next(f.formset for f in response.context['inline_admin_formsets']
                       if f.formset.model is inline_model)
        queryset = formset.empty_form.fields[field].queryset
    return {row.pk for row in queryset}


@pytest.mark.django_db
@pytest.mark.parametrize('page_model, inline_model, field, choice', [
    (AttributeSet, AttributeSetGroup, 'attribute_group', 'AttributeGroup'),
    (AttributeSet, AttributeSetDefault, 'attribute_definition', 'AttributeDefinition'),
    (Product, ProductAttributeString, 'attribute_definition', 'AttributeDefinition'),
    (AttributeDefinition, None, 'group', 'AttributeGroup'),
], ids=['set-group', 'set-default', 'product-value', 'definition-group'])
def test_admin_choices_hold_own_and_global_rows_only(
        member_of_a, two_tenants, page_model, inline_model, field, choice):
    own, foreign = two_tenants
    own_row, foreign_row = own[choice], foreign[choice]
    factory = StandardAttributeGroupFactory if choice == 'AttributeGroup' else StandardAttributeDefinitionFactory
    extra = {} if choice == 'AttributeGroup' else {'group': None}
    shared = factory(workspace=None, scope=AttributeScope.GLOBAL, key='shared-choice', **extra)

    response = member_of_a.get(_admin_url(page_model, 'add'))

    offered = _offered(response, inline_model, field)
    assert foreign_row.pk not in offered
    assert {own_row.pk, shared.pk} <= offered


def _attribute_set_data(workspace, name):
    return {
        'workspace': workspace.pk, 'name': name, 'description': '',
        'classification_node': '', 'kind': '', 'product_family': '',
        **_inline_formset('set_groups', []),
        **_inline_formset('defaults', []),
        **_inline_formset('validation_rules', [
            {'key': 'rule', 'name': 'Rule', 'order': '0', 'is_active': 'on', 'condition': '{"a": 1}',
             'then': '{"b": 2}'}]),
    }


@pytest.fixture
def superuser_in_a(client, two_tenants):
    client.force_login(User.objects.create_superuser('root', 'root@example.com', 'x'))
    session = client.session
    session['active_workspace_id'] = two_tenants[0].workspace.pk
    session.save()
    client.raise_request_exception = False
    return client


@pytest.mark.django_db
def test_superuser_adds_into_the_active_workspace(superuser_in_a, two_tenants):
    own, other = two_tenants

    response = superuser_in_a.post(
        _admin_url(AttributeSet, 'add'), _attribute_set_data(other.workspace, 'Posted for B'))

    assert response.status_code == 302, _form_errors(response)
    parent = AttributeSet._base_manager.get(name='Posted for B')
    rows = AttributeValidationRule._base_manager.filter(attribute_set=parent)
    assert parent.workspace_id == own.workspace.pk
    assert [(row.key, row.workspace_id) for row in rows] == [('rule', own.workspace.pk)]


def _definition_data(workspace, scope, key):
    return {
        'workspace': workspace.pk, 'scope': scope, 'key': key, 'canonical_key': '', 'label': key,
        'group': '', 'order': '0', 'data_type': 'string', 'unit': '', 'enum_values': '[]',
        'min_value': '', 'max_value': '', 'regex': '',
    }


def _group_data(workspace, scope, key):
    return {'workspace': workspace.pk, 'scope': scope, 'key': key, 'name': key, 'order': '0', 'description': ''}


@pytest.mark.django_db
@pytest.mark.parametrize('model, data', [(AttributeDefinition, _definition_data), (AttributeGroup, _group_data)],
                         ids=['definition', 'group'])
def test_superuser_chooses_the_scope(superuser_in_a, two_tenants, model, data):
    own, other = two_tenants

    added = superuser_in_a.post(_admin_url(model, 'add'), data(own.workspace, AttributeScope.GLOBAL, 'for-all'))
    assert added.status_code == 302, _form_errors(added)
    row = model._base_manager.get(key='for-all')
    assert (row.scope, row.workspace_id) == (AttributeScope.GLOBAL, None)

    changed = superuser_in_a.post(
        _admin_url(model, 'change', row.pk), data(other.workspace, AttributeScope.WORKSPACE, 'for-all'))
    assert changed.status_code == 302, _form_errors(changed)
    row = model._base_manager.get(pk=row.pk)
    assert (row.scope, row.workspace_id) == (AttributeScope.WORKSPACE, own.workspace.pk)


@pytest.mark.django_db
def test_inline_refuses_a_generic_reference_to_a_foreign_row(two_tenants):
    own, other = two_tenants
    parent = own['Product']
    request = RequestFactory().get('/')
    request.user = make_member(own.workspace, username='staff', is_staff=True)
    request.active_workspace = own.workspace
    formset_class = next(
        formset for formset, inline in admin.site._registry[Product].get_formsets_with_inlines(request, parent)
        if inline.model is ProductAttributeReference)
    definition = own['AttributeDefinition']

    def submitted(target):
        data = _inline_formset('references', [{
            'attribute_definition': definition.pk, 'variant': '',
            'content_type': ContentType.objects.get_for_model(target).pk, 'object_id': target.pk}])
        with workspace_context(own.workspace):
            formset = formset_class(data=data, instance=parent, prefix='references')
            formset.is_valid()
            return formset.errors[0]

    assert submitted(own['Party']) == {}
    assert 'object_id' in submitted(other['Party'])


@pytest.mark.django_db
def test_existing_parent_gives_its_inline_row_its_workspace(two_tenants):
    """The admin pages only open rows of the active workspace, so the formset
    is taken from the model admin, for a row of B while A is active."""
    own, other = two_tenants
    parent = other['AttributeSet']
    data = _attribute_set_data(other.workspace, parent.name)
    request = RequestFactory().post('/', data)
    request.user = User.objects.create_superuser('root', 'root@example.com', 'x')
    request.active_workspace = own.workspace
    model_admin = admin.site._registry[AttributeSet]

    formset_class = next(
        formset for formset, inline in model_admin.get_formsets_with_inlines(request, parent)
        if inline.model is AttributeValidationRule)
    formset = formset_class(data=data, instance=parent, prefix='validation_rules')

    assert formset.is_valid(), formset.errors
    assert [form.instance.workspace_id for form in formset.forms] == [other.workspace.pk]


# ---------------------------------------------------------------------------
# 9. Admin: document templates with their files
# ---------------------------------------------------------------------------

@pytest.fixture
def template_storage(monkeypatch):
    storage = InMemoryStorage()
    for name in ('xsl_file', 'fop_config_file', 'logo'):
        monkeypatch.setattr(DocumentTemplate._meta.get_field(name), 'storage', storage)
    return storage


def _template_data(title, **files):
    return {'title': title, **files, **_inline_formset('textparagraphindocumenttemplate_set', [])}


def _content(file):
    with file.open('rb') as stored_file:
        return stored_file.read()


@pytest.mark.django_db
def test_template_with_empty_optional_files_is_added_and_changed(editor, template_storage):
    upload = SimpleUploadedFile('sheet.xsl', b'<xsl/>')

    added = editor.post(_admin_url(InvoiceTemplate, 'add'), _template_data('new', xsl_file=upload))
    assert added.status_code == 302, _form_errors(added)
    template = InvoiceTemplate._base_manager.get(title='new')
    assert _content(template.xsl_file) == b'<xsl/>'

    changed = editor.post(_admin_url(InvoiceTemplate, 'change', template.pk), _template_data('renamed'))
    assert changed.status_code == 302, _form_errors(changed)

    replaced = editor.post(
        _admin_url(InvoiceTemplate, 'change', template.pk),
        _template_data('renamed', logo=SimpleUploadedFile('logo.png', b'picture')))
    assert replaced.status_code == 302, _form_errors(replaced)
    template = InvoiceTemplate._base_manager.get(pk=template.pk)
    assert (template.title, _content(template.xsl_file), _content(template.logo)) == ('renamed', b'<xsl/>', b'picture')


@pytest.mark.django_db
def test_template_with_a_missing_stored_file_can_be_changed(editor, two_tenants, template_storage):
    template = InvoiceTemplate._base_manager.create(
        workspace=two_tenants[0].workspace, title='old', xsl_file='xsl/gone.xsl')

    response = editor.post(_admin_url(InvoiceTemplate, 'change', template.pk), _template_data('renamed'))

    assert response.status_code == 302, _form_errors(response)
    assert InvoiceTemplate._base_manager.get(pk=template.pk).title == 'renamed'


def test_reference_check_leaves_an_upload_unread():
    upload = SimpleUploadedFile('sheet.xsl', b'<xsl/>')

    assert foreign_references(InvoiceTemplate, {'xsl_file': upload}, Workspace(pk=1)) == []
    assert upload.read() == b'<xsl/>'


# ---------------------------------------------------------------------------
# 10. Shared attribute definitions stay shared
# ---------------------------------------------------------------------------

def _global_definition(key='for-all'):
    return StandardAttributeDefinitionFactory(
        workspace=None, scope=AttributeScope.GLOBAL, key=key, group=None)


@pytest.mark.django_db
def test_global_definition_takes_a_global_group_only(superuser_in_a, two_tenants):
    own = two_tenants[0]
    shared_group = StandardAttributeGroupFactory(workspace=None, scope=AttributeScope.GLOBAL, key='shared')
    data = _definition_data(own.workspace, AttributeScope.GLOBAL, 'for-all')

    refused = superuser_in_a.post(
        _admin_url(AttributeDefinition, 'add'), {**data, 'group': own['AttributeGroup'].pk})

    assert refused.status_code == 200
    assert 'group' in refused.context['adminform'].form.errors
    assert not AttributeDefinition._base_manager.filter(key='for-all').exists()

    added = superuser_in_a.post(_admin_url(AttributeDefinition, 'add'), {**data, 'group': shared_group.pk})
    assert added.status_code == 302, _form_errors(added)


def _value_of(tenant, definition):
    ProductAttributeString._base_manager.create(
        workspace=tenant.workspace, product=tenant['Product'], attribute_definition=definition, value='x')


def _default_of(tenant, definition):
    AttributeSetDefault._base_manager.create(
        workspace=tenant.workspace, attribute_set=tenant['AttributeSet'], attribute_definition=definition,
        default_value='x')


@pytest.mark.django_db
@pytest.mark.parametrize('use', [_value_of, _default_of], ids=['value', 'set-default'])
def test_definition_used_elsewhere_stays_global(superuser_in_a, two_tenants, use):
    own, other = two_tenants
    definition = _global_definition()
    use(other, definition)
    url = _admin_url(AttributeDefinition, 'change', definition.pk)
    data = _definition_data(own.workspace, AttributeScope.WORKSPACE, 'for-all')

    response = superuser_in_a.post(url, data)

    assert response.status_code == 200
    errors = response.context['adminform'].form.errors
    assert 'scope' in errors
    assert other.workspace.name not in str(errors)
    assert AttributeDefinition._base_manager.get(pk=definition.pk).scope == AttributeScope.GLOBAL


@pytest.mark.django_db
def test_definition_used_in_the_own_workspace_only_can_leave_global(superuser_in_a, two_tenants):
    own = two_tenants[0]
    definition = _global_definition()
    _value_of(own, definition)

    response = superuser_in_a.post(
        _admin_url(AttributeDefinition, 'change', definition.pk),
        _definition_data(own.workspace, AttributeScope.WORKSPACE, 'for-all'))

    assert response.status_code == 302, _form_errors(response)

# -*- coding: utf-8 -*-
"""What each role may do with each model.

The table is written down here a second time, on purpose not derived from the
policies of the apps, so that a change of a policy shows up as a failing test.
"""
from __future__ import annotations

import pytest
from django.apps import apps
from django.contrib.auth.models import Group, User

from koalixcrm.core.checks import check_policies, policy_errors
from koalixcrm.core.managers.workspace_aware import workspace_context
from koalixcrm.core.models.access import Role, RoleInWorkspace
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.role_policy import (
    SYSTEM,
    koalixcrm_app_configs,
    own_rows_for_role,
    permissions_for_role,
)
from koalixcrm.core.role_projection import project_groups
from koalixcrm.shared.policy_table import NO, L, PolicyTable, row

ROLES = [
    'admin', 'sales', 'purchasing', 'warehouse', 'accounting', 'product_data', 'project_manager', 'employee',
    'viewer',
]
ACTIONS = {
    'V': {'view', 'add', 'change', 'delete'},
    'B': {'view', 'add', 'change'},
    'N': {'view', 'add'},
    'L': {'view'},
    '-': set(),
}
#: Own rows: the actions depend on the area.
OWN = {'Working times': ACTIONS['V'], 'PDF jobs': ACTIONS['L']}

#: area, levels in the order of ROLES, models
TABLE = [
    ('Contacts', 'V B B L B L L - L',
     'PartyIdentification Address Party PartyEmail PartyContact Organization PartyGroup PhoneNumber'),
    ('Contact assignments', 'V V V L V L L - L',
     'AddressAssignment EmailAssignment PhoneAssignment PartyGroupMembership OrganizationMembership '
     'OrganizationRelationship PartyRole'),
    ('Payment terms', 'V L L - B - - - L', 'CustomerBillingCycle'),
    ('Contracts', 'V B B L L - L - L', 'Contract'),
    ('Quotations and orders', 'V B L L L - L - L', 'Quotation SalesOrder'),
    ('Despatch advices', 'V B L B L - L - L', 'DespatchAdvice'),
    ('Invoices', 'V B L - B - L - L', 'Invoice'),
    ('Credit notes and reminders', 'V L - - B - - - L', 'CreditNote PaymentReminder'),
    ('Purchase orders', 'V - B L L - - - -', 'PurchaseOrder'),
    ('Products', 'V L L L L B L - L',
     'Product ProductVariant ProductFamily ServiceProfile ProductPassport BillOfMaterials'),
    ('Product details', 'V L L L L V L - L',
     'BomItem CurrencyTransform UnitTransform ProductTranslation ProductMedia ProductClassification '
     'ProductAttributeBool ProductAttributeDecimal ProductAttributeEnum ProductAttributeInt '
     'ProductAttributeReference ProductAttributeString UnitOfMeasureConversion'),
    ('Sales prices', 'V L L - L V L - L', 'PriceList ProductPrice Price CustomerGroupTransform'),
    ('Purchase prices', 'V - V L L L - - -', 'ProductSupply'),
    ('Attribute vocabulary', 'V L L L - L - - L',
     'AttributeSet AttributeSetGroup AttributeSetDefault AttributeValidationRule ProductAttributeMapping '
     'AttributeDefinition AttributeGroup'),
    ('Locations', 'V L L B L L - - L', 'Location RetentionPolicy'),
    ('Stock processes', 'V L L B L - - - L', 'HandlingUnit Batch SerialUnit GoodsReceipt ProductionOrder'),
    ('Stock process lines', 'V L L V L - - - L', 'GoodsReceiptLine ProductionOrderComponent'),
    ('Reservations and rentals', 'V B L B L - - - L', 'StockReservation RentalAssignment'),
    ('Stock movements', 'N L L N L - - - L', 'StockMovement'),
    ('Computed values', 'L L L L L L - - L',
     'OnHandRecord StockBalance BillOfMaterialsExplosion ProductAttributeMirror'),
    ('Projects', 'V L - - L - B L L', 'Project Task ReportingPeriod'),
    ('Project links', 'V L - - L - V L L', 'GenericProjectLink GenericTaskLink'),
    ('Estimations', 'V - - - L - V - -', 'Estimation Agreement'),
    ('Working times', 'V - - - L - B E -', 'Work'),
    ('People and rates', 'V - - - L - L - -', 'HumanResource ResourceManager Resource ResourcePrice'),
    ('Accounting', 'V - - - B - - - -',
     'Account Booking AccountingPeriod ProductCategory ProductCategoryAssignment TaxAccountAssignment '
     'AccountingSettings'),
    ('Subscriptions', 'V B - - L - - - L', 'Subscription'),
    ('Subscription events', 'V V - - L - - - L', 'SubscriptionEvent'),
    ('Subscription types', 'L L L L L L L L L', 'SubscriptionType'),
    ('Document templates', 'V L L L L - L - L',
     'TextParagraphInDocumentTemplate DocumentTemplate InvoiceTemplate QuotationTemplate '
     'DespatchAdviceTemplate CreditNoteTemplate PaymentReminderTemplate PurchaseOrderTemplate SalesOrderTemplate '
     'ProfitLossStatementTemplate BalanceSheetTemplate MonthlyProjectSummaryTemplate WorkReportTemplate '
     'TemplateSet'),
    ('User profiles', 'V - - - - - - - -',
     'UserExtension UserAddressAssignment UserPhoneAssignment UserEmailAssignment'),
    ('PDF jobs', 'L E E E E - E - E', 'PDFExportProcess'),
    ('Tax rates', 'V L L L B L L L L', 'Tax'),
    ('Shared master data', 'L L L L L L L L L',
     'Currency Unit Classification ClassificationNode MovementReasonCode AgreementStatus AgreementType '
     'EstimationStatus ProjectLinkType ProjectStatus ReportingPeriodStatus ResourceType TaskLinkType TaskStatus'),
    ('Roles in a workspace', 'L - - - - - - - -', 'RoleInWorkspace'),
    ('Superusers only', '- - - - - - - - -', 'Workspace OidcTenant ServiceAccountGrant WorkspaceSwitchEvent'),
]

DOCUMENTS = 'Quotation SalesOrder DespatchAdvice Invoice CreditNote PaymentReminder PurchaseOrder'.split()
#: These follow the right on the documents, respectively on the contract.
LINES = {
    **dict.fromkeys(
        'Position CommercialDocument CommercialDocumentPosition TextParagraphInCommercialDocument '
        'CommercialDocumentAddressAssignment CommercialDocumentPhoneAssignment CommercialDocumentEmailAssignment '
        'CommercialDocumentS3Media'.split(), DOCUMENTS),
    **dict.fromkeys(
        'ContractAddressAssignment ContractPhoneAssignment ContractEmailAssignment'.split(), ['Contract']),
}

MODELS = [model for _area, _levels, models in TABLE for model in models.split()] + list(LINES)


def _expected(role: str, model: str) -> set[str]:
    if model in LINES:
        of_documents = set().union(*(_expected(role, document) for document in LINES[model]))
        of_documents = {action.split('_')[0] for action in of_documents}
        if 'change' in of_documents:
            return {f'{action}_{model.lower()}' for action in ACTIONS['V']}
        return {f'view_{model.lower()}'} if 'view' in of_documents else set()
    area, levels = next((area, levels) for area, levels, models in TABLE if model in models.split())
    level = levels.split()[ROLES.index(role)]
    actions = OWN[area] if level == 'E' else ACTIONS[level]
    return {f'{action}_{model.lower()}' for action in actions}


def _koalixcrm_models() -> dict:
    return {model.__name__: model for config in koalixcrm_app_configs() for model in config.get_models()}


def test_the_roles_are_the_nine_of_the_table():
    assert sorted(Role.values) == sorted(ROLES)


def test_the_table_names_every_model_once():
    assert sorted(MODELS) == sorted(_koalixcrm_models())


@pytest.mark.parametrize('model', MODELS)
@pytest.mark.parametrize('role', ROLES)
def test_role_and_model(role, model):
    label = _koalixcrm_models()[model]._meta.app_label
    name = model.lower()
    codenames = {
        permission.partition('.')[2] for permission in permissions_for_role(role)
        if permission.startswith(f'{label}.')
    }
    granted = {codename for codename in codenames if codename.partition('_')[2] == name}

    assert granted == _expected(role, model)


def test_no_role_gets_a_right_outside_koalixcrm():
    labels = {config.label for config in koalixcrm_app_configs()}
    for role in ROLES:
        assert {permission.partition('.')[0] for permission in permissions_for_role(role)} <= labels


def test_own_rows():
    own = {role: own_rows_for_role(role) for role in ROLES}

    assert own['employee'] == {f'reporting.{action}_work' for action in ACTIONS['V']}
    for role in ('sales', 'purchasing', 'warehouse', 'accounting', 'project_manager', 'viewer'):
        assert own[role] == {'core.view_pdfexportprocess'}
    assert own['admin'] == own['product_data'] == frozenset()


def test_system_is_no_role():
    assert SYSTEM not in Role.values


@pytest.mark.django_db
@pytest.mark.parametrize('role', ROLES)
def test_a_member_has_exactly_the_rights_of_the_table(role):
    workspace = Workspace.objects.create(name='A')
    group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:test')
    user = User.objects.create_user(username='member')
    user.groups.add(group)
    RoleInWorkspace.objects.create(group=group, workspace=workspace, role=role)
    project_groups([group.pk])
    models = _koalixcrm_models()

    with workspace_context(workspace):
        granted = {
            f'{action}_{name.lower()}' for name, model in models.items() for action in ACTIONS['V']
            if user.has_perm(f'{model._meta.app_label}.{action}_{name.lower()}')
        }

    assert granted == set().union(*(_expected(role, name) for name in models))


def test_policies_pass_the_checks():
    assert check_policies(None) == []


def test_checks_name_missing_doubled_and_unknown_models():
    config = apps.get_app_config('subscriptions')
    table = PolicyTable(
        row('Subscription Nothing', L, L, L, L, L, L, L, L, L),
        row('Subscription', NO, NO, NO, NO, NO, NO, NO, NO, NO),
        system=('view_other',),
    )

    messages = [error.msg for error in policy_errors(config, table)]

    assert any('Subscription stands in 2 rows' in message for message in messages)
    assert any('SubscriptionEvent stands in 0 rows' in message for message in messages)
    assert any('SubscriptionType stands in 0 rows' in message for message in messages)
    assert any('unknown model nothing' in message for message in messages)
    assert any('unknown model other' in message for message in messages)


def test_check_names_an_app_without_policy(monkeypatch):
    monkeypatch.setattr('koalixcrm.core.checks.policy_module', lambda config: None)

    assert {error.id for error in check_policies(None)} == {'core.E012'}


def test_a_row_needs_a_level_per_role():
    with pytest.raises(ValueError):
        row('Subscription', L)

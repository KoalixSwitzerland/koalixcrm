# -*- coding: utf-8 -*-
"""Helpers for the tests of workspace separation and delete protection.

:class:`Tenant` builds one row of any model, together with everything that row
points at, inside one workspace. The existing factories are used wherever there
is one; every relation to workspace data is passed explicitly, because the
factories would otherwise fall back to the default workspace.

:func:`workspace_routes` walks the URL configuration, so that a view set added
later is covered by the route-walking tests without anybody listing it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Iterator

import pytest
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.test import Client
from django.urls import URLResolver, get_resolver
from rest_framework.test import APIClient

from koalixcrm.accounting.models import (
    Account,
    AccountingPeriod,
    AccountingSettings,
    Booking,
    ProductCategory,
    ProductCategoryAssignment,
    TaxAccountAssignment,
)
from koalixcrm.contacts.models.address_assignment import AddressAssignment
from koalixcrm.contacts.models.email_assignment import EmailAssignment
from koalixcrm.contacts.models.natural_person import PartyContact
from koalixcrm.contacts.models.organization_membership import OrganizationMembership
from koalixcrm.contacts.models.organization_relationship import OrganizationRelationship
from koalixcrm.contacts.models.party_email import PartyEmail
from koalixcrm.contacts.models.party_group_membership import PartyGroupMembership
from koalixcrm.contacts.models.party_identification import PartyIdentification
from koalixcrm.contacts.models.party_role import PartyRole
from koalixcrm.contacts.models.phone_assignment import PhoneAssignment
from koalixcrm.contacts.models.phone_number import PhoneNumber
from koalixcrm.contacts.tests.factories.contact_factory import StandardContactFactory
from koalixcrm.contacts.tests.factories.customer_billing_cycle_factory import StandardCustomerBillingCycleFactory
from koalixcrm.contacts.tests.factories.customer_group_factory import StandardCustomerGroupFactory
from koalixcrm.contacts.tests.factories.postal_address_factory import StandardPostalAddressFactory
from koalixcrm.contracts.models.commercial_document_media import CommercialDocumentS3Media
from koalixcrm.contracts.tests.factories.commercial_document_factory import StandardCommercialDocumentFactory
from koalixcrm.contracts.tests.factories.commercial_document_position_factory import (
    StandardCommercialDocumentPositionFactory,
)
from koalixcrm.contracts.tests.factories.contract_factory import StandardContractFactory
from koalixcrm.contracts.tests.factories.credit_note_factory import StandardCreditNoteFactory
from koalixcrm.contracts.tests.factories.despatch_advice_factory import StandardDespatchAdviceFactory
from koalixcrm.contracts.tests.factories.invoice_factory import StandardInvoiceFactory
from koalixcrm.contracts.tests.factories.payment_reminder_factory import StandardPaymentReminderFactory
from koalixcrm.contracts.tests.factories.purchase_order_factory import StandardPurchaseOrderFactory
from koalixcrm.contracts.tests.factories.quotation_factory import StandardQuotationFactory
from koalixcrm.contracts.tests.factories.sales_order_factory import StandardSalesOrderFactory
from koalixcrm.core import auth_backends
from koalixcrm.core.models.access import Role, RoleInWorkspace
from koalixcrm.core.models.pdf_export_process import PDFExportProcess
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.role_policy import SYSTEM, koalixcrm_app_labels
from koalixcrm.core.role_projection import project_groups
from koalixcrm.core.tests.factories.currency_factory import StandardCurrencyFactory
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.djangoUserExtension.models import (
    BalanceSheetTemplate,
    CreditNoteTemplate,
    DespatchAdviceTemplate,
    MonthlyProjectSummaryTemplate,
    PaymentReminderTemplate,
    ProfitLossStatementTemplate,
    PurchaseOrderTemplate,
    QuotationTemplate,
    SalesOrderTemplate,
    WorkReportTemplate,
)
from koalixcrm.djangoUserExtension.tests.factories.document_template_factory import StandardInvoiceTemplateFactory
from koalixcrm.djangoUserExtension.tests.factories.template_set_factory import StandardTemplateSetFactory
from koalixcrm.djangoUserExtension.tests.factories.user_extension_factory import StandardUserExtensionFactory
from koalixcrm.products.models.choices import AttributeDataType, ProductKind
from koalixcrm.products.models.product_attribute_mapping import ProductAttributeMapping
from koalixcrm.products.models.product_attribute_mirror import ProductAttributeMirror
from koalixcrm.products.models.product_media import ProductMedia
from koalixcrm.products.models.product_passport import ProductPassport
from koalixcrm.products.models.product_supply import ProductSupply
from koalixcrm.products.models.product_translation import ProductTranslation
from koalixcrm.products.models.service_profile import ServiceProfile
from koalixcrm.products.tests.factories.attribute_definition_factory import StandardAttributeDefinitionFactory
from koalixcrm.products.tests.factories.attribute_group_factory import StandardAttributeGroupFactory
from koalixcrm.products.tests.factories.attribute_set_default_factory import StandardAttributeSetDefaultFactory
from koalixcrm.products.tests.factories.attribute_set_factory import (
    StandardAttributeSetFactory,
    StandardAttributeSetGroupFactory,
)
from koalixcrm.products.tests.factories.attribute_validation_rule_factory import StandardAttributeValidationRuleFactory
from koalixcrm.products.tests.factories.bill_of_materials_factory import (
    StandardBillOfMaterialsFactory,
    StandardBomItemFactory,
)
from koalixcrm.products.tests.factories.classification_factory import StandardClassificationNodeFactory
from koalixcrm.products.tests.factories.customer_group_transform_factory import StandardCustomerGroupTransformFactory
from koalixcrm.products.tests.factories.price_list_factory import StandardPriceListFactory
from koalixcrm.products.tests.factories.product_attribute_value_factories import (
    StandardProductAttributeBoolFactory,
    StandardProductAttributeDecimalFactory,
    StandardProductAttributeEnumFactory,
    StandardProductAttributeIntFactory,
    StandardProductAttributeReferenceFactory,
    StandardProductAttributeStringFactory,
)
from koalixcrm.products.tests.factories.product_classification_factory import StandardProductClassificationFactory
from koalixcrm.products.tests.factories.product_family_factory import StandardProductFamilyFactory
from koalixcrm.products.tests.factories.product_price_factory import StandardPriceFactory
from koalixcrm.products.tests.factories.product_type_factory import StandardProductTypeFactory
from koalixcrm.products.tests.factories.product_variant_factory import StandardProductVariantFactory
from koalixcrm.products.tests.factories.unit_of_measure_conversion_factory import (
    StandardUnitOfMeasureConversionFactory,
)
from koalixcrm.reporting.tests.factories.agreement_factory import StandardAgreementToTaskFactory
from koalixcrm.reporting.tests.factories.agreement_status_factory import AgreedAgreementStatusFactory
from koalixcrm.reporting.tests.factories.agreement_type_factory import StandardAgreementTypeFactory
from koalixcrm.reporting.tests.factories.estimation_factory import StandardEstimationToTaskFactory
from koalixcrm.reporting.tests.factories.estimation_status_factory import StartedEstimationStatusFactory
from koalixcrm.reporting.tests.factories.human_resource_factory import StandardHumanResourceFactory
from koalixcrm.reporting.tests.factories.project_factory import StandardProjectFactory
from koalixcrm.reporting.tests.factories.reporting_period_factory import StandardReportingPeriodFactory
from koalixcrm.reporting.tests.factories.resource_factory import StandardResourceFactory
from koalixcrm.reporting.tests.factories.resource_manager_factory import StandardResourceManagerFactory
from koalixcrm.reporting.tests.factories.resource_price_factory import StandardResourcePriceFactory
from koalixcrm.reporting.tests.factories.task_factory import StandardTaskFactory
from koalixcrm.reporting.tests.factories.work_factory import StandardWorkFactory
from koalixcrm.stock.models.bill_of_materials_explosion import BillOfMaterialsExplosion
from koalixcrm.stock.tests.factories.batch_factory import StandardBatchFactory
from koalixcrm.stock.tests.factories.goods_receipt_factory import (
    StandardGoodsReceiptFactory,
    StandardGoodsReceiptLineFactory,
)
from koalixcrm.stock.tests.factories.handling_unit_factory import StandardHandlingUnitFactory
from koalixcrm.stock.tests.factories.location_factory import StandardLocationFactory
from koalixcrm.stock.tests.factories.on_hand_record_factory import StandardOnHandRecordFactory
from koalixcrm.stock.tests.factories.production_order_factory import StandardProductionOrderFactory
from koalixcrm.stock.tests.factories.rental_assignment_factory import StandardRentalAssignmentFactory
from koalixcrm.stock.tests.factories.retention_policy_factory import StandardRetentionPolicyFactory
from koalixcrm.stock.tests.factories.serial_unit_factory import StandardSerialUnitFactory
from koalixcrm.stock.tests.factories.stock_balance_factory import StandardStockBalanceFactory
from koalixcrm.stock.tests.factories.stock_movement_factory import StandardStockMovementFactory
from koalixcrm.stock.tests.factories.stock_reservation_factory import (
    RentalStockReservationFactory,
    StandardStockReservationFactory,
)
from koalixcrm.subscriptions.models.subscription import Subscription
from koalixcrm.subscriptions.models.subscription_type import SubscriptionType

# ---------------------------------------------------------------------------
# users and clients
# ---------------------------------------------------------------------------

def make_workspace(name: str) -> Workspace:
    return Workspace.objects.create(name=name, is_active=True)


def grant_all_role_rights(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let every role cover every model permission of koalixcrm.

    For tests of something else than the rights of the roles, together with
    :func:`make_member`: a refusal can then only come from what is tested,
    never from a right that the role does not have. The role backend stays in
    place, so a request without a workspace is still refused.
    """
    real = auth_backends.permissions_for_role

    def everything(role: str) -> frozenset[str]:
        if role == SYSTEM:
            return real(role)
        return frozenset(
            f'{app_label}.{codename}' for app_label, codename in Permission.objects.filter(
                content_type__app_label__in=koalixcrm_app_labels(),
            ).values_list('content_type__app_label', 'codename'))

    monkeypatch.setattr(auth_backends, 'permissions_for_role', everything)


def make_member(*workspaces: Workspace, username: str = 'member', **user_fields: Any) -> User:
    """A non-superuser holding every model permission and a role in ``workspaces``.

    A test module using this needs the fixture ``all_role_rights``,, or the
    role narrows the permissions.
    """
    user = User.objects.create_user(username=username, password='pw', **user_fields)
    user.user_permissions.set(Permission.objects.all())
    for workspace in workspaces:
        group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:{username}')
        user.groups.add(group)
        RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.ADMIN)
    return user


def role_user(workspace: Workspace, *roles: str, username: str | None = None) -> User:
    """A staff user with the rights of ``roles`` in ``workspace`` and no others."""
    username = username or 'user-' + '-'.join(roles)
    user = User.objects.create_user(username=username, password='pw', is_staff=True)
    for role in roles:
        group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:{username}-{role}')
        user.groups.add(group)
        RoleInWorkspace.objects.create(group=group, workspace=workspace, role=role)
        project_groups([group.pk])
    return user


def admin_client(user: User) -> Client:
    """A client logged into the admin."""
    client = Client()
    client.force_login(user)
    return client


def api_client(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    # A server error must show up as status 500 in the assertion message.
    client.raise_request_exception = False
    return client


def stored(obj: Any) -> Any:
    """The row as it is in the database, past every workspace filter."""
    return type(obj)._base_manager.get(pk=obj.pk)


def exists(obj: Any) -> bool:
    return type(obj)._base_manager.filter(pk=obj.pk).exists()


# ---------------------------------------------------------------------------
# objects of one workspace
# ---------------------------------------------------------------------------

_BUILDERS: dict[str, Callable[['Tenant'], Any]] = {}


def _builder(name: str) -> Callable[[Callable[['Tenant'], Any]], Callable[['Tenant'], Any]]:
    def register(function: Callable[['Tenant'], Any]) -> Callable[['Tenant'], Any]:
        _BUILDERS[name] = function
        return function
    return register


class Tenant:
    """Lazily built, cached rows of one workspace, addressed by model name."""

    def __init__(self, workspace: Workspace, tag: str) -> None:
        self.workspace = workspace
        self.tag = tag
        self._cache: dict[str, Any] = {}

    def __getitem__(self, model_name: str) -> Any:
        if model_name not in self._cache:
            self._cache[model_name] = _BUILDERS[model_name](self)
        return self._cache[model_name]

    def make(self, factory: Any, **kwargs: Any) -> Any:
        return factory(workspace=self.workspace, **kwargs)

    def create(self, model: Any, **kwargs: Any) -> Any:
        return model._base_manager.create(workspace=self.workspace, **kwargs)

    def user(self, suffix: str = 'staff') -> User:
        user, _ = User.objects.get_or_create(username=f'{suffix}_{self.tag}', defaults={'is_staff': True})
        return user


# contacts
@_builder('CustomerBillingCycle')
def _billing_cycle(t: Tenant) -> Any:
    return t.make(StandardCustomerBillingCycleFactory, name=f'cycle {t.tag}')


@_builder('Party')
def _party(t: Tenant) -> Any:
    return stored(t['Organization']).party_ptr


@_builder('Organization')
def _organization(t: Tenant) -> Any:
    return t.make(StandardContactFactory, display_name=f'Organization {t.tag}', last_modified_by=t.user())


@_builder('PartyContact')
def _party_contact(t: Tenant) -> Any:
    return t.create(PartyContact, display_name=f'Person {t.tag}', given_name='Pat', family_name=t.tag,
                    last_modified_by=t.user())


@_builder('PartyIdentification')
def _party_identification(t: Tenant) -> Any:
    return t.create(PartyIdentification, party=t['Party'], scheme='VAT', value=f'ID-{t.tag}')


@_builder('PartyRole')
def _party_role(t: Tenant) -> Any:
    return t.create(PartyRole, party=t['Party'], role_type='customer', valid_from='2020-01-01')


@_builder('OrganizationMembership')
def _membership(t: Tenant) -> Any:
    return t.create(OrganizationMembership, contact=t['PartyContact'], organization=t['Organization'])


@_builder('OrganizationRelationship')
def _relationship(t: Tenant) -> Any:
    child = t.make(StandardContactFactory, display_name=f'Child {t.tag}', last_modified_by=t.user())
    return t.create(OrganizationRelationship, parent=t['Organization'], child=child,
                    relationship_type='subsidiary')


@_builder('Address')
def _address(t: Tenant) -> Any:
    return t.make(StandardPostalAddressFactory, street=f'Street {t.tag}')


@_builder('PhoneNumber')
def _phone(t: Tenant) -> Any:
    return t.create(PhoneNumber, phone_e164='+41440000000')


@_builder('PartyEmail')
def _email(t: Tenant) -> Any:
    return t.create(PartyEmail, email=f'mail@{t.tag}.example.com')


@_builder('AddressAssignment')
def _address_assignment(t: Tenant) -> Any:
    return t.create(AddressAssignment, party=t['Party'], address=t['Address'], purpose='billing')


@_builder('PhoneAssignment')
def _phone_assignment(t: Tenant) -> Any:
    return t.create(PhoneAssignment, party=t['Party'], phone=t['PhoneNumber'], purpose='billing')


@_builder('EmailAssignment')
def _email_assignment(t: Tenant) -> Any:
    return t.create(EmailAssignment, party=t['Party'], email=t['PartyEmail'], purpose='billing')


@_builder('PartyGroup')
def _party_group(t: Tenant) -> Any:
    return t.make(StandardCustomerGroupFactory, name=f'Party group {t.tag}')


@_builder('PartyGroupMembership')
def _party_group_membership(t: Tenant) -> Any:
    return t.create(PartyGroupMembership, party=t['Party'], party_group=t['PartyGroup'])


# products
@_builder('Product')
def _product(t: Tenant) -> Any:
    product = t.make(StandardProductTypeFactory, product_type_identifier=f'P-{t.tag}', title=f'Product {t.tag}',
                     last_modified_by=t.user())
    # Every product has a variant.
    t.make(StandardProductVariantFactory, product=product, sku=f'SKU-{t.tag}')
    return product


@_builder('ProductFamily')
def _product_family(t: Tenant) -> Any:
    return t.make(StandardProductFamilyFactory, name=f'Family {t.tag}')


@_builder('ProductVariant')
def _variant(t: Tenant) -> Any:
    return t['Product'].variants.get()


@_builder('ProductTranslation')
def _translation(t: Tenant) -> Any:
    return t.create(ProductTranslation, product=t['Product'], language_code='de', name=f'Titel {t.tag}')


@_builder('ProductMedia')
def _media(t: Tenant) -> Any:
    return t.create(ProductMedia, product=t['Product'], media_type='image', object_key=f'media/{t.tag}.jpg')


@_builder('ProductPrice')
def _price(t: Tenant) -> Any:
    return t.make(StandardPriceFactory, variant=t['ProductVariant'], party_group=t['PartyGroup'])


@_builder('CustomerGroupTransform')
def _group_transform(t: Tenant) -> Any:
    to_group = t.make(StandardCustomerGroupFactory, name=f'Target group {t.tag}')
    return t.make(StandardCustomerGroupTransformFactory, from_party_group=t['PartyGroup'],
                  to_party_group=to_group, product_type=t['Product'])


@_builder('ProductClassification')
def _product_classification(t: Tenant) -> Any:
    return t.make(StandardProductClassificationFactory, product=t['Product'],
                  classification_node=StandardClassificationNodeFactory(code=f'node-{t.tag}'))


@_builder('AttributeGroup')
def _attribute_group(t: Tenant) -> Any:
    return t.make(StandardAttributeGroupFactory, key=f'group-{t.tag}', name=f'Group {t.tag}')


@_builder('AttributeDefinition')
def _attribute_definition(t: Tenant) -> Any:
    return t.make(StandardAttributeDefinitionFactory, key=f'key_{t.tag}', label=f'Definition {t.tag}',
                  data_type=AttributeDataType.STRING, enum_values=[], group=t['AttributeGroup'])


@_builder('AttributeSet')
def _attribute_set(t: Tenant) -> Any:
    return t.make(StandardAttributeSetFactory, name=f'Set {t.tag}')


@_builder('AttributeSetGroup')
def _attribute_set_group(t: Tenant) -> Any:
    return StandardAttributeSetGroupFactory(attribute_set=t['AttributeSet'], attribute_group=t['AttributeGroup'])


@_builder('AttributeSetDefault')
def _attribute_set_default(t: Tenant) -> Any:
    return t.make(StandardAttributeSetDefaultFactory, attribute_set=t['AttributeSet'],
                  attribute_definition=t['AttributeDefinition'])


@_builder('AttributeValidationRule')
def _rule(t: Tenant) -> Any:
    return t.make(StandardAttributeValidationRuleFactory, attribute_set=t['AttributeSet'])


@_builder('ProductAttributeMapping')
def _mapping(t: Tenant) -> Any:
    return t.create(ProductAttributeMapping, source_standard='etim', source_attribute_id=f'EF-{t.tag}',
                    canonical_key='koalix.shelf_life_days')


@_builder('ProductAttributeMirror')
def _mirror(t: Tenant) -> Any:
    mirror, _ = ProductAttributeMirror._base_manager.get_or_create(
        product=t['Product'], variant=None, defaults={'workspace': t.workspace, 'data': {}})
    return mirror


def _value(t: Tenant, factory: Any, **kwargs: Any) -> Any:
    return t.make(factory, product=t['Product'], attribute_definition=t['AttributeDefinition'], **kwargs)


@_builder('ProductAttributeString')
def _value_string(t: Tenant) -> Any:
    return _value(t, StandardProductAttributeStringFactory)


@_builder('ProductAttributeInt')
def _value_int(t: Tenant) -> Any:
    return _value(t, StandardProductAttributeIntFactory)


@_builder('ProductAttributeDecimal')
def _value_decimal(t: Tenant) -> Any:
    return _value(t, StandardProductAttributeDecimalFactory)


@_builder('ProductAttributeBool')
def _value_bool(t: Tenant) -> Any:
    return _value(t, StandardProductAttributeBoolFactory)


@_builder('ProductAttributeEnum')
def _value_enum(t: Tenant) -> Any:
    return _value(t, StandardProductAttributeEnumFactory)


@_builder('ProductAttributeReference')
def _value_reference(t: Tenant) -> Any:
    product = t['Product']
    return _value(t, StandardProductAttributeReferenceFactory,
                  content_type=ContentType.objects.get_for_model(product), object_id=product.pk)


@_builder('PriceList')
def _price_list(t: Tenant) -> Any:
    return t.make(StandardPriceListFactory, name=f'Price list {t.tag}')


@_builder('UnitOfMeasureConversion')
def _conversion(t: Tenant) -> Any:
    return t.make(StandardUnitOfMeasureConversionFactory, product=t['Product'])


@_builder('ProductSupply')
def _supply(t: Tenant) -> Any:
    return t.create(ProductSupply, product=t['Product'], supplier=t['Party'])


@_builder('BillOfMaterials')
def _bom(t: Tenant) -> Any:
    parent = t.make(StandardProductTypeFactory, product_type_identifier=f'BOM-{t.tag}',
                    kind=ProductKind.MANUFACTURED_GOOD, last_modified_by=t.user())
    return t.make(StandardBillOfMaterialsFactory, product=parent)


@_builder('BomItem')
def _bom_item(t: Tenant) -> Any:
    component = t.make(StandardProductTypeFactory, product_type_identifier=f'COMP-{t.tag}',
                       kind=ProductKind.RAW_MATERIAL, last_modified_by=t.user())
    return t.make(StandardBomItemFactory, bill_of_materials=t['BillOfMaterials'], component_product=component)


@_builder('ServiceProfile')
def _service_profile(t: Tenant) -> Any:
    product = t.make(StandardProductTypeFactory, product_type_identifier=f'SRV-{t.tag}',
                     kind=ProductKind.SERVICE, last_modified_by=t.user())
    return t.create(ServiceProfile, product=product, billing_model='hourly', deliverable=f'Work {t.tag}')


@_builder('ProductPassport')
def _passport(t: Tenant) -> Any:
    return t.create(ProductPassport, product=t['Product'], passport_data={'origin': t.tag})


# stock
@_builder('Location')
def _location(t: Tenant) -> Any:
    return t.make(StandardLocationFactory, code=f'LOC-{t.tag}', name=f'Location {t.tag}')


@_builder('HandlingUnit')
def _handling_unit(t: Tenant) -> Any:
    return t.make(StandardHandlingUnitFactory, location=t['Location'])


@_builder('Batch')
def _batch(t: Tenant) -> Any:
    return t.make(StandardBatchFactory, variant=t['ProductVariant'], batch_number=f'BATCH-{t.tag}')


@_builder('SerialUnit')
def _serial_unit(t: Tenant) -> Any:
    return t.make(StandardSerialUnitFactory, variant=t['ProductVariant'], serial_number=f'SN-{t.tag}')


@_builder('OnHandRecord')
def _on_hand(t: Tenant) -> Any:
    return t.make(StandardOnHandRecordFactory, variant=t['ProductVariant'], location=t['Location'])


@_builder('RetentionPolicy')
def _retention(t: Tenant) -> Any:
    return t.make(StandardRetentionPolicyFactory)


@_builder('StockMovement')
def _movement(t: Tenant) -> Any:
    return t.make(StandardStockMovementFactory, variant=t['ProductVariant'], destination_location=t['Location'])


@_builder('StockBalance')
def _balance(t: Tenant) -> Any:
    return t.make(StandardStockBalanceFactory, variant=t['ProductVariant'], location=t['Location'])


@_builder('StockReservation')
def _reservation(t: Tenant) -> Any:
    return t.make(StandardStockReservationFactory, variant=t['ProductVariant'])


@_builder('RentalAssignment')
def _rental(t: Tenant) -> Any:
    reservation = t.make(RentalStockReservationFactory, variant=t['ProductVariant'],
                         serial_unit=t['SerialUnit'], status='FULFILLED')
    return StandardRentalAssignmentFactory(reservation=reservation, party=t['Party'])


@_builder('GoodsReceipt')
def _goods_receipt(t: Tenant) -> Any:
    return t.make(StandardGoodsReceiptFactory, supplier_party=t['Party'])


@_builder('GoodsReceiptLine')
def _goods_receipt_line(t: Tenant) -> Any:
    return t.make(StandardGoodsReceiptLineFactory, goods_receipt=t['GoodsReceipt'], variant=t['ProductVariant'])


@_builder('ProductionOrder')
def _production_order(t: Tenant) -> Any:
    return t.make(StandardProductionOrderFactory, bill_of_materials=t['BillOfMaterials'])


@_builder('BillOfMaterialsExplosion')
def _explosion(t: Tenant) -> Any:
    item = t['BomItem']
    return t.create(BillOfMaterialsExplosion, bill_of_materials=item.bill_of_materials, bom_item=item,
                    bom_version=1, depth=1, effective_qty=2, uom=item.unit)


# contracts and templates
@_builder('TemplateSet')
def _template_set(t: Tenant) -> Any:
    return t.make(StandardTemplateSetFactory, title=f'Template set {t.tag}')


@_builder('DocumentTemplate')
def _document_template(t: Tenant) -> Any:
    template = t.make(StandardInvoiceTemplateFactory, title=f'Template {t.tag}')
    return stored(template).documenttemplate_ptr


@_builder('UserExtension')
def _user_extension(t: Tenant) -> Any:
    return t.make(StandardUserExtensionFactory, user=t.user('extension'), default_template_set=t['TemplateSet'])


@_builder('Contract')
def _contract(t: Tenant) -> Any:
    return t.make(StandardContractFactory, buyer_party=t['Party'], staff=t.user(), last_modified_by=t.user(),
                  default_template_set=t['TemplateSet'], description=f'Contract {t.tag}')


def _document(t: Tenant, factory: Any, **kwargs: Any) -> Any:
    return t.make(factory, contract=t['Contract'], party=t['Party'], staff=t.user(), last_modified_by=t.user(),
                  template_set=t['DocumentTemplate'], description=f'Document {t.tag}', **kwargs)


_DOCUMENT_FACTORIES = {
    'CommercialDocument': StandardCommercialDocumentFactory,
    'Invoice': StandardInvoiceFactory,
    'Quotation': StandardQuotationFactory,
    'PurchaseOrder': StandardPurchaseOrderFactory,
    'SalesOrder': StandardSalesOrderFactory,
    'DespatchAdvice': StandardDespatchAdviceFactory,
    'PaymentReminder': StandardPaymentReminderFactory,
    'CreditNote': StandardCreditNoteFactory,
}
for _name, _factory in _DOCUMENT_FACTORIES.items():
    _BUILDERS[_name] = lambda t, factory=_factory: _document(t, factory)


@_builder('CommercialDocumentPosition')
def _position(t: Tenant) -> Any:
    return t.make(StandardCommercialDocumentPositionFactory, commercial_document=t['Quotation'],
                  product_type=t['Product'])


@_builder('CommercialDocumentS3Media')
def _document_media(t: Tenant) -> Any:
    return t.create(CommercialDocumentS3Media, commercial_document=t['Quotation'],
                    s3_url=f's3://bucket/{t.tag}.pdf')


@_builder('PDFExportProcess')
def _export(t: Tenant) -> Any:
    return t.create(PDFExportProcess, source_model='Invoice', source_id=1,
                    result_url=f'http://storage/{t.tag}.pdf')


# reporting
@_builder('Project')
def _project(t: Tenant) -> Any:
    return t.make(StandardProjectFactory, project_name=f'Project {t.tag}', project_manager=t.user(),
                  last_modified_by=t.user(), default_template_set=t['TemplateSet'])


@_builder('Task')
def _task(t: Tenant) -> Any:
    return t.make(StandardTaskFactory, project=t['Project'], title=f'Task {t.tag}')


@_builder('ReportingPeriod')
def _period(t: Tenant) -> Any:
    return t.make(StandardReportingPeriodFactory, project=t['Project'], title=f'Period {t.tag}')


@_builder('ResourceManager')
def _resource_manager(t: Tenant) -> Any:
    return t.make(StandardResourceManagerFactory, user=t['UserExtension'])


@_builder('Resource')
def _resource(t: Tenant) -> Any:
    return t.make(StandardResourceFactory, resource_manager=t['ResourceManager'])


@_builder('HumanResource')
def _human_resource(t: Tenant) -> Any:
    return t.make(StandardHumanResourceFactory, user=t['UserExtension'], resource_manager=t['ResourceManager'])


@_builder('ResourcePrice')
def _resource_price(t: Tenant) -> Any:
    return t.make(StandardResourcePriceFactory, resource=t['Resource'], party_group=t['PartyGroup'])


@_builder('Agreement')
def _agreement(t: Tenant) -> Any:
    return t.make(StandardAgreementToTaskFactory, task=t['Task'], resource=t['Resource'], costs=t['ResourcePrice'],
                  status=AgreedAgreementStatusFactory(), type=StandardAgreementTypeFactory())


@_builder('Estimation')
def _estimation(t: Tenant) -> Any:
    return t.make(StandardEstimationToTaskFactory, task=t['Task'], resource=t['Resource'],
                  reporting_period=t['ReportingPeriod'], status=StartedEstimationStatusFactory())


@_builder('Work')
def _work(t: Tenant) -> Any:
    return t.make(StandardWorkFactory, human_resource=t['HumanResource'], task=t['Task'],
                  reporting_period=t['ReportingPeriod'])


@_builder('GenericProjectLink')
def _project_link(t: Tenant) -> Any:
    from koalixcrm.reporting.models.generic_project_link import GenericProjectLink
    from koalixcrm.reporting.tests.factories.project_link_type_factory import RelatedToProjectLinkTypeFactory

    task = t['Task']
    return t.create(GenericProjectLink, project=t['Project'], project_link_type=RelatedToProjectLinkTypeFactory(),
                    content_type=ContentType.objects.get_for_model(task), object_id=task.pk,
                    last_modified_by=t.user())


@_builder('GenericTaskLink')
def _task_link(t: Tenant) -> Any:
    from koalixcrm.reporting.models.generic_task_link import GenericTaskLink
    from koalixcrm.reporting.tests.factories.task_link_type_factory import RelatedToTaskLinkTypeFactory

    project = t['Project']
    return t.create(GenericTaskLink, task=t['Task'], task_link_type=RelatedToTaskLinkTypeFactory(),
                    content_type=ContentType.objects.get_for_model(project), object_id=project.pk,
                    last_modified_by=t.user())


@_builder('UnitTransform')
def _unit_transform(t: Tenant) -> Any:
    from koalixcrm.core.tests.factories.unit_transform_factory import StandardUnitTransformFactory

    # The factory is a get-or-create on the units alone, so each tenant gets its own pair.
    return StandardUnitTransformFactory(
        product_type=t['Product'],
        from_unit=StandardUnitFactory(short_name=f'f-{t.tag}'), to_unit=StandardUnitFactory(short_name=f't-{t.tag}'))


@_builder('CurrencyTransform')
def _currency_transform(t: Tenant) -> Any:
    from koalixcrm.core.models.currency_transform import CurrencyTransform
    from koalixcrm.core.tests.factories.currency_factory import (
        SecondStandardCurrencyFactory,
        StandardCurrencyFactory,
    )

    return CurrencyTransform.objects.create(
        product_type=t['Product'], from_currency=StandardCurrencyFactory(),
        to_currency=SecondStandardCurrencyFactory(), factor=2)


@_builder('InvoiceTemplate')
def _invoice_template(t: Tenant) -> Any:
    return t.make(StandardInvoiceTemplateFactory, title=f'Invoice template {t.tag}')


for _model in (
        QuotationTemplate, DespatchAdviceTemplate, PaymentReminderTemplate, PurchaseOrderTemplate,
        SalesOrderTemplate, ProfitLossStatementTemplate, BalanceSheetTemplate, MonthlyProjectSummaryTemplate,
        WorkReportTemplate, CreditNoteTemplate):
    _BUILDERS[_model.__name__] = lambda t, model=_model: t.create(
        model, title=f'{model.__name__} {t.tag}', xsl_file='x.xsl', fop_config_file='x.xml', logo='x.jpg')


@_builder('UserAddressAssignment')
def _user_address(t: Tenant) -> Any:
    from koalixcrm.djangoUserExtension.models.user_extension import UserAddressAssignment

    return t.create(UserAddressAssignment, user=t.user('contact'), address=t['Address'], purpose='billing')


@_builder('UserPhoneAssignment')
def _user_phone(t: Tenant) -> Any:
    from koalixcrm.djangoUserExtension.models.user_extension import UserPhoneAssignment

    return t.create(UserPhoneAssignment, user=t.user('contact'), phone_number=t['PhoneNumber'], purpose='billing')


@_builder('UserEmailAssignment')
def _user_email(t: Tenant) -> Any:
    from koalixcrm.djangoUserExtension.models.user_extension import UserEmailAssignment

    return t.create(UserEmailAssignment, user=t.user('contact'), email=t['PartyEmail'], purpose='billing')


# subscriptions
@_builder('SubscriptionType')
def _subscription_type(t: Tenant) -> Any:
    return SubscriptionType.objects.create(product_type=t['Product'])


@_builder('Subscription')
def _subscription(t: Tenant) -> Any:
    return Subscription.objects.create(contract=t['Contract'], subscription_type=t['SubscriptionType'])


# accounting
def _account(t: Tenant, number: int, kind: str, **values: Any) -> Any:
    return t.create(
        Account, account_number=number, title=f'{t.tag} {number}', account_type=kind,
        is_open_reliabilities_account=False, is_open_interest_account=False,
        is_product_inventory_activa=False, is_a_customer_payment_account=False, **values)


@_builder('Account')
def _asset_account(t: Tenant) -> Any:
    return _account(t, 1000, 'A')


@_builder('AccountingPeriod')
def _accounting_period(t: Tenant) -> Any:
    return t.create(AccountingPeriod, title=f'{t.tag} year', begin='2018-01-01', end='2018-12-31')


@_builder('Booking')
def _booking(t: Tenant) -> Any:
    return t.create(
        Booking, from_account=t['Account'], to_account=_account(t, 1020, 'A'), amount=10,
        booking_date='2018-06-01T12:00:00Z', accounting_period=t['AccountingPeriod'],
        staff=t.user('bookkeeper'), last_modified_by=t.user('bookkeeper'))


@_builder('ProductCategory')
def _product_category(t: Tenant) -> Any:
    return t.create(
        ProductCategory, title=f'{t.tag} category', profit_account=_account(t, 3000, 'E'),
        loss_account=_account(t, 4000, 'S'))


@_builder('ProductCategoryAssignment')
def _product_category_assignment(t: Tenant) -> Any:
    return t.create(ProductCategoryAssignment, product_type=t['Product'], category=t['ProductCategory'])


@_builder('Tax')
def _tax(t: Tenant) -> Any:
    return StandardTaxFactory(workspace=t.workspace, name=f'{t.tag} tax')


@_builder('TaxAccountAssignment')
def _tax_account_assignment(t: Tenant) -> Any:
    return t.create(TaxAccountAssignment, tax=t['Tax'], activa_account=t['Account'])


@_builder('AccountingSettings')
def _accounting_settings(t: Tenant) -> Any:
    return t.create(AccountingSettings, booking_currency=StandardCurrencyFactory())


def has_builder(model_name: str) -> bool:
    return model_name in _BUILDERS


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Route:
    app: str
    resource: str
    detail: bool
    view: type
    actions: tuple[tuple[str, str], ...]

    @property
    def model(self) -> Any:
        queryset = getattr(self.view, 'queryset', None)
        return None if queryset is None else queryset.model

    @property
    def methods(self) -> set[str]:
        return {method for method, _ in self.actions}

    def url(self, workspace: Workspace, pk: Any = None) -> str:
        url = f'/koalixcrm_{self.app}/api/v1/{workspace.pk}/{self.resource}/'
        return url if pk is None else f'{url}{pk}/'

    def __str__(self) -> str:
        return f'{self.app}-{self.resource}'


def _walk(patterns: list, prefix: str = '') -> Iterator[tuple[str, Any]]:
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk(pattern.url_patterns, prefix + str(pattern.pattern))
        else:
            yield prefix + str(pattern.pattern), pattern


def workspace_url_patterns() -> list[tuple[str, Any]]:
    """Every URL pattern below a ``<workspace_id>`` segment, format suffixes aside."""
    return [
        (path, pattern) for path, pattern in _walk(get_resolver().url_patterns)
        if '<int:workspace_id>' in path and 'format' not in path
    ]


def workspace_routes(detail: bool | None = None) -> list[Route]:
    """The list and detail routes of the view sets mounted under a workspace."""
    routes = []
    expression = re.compile(
        r'^koalixcrm_(\w+)/api/v1/<int:workspace_id>/\^([a-z-]+)/(\(\?P<pk>\[\^/\.\]\+\)/)?\$$'
    )
    for path, pattern in workspace_url_patterns():
        match = expression.match(path)
        actions = getattr(pattern.callback, 'actions', None)
        if match is None or actions is None:
            continue
        route = Route(app=match[1], resource=match[2], detail=match[3] is not None,
                      view=pattern.callback.cls, actions=tuple(actions.items()))
        if detail is None or route.detail == detail:
            routes.append(route)
    return routes


#: Models a view set may serve unscoped: shared master data (ADR-0004,
#: ADR-0011) and the shared status and type tables of reporting.
GLOBAL_MODELS = frozenset({
    'Classification', 'ClassificationNode', 'Currency', 'MovementReasonCode', 'Unit',
    'AgreementStatus', 'AgreementType', 'EstimationStatus', 'ProjectLinkType', 'ProjectStatus',
    'ReportingPeriodStatus', 'ResourceType', 'TaskLinkType', 'TaskStatus',
})


#: Models that have or reach a workspace and are deliberately not confined to
#: the active one, with the reason.
UNCONFINED_MODELS = {
    'Workspace': 'shown to those who hold a role in it, changed by superusers',
    'RoleInWorkspace': 'shown to those who hold a role in its workspace, changed by superusers',
}


def reaches_workspace(model: Any, depth: int = 3, seen: tuple = ()) -> bool:
    """True when the model has a workspace or leads to one through its relations."""
    if any(field.name == 'workspace' for field in model._meta.fields):
        return True
    targets = [
        field.related_model for field in (*model._meta.fields, *model._meta.many_to_many)
        if field.is_relation and field.related_model not in (None, model, *seen)
    ]
    return depth > 0 and any(reaches_workspace(target, depth - 1, (*seen, model)) for target in targets)


def tenant_routes(detail: bool) -> list[Route]:
    """The routes whose rows belong to one workspace."""
    return [r for r in workspace_routes(detail) if r.model.__name__ not in GLOBAL_MODELS]


def route_for(model_name: str, detail: bool = True) -> Route:
    return next(r for r in workspace_routes(detail) if r.model is not None and r.model.__name__ == model_name)

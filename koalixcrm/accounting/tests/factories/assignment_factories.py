# -*- coding: utf-8 -*-

import factory

from koalixcrm.accounting.models import AccountingSettings, ProductCategoryAssignment, TaxAccountAssignment
from koalixcrm.accounting.tests.factories.account_factory import StandardAccountFactory
from koalixcrm.accounting.tests.factories.product_category_factory import StandardProductCategoryFactory
from koalixcrm.core.tests.factories.currency_factory import StandardCurrencyFactory
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.workspace_factory import DefaultWorkspaceFactory
from koalixcrm.products.tests.factories.product_type_factory import StandardProductTypeFactory


class StandardProductCategoryAssignmentFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = ProductCategoryAssignment

    workspace = factory.SubFactory(DefaultWorkspaceFactory)
    product_type = factory.SubFactory(StandardProductTypeFactory, workspace=factory.SelfAttribute('..workspace'))
    category = factory.SubFactory(StandardProductCategoryFactory, workspace=factory.SelfAttribute('..workspace'))


class StandardTaxAccountAssignmentFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = TaxAccountAssignment

    workspace = factory.SubFactory(DefaultWorkspaceFactory)
    tax = factory.SubFactory(StandardTaxFactory, workspace=factory.SelfAttribute('..workspace'))
    passiva_account = factory.SubFactory(
        StandardAccountFactory, account_number=2200, title="Tax", account_type="L",
        workspace=factory.SelfAttribute('..workspace'))


class StandardAccountingSettingsFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = AccountingSettings
        django_get_or_create = ('workspace',)

    workspace = factory.SubFactory(DefaultWorkspaceFactory)
    booking_currency = factory.SubFactory(StandardCurrencyFactory)

# -*- coding: utf-8 -*-

import factory

from koalixcrm.accounting.models import ProductCategory
from koalixcrm.accounting.tests.factories.account_factory import StandardAccountFactory
from koalixcrm.core.tests.factories.workspace_factory import DefaultWorkspaceFactory


class StandardProductCategoryFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = ProductCategory
        django_get_or_create = ('title', 'workspace')

    title = "Service"
    workspace = factory.SubFactory(DefaultWorkspaceFactory)
    profit_account = factory.SubFactory(
        StandardAccountFactory, account_number=3000, title="Revenue", account_type="E",
        workspace=factory.SelfAttribute('..workspace'))
    loss_account = factory.SubFactory(
        StandardAccountFactory, account_number=4000, title="Expense", account_type="S",
        workspace=factory.SelfAttribute('..workspace'))

# -*- coding: utf-8 -*-

import factory

from koalixcrm.core.models.tax import Tax
from koalixcrm.core.tests.factories.workspace_factory import DefaultWorkspaceFactory


class StandardTaxFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Tax
        django_get_or_create = ('name', 'workspace')

    workspace = factory.SubFactory(DefaultWorkspaceFactory)
    tax_rate = "7.7"
    name = "Swiss MwSt 7.7%"

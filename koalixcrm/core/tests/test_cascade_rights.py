# -*- coding: utf-8 -*-
"""Whoever may delete a row may delete what goes with it."""
from __future__ import annotations

import pytest
from django.contrib import admin
from django.db import models
from django.urls import reverse

from koalixcrm.core.models.access import Role
from koalixcrm.core.role_policy import calculated_models, koalixcrm_app_configs, permissions_for_role
from koalixcrm.products.models.product import Product
from koalixcrm.products.models.product_attribute_mirror import ProductAttributeMirror
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace, role_user

pytestmark = pytest.mark.django_db


def _may_delete(role, model):
    return f'{model._meta.app_label}.delete_{model._meta.model_name}' in permissions_for_role(role)


def _cascades_without_right(role):
    for config in koalixcrm_app_configs():
        for model in config.get_models():
            if not _may_delete(role, model):
                continue
            for relation in model._meta.related_objects:
                if relation.on_delete is not models.CASCADE:
                    continue
                # The same row under its subclass. A base without an admin is
                # never deleted on its own.
                if relation.parent_link and model not in admin.site._registry:
                    continue
                target = relation.related_model
                if not _may_delete(role, target) and target not in calculated_models():
                    yield f'{model.__name__} -> {target.__name__}'


#: Open: no role has rights on accounting, so a product with an accounting
#: category is deleted by superusers only.
_KNOWN = {Role.ADMIN: ['Product -> ProductCategoryAssignment']}


@pytest.mark.parametrize('role', Role.values)
def test_a_cascade_needs_no_further_right(role):
    assert sorted(_cascades_without_right(role)) == _KNOWN.get(role, [])


@pytest.fixture
def product():
    tenant = Tenant(make_workspace('A'), 'a')
    tenant['ProductAttributeString']
    mirrored = tenant['ProductAttributeString'].product
    assert ProductAttributeMirror._base_manager.filter(product=mirrored).exists()
    return tenant, mirrored


@pytest.mark.parametrize('bulk', [False, True])
def test_calculated_rows_do_not_block_a_deletion(product, bulk):
    tenant, row = product
    client = admin_client(role_user(tenant.workspace, Role.ADMIN))

    if bulk:
        client.post(reverse('admin:products_product_changelist'),
                    {'action': 'delete_selected', '_selected_action': [row.pk], 'post': 'yes'})
    else:
        client.post(reverse('admin:products_product_delete', args=[row.pk]), {'post': 'yes'})

    assert not Product._base_manager.filter(pk=row.pk).exists()
    assert not ProductAttributeMirror._base_manager.filter(product=row.pk).exists()


def test_a_calculated_row_is_still_not_deleted_by_itself(product):
    tenant, row = product
    mirror = ProductAttributeMirror._base_manager.filter(product=row).first()
    client = admin_client(role_user(tenant.workspace, Role.ADMIN))

    client.post(reverse('admin:products_productattributemirror_delete', args=[mirror.pk]), {'post': 'yes'})

    assert ProductAttributeMirror._base_manager.filter(pk=mirror.pk).exists()

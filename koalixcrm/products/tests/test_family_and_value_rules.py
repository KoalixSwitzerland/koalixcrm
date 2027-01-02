# -*- coding: utf-8 -*-
"""A family has a name of its own and products of one kind; a product has one
value of an attribute."""
from __future__ import annotations

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from koalixcrm.products.models.choices import ProductKind
from koalixcrm.products.models.product_attribute_string import ProductAttributeString
from koalixcrm.products.models.product_family import ProductFamily
from koalixcrm.shared.tests.admin_forms import add_inline_row, form_errors, inline_prefix, page_data
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    admin_client,
    api_client,
    make_member,
    make_workspace,
    route_for,
    stored,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('all_role_rights'), pytest.mark.back_end_tests]


class World:
    def __init__(self):
        self.own = Tenant(make_workspace('Catalog'), 'own')
        member = make_member(self.own.workspace, is_staff=True)
        self.client, self.admin = api_client(member), admin_client(member)
        self.product = self.own['Product']

    def send(self, method, model, obj=None, **values):
        url = route_for(model, detail=obj is not None).url(self.own.workspace, None if obj is None else obj.pk)
        return getattr(self.client, method)(url, values, format='json')

    def sibling(self, **values):
        fields = {'title': 'sibling', 'kind': self.product.kind, 'base_uom': self.product.base_uom,
                  'tax_class': self.product.tax_class, **values}
        return self.own.create(type(self.product), **fields)

    def value(self, text='x', **values):
        return self.own.create(ProductAttributeString, **{
            'product': self.product, 'attribute_definition': self.own['AttributeDefinition'], 'value': text, **values})


@pytest.fixture
def world():
    return World()


def _refused(response, field):
    assert response.status_code == 400, response.content
    assert field in response.json(), response.json()


# --- family -------------------------------------------------------------------------------------------------------

def test_a_family_name_is_given_once_per_workspace(world):
    family = world.own['ProductFamily']

    _refused(world.send('post', 'ProductFamily', name=family.name), 'name')
    with pytest.raises(IntegrityError), transaction.atomic():
        world.own.create(ProductFamily, name=family.name)
    Tenant(make_workspace('Elsewhere'), 'x').create(ProductFamily, name=family.name)

    response = world.admin.post(reverse('admin:products_productfamily_add'), {'name': family.name})
    assert response.status_code == 200 and form_errors(response)


def test_a_family_holds_products_of_one_kind(world):
    family = world.own['ProductFamily']
    service = world.sibling(kind=ProductKind.SERVICE)
    assert world.send('patch', 'Product', world.product, product_family=family.pk).status_code == 200

    _refused(world.send('patch', 'Product', service, product_family=family.pk), 'product_family')
    _refused(world.send('post', 'Product', title='new', kind=ProductKind.SERVICE, product_family=family.pk,
                        base_uom={'id': service.base_uom_id}, tax_class={'id': service.tax_class_id}),
             'product_family')
    assert stored(service).product_family_id is None


def test_the_kind_follows_the_family(world):
    family = world.own['ProductFamily']
    alone = world.sibling(product_family=family)
    assert world.send('patch', 'Product', alone, kind=ProductKind.RAW_MATERIAL).status_code == 200
    assert world.send('patch', 'Product', alone, kind=world.product.kind).status_code == 200

    world.sibling(product_family=family)
    _refused(world.send('patch', 'Product', alone, kind=ProductKind.RAW_MATERIAL), 'kind')


def test_a_stored_mixed_family_stays_until_it_is_changed(world):
    family = world.own['ProductFamily']
    world.sibling(product_family=family, kind=ProductKind.SERVICE)
    other = world.sibling(product_family=family)

    assert world.send('patch', 'Product', other, title='renamed').status_code == 200


def test_the_admin_shows_a_product_of_another_kind_at_the_family(world):
    family = world.own['ProductFamily']
    world.sibling(product_family=family, kind=ProductKind.SERVICE)
    url = reverse('admin:products_product_change', args=[world.product.pk])

    response = world.admin.post(url, {**page_data(world.admin, url), 'product_family': family.pk})

    assert response.status_code == 200
    assert 'product_family' in response.context['adminform'].form.errors


# --- attribute values ---------------------------------------------------------------------------------------------

def _post_value(world, text):
    return world.send('post', 'ProductAttributeString', product=world.product.pk,
                      attribute_definition=world.own['AttributeDefinition'].pk, value=text)


def test_a_product_has_one_value_of_an_attribute(world):
    assert _post_value(world, 'first').status_code == 201

    _refused(_post_value(world, 'second'), 'attribute_definition')
    row = ProductAttributeString._base_manager.get()
    assert world.send('patch', 'ProductAttributeString', row, value='changed').status_code == 200


def test_an_attribute_with_several_values_takes_them(world):
    definition = world.own['AttributeDefinition']
    type(definition)._base_manager.filter(pk=definition.pk).update(is_multivalued=True)

    assert [_post_value(world, text).status_code for text in ('first', 'second')] == [201, 201]


def test_stored_double_values_can_be_edited_and_cleared(world):
    one, _two = world.value('one'), world.value('two')

    assert world.send('patch', 'ProductAttributeString', one, value='new').status_code == 200
    url = reverse('admin:products_product_change', args=[world.product.pk])
    response = world.admin.post(url, page_data(world.admin, url))
    assert response.status_code == 302, form_errors(response)


def test_the_admin_refuses_a_second_value(world):
    url = reverse('admin:products_product_change', args=[world.product.pk])
    values = {'attribute_definition': world.own['AttributeDefinition'].pk, 'value': 'x'}
    prefix, _rows = inline_prefix(world.admin, url, ProductAttributeString)
    data = {**page_data(world.admin, url), f'{prefix}-TOTAL_FORMS': 2}
    data.update({f'{prefix}-{index}-{name}': value for index in range(2) for name, value in values.items()})

    both = world.admin.post(url, data)
    assert both.status_code == 200 and 'already has a value' in form_errors(both)

    assert add_inline_row(world.admin, url, ProductAttributeString, **values).status_code == 302
    second = add_inline_row(world.admin, url, ProductAttributeString, **values)
    assert second.status_code == 200 and 'already has a value' in form_errors(second)
    assert ProductAttributeString._base_manager.count() == 1


def test_the_admin_replaces_a_value_in_one_form(world):
    world.value('old')
    url = reverse('admin:products_product_change', args=[world.product.pk])
    prefix, _rows = inline_prefix(world.admin, url, ProductAttributeString)
    data = {**page_data(world.admin, url), f'{prefix}-TOTAL_FORMS': 2, f'{prefix}-0-DELETE': 'on',
            f'{prefix}-1-attribute_definition': world.own['AttributeDefinition'].pk, f'{prefix}-1-value': 'new'}

    response = world.admin.post(url, data)

    assert response.status_code == 302, form_errors(response)
    assert ProductAttributeString._base_manager.get().value == 'new'

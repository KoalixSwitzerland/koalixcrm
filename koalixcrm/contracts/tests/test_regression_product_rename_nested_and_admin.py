# -*- coding: utf-8 -*-
"""Regression tests for koalixcrm#419 -- stale consumers of the renamed
``ProductType`` model (now ``products.Product``; ``tax`` -> ``tax_class``,
``default_unit`` -> ``base_uom``).

Covers the nested PDF-export serializer and saving a commercial document in the
Django admin.
"""
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse
from rest_framework.test import APIClient

from koalixcrm.contracts.models.quotation import Quotation
from koalixcrm.contracts.serializers.nested_commercial_document import (
    ProductNestedSerializer,
    _compute_tax_summary,
)
from koalixcrm.contracts.tests.factories.commercial_document_position_factory import (
    StandardCommercialDocumentPositionFactory,
)
from koalixcrm.contracts.tests.factories.credit_note_factory import StandardCreditNoteFactory
from koalixcrm.contracts.tests.factories.despatch_advice_factory import StandardDespatchAdviceFactory
from koalixcrm.contracts.tests.factories.invoice_factory import StandardInvoiceFactory
from koalixcrm.contracts.tests.factories.payment_reminder_factory import StandardPaymentReminderFactory
from koalixcrm.contracts.tests.factories.purchase_order_factory import StandardPurchaseOrderFactory
from koalixcrm.contracts.tests.factories.quotation_factory import StandardQuotationFactory
from koalixcrm.core.models.currency_transform import CurrencyTransform
from koalixcrm.core.tests.factories.currency_factory import (
    SecondStandardCurrencyFactory,
    StandardCurrencyFactory,
)
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.unit_factory import SmallUnitFactory, StandardUnitFactory
from koalixcrm.products.services.price_resolution import resolve_price
from koalixcrm.products.tests.factories.product_price_factory import StandardPriceFactory
from koalixcrm.products.tests.factories.product_type_factory import StandardProductTypeFactory
from koalixcrm.products.tests.factories.product_variant_factory import StandardProductVariantFactory
from koalixcrm.shared.tests.tenant_objects import make_member

pytestmark = pytest.mark.usefixtures('all_role_rights')


@pytest.fixture
def product(db):
    tax = StandardTaxFactory.create(name="Swiss MwSt 8.1%", tax_rate="8.1")
    product = StandardProductTypeFactory.create(tax_class=tax)
    product.refresh_from_db()
    tax.refresh_from_db()
    return product


def _position(document, product, **kwargs):
    values = {
        "position_tax_rate": None,
        "last_calculated_price": Decimal("100.00"),
        "last_calculated_tax": Decimal("8.10"),
    }
    values.update(kwargs)
    return StandardCommercialDocumentPositionFactory.create(
        commercial_document=document, product_type=product, **values
    )


def _price(product, currency, unit, amount):
    return StandardPriceFactory.create(
        variant=StandardProductVariantFactory.create(product=product),
        currency=currency,
        unit=unit,
        party_group=None,
        price=amount,
        valid_from=None,
        valid_until=None,
    )


def _nested(admin_user, document, route):
    client = APIClient()
    client.force_authenticate(admin_user)
    return client.get(f"/koalixcrm_contracts/api/v1/{document.workspace_id}/{route}/{document.id}/nested/")


@pytest.mark.django_db
class TestNestedPdfExportSerializerRegression:

    @pytest.mark.parametrize(
        "factory_class,route",
        [
            (StandardQuotationFactory, "quotations"),
            (StandardInvoiceFactory, "invoices"),
            (StandardPurchaseOrderFactory, "purchase-orders"),
            (StandardDespatchAdviceFactory, "despatch-advices"),
            (StandardPaymentReminderFactory, "payment-reminders"),
            (StandardCreditNoteFactory, "credit-notes"),
        ],
        ids=["quotation", "invoice", "purchase_order", "despatch_advice", "payment_reminder", "credit_note"],
    )
    def test_nested_endpoint_with_product_position(self, admin_user, product, factory_class, route):
        document = factory_class.create()
        _position(document, product)

        response = _nested(admin_user, document, route)

        assert response.status_code == 200
        data = response.json()
        nested_product = data["items"][0]["product_type"]
        assert set(nested_product) == {
            "id",
            "product_type_identifier",
            "title",
            "description",
            "base_uom",
            "tax_class",
            "tax_rate",
        }
        assert nested_product["base_uom"] == {
            "id": product.base_uom.id,
            "description": product.base_uom.description,
            "short_name": product.base_uom.short_name,
        }
        assert nested_product["tax_class"] == {"id": product.tax_class.id, "name": product.tax_class.name}
        assert nested_product["tax_rate"] == str(product.get_tax_rate())
        assert data["tax_summary"] == [
            {"rate": str(product.get_tax_rate()), "taxable_amount": "100.00", "tax_amount": "8.10"}
        ]

    def test_nested_endpoint_shows_the_calculated_rate_after_the_product_got_another(self, admin_user, product):
        document = StandardInvoiceFactory.create()
        calculated = product.tax_class
        _position(document, product, calculated_tax_class=calculated)
        product.tax_class = StandardTaxFactory.create(name="other", tax_rate="9.90")
        product.save()

        data = _nested(admin_user, document, "invoices").json()

        nested_product = data["items"][0]["product_type"]
        assert nested_product["tax_class"] == {"id": calculated.id, "name": calculated.name}
        assert nested_product["tax_rate"] == data["tax_summary"][0]["rate"] == "8.10"

    def test_nested_endpoint_with_position_without_product(self, admin_user):
        document = StandardQuotationFactory.create()
        position = _position(document, None, position_tax_rate=Decimal("2.60"))
        position.refresh_from_db()

        response = _nested(admin_user, document, "quotations")

        assert response.status_code == 200
        data = response.json()
        assert data["items"][0]["product_type"] is None
        assert data["tax_summary"] == [
            {"rate": str(position.position_tax_rate), "taxable_amount": "100.00", "tax_amount": "8.10"}
        ]

    def test_product_serializer_declares_renamed_fields(self):
        fields = set(ProductNestedSerializer().fields)

        assert {"base_uom", "tax_class", "tax_rate"} <= fields
        assert not {"default_unit", "tax"} & fields

    def test_tax_summary_uses_product_tax_rate(self, product):
        document = StandardQuotationFactory.create()
        position = _position(document, product)

        summary = _compute_tax_summary([position])

        assert [entry["rate"] for entry in summary] == [str(product.get_tax_rate())]


def _form_data(form):
    """POST data reproducing a rendered, unchanged admin form."""
    data = {}
    for bound_field in form:
        value = bound_field.value()
        widget = bound_field.field.widget
        if value is None or value is False:
            continue
        if hasattr(widget, "widgets"):  # split date/time widgets
            for index, part in enumerate(widget.decompress(value)):
                data[f"{bound_field.html_name}_{index}"] = "" if part is None else str(part)
            continue
        if hasattr(widget, "input_type") and widget.input_type == "file":
            continue
        data[bound_field.html_name] = value
        if bound_field.field.show_hidden_initial:
            data[bound_field.html_initial_name] = value
    return data


def _admin_post_data(response):
    data = _form_data(response.context["adminform"].form)
    for inline in response.context["inline_admin_formsets"]:
        formset = inline.formset
        data.update(_form_data(formset.management_form))
        for form in formset.forms:
            data.update(_form_data(form))
    return data


def _save_in_admin(admin_user, client, document, **changes):
    client.force_login(admin_user)
    url = reverse("admin:contract_object_management_quotation_change", args=[document.id])
    data = _admin_post_data(client.get(url))
    data.update(changes)
    return client.post(url, data)


def _assert_saved(response):
    assert response.status_code == 302, response.context["errors"]
    assert response["Location"] == reverse("admin:contract_object_management_quotation_changelist")


def _assert_calculated(document, price, tax):
    assert document.last_calculated_price == Decimal(price)
    assert document.last_calculated_tax == Decimal(tax)
    assert document.last_pricing_date == date.today()


@pytest.mark.django_db
class TestPriceLookupWithoutTransform:

    def test_resolve_price_ignores_price_without_currency_transform(self, product):
        chf = StandardCurrencyFactory.create()
        unit = StandardUnitFactory.create()
        price = _price(product, chf, unit, "100.00")
        StandardPriceFactory.create(
            variant=price.variant,
            currency=SecondStandardCurrencyFactory.create(),
            unit=unit,
            party_group=None,
            price="50.00",
            valid_from=None,
            valid_until=None,
        )

        assert resolve_price(price.variant, date.today(), unit, None, chf) == Decimal("100.00")

    def test_ambiguous_transform_is_not_hidden(self, product):
        chf = StandardCurrencyFactory.create()
        eur = SecondStandardCurrencyFactory.create()
        price = _price(product, eur, StandardUnitFactory.create(), "50.00")
        for factor in ("0.90", "0.95"):
            CurrencyTransform.objects.create(from_currency=eur, to_currency=chf, product_type=product, factor=factor)

        with pytest.raises(CurrencyTransform.MultipleObjectsReturned):
            price.get_currency_transform_factor(chf, product.id)


@pytest.mark.django_db
class TestCommercialDocumentAdminSaveRegression:

    def test_change_quotation_with_product_position(self, admin_user, client, product):
        document = StandardQuotationFactory.create()
        _position(document, product)

        response = _save_in_admin(admin_user, client, document, description="Changed through the admin")

        _assert_saved(response)
        document.refresh_from_db()
        assert document.description == "Changed through the admin"
        # 5 x 155.00 less 10 % = 697.50; 8.1 % tax = 56.4975, rounded to 0.05
        _assert_calculated(document, "697.50", "56.50")

    def test_change_takes_price_from_product(self, admin_user, client, product):
        document = StandardQuotationFactory.create()
        _price(product, document.currency, StandardUnitFactory.create(), "100.00")
        position = _position(document, product, overwrite_product_price=False)

        response = _save_in_admin(admin_user, client, document)

        _assert_saved(response)
        position.refresh_from_db()
        assert position.position_price_per_unit == Decimal("100.00")
        document.refresh_from_db()
        # 5 x 100.00 less 10 % = 450.00; 8.1 % tax = 36.45
        _assert_calculated(document, "450.00", "36.45")

    @pytest.mark.parametrize("mismatch", ["unit", "currency"])
    def test_change_without_applicable_price_shows_error(self, admin_user, client, product, mismatch):
        document = StandardQuotationFactory.create()
        unit = SmallUnitFactory.create() if mismatch == "unit" else StandardUnitFactory.create()
        currency = SecondStandardCurrencyFactory.create() if mismatch == "currency" else document.currency
        _price(product, currency, unit, "100.00")
        _position(document, product, overwrite_product_price=False)

        response = _save_in_admin(admin_user, client, document)

        _assert_saved(response)
        messages = [str(message) for message in get_messages(response.wsgi_request)]
        assert any(message.startswith("Unsuccessful in updating the Prices") for message in messages), messages

    @pytest.mark.parametrize("mismatch", ["unit", "currency"])
    def test_change_ignores_non_matching_price(self, admin_user, client, product, mismatch):
        document = StandardQuotationFactory.create()
        unit = StandardUnitFactory.create()
        other_unit = SmallUnitFactory.create() if mismatch == "unit" else unit
        other_currency = SecondStandardCurrencyFactory.create() if mismatch == "currency" else document.currency
        _price(product, other_currency, other_unit, "50.00")
        _price(product, document.currency, unit, "100.00")
        _position(document, product, overwrite_product_price=False)

        response = _save_in_admin(admin_user, client, document)

        _assert_saved(response)
        document.refresh_from_db()
        _assert_calculated(document, "450.00", "36.45")

    @pytest.mark.parametrize("role", ["superuser", "member"])
    def test_add_quotation(self, admin_user, client, product, role):
        """Adds no position: new position inlines fail for an unrelated reason
        (``workspace_id`` is never set on them)."""
        template = StandardQuotationFactory.create()
        user = admin_user
        if role == "member":
            user = make_member(template.workspace, username="staff", is_staff=True)
        client.force_login(user)
        url = reverse("admin:contract_object_management_quotation_add")
        data = _admin_post_data(client.get(url))
        data.update({
            "contract": template.contract_id,
            "party": template.party_id,
            "currency": template.currency_id,
            "staff": template.staff_id,
            "template_set": template.template_set_id,
            "description": "Added through the admin",
            "discount": "0",
            "valid_until": "2027-01-31",
            "status": "I",
        })

        response = client.post(url, data)

        assert response.status_code == 302, (
            response.context["adminform"].form.errors,
            [inline.formset.errors for inline in response.context["inline_admin_formsets"]],
        )
        assert response["Location"] == reverse("admin:contract_object_management_quotation_changelist")
        document = Quotation.objects.get(description="Added through the admin")
        _assert_calculated(document, "0", "0")

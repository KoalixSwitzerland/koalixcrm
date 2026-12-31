# -*- coding: utf-8 -*-
"""A workspace that can book, for the tests of the booking module and the locks."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils import timezone

from koalixcrm.accounting.models import (
    AccountingPeriod,
    AccountingSettings,
    Booking,
    ProductCategory,
    ProductCategoryAssignment,
    TaxAccountAssignment,
)
from koalixcrm.accounting.tests.factories.account_factory import OpenInterestAccountFactory, StandardAccountFactory
from koalixcrm.contracts.models.calculations import Calculations
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.core.models.currency import Currency
from koalixcrm.core.models.tax import Tax
from koalixcrm.products.models.product import Product
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace


class Books:
    """One workspace with open interest account, bank, period and booking currency."""

    def __init__(self, name: str = 'Bookkeeping', settings: bool = True, period: bool = True) -> None:
        self.tenant = Tenant(make_workspace(name), name[:6].lower())
        self.workspace = self.tenant.workspace
        self.open_interest = OpenInterestAccountFactory(workspace=self.workspace)
        self.bank = StandardAccountFactory(account_number=1020, title='Bank', workspace=self.workspace)
        self.period = self.make_period(-30, 30) if period else None
        self.currency = Currency.objects.create(description=f'money {name}', short_name='CHF', rounding='0.05')
        self.settings = self.tenant.create(AccountingSettings, booking_currency=self.currency) if settings else None
        self._count = 0

    def make_period(self, begin: int, end: int, title: str = 'now') -> AccountingPeriod:
        return self.tenant.create(AccountingPeriod, title=title, begin=date.today() + timedelta(days=begin),
                                  end=date.today() + timedelta(days=end))

    def account(self, number: int, account_type: str):
        return StandardAccountFactory(
            account_number=number, title=f'account {number}', account_type=account_type, workspace=self.workspace)

    def category(self, number: int) -> ProductCategory:
        """A product category whose profit account has ``number``."""
        return self.tenant.create(ProductCategory, title=f'category {number}',
                                  profit_account=self.account(number, 'E'),
                                  loss_account=self.account(number + 1000, 'S'))

    def tax(self, rate: str, account_number: int | None):
        """A tax rate, with its passiva account unless ``account_number`` is None."""
        tax = Tax.objects.create(name=f'VAT {rate} {self.workspace.pk}', tax_rate=Decimal(rate))
        if account_number is not None:
            self.tenant.create(TaxAccountAssignment, tax=tax, passiva_account=self.account(account_number, 'L'))
        return tax

    def product(self, category: ProductCategory | None = None, tax=None):
        self._count += 1
        product = Tenant(self.workspace, f'{self.tenant.tag}{self._count}')['Product']
        if tax is not None:
            Product._base_manager.filter(pk=product.pk).update(tax_class=tax)
        if category is not None:
            ProductCategoryAssignment.objects.create(
                product_type_id=product.pk, category=category, workspace=self.workspace)
        return Product._base_manager.get(pk=product.pk)

    def document(self, kind: str, positions, discount=None, **fields):
        """A calculated document; ``positions`` are (product, quantity, unit price)."""
        self._count += 1
        document = Tenant(self.workspace, f'{self.tenant.tag}{self._count}')[kind]
        if kind == 'Invoice':
            fields.setdefault('date_of_creation', timezone.now())
        else:
            fields.setdefault('issue_date', date.today())
        type(document)._base_manager.filter(pk=document.pk).update(
            currency=self.currency, discount=discount, **fields)
        CommercialDocumentPosition._base_manager.filter(commercial_document_id=document.pk).delete()
        for number, (product, quantity, price) in enumerate(positions, start=1):
            self.tenant.create(
                CommercialDocumentPosition, commercial_document_id=document.pk, position_number=number,
                quantity=Decimal(quantity), product_type_id=product.pk if product else None,
                overwrite_product_price=True, position_price_per_unit=Decimal(price), discount=None)
        document = type(document)._base_manager.get(pk=document.pk)
        Calculations.calculate_document_price(document, date.today())
        return type(document)._base_manager.get(pk=document.pk)

    def invoice(self, positions=None, **kwargs):
        return self.document('Invoice', positions or [(self.simple_product(), '1', '100')], **kwargs)

    def credit_note(self, positions=None, **kwargs):
        kwargs.setdefault('corrects_invoice', None)
        kwargs.setdefault('status', 'C')
        return self.document('CreditNote', positions or [(self.simple_product(), '1', '100')], **kwargs)

    def simple_product(self):
        """A product with a category and no tax."""
        if not hasattr(self, '_simple'):
            self._simple = (self.category(3000), self.tax('0.00', None))
        return self.product(*self._simple)


def entries():
    """The bookings as (from account, to account, amount)."""
    return sorted((b.from_account.account_number, b.to_account.account_number, b.amount)
                  for b in Booking._base_manager.all())


def client_for(user, books: Books):
    client = admin_client(user)
    session = client.session
    session['active_workspace_id'] = books.workspace.pk
    session.save()
    return client


def act(client, document, action, **data):
    name = type(document).__name__.lower()
    url = reverse(f'admin:contract_object_management_{name}_changelist')
    return client.post(url, {'action': action, '_selected_action': [document.pk], **data}, follow=True)


def messages_of(response) -> str:
    return ' '.join(str(message) for message in get_messages(response.wsgi_request))

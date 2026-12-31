# -*- coding: utf-8 -*-
"""Books invoices, credit notes, payments and refunds.

A booking takes what the document says: nothing is priced or taxed again. It is
written completely or not at all.

Justification: local, synchronous writes to the own database within one
transaction; no external input or output, and the user gets the answer in the
request that asked.
"""
from __future__ import annotations

import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from koalixcrm.accounting.exceptions import AccountingPeriodNotFound
from koalixcrm.accounting.models import (
    Account,
    AccountingPeriod,
    AccountingSettings,
    Booking,
    ProductCategoryAssignment,
    TaxAccountAssignment,
)
from koalixcrm.contracts.booked import claim
from koalixcrm.contracts.models.calculations import Calculations
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.contracts.models.credit_note import CreditNote
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.core.exceptions import BookingNotPossible
from koalixcrm.core.models.currency_transform import CurrencyTransform
from koalixcrm.core.models.unit_transform import UnitTransform
from koalixcrm.products.models.customer_group_transform import CustomerGroupTransform

CENT = Decimal("0.01")
HALF_CENT = CENT / 2


def document_is_booked(document_id: int) -> bool:
    return Booking._base_manager.filter(
        Q(booking_reference=document_id) | Q(credit_note_reference=document_id), entry_kind=Booking.DOCUMENT
    ).exists()


def has_booked_documents(workspace_id: int) -> bool:
    """Whether a document, a payment or a refund is booked in the workspace."""
    return Booking._base_manager.filter(workspace=workspace_id).exclude(entry_kind="").exists()


def payment_accounts(workspace_id: int) -> Any:
    """Where money comes in and goes out: the asset accounts, without the open interest account."""
    return Account._base_manager.filter(workspace=workspace_id, account_type="A", is_open_interest_account=False)


@transaction.atomic
def book_invoice(invoice: Invoice, user: Any) -> None:
    invoice = _claim_document(invoice)
    created = invoice.date_of_creation
    day = created.date() if timezone.is_naive(created) else timezone.localdate(created)
    _book_document(invoice, user, day, created, reverse=False, booking_reference=invoice)


@transaction.atomic
def book_credit_note(credit_note: CreditNote, user: Any) -> None:
    credit_note = _claim_document(credit_note)
    if credit_note.corrects_invoice_id and not document_is_booked(credit_note.corrects_invoice_id):
        raise BookingNotPossible(_("The corrected invoice %(id)s is not booked.")
                                 % {"id": credit_note.corrects_invoice_id})
    booked_at = datetime.datetime.combine(credit_note.issue_date, datetime.time())
    if settings.USE_TZ:
        booked_at = timezone.make_aware(booked_at)
    _book_document(credit_note, user, credit_note.issue_date, booked_at, reverse=True,
                   credit_note_reference=credit_note)
    credit_note.status = "B"
    credit_note.last_modified_by = user
    credit_note.save(update_fields=["status", "last_modified_by", "last_modification"])


@transaction.atomic
def register_payment(invoice: Invoice, amount: Decimal, account: Account, user: Any) -> None:
    invoice = _claim_document(invoice)
    _book_money(invoice, amount, account, user, Booking.PAYMENT, booking_reference=invoice)


@transaction.atomic
def register_refund(credit_note: CreditNote, amount: Decimal, account: Account, user: Any) -> None:
    credit_note = _claim_document(credit_note)
    if not document_is_booked(credit_note.pk):
        raise BookingNotPossible(_("The credit note is not booked."))
    _book_money(credit_note, amount, account, user, Booking.REFUND, credit_note_reference=credit_note)


def _claim_document(document: Any) -> Any:
    """Takes the document, then the settings of its workspace, before anything is
    read. Returns the stored document, which must be in the booking currency."""
    claim(document.pk)
    document = type(document)._base_manager.get(pk=document.pk)
    rows = AccountingSettings._base_manager.filter(workspace=document.workspace_id)
    rows.update(booking_currency=F("booking_currency"))
    currency_id = rows.values_list("booking_currency", flat=True).first()
    if currency_id is None:
        raise BookingNotPossible(_("The workspace has no booking currency. Set it in the accounting settings."))
    if document.currency_id != currency_id:
        raise BookingNotPossible(_("The currency of the document is not the booking currency."))
    return document


def _period(workspace_id: int, day: datetime.date) -> AccountingPeriod:
    try:
        return AccountingPeriod.covering(workspace_id, day)
    except AccountingPeriodNotFound as error:
        raise BookingNotPossible(str(error)) from error


def _open_interest_account(workspace_id: int) -> Account:
    account = Account._base_manager.filter(workspace=workspace_id, is_open_interest_account=True).first()
    if account is None:
        raise BookingNotPossible(_("Please specify one open interest account in the accounting"))
    return account


def _book_money(document: Any, amount: Decimal, account: Account, user: Any, entry_kind: str,
                **reference: Any) -> None:
    """A payment comes from the open interest account, a refund goes to it."""
    if amount < CENT:
        raise BookingNotPossible(_("The amount must be at least 0.01."))
    if not payment_accounts(document.workspace_id).filter(pk=account.pk).exists():
        raise BookingNotPossible(_("This account cannot take a payment."))
    accounts = (_open_interest_account(document.workspace_id), account)
    if entry_kind == Booking.REFUND:
        accounts = accounts[::-1]
    period = _period(document.workspace_id, timezone.localdate() if settings.USE_TZ else datetime.date.today())
    _write(document, user, period, timezone.now(), [(*accounts, amount)], entry_kind, **reference)


def _write(document: Any, user: Any, period: AccountingPeriod, booked_at: datetime.datetime,
           entries: list[tuple[Account, Account, Decimal]], entry_kind: str, **reference: Any) -> None:
    for from_account, to_account, amount in entries:
        Booking.objects.create(
            from_account=from_account, to_account=to_account, amount=amount, entry_kind=entry_kind,
            workspace_id=document.workspace_id, booking_date=booked_at, accounting_period=period,
            staff=user, last_modified_by=user, **reference)


def _book_document(document: Any, user: Any, day: datetime.date, booked_at: datetime.datetime,
                   reverse: bool, **reference: Any) -> None:
    """Moves the net amount per profit account and the tax per tax account to the
    open interest account, for a credit note back from it."""
    if document_is_booked(document.pk):
        raise BookingNotPossible(_("The document is already registered."))
    period = _period(document.workspace_id, day)
    if document.last_calculated_price is None or document.last_calculated_price < CENT:
        raise BookingNotPossible(_("The document has no price of at least 0.01. Recalculate it."))
    positions = list(CommercialDocumentPosition._base_manager.filter(commercial_document=document.pk)
                     .select_related("product_type__tax_class").order_by("position_number", "pk"))
    categories = _categories(document.workspace_id, positions)
    nets = _check_totals(document, positions)
    open_interest = _open_interest_account(document.workspace_id)

    profit_accounts: dict[Account, Decimal] = {}
    tax_rates: dict[Any, Decimal] = {}
    for position, net in zip(positions, nets):
        account = categories[position.product_type_id].profit_account
        profit_accounts[account] = profit_accounts.get(account, Decimal(0)) + net
        tax_class = position.product_type.tax_class
        tax_rates[tax_class] = tax_rates.get(tax_class, Decimal(0)) + (position.last_calculated_tax or Decimal(0))
    tax_accounts = _tax_accounts(document.workspace_id, tax_rates)

    shares = [*_split(document.last_calculated_price, profit_accounts).items(),
              *_split(document.last_calculated_tax, tax_accounts).items()]
    entries = []
    for account, amount in shares:
        if not amount:
            continue
        # A negative share goes the other way round.
        accounts = (account, open_interest) if (amount > 0) != reverse else (open_interest, account)
        entries.append((*accounts, abs(amount)))
    _write(document, user, period, booked_at, entries, Booking.DOCUMENT, **reference)


def _categories(workspace_id: int, positions: list) -> dict[int, Any]:
    """The product category of every product on the document. A single position
    without one refuses the whole document."""
    assignments = ProductCategoryAssignment._base_manager.filter(
        workspace=workspace_id, category__workspace=workspace_id,
        product_type__in=[p.product_type_id for p in positions if p.product_type_id is not None],
    ).select_related("category__profit_account")
    categories = {assignment.product_type_id: assignment.category for assignment in assignments}
    reasons = []
    for text, missing in (
        (_("Positions without product: %(numbers)s."), [p for p in positions if p.product_type_id is None]),
        (_("Positions whose product has no accounting product category: %(numbers)s."),
         [p for p in positions if p.product_type_id is not None and p.product_type_id not in categories]),
    ):
        if missing:
            reasons.append(text % {"numbers": ", ".join(str(p.position_number) for p in missing)})
    if reasons:
        raise BookingNotPossible(" ".join(reasons))
    return categories


def _check_totals(document: Any, positions: list) -> list[Decimal]:
    """The net amount of every position, after making sure that the positions
    still give the stored totals of the document. Rounding alone is no difference:
    the totals were rounded from exact values, in 1.14 downwards."""
    mismatch = BookingNotPossible(_("The positions do not give the totals of the document. Recalculate it."))
    if not positions or any(p.position_price_per_unit is None for p in positions):
        raise mismatch
    converted = _products_with_converted_prices(positions)
    nets, estimated = [], 0
    for position in positions:
        net = Calculations.position_net(position)
        if not position.overwrite_product_price and position.product_type_id in converted:
            # The unit price was multiplied by a factor and stored with two decimals only,
            # so the calculated amount is the better one, as long as rounding explains it.
            calculated = position.last_calculated_price
            if calculated is None or abs(calculated - net) > HALF_CENT * (abs(position.quantity) + 1):
                raise mismatch
            net = calculated
            estimated += 1
        nets.append(net)
    taxes = [position.last_calculated_tax or Decimal(0) for position in positions]
    net, tax = Calculations.less_discount(document, sum(nets, Decimal(0)), sum(taxes, Decimal(0)))
    step = document.currency.get_rounding()
    if (abs(net - document.last_calculated_price) >= step + HALF_CENT * estimated
            or abs(tax - (document.last_calculated_tax or 0)) >= step + HALF_CENT * len(taxes)):
        raise mismatch
    return nets


def _products_with_converted_prices(positions: list) -> set[int]:
    """The products whose price can come from a factor between units, currencies or party groups."""
    products = {position.product_type_id for position in positions}
    return {pk for model in (UnitTransform, CurrencyTransform, CustomerGroupTransform)
            for pk in model._base_manager.filter(product_type__in=products).values_list("product_type", flat=True)}


def _tax_accounts(workspace_id: int, tax_rates: dict[Any, Decimal]) -> dict[Account, Decimal]:
    assignments = {a.tax_id: a.passiva_account for a in TaxAccountAssignment._base_manager.filter(
        workspace=workspace_id, tax__in=[tax.pk for tax in tax_rates],
        passiva_account__workspace=workspace_id).select_related("passiva_account")}
    accounts: dict[Account, Decimal] = {}
    for tax, amount in tax_rates.items():
        if not amount:
            continue
        if tax.pk not in assignments:
            raise BookingNotPossible(_("The tax rate %(tax)s has no passiva account. Set it in the accounting.")
                                     % {"tax": tax})
        account = assignments[tax.pk]
        accounts[account] = accounts.get(account, Decimal(0)) + amount
    return accounts


def _split(total: Decimal | None, weights: dict[Account, Decimal]) -> dict[Account, Decimal]:
    """Shares ``total`` in proportion to the weights, to 0.01. The largest share
    takes the difference, of equal ones that of the smallest account number."""
    whole = sum(weights.values())
    if not total and not any(weights.values()):
        return {}
    if not whole:
        raise BookingNotPossible(_("The amounts of the positions add up to zero, so they cannot be shared "
                                   "between the accounts."))
    shares = {account: (total * weight / whole).quantize(CENT, rounding=ROUND_HALF_UP)
              for account, weight in weights.items()}
    largest = min(shares, key=lambda account: (-abs(shares[account]), account.account_number, account.pk))
    shares[largest] += total - sum(shares.values())
    return shares

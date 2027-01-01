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
from koalixcrm.core.models.tax import Tax
from koalixcrm.core.models.unit_transform import UnitTransform
from koalixcrm.products.models.customer_group_transform import CustomerGroupTransform

CENT = Decimal("0.01")
HALF_CENT = CENT / 2

#: What one booking of a document stands for: the account and the tax rate.
Share = tuple[Account, Tax]


def document_is_booked(document_id: int) -> bool:
    return Booking._base_manager.filter(
        Q(booking_reference=document_id) | Q(credit_note_reference=document_id), entry_kind=Booking.DOCUMENT
    ).exists()


def has_booked_documents(workspace_id: int) -> bool:
    """Whether a document, a payment or a refund is booked in the workspace."""
    return Booking._base_manager.filter(workspace=workspace_id).exclude(entry_kind="").exists()


def tax_is_booked(tax: Tax) -> bool:
    return Booking._base_manager.filter(tax=tax.pk).exists()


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
    _write(document, user, period, timezone.now(), [(*accounts, amount, None)], entry_kind, **reference)


def _write(document: Any, user: Any, period: AccountingPeriod, booked_at: datetime.datetime,
           entries: list[tuple[Account, Account, Decimal, Tax | None]], entry_kind: str, **reference: Any) -> None:
    for from_account, to_account, amount, tax in entries:
        Booking.objects.create(
            from_account=from_account, to_account=to_account, amount=amount, tax=tax, entry_kind=entry_kind,
            workspace_id=document.workspace_id, booking_date=booked_at, accounting_period=period,
            staff=user, last_modified_by=user, **reference)


def _book_document(document: Any, user: Any, day: datetime.date, booked_at: datetime.datetime,
                   reverse: bool, **reference: Any) -> None:
    """Moves the net amount per profit account and tax rate, and the tax per tax
    rate, to the open interest account, for a credit note back from it."""
    if document_is_booked(document.pk):
        raise BookingNotPossible(_("The document is already registered."))
    period = _period(document.workspace_id, day)
    if document.last_calculated_price is None or document.last_calculated_price < CENT:
        raise BookingNotPossible(_("The document has no price of at least 0.01. Recalculate it."))
    positions = list(CommercialDocumentPosition._base_manager.filter(commercial_document=document.pk)
                     .select_related("product_type").order_by("position_number", "pk"))
    categories = _categories(document.workspace_id, positions)
    nets = _check_totals(document, positions)
    open_interest = _open_interest_account(document.workspace_id)

    tax_rates = _tax_rates(document.workspace_id, positions, nets)
    remaining = Calculations.less_discount(document, Decimal(1), Decimal(1))[0]
    net_amounts: dict[Share, Decimal] = {}
    tax_amounts: dict[Tax, Decimal] = {}
    for position, net, tax in zip(positions, nets, tax_rates):
        share = (categories[position.product_type_id].profit_account, tax)
        net_amounts[share] = net_amounts.get(share, Decimal(0)) + net * remaining
        tax_amounts[tax] = (tax_amounts.get(tax, Decimal(0))
                            + (position.last_calculated_tax or Decimal(0)) * remaining)
    tax_accounts = _tax_accounts(document.workspace_id, [tax for tax, amount in tax_amounts.items() if amount])

    shares = [*_split(document.last_calculated_price, net_amounts).items(),
              *_split(document.last_calculated_tax,
                      {(tax_accounts[tax], tax): amount for tax, amount in tax_amounts.items() if amount}).items()]
    entries = []
    for (account, tax), amount in shares:
        if not amount:
            continue
        # A negative share goes the other way round.
        accounts = (account, open_interest) if (amount > 0) != reverse else (open_interest, account)
        entries.append((*accounts, abs(amount), tax))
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


def _tax_rates(workspace_id: int, positions: list, nets: list[Decimal]) -> list[Tax]:
    """The tax rate each position was calculated with: the one it remembers, for
    an older document the one of its product, else the only one of the workspace
    that gives the stored tax. The product may have got another rate since."""
    rows = Tax._base_manager.filter(workspace=workspace_id)
    # Taken before they are read, so that no rate changes while it is booked.
    rows.update(tax_rate=F("tax_rate"))
    rates = {tax.pk: tax for tax in rows.order_by("pk")}
    found, unclear = [], []
    for position, net in zip(positions, nets):
        fitting = [tax for tax in rates.values() if _gives_the_tax(tax, position, net)]
        known = (rates.get(position.calculated_tax_class_id), rates.get(position.product_type.tax_class_id))
        tax = next((tax for tax in known if tax in fitting), fitting[0] if len(fitting) == 1 else None)
        if tax is None:
            unclear.append(str(position.position_number))
        found.append(tax)
    if unclear:
        raise BookingNotPossible(
            _("The tax of these positions does not match the tax rate of their product, and no other tax rate of "
              "the workspace or more than one does: %(numbers)s. Give the product the tax rate the document was "
              "calculated with.") % {"numbers": ", ".join(unclear)})
    return found


def _gives_the_tax(tax: Tax, position: Any, net: Decimal) -> bool:
    """Up to a cent: the tax was calculated from the exact or from the stored unit price."""
    stored = position.last_calculated_tax or Decimal(0)
    return any(abs(amount * tax.tax_rate / 100 - stored) <= CENT
               for amount in (net, Calculations.position_net(position)))


def _tax_accounts(workspace_id: int, taxes: list[Tax]) -> dict[Tax, Account]:
    assignments = {a.tax_id: a.passiva_account for a in TaxAccountAssignment._base_manager.filter(
        workspace=workspace_id, tax__in=[tax.pk for tax in taxes],
        passiva_account__workspace=workspace_id).select_related("passiva_account")}
    for tax in taxes:
        if tax.pk not in assignments:
            raise BookingNotPossible(_("The tax rate %(tax)s has no passiva account. Set it in the accounting.")
                                     % {"tax": tax})
    return {tax: assignments[tax.pk] for tax in taxes}


def _split(total: Decimal | None, amounts: dict[Share, Decimal]) -> dict[Share, Decimal]:
    """Rounds the amounts to 0.01 and makes them add up to ``total``. The largest
    share takes the rounding difference, of equal ones that of the smallest
    account number, then that of the older tax rate."""
    shares = {share: amount.quantize(CENT, rounding=ROUND_HALF_UP) for share, amount in amounts.items()}
    difference = (total or Decimal(0)) - sum(shares.values())
    if difference:
        if not any(amounts.values()):
            raise BookingNotPossible(_("The positions do not give the totals of the document. Recalculate it."))
        largest = min(shares, key=lambda share: (
            -abs(shares[share]), share[0].account_number, share[0].pk, share[1].pk))
        shares[largest] += difference
    return shares

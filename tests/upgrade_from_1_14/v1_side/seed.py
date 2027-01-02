"""Fill a migrated 1.14.x database with deterministic test data (ADR-0026 §34).

Runs under the Python 3.10 interpreter of the 1.14.x side with the checkout of the tag on ``PYTHONPATH``. It uses the
models and the factories of the tag. All values are fixed (no random Faker values, fixed dates); several carry
non-ASCII characters. Every entity group of REQ-0043 AC-1 gets three records, so that three records per group can be
compared after the upgrade.
"""
import datetime
import os
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "v1_settings")
django.setup()

from django.db import transaction  # noqa: E402
from filebrowser.base import FileObject  # noqa: E402
from koalixcrm.crm.factories.factory_currency import SecondStandardCurrencyFactory, StandardCurrencyFactory  # noqa: E402
from koalixcrm.crm.factories.factory_customer_billing_cycle import StandardCustomerBillingCycleFactory  # noqa: E402
from koalixcrm.crm.factories.factory_customer_group import StandardCustomerGroupFactory  # noqa: E402
from koalixcrm.crm.factories.factory_tax import StandardTaxFactory  # noqa: E402
from koalixcrm.crm.factories.factory_unit import StandardUnitFactory  # noqa: E402
from koalixcrm.crm.factories.factory_user import StaffUserFactory  # noqa: E402
from koalixcrm.crm.models import (  # noqa: E402
    Contact,
    ContactPersonAssociation,
    Contract,
    Customer,
    CustomerGroupTransform,
    EmailAddressForContact,
    Invoice,
    Person,
    PhoneAddressForContact,
    PostalAddressForContact,
    Product,
    ProductPrice,
    ProductType,
    Quote,
    SalesDocumentPosition,
    Supplier,
)
from koalixcrm.djangoUserExtension.factories.factory_document_template import (  # noqa: E402
    StandardInvoiceTemplateFactory,
    StandardQuoteTemplateFactory,
)
from koalixcrm.djangoUserExtension.factories.factory_template_set import StandardTemplateSetFactory  # noqa: E402

from koalixcrm.accounting.models import Account, AccountingPeriod, Booking, ProductCategory  # noqa: E402
from koalixcrm.djangoUserExtension.models import BalanceSheetTemplate, ProfitLossStatementTemplate  # noqa: E402

CREATED = datetime.datetime(2018, 5, 1, 8, 30, tzinfo=datetime.timezone.utc)
MODIFIED = datetime.datetime(2018, 5, 3, 9, 45, tzinfo=datetime.timezone.utc)

ORGANIZATION_NAMES = ["Müller & Söhne AG", "Café Zürichsee GmbH", "Łódź Trading sp. z o.o."]
CUSTOMER_NAMES = ["Kundin Bäckerei Grüezi", "Kunde Boulangerie Crème", "Kunde Ölmühle Østergaard"]
SUPPLIER_NAMES = ["Lieferant Käserei Emmental", "Lieferant Weingut Côte", "Lieferant Papier & Co."]
GROUP_NAMES = ["Stammkunden Zürich", "Grosshändler", "Gäste"]
PERSONS = [("M", "Meier", "Jürgen"), ("F", "Dubois", "Hélène"), ("M", "Nowak", "Łukasz")]
STREETS = ["Bahnhofstrasse 12", "Rue de l'Église 3", "Hauptstrasse 7"]
TOWNS = [("Zürich", "ZH", 8001), ("Genève", "GE", 1201), ("Bern", "BE", 3011)]


def build():
    staff = StaffUserFactory()
    chf = StandardCurrencyFactory()
    eur = SecondStandardCurrencyFactory()
    kg = StandardUnitFactory()
    tax = StandardTaxFactory()
    billing_cycle = StandardCustomerBillingCycleFactory()
    account_specs = [
        (1000, "Kasse", "A"), (1020, "Bank Zürcher Kantonalbank", "A"), (2000, "Verbindlichkeiten", "L"),
        (3000, "Erlöse Dienstleistungen", "E"), (4000, "Aufwand Material", "S"),
        # 1.14 allows the open interest flag more than once; the upgrade keeps the smallest number.
        (1100, "Debitoren", "A"), (1109, "Debitoren alt", "A"),
    ]
    accounts = [
        Account.objects.create(
            account_number=number, title=title, account_type=kind, description="Konto %d Übersicht" % number,
            is_open_reliabilities_account=False, is_open_interest_account=number in (1100, 1109),
            is_product_inventory_activa=False, is_a_customer_payment_account=number == 1020,
        )
        for number, title, kind in account_specs
    ]
    category = ProductCategory.objects.create(
        title="Dienstleistungen Größe", profit_account=accounts[3], loss_account=accounts[4],
    )
    tax.account_activa, tax.account_passiva = accounts[0], accounts[2]
    tax.save()
    template_set = StandardTemplateSetFactory(title="Vorlagensatz Standard")

    groups = [StandardCustomerGroupFactory(name=name) for name in GROUP_NAMES]

    organizations = [
        Contact.objects.create(name=n, date_of_creation=CREATED, last_modification=MODIFIED, last_modified_by=staff)
        for n in ORGANIZATION_NAMES
    ]
    customers = []
    for index, name in enumerate(CUSTOMER_NAMES):
        customer = Customer.objects.create(
            name=name, date_of_creation=CREATED, last_modification=MODIFIED, last_modified_by=staff,
            default_customer_billing_cycle=billing_cycle, is_lead=index == 0,
        )
        customer.is_member_of.add(groups[index])
        customers.append(customer)
    suppliers = [
        Supplier.objects.create(
            name=name, date_of_creation=CREATED, last_modification=MODIFIED, last_modified_by=staff,
            offers_shipment_to_customers=index != 1,
        )
        for index, name in enumerate(SUPPLIER_NAMES)
    ]

    persons = []
    for index, (prefix, name, pre_name) in enumerate(PERSONS):
        person = Person.objects.create(
            prefix=prefix, name=name, pre_name=pre_name, email="person%d@beispiel.ch" % index,
            phone="+4144000%04d" % index, role="Einkäufer %d" % index,
        )
        persons.append(person)
        ContactPersonAssociation.objects.create(contact=organizations[index], person=person)

    # One postal address, e-mail address and phone number per contact (REQ-0043 AC-1).
    contacts = organizations + customers + suppliers
    for index, contact in enumerate(contacts):
        town, state, zip_code = TOWNS[index % 3]
        PostalAddressForContact.objects.create(
            person=contact, purpose="O" if index % 2 == 0 else "H", prefix="M", name="Adressat%d" % index,
            pre_name="Zoë", address_line_1=STREETS[index % 3], address_line_2="Postfach %d" % index,
            zip_code=zip_code, town=town, state=state, country="CH",
        )
        EmailAddressForContact.objects.create(
            person=contact, purpose="O", email="kontakt%d@firma-beispiel.ch" % index,
        )
        PhoneAddressForContact.objects.create(
            person=contact, purpose="B" if index % 2 == 0 else "P", phone="+4143111%04d" % index,
        )

    contracts = []
    for index in range(3):
        contracts.append(Contract.objects.create(
            staff=staff, description="Rahmenvertrag %d für Süßwaren-Lieferungen" % index,
            default_customer=customers[index], default_supplier=suppliers[index], default_currency=chf,
            default_template_set=template_set, date_of_creation=CREATED, last_modification=MODIFIED,
            last_modified_by=staff,
        ))

    product_types = []
    for index in range(3):
        product_types.append(ProductType.objects.create(
            title="Produkt Äpfel %d" % index, description="Beschreibung Größe %d" % index,
            product_type_identifier="P-%03d" % (index + 1), default_unit=kg, tax=tax,
            date_of_creation=CREATED, last_modification=MODIFIED, last_modified_by=staff,
            accounting_product_category=category,
        ))
        Product.objects.create(identifier="SKU-%03d" % (index + 1), product_type=product_types[index])
        ProductPrice.objects.create(
            product_type=product_types[index], unit=kg, currency=chf if index != 2 else eur,
            customer_group=groups[index], price="%d.%02d" % (100 + index, 5 * (index + 1)),
            valid_from=datetime.date(2018, 6, 15), valid_until=datetime.date(2024, 6, 15 + index),
        )
        CustomerGroupTransform.objects.create(
            from_customer_group=groups[(index + 1) % 3], to_customer_group=groups[index],
            product_type=product_types[index], factor="%d.5" % (index + 1),
        )

    # 1.14 allows a product number twice; this product has no price.
    ProductType.objects.create(
        title="Produkt Doppelnummer", description="Ohne Preis", product_type_identifier="P-001",
        default_unit=kg, tax=tax, date_of_creation=CREATED, last_modification=MODIFIED, last_modified_by=staff,
        accounting_product_category=category,
    )

    quote_templates = [
        StandardQuoteTemplateFactory(title="Offertvorlage %d (Größe)" % index) for index in range(3)
    ]
    invoice_templates = [
        StandardInvoiceTemplateFactory(title="Rechnungsvorlage %d" % index) for index in range(3)
    ]

    for index in range(3):
        quote = Quote.objects.create(
            contract=contracts[index], external_reference="Ref-Q-%d Grüsse" % index, discount="%d" % index,
            description="Offerte %d für Bäckerei" % index, last_pricing_date=datetime.date(2018, 5, 1),
            last_calculated_price="%d.50" % (220 + index), last_calculated_tax="%d.70" % (10 + index),
            customer=customers[index], staff=staff, currency=chf, date_of_creation=CREATED,
            custom_date_field=datetime.date(2018, 5, 20), last_modification=MODIFIED, last_modified_by=staff,
            template_set=quote_templates[index], last_print_date=MODIFIED,
            valid_until=datetime.date(2018, 6, 1 + index), status="C",
        )
        invoice = Invoice.objects.create(
            contract=contracts[index], external_reference="Ref-I-%d Rückfrage" % index, discount="0",
            description="Rechnung %d für Café" % index, last_pricing_date=datetime.date(2018, 5, 2),
            last_calculated_price="%d.25" % (330 + index), last_calculated_tax="%d.40" % (20 + index),
            customer=customers[index], staff=staff, currency=chf, date_of_creation=CREATED,
            custom_date_field=datetime.date(2018, 5, 21), last_modification=MODIFIED, last_modified_by=staff,
            template_set=invoice_templates[index], last_print_date=MODIFIED,
            payable_until=datetime.date(2018, 6, 20 + index), payment_bank_reference="CH93 0076 2011 6238 %04d" % index,
            status="C", derived_from_sales_document=quote,
        )
        for position_number in (1, 2):
            for document in (quote, invoice):
                SalesDocumentPosition.objects.create(
                    sales_document=document, position_number=position_number + 10 * index,
                    quantity="%d.50" % position_number, description="Position %d Stück Käse" % position_number,
                    discount="%d.00" % position_number, product_type=product_types[index], unit=kg,
                    sent_on=datetime.date(2018, 5, 10 + position_number), overwrite_product_price=True,
                    position_price_per_unit="%d.75" % (150 + position_number), last_pricing_date=datetime.date(2018, 5, 1),
                    last_calculated_price="%d.00" % (100 * position_number), last_calculated_tax="%d.70" % position_number,
                )

    balance_sheet = BalanceSheetTemplate.objects.create(
        title="Bilanzvorlage", xsl_file=FileObject("~/path/to/xsl_file.xsl"),
    )
    profit_loss = ProfitLossStatementTemplate.objects.create(
        title="Erfolgsrechnung Vorlage", xsl_file=FileObject("~/path/to/xsl_file.xsl"),
    )
    period = AccountingPeriod.objects.create(
        title="Geschäftsjahr 2018", begin=datetime.date(2018, 1, 1), end=datetime.date(2018, 12, 31),
        template_set_balance_sheet=balance_sheet, template_profit_loss_statement=profit_loss,
    )
    invoices = list(Invoice.objects.order_by("pk"))
    for index in range(3):
        Booking.objects.create(
            from_account=accounts[index], to_account=accounts[3 + (index % 2)], amount="%d.25" % (500 + index),
            description="Buchung %d Zahlungseingang für Müller" % index, booking_reference=invoices[index],
            booking_date=datetime.datetime(2018, 6, 1 + index, 12, 0, tzinfo=datetime.timezone.utc),
            accounting_period=period, staff=staff, last_modified_by=staff,
        )
    # A booked invoice and its payment, as the 1.14 invoice actions wrote them.
    debtors, bank, income = accounts[5], accounts[1], accounts[3]
    for from_account, to_account, description in (
        (income, debtors, "Rechnung gebucht"),
        (debtors, bank, "Zahlung erfasst"),
    ):
        Booking.objects.create(
            from_account=from_account, to_account=to_account, amount="420.00", description=description,
            booking_reference=invoices[0], booking_date=datetime.datetime(2018, 7, 1, 12, 0, tzinfo=datetime.timezone.utc),
            accounting_period=period, staff=staff, last_modified_by=staff,
        )


if __name__ == "__main__":
    with transaction.atomic():
        build()
    sys.stdout.write("seeded\n")

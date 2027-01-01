# -*- coding: utf-8 -*-
"""Two connections at once: a document is booked once, and nobody changes it
or its tax rate while it is being booked.

Runs in a process of its own with a database on disk. With
``KOALIXCRM_CONCURRENCY_POSTGRES=1`` and the ``SQL_*`` variables of an empty
database it runs on PostgreSQL instead of SQLite.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]

SETTINGS = """
import os
from projectsettings.settings.development_docker_sqlite_settings import *

DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3', 'NAME': {database!r}}}}}
if os.environ.get('KOALIXCRM_CONCURRENCY_POSTGRES'):
    DATABASES['default'] = {{'ENGINE': 'django.db.backends.postgresql', **{{
        key: os.environ['SQL_' + name] for key, name in
        (('NAME', 'DATABASE'), ('USER', 'USER'), ('PASSWORD', 'PASSWORD'), ('HOST', 'HOST'), ('PORT', 'PORT'))}}}}
"""

SCRIPT = """
import threading
import time

from django.core.management import call_command
from django.db import connection

from koalixcrm.accounting import document_booking
from koalixcrm.accounting.models import Booking
from koalixcrm.accounting.tests.bookkeeping import Books
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.core.exceptions import BookingNotPossible, RecordLocked

call_command('migrate', interactive=False, verbosity=0)
from django.contrib.auth.models import User
user = User.objects.create_superuser('booker')
books = Books()

asked = threading.Event()
answer = document_booking.document_is_booked


def slow_answer(document_id):
    result = answer(document_id)
    asked.set()
    time.sleep(1.5)
    return result


document_booking.document_is_booked = slow_answer


def at_once(*tasks):
    outcomes = [None] * len(tasks)

    def run(index, task):
        try:
            task()
            outcomes[index] = 'done'
        except (BookingNotPossible, RecordLocked) as error:
            outcomes[index] = str(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=item) for item in enumerate(tasks)]
    threads[0].start()
    assert asked.wait(30)
    for thread in threads[1:]:
        thread.start()
    for thread in threads:
        thread.join(60)
    asked.clear()
    return outcomes


invoice = books.invoice()
book = lambda: document_booking.book_invoice(invoice, user)
assert at_once(book, book) == ['done', 'The document is already registered.']
assert Booking._base_manager.count() == 1

invoice = books.invoice()


def change_position():
    position = CommercialDocumentPosition._base_manager.get(commercial_document=invoice.pk)
    position.quantity = 9
    position.save()


first, second = at_once(lambda: document_booking.book_invoice(invoice, user), change_position)
assert (first, 'booked' in second) == ('done', True), second
assert CommercialDocumentPosition._base_manager.get(commercial_document=invoice.pk).quantity == 1

# The tax rate: booked as it was calculated, and the change that waited is refused.
tax = books.tax('7.60', 2200)
invoice = books.invoice([(books.product(books.category(3100), tax), '1', '100')])
document_booking.document_is_booked = answer
check_rates = document_booking._tax_rates


def slow_rates(*args):
    result = check_rates(*args)
    asked.set()
    time.sleep(1.5)
    return result


document_booking._tax_rates = slow_rates


def change_rate():
    rate = type(tax)._base_manager.get(pk=tax.pk)
    rate.tax_rate = 9
    rate.save()


first, second = at_once(lambda: document_booking.book_invoice(invoice, user), change_rate)
assert (first, 'no longer changes' in str(second)) == ('done', True), (first, second)
tax.refresh_from_db()
assert str(tax.tax_rate) == '7.60'
print('booked once')
"""


@pytest.mark.back_end_tests
def test_two_connections_book_a_document_once(tmp_path):
    (tmp_path / 'concurrency_settings.py').write_text(SETTINGS.format(database=str(tmp_path / 'db.sqlite3')))
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='concurrency_settings',
               PYTHONPATH=os.pathsep.join([str(tmp_path), str(REPO_ROOT)]))

    result = subprocess.run(
        [sys.executable, 'manage.py', 'shell', '-c', SCRIPT], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
        timeout=600)

    assert result.stdout.rstrip().endswith('booked once'), result.stdout + result.stderr

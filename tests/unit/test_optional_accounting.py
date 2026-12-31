# -*- coding: utf-8 -*-
"""The accounting app is optional.

With it, the existing migrations run in the recorded order. Without it, a new
database migrates, the checks pass and documents can be kept and printed.
Whether an app is installed is fixed when Django starts, so the second part
runs in a process of its own.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest
from django.db.migrations.loader import MigrationLoader

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
RECORDED_PLAN = pathlib.Path(__file__).with_name('migration_plan_with_accounting.txt')

SETTINGS = """
from projectsettings.settings.development_docker_sqlite_settings import *

ABSENT = {absent!r}
INSTALLED_APPS = [app for app in INSTALLED_APPS if app not in ABSENT]
KOALIXCRM_PLUGINS = tuple(app for app in KOALIXCRM_PLUGINS if app not in ABSENT)
DATABASES['default']['NAME'] = {database!r}
KOALIXCRM_PDF_EXPORT_DISPATCHER = 'builtins.print'
"""

KEEP_AND_PRINT = """
from django.apps import apps
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import RequestFactory
from django.urls import get_resolver

from koalixcrm.contracts.tests.factories.credit_note_factory import StandardCreditNoteFactory
from koalixcrm.contracts.tests.factories.invoice_factory import StandardInvoiceFactory
from koalixcrm.core.models.pdf_export_process import PDFExportProcess
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.djangoUserExtension.tests.factories.document_template_factory import StandardInvoiceTemplateFactory
from koalixcrm.products.tests.factories.product_type_factory import StandardProductTypeFactory

assert not apps.is_installed('koalixcrm.accounting')
call_command('migrate', interactive=False, verbosity=0)
call_command('check')
call_command('makemigrations', check=True, dry_run=True)
get_resolver().url_patterns
StandardTaxFactory().full_clean()
StandardProductTypeFactory().save()
StandardCreditNoteFactory().save()
invoice = StandardInvoiceFactory()
invoice.save()
PDFExportProcess.objects.create(
    workspace=invoice.workspace, source_model='Invoice', source_id=invoice.pk,
    template_set=StandardInvoiceTemplateFactory(), triggered_by=User.objects.create_superuser('printer'))

request = RequestFactory().get('/admin/')
request.user = User.objects.get(username='printer')
offered = [name for model_admin in admin.site._registry.values() for name in model_admin.get_actions(request)]
assert not [name for name in offered if 'accounting' in name], offered
print('kept and printed')
"""


def test_the_migrations_run_in_the_recorded_order():
    recorded = [tuple(line.split('.', 1)) for line in RECORDED_PLAN.read_text().split()]
    graph = MigrationLoader(None).graph
    # Only the recorded migrations are targets, so a later one does not count.
    targets = [leaf for leaf in recorded if not any(node.key in recorded for node in graph.node_map[leaf].children)]
    plan: list[tuple[str, str]] = []
    for target in sorted(targets):
        plan += [node for node in graph.forwards_plan(target) if node not in plan]

    assert plan == recorded


@pytest.mark.parametrize('absent', [
    ['koalixcrm.accounting'],
    ['koalixcrm.accounting', 'koalixcrm.reporting', 'koalixcrm.subscriptions'],
], ids=['without accounting', 'without all optional apps'])
def test_a_new_installation_works_without(tmp_path, absent):
    (tmp_path / 'slim_settings.py').write_text(
        SETTINGS.format(absent=absent, database=str(tmp_path / 'slim.sqlite3')))
    environment = {
        **os.environ,
        'DJANGO_SETTINGS_MODULE': 'slim_settings',
        'PYTHONPATH': os.pathsep.join([str(tmp_path), str(REPO_ROOT)]),
    }

    done = subprocess.run(
        [sys.executable, '-m', 'django', 'shell', '-c', KEEP_AND_PRINT], cwd=REPO_ROOT, env=environment,
        capture_output=True, text=True, timeout=300)

    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-4000:]
    assert 'kept and printed' in done.stdout

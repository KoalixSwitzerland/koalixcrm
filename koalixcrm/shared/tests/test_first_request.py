"""What a caller sees does not depend on who called the server process first.

The state in question is built once per process, so each case runs in a fresh
one, on a database of its own.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings

_SERVER = '''
import sys
import django
from django.conf import settings

class NoMigrations(dict):
    def __contains__(self, app): return True
    def __getitem__(self, app): return None

database, first_caller = sys.argv[1:]
settings.DATABASES['default'] = {'ENGINE': 'django.db.backends.sqlite3', 'NAME': database}
settings.MIGRATION_MODULES = NoMigrations()
settings.ALLOWED_HOSTS = ['testserver']
django.setup()

from django.core.management import call_command
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth.models import Group, Permission, User
from django.test import Client
from koalixcrm.core.models.access import Role, RoleInWorkspace
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.products.models.product_family import ProductFamily

def client_of(name, workspace):
    user = User.objects.create_user(username=name, password='pw')
    if workspace is not None:
        group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:{name}')
        group.permissions.set(Permission.objects.all())
        user.groups.add(group)
        RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.ADMIN)
    client = Client()
    client.force_login(user)
    return client

a, b = (Workspace.objects.create(name=name, is_active=True) for name in 'AB')
ProductFamily._base_manager.create(workspace=b, name='family of B')
url = '/koalixcrm_products/api/v1/{}/product-families/'
member_of_b = client_of('member-b', b)
if first_caller == 'member-of-another-workspace':
    client_of('member-a', a).get(url.format(a.pk))
else:
    client_of('nobody', None).get(url.format(b.pk))
response = member_of_b.get(url.format(b.pk))
print(response.status_code, [row['name'] for row in response.json()['results']])
'''


def test_first_caller_does_not_decide_what_others_see(tmp_path):
    root = Path(__file__).resolve().parents[3]
    env = {**os.environ, 'DJANGO_SETTINGS_MODULE': settings.SETTINGS_MODULE}
    servers = {
        first_caller: subprocess.Popen(
            [sys.executable, '-c', _SERVER, str(tmp_path / f'{first_caller}.sqlite3'), first_caller],
            cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for first_caller in ('member-of-another-workspace', 'user-without-a-role')
    }

    answers = {}
    for first_caller, server in servers.items():
        out, err = server.communicate(timeout=300)
        answers[first_caller] = out.strip().splitlines()[-1] if server.returncode == 0 else err[-2000:]

    assert answers == dict.fromkeys(servers, "200 ['family of B']")

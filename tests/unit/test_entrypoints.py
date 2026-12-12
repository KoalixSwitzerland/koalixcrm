# -*- coding: utf-8 -*-
"""The entrypoints stop at the first failing migration step (REQ-0042)."""

import os
import pathlib
import stat
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture
def fake_bin(tmp_path):
    """A `python` that fails on a chosen subcommand, and a `gunicorn` that records its start."""
    log = tmp_path / "calls.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    python = bin_dir / "python"
    python.write_text(
        "#!/bin/sh\n"
        f'echo "python $*" >> "{log}"\n'
        'case "$*" in *"$FAIL_ON"*) echo "boom: $*" >&2; exit 1;; esac\n'
        "exit 0\n"
    )
    gunicorn = bin_dir / "gunicorn"
    gunicorn.write_text(f'#!/bin/sh\necho "gunicorn $*" >> "{log}"\nexit 0\n')
    for script in (python, gunicorn):
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return bin_dir, log


def run_entrypoint(name, fake_bin, fail_on):
    bin_dir, log = fake_bin
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAIL_ON": fail_on}
    result = subprocess.run(
        ["sh", str(ROOT / "docker" / name / "entrypoint.sh")], env=env, capture_output=True, text=True, cwd=ROOT
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return result, calls


@pytest.mark.parametrize("name", ["prod", "dev"])
def test_failing_sync_stops_before_migrate_and_server(name, fake_bin):
    result, calls = run_entrypoint(name, fake_bin, "sync_split_migrations")
    assert result.returncode != 0
    assert "boom" in result.stderr
    assert calls == ["python manage.py sync_split_migrations"]


@pytest.mark.parametrize("name", ["prod", "dev"])
def test_failing_migrate_stops_before_collectstatic_and_server(name, fake_bin):
    result, calls = run_entrypoint(name, fake_bin, "migrate")
    assert result.returncode != 0
    assert calls == ["python manage.py sync_split_migrations", "python manage.py migrate --noinput"]


def test_prod_success_starts_gunicorn_in_the_same_order(fake_bin):
    result, calls = run_entrypoint("prod", fake_bin, "never-matches-anything")
    assert result.returncode == 0
    assert [c.split()[0:3] for c in calls][:3] == [
        ["python", "manage.py", "sync_split_migrations"],
        ["python", "manage.py", "migrate"],
        ["python", "manage.py", "collectstatic"],
    ]
    assert calls[-1].startswith("gunicorn ")


@pytest.mark.parametrize("name", ["prod", "dev"])
def test_no_error_suppression_around_the_migration_steps(name):
    for line in (ROOT / "docker" / name / "entrypoint.sh").read_text().splitlines():
        if "sync_split_migrations" in line or "migrate --noinput" in line:
            assert "||" not in line
    assert "set +e" not in (ROOT / "docker" / name / "entrypoint.sh").read_text()


def test_removed_helpers_are_gone():
    assert not (ROOT / "koalixcrm_utils" / "pg2sqlite.py").exists()
    assert not (ROOT / "koalixcrm_utils" / "pre_migrate_cleanup.py").exists()

import ast
import pathlib

PACKAGE = pathlib.Path(__file__).resolve().parent.parent


def test_package_imports_only_django_db_conf_and_stdlib():
    allowed_django = ("django.db", "django.conf")
    for path in PACKAGE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                module = node.module or ""
            elif isinstance(node, ast.Import):
                module = node.names[0].name
            else:
                continue
            assert not module.startswith("koalixcrm"), (path.name, module)
            if module.startswith("django"):
                assert module.startswith(allowed_django), (path.name, module)


def test_no_signal_check_or_migrate_hook():
    text = "\n".join(p.read_text(encoding="utf-8") for p in PACKAGE.glob("*.py"))
    for forbidden in ("pre_migrate", "post_migrate", "register(", "checks"):
        assert forbidden not in text

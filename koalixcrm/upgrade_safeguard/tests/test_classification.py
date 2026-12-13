import pytest

from koalixcrm.upgrade_safeguard import classification
from koalixcrm.upgrade_safeguard.classification import State, classify
from koalixcrm.upgrade_safeguard.common import ClassificationError

from .helpers import OLDER_MIGRATIONS, V1_14_MIGRATIONS, V2_MIGRATIONS, make_database


@pytest.mark.parametrize(
    "migrations,expected",
    [
        (None, State.EMPTY),
        ([], State.EMPTY),
        ([("auth", "0001_initial")], State.EMPTY),
        (V2_MIGRATIONS, State.V2),
        ([("stock", "0001_initial")], State.V2),
        (V1_14_MIGRATIONS, State.V1_14),
        (OLDER_MIGRATIONS, State.OLDER),
    ],
)
def test_four_states(file_database, migrations, expected):
    make_database(file_database, migrations)
    assert classify(file_database) is expected


def test_pre_1_9_migration_table_is_readable(file_database):
    make_database(file_database, V1_14_MIGRATIONS, legacy_layout=True)
    assert classify(file_database) is State.V1_14


def test_v2_wins_over_1_14_after_an_aborted_run(file_database):
    make_database(file_database, V2_MIGRATIONS)
    assert classify(file_database) is State.V2


def test_only_select_statements(file_database):
    make_database(file_database, V1_14_MIGRATIONS)
    statements = []

    def record(execute, sql, params, many, context):
        statements.append(sql)
        return execute(sql, params, many, context)

    with file_database.execute_wrapper(record):
        classify(file_database)
    assert statements
    assert all(sql.lstrip().upper().startswith("SELECT") for sql in statements)


def test_unreadable_log_is_fail_closed(file_database):
    with file_database.cursor() as cursor:
        cursor.execute("CREATE TABLE django_migrations (foo integer)")
    with pytest.raises(ClassificationError):
        classify(file_database)


def test_state_rules_do_not_need_a_database():
    assert classification._state_of([]) is State.EMPTY


def test_has_v1_14_data_tables(file_database):
    make_database(file_database, None, with_contacts=False)
    assert classification.has_v1_14_data_tables(file_database) is False
    with file_database.cursor() as cursor:
        cursor.execute("CREATE TABLE crm_contact (id integer)")
    assert classification.has_v1_14_data_tables(file_database) is True


def test_has_v1_14_data_tables_fake_postgresql_connection():
    class Conn:
        class introspection:
            @staticmethod
            def table_names():
                return ["crm_contact"]

    assert classification.has_v1_14_data_tables(Conn()) is True

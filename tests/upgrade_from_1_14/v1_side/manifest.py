"""Write the "before" manifest of a seeded 1.14.x database (ADR-0026 §35).

Runs under the 1.14.x interpreter. Reads the database with plain SQL (no model, no factory), so the comparison on the
v2 side does not rest on the constants of the seed script. The manifest holds, for every table of the database, the
row count and the first rows by primary key (at most ``SAMPLE_ROWS``), plus the primary keys of ``crm_contact``.

Usage: manifest.py <output.json>
"""
import datetime
import decimal
import json
import os
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "v1_settings")
django.setup()

from django.db import connection  # noqa: E402

SAMPLE_ROWS = 10


def jsonable(value):
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return format(value, "f")
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def main(target):
    tables = {}
    with connection.cursor() as cursor:
        names = sorted(connection.introspection.table_names())
        for name in names:
            quoted = connection.ops.quote_name(name)
            cursor.execute("SELECT COUNT(*) FROM %s" % quoted)
            count = cursor.fetchone()[0]
            columns = [c.name for c in connection.introspection.get_table_description(cursor, name)]
            order = "id" if "id" in columns else columns[0]
            cursor.execute("SELECT * FROM %s ORDER BY %s LIMIT %d" % (quoted, connection.ops.quote_name(order), SAMPLE_ROWS))
            fetched = cursor.fetchall()
            rows = [{column: jsonable(value) for column, value in zip(columns, row)} for row in fetched]
            tables[name] = {"count": count, "columns": columns, "rows": rows}
        cursor.execute("SELECT id FROM crm_contact ORDER BY id")
        contact_pks = [row[0] for row in cursor.fetchall()]
        cursor.execute("SELECT app, name FROM django_migrations ORDER BY app, name")
        migrations = [list(row) for row in cursor.fetchall()]
    with open(target, "w", encoding="utf-8") as handle:
        json.dump({"tables": tables, "contact_pks": contact_pks, "migrations": migrations},
                  handle, ensure_ascii=False, indent=1, sort_keys=True)


if __name__ == "__main__":
    main(sys.argv[1])

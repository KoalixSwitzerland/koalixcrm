"""Safeguard for the one-way upgrade of a 1.14.x database to v2.

This package is not a Django app: it has no models, no migrations and no entry
in ``INSTALLED_APPS``. It is used by the management commands
``sync_split_migrations``, ``v1_snapshot_status`` and ``v1_snapshot_delete``.

Building blocks:

* ``classification`` - reads ``django_migrations`` and returns one of four states.
* ``gate``           - evaluates the operator's backup confirmation.
* ``sqlite_adapter`` / ``postgresql_adapter`` - snapshot per database system.
* ``snapshot``       - facade that picks the adapter by ``connection.vendor``.
* ``messages``       - every text and the variable names and values.

The package imports only ``django.db``, ``django.conf`` and the standard
library; no model, no ORM access and no other module of ``koalixcrm``.
"""

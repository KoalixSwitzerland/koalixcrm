# Upgrade guide: KoalixCRM 1.14.x to v2.0.0

This is the single guide for upgrading an existing KoalixCRM 1.14.x installation to v2.0.0. There is exactly
one upgrade path: **in place**, with `sync_split_migrations` followed by `migrate`. The release notes list
everything else that changes for operators: [release-notes-v2.0.0.md](release-notes-v2.0.0.md).

| You run | Read |
| --- | --- |
| The Docker images of this repository | [Container path](#container-path) |
| The image of `koalixcrm-prod-container` (1.14) | [Operators of koalixcrm-prod-container](#operators-of-koalixcrm-prod-container-114) |
| The PyPI package `koalix-crm` with your own settings | [pip installations](#pip-installations) |
| Your own XSL-FO document templates | [XSLT template migration](#xslt-template-migration) |

## Prerequisites and ground rules

- **Only 1.14.x can be upgraded.** A database older than 1.14.x is refused with "upgrade to 1.14.x first".
  Update such an installation to 1.14.x first (see "Update from version 1.12 to 1.14" in the
  [README](../README.md)), then follow this guide.
- **The upgrade is one-way.** v2.0.0 migrates the schema and moves contacts into the party model; the database
  has no downgrade. The way back is a snapshot or your own backup ([Restore](#restore)).
- **Back up first, and test on a copy.** [Back up](#1-back-up-the-database) and
  [test the upgrade on a copy](#2-test-the-upgrade-on-a-copy-of-the-database) before you touch production.
- **Prepare the new infrastructure.** v2.0.0 needs Celery workers, a message queue (SQS or ElasticMQ),
  S3-compatible storage, the PDF service and an OIDC provider. See the release notes.
- **Orchestration is yours.** This repository ships no Compose or Terraform files for production operation.

## 1. Back up the database

Stop the application so no write is in flight, then take a backup and store it somewhere safe (not on the
same disk as the database).

SQLite (with the application stopped; `cp` of the file also works, but only while nothing writes to it):

```bash
sqlite3 /path/to/db.sqlite3 ".backup /path/to/db.sqlite3.backup"
```

PostgreSQL:

```bash
pg_dump --format=custom --file=koalixcrm-backup.dump <database>
```

Add `--host`, `--port` and `--username` as usual. Check that the backup is usable: for PostgreSQL restore it
into a scratch database (`createdb koalixcrm_scratch`, then
`pg_restore --no-owner --dbname=koalixcrm_scratch koalixcrm-backup.dump`).

Write down these numbers now; the [restore checks](#restore) and the [verification](#verify-the-upgrade) use them:

```sql
SELECT count(*) FROM crm_contact;
SELECT count(*) FROM crm_person;
SELECT count(*) FROM django_migrations;
```

## The gate variable

A 1.14.x database is only migrated when you confirm the backup with this variable. Any other value, or no
value, refuses the upgrade. The comparison is exact.

```bash
KOALIXCRM_V1_BACKUP_CONFIRMED=i-made-a-backup-before-upgrade-and-stored-it-safely
```

The gate and the snapshot belong to `sync_split_migrations`
(`koalixcrm/core/management/commands/sync_split_migrations.py`). They apply only to a 1.14.x database; an empty
database (fresh install) and a database that is already v2 pass without the variable.

## What happens on start

`sync_split_migrations` runs before `migrate` (the container entrypoint does this for you). Steps in order; steps
1 to 4 write nothing except the snapshot itself:

| Step | What | If it fails |
| --- | --- | --- |
| 1 | Classify the database (read only): empty, v2, 1.14.x or older | the run stops, nothing is changed |
| 2 | Older than 1.14.x: stop | "upgrade to 1.14.x first" |
| 3 | Gate: the variable above must be set (1.14.x only) | the run stops, nothing is changed |
| 4 | Snapshot of the 1.14 data, unless skipped (1.14.x only) | the run stops, nothing is changed |
| 5 to 7 | Reconcile `django_migrations` and, on SQLite, legacy `id` columns | not rolled back; the snapshot stays |
| 8 | On success: remind in the log that a snapshot exists | a failed check is logged, the run continues |

Then `migrate` applies the v2 migrations. A failure in step 5 or later, or in `migrate`, does not undo anything:
the snapshot and your own backup are the way back.

### The snapshot

Before the first schema change the upgrade copies the 1.14 data:

| Database | Snapshot | Where |
| --- | --- | --- |
| SQLite | a complete database file | `<db>.v1.14-backup-<YYYYMMDDTHHMMSSZ>.sqlite3` next to the database file (UTC time stamp) |
| PostgreSQL | a copy of every table of the Django schema (data only, no indexes, constraints or sequences) | schema `koalixcrm_v1_snapshot` in the same database |

- The copy is verified (integrity check and row counts per table); a snapshot that cannot be verified aborts
  the run. An existing snapshot is never overwritten: an existing PostgreSQL schema
  `koalixcrm_v1_snapshot` aborts the run.
- SQLite: keep the database directory on a volume. A snapshot written inside a container's own file system is
  gone with the container. You need free disk space of about the size of the database.
- PostgreSQL: the database user needs no superuser rights, but `CREATE` on the database and `SELECT` on all
  tables of the Django schema. You need free space of about the size of the data.
- Skip the snapshot only if your own backup is enough. Then returning to 1.14.x is only possible from that backup.

  ```bash
  KOALIXCRM_V1_SNAPSHOT=skip
  ```

  Only the exact value `skip` counts; every other value counts as not set.
- While a snapshot exists, every successful run of `sync_split_migrations` logs a reminder with its location and
  the delete command. Remove the snapshot once you have checked v2 ([Snapshot status and delete](#snapshot-status-and-delete)).

### Plain `migrate` is not guarded

`python manage.py migrate` run by hand is deliberately **not** protected: it neither asks for the gate nor
takes a snapshot. That is the expert path; whoever runs it takes their own backup. Always run
`sync_split_migrations` first.

## 2. Test the upgrade on a copy of the database

Never run the first upgrade against production. Run the complete procedure on a copy with the same v2 images
and the same settings, only `SQL_DATABASE` (or the SQLite file) pointing at the copy:

- SQLite: copy the file and point `SQL_DATABASE` at the copy.
- PostgreSQL: restore your `pg_dump` backup into a new database (`createdb koalixcrm_copy`, then
  `pg_restore --no-owner --dbname=koalixcrm_copy koalixcrm-backup.dump`).

Check the result as described in [Verify the upgrade](#verify-the-upgrade), note how long it takes, and
open a few documents and PDFs.

If `migrate` stops with a `BackfillVerificationError` (raised by `contacts.0006_verify_ready_for_cutover`),
the contact data of 1.14.x contains rows the migration cannot map (typically orphaned address rows, duplicate
customers, or persons without a contact). Nothing destructive has run at that point. Print the table of
checks in the v2 environment:

```bash
python manage.py contacts_backfill_reconcile
```

Restore the copy to 1.14.x ([Restore](#restore)), fix the source data there (in the 1.14.x admin), take a new
backup and try again. Only upgrade production once the run on a fresh copy is green.

## Container path

v2.0.0 publishes one image for Django and one for Celery:

| Image | Role |
| --- | --- |
| `ghcr.io/koalixswitzerland/koalixcrm_django` | web application (Gunicorn); runs `sync_split_migrations` and `migrate` on start |
| `ghcr.io/koalixswitzerland/koalixcrm_celery` | Celery worker (with embedded beat) |

Pin an explicit version tag (for example `2.0.0`), never `latest`. The PDF service is a separate project
(`koalixcrm-fop-service`, image `ghcr.io/koalixswitzerland/koalixcrm_pdf_service`) with its own configuration.

The Django image starts `docker/prod/entrypoint.sh`: `sync_split_migrations`, `migrate --noinput`,
`collectstatic --noinput`, then Gunicorn. A non-zero exit of one of the first two steps ends the container
before the application starts; the message is in the container output. The default settings module is the
built-in `projectsettings.settings.production_docker_postgres_settings`, which is configured only through
environment variables (`projectsettings/settings/production_docker_postgres_settings.py` and
`projectsettings/settings/v2_service_settings.py`). It contains no operator-specific value.

Procedure:

1. Back up and test on a copy (above).
2. Set the gate variable ([above](#the-gate-variable)) in the environment of the Django container.
3. Replace the 1.14 container by the v2 Django image, start the Celery image and the other services, and
   start. Watch the log until Gunicorn is up.
4. [Verify the upgrade](#verify-the-upgrade).

### Environment variables of the Django image

| Variable | Default | Meaning |
| --- | --- | --- |
| `SECRET_KEY` | none, **mandatory** | Django secret key; the container does not start without it |
| `DEBUG` | off | on only for `true`, `1` or `yes` (any case) |
| `DJANGO_ALLOWED_HOSTS` | `localhost` | host names, separated by spaces or commas |
| `SQL_ENGINE` | `django.db.backends.postgresql` | database backend; `django.db.backends.sqlite3` works with only `SQL_DATABASE` set |
| `SQL_DATABASE`, `SQL_USER`, `SQL_PASSWORD`, `SQL_HOST`, `SQL_PORT` | empty | database connection (for SQLite `SQL_DATABASE` is the file path) |
| `KOALIXCRM_V1_BACKUP_CONFIRMED` | none | [gate](#the-gate-variable); only needed for the upgrade run |
| `KOALIXCRM_V1_SNAPSHOT` | none | `skip` skips the snapshot |
| `S3_ENDPOINT_URL` | none (AWS S3) | object storage endpoint; set for MinIO or other S3-compatible storage |
| `S3_PDF_BUCKET` | `koalixcrm-pdf-exports` | bucket for generated PDFs |
| `S3_MEDIA_BUCKET` | value of `S3_PDF_BUCKET` | bucket for media files |
| `S3_PUBLIC_ENDPOINT_URL` | none | endpoint the browser uses for presigned URLs, when it differs from `S3_ENDPOINT_URL` |
| `PRESIGNED_DOWNLOAD_URL_EXPIRY` | `300` | lifetime of presigned download URLs in seconds |
| `ADMIN_OIDC_ISSUER`, `ADMIN_OIDC_CLIENT_ID`, `ADMIN_OIDC_CLIENT_SECRET` | none | OIDC client for the admin login |
| `CELERY_WORKER_M2M_OIDC_ISSUER`, `CELERY_WORKER_M2M_CLIENT_ID`, `CELERY_WORKER_M2M_CLIENT_SECRET` | none | machine-to-machine client of the workers |
| `OIDC_ISSUER`, `OIDC_ACCEPTED_AUDIENCES` | none | token validation for the REST API (audiences comma-separated) |
| `SITE_URL` | empty | public base URL, used for OAuth callback URLs |
| `KOALIXCRM_LANGUAGE_CODE` | `en-us` | UI language |
| `SQS_ENDPOINT_URL` | none (AWS SQS) | queue endpoint; set for ElasticMQ |
| `KOALIXCRM_MICROSERVICE_SQS` | `koalixcrm-microservice-sqs` | name of the queue that receives the PDF export commands |
| `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | none | AWS access; with `S3_ENDPOINT_URL` set the access key pair defaults to the MinIO development credentials, so always set your own |
| `GUNICORN_WORKERS`, `GUNICORN_TIMEOUT` | `3`, `120` | Gunicorn settings |
| `DJANGO_SETTINGS_MODULE` | `projectsettings.settings.production_docker_postgres_settings` | override only if you build your own image |

The Celery image reads `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `CELERY_SQS` (queue name),
`SQS_ENDPOINT_URL`, `AWS_REGION` and `KOALIXCRM_MICROSERVICE_SQS`.

## Operators of koalixcrm-prod-container (1.14)

The repository `koalixcrm-prod-container` and its image
`ghcr.io/koalixswitzerland/koalixcrm-prod-container` cover **version 1.14 only**. That image never updates
itself to v2: it keeps installing 1.14 and starts with a plain `migrate`. You move to the v2 images of this
repository yourself, against your existing PostgreSQL database.

What to do:

1. Back up and test on a copy (above).
2. Take the environment of your running 1.14 container. The names and values carry over unchanged:

   | 1.14 variable | In v2 |
   | --- | --- |
   | `SQL_ENGINE` | same name and value; default `django.db.backends.postgresql` |
   | `SQL_DATABASE` | same name and value (database name) |
   | `SQL_USER` | same name and value |
   | `SQL_PASSWORD` | same name and value |
   | `SQL_HOST` | same name and value |
   | `SQL_PORT` | same name and value |
   | `SECRET_KEY` | same name and value; now mandatory, an empty value stops the start |
   | `DJANGO_ALLOWED_HOSTS` | same name and value; spaces or commas as separators; default `localhost` (not `*`) |
   | `DEBUG` | same name; off unless `true`, `1` or `yes` |

   Remove the 1.14 settings module name: the v2 images already default to
   `projectsettings.settings.production_docker_postgres_settings`; do not set `DJANGO_SETTINGS_MODULE` to the
   1.14 module `settings.production_docker_postgres_settings`.
3. Add the gate variable ([above](#the-gate-variable)).
4. Add the variables of the new services ([table above](#environment-variables-of-the-django-image)).
5. Provide the services v2 needs in addition to Django and PostgreSQL:
   - the Celery worker image (`koalixcrm_celery`),
   - a message queue: SQS, or ElasticMQ for development and test,
   - S3-compatible object storage,
   - the PDF service (Java; `koalixcrm-fop-service`),
   - an OIDC provider (workspaces and the REST API authenticate through it).
6. Swap the images and orchestrate yourself. v2.0.0 ships **no** Compose or Terraform files for production.
7. Migrate your XSL-FO templates ([XSLT template migration](#xslt-template-migration)) before users create PDFs.

## pip installations

`pip install koalix-crm` (Python 3.11 or newer; 1.14.x ran on 3.10) installs the application but **not** the
project package `projectsettings`: settings, URL configuration and `manage.py` stay yours. Update your settings
module to v2 first; the reference files are `projectsettings/settings/base_settings.py`,
`projectsettings/settings/v2_service_settings.py`, `projectsettings/settings/production_docker_postgres_settings.py`
and `projectsettings/urls.py` in the v2.0.0 source of this repository.

| Setting | v2.0.0 requires |
| --- | --- |
| `INSTALLED_APPS` | the `koalixcrm.*` apps listed in the [release notes](release-notes-v2.0.0.md#installed_apps-for-pip-installations), plus `grappelli.dashboard`, `grappelli`, `filebrowser`, `rest_framework`, `django_filters`, `drf_spectacular`, `storages`. Remove `koalixcrm.crm`. |
| `MIDDLEWARE` | `koalixcrm.core.middleware.workspace_context.WorkspaceContextMiddleware` and `koalixcrm.core.middleware.timezoneMiddleware.TimezoneMiddleware` (the time zone middleware moved from `koalixcrm.crm`) |
| `TEMPLATES` | context processor `koalixcrm.core.context_processors.workspace_context` and the directory `koalixcrm/core/templates` first in `DIRS` |
| `REST_FRAMEWORK`, `SPECTACULAR_SETTINGS`, `AUTHENTICATION_BACKENDS`, `LOGIN_URL` | as in `base_settings.py` |
| OIDC and service settings | `OIDC_ISSUER`, `OIDC_ACCEPTED_AUDIENCES`, and the settings of `v2_service_settings.py` (S3, admin and worker OIDC clients, `SITE_URL`) |
| `ROOT_URLCONF` | a URL configuration like `projectsettings/urls.py`: REST routes under `/<service>/api/v1/<workspace_id>/...` plus the OIDC login views |

Upgrade steps:

1. Back up, test on a copy (above).
2. Update the settings module as in the table, install v2.0.0 (`pip install koalix-crm==2.0.0`).
3. Set the gate variable ([above](#the-gate-variable)) in the shell.
4. Run, in this order:

   ```bash
   python manage.py sync_split_migrations
   python manage.py migrate --noinput
   ```

   Only `sync_split_migrations` gives you the gate and the snapshot. If you run `migrate` alone you are on the
   unguarded expert path.
5. Provide Celery workers, queue, object storage, PDF service and OIDC provider as in the release notes.

## After the upgrade: roles and changed behaviour

v2.0.0 keeps the data of every workspace apart. Do these things after the upgrade:

- **Add your users to the role groups. This step is required.** Until then only superusers have any rights: the
  REST API answers 403 and the admin shows nothing.

  The upgrade creates one group for every role in every workspace, named `koalixcrm:<workspace id>:<role>`, for
  example `koalixcrm:1:sales`. These groups have no members. As a superuser, open each user in the admin, add the
  groups of the roles the user has, and tick "Staff status" if the user works in the admin. A user may hold
  several roles; the broadest one wins. A user who works in two workspaces needs a group in each of them.

  Do not rename your 1.14 groups. Use the new role groups and move the users to them. A new group of your own
  may hold a role too: name it `koalixcrm:<workspace id>:<name>`, and add the group, the workspace and the role
  under "Roles in Workspace".
- **Register the service account of the workers. This step is required for every PDF.** Until then the PDF
  service gets the answer 403 and every PDF export stays "Pending".

  The user of the service account appears with the first call of the service. Start one PDF export, then run:

  ```bash
  python manage.py grant_service_account
  ```

  The command takes the user name from `CELERY_WORKER_M2M_CLIENT_ID`; you may also name the user as argument.
  Do this once per environment. The waiting export continues when the queue delivers its message again. A role
  or a group with permissions does not replace this step, also not the group of an earlier setup.
- **The role decides what a group may do.** The permissions of a group with a role are set by koalixcrm and
  locked. Groups with another name keep their name and permissions, but give no rights on the data of a
  workspace.

  Renaming a group to a name that starts with `koalixcrm:` or `oidc:` removes at once the permissions that were
  given to it by hand, also those of other applications, and before the group has any role. The group then has
  only what its roles give, which is nothing until you give it one. A dry run cannot show this beforehand,
  because it looks only at groups that already have such a name or a role. If you rename a group anyway, note
  its permissions first; renaming it back does not restore them.

  For the groups that already have such a name or a role, this command shows what would change:

  ```bash
  python manage.py project_group_permissions --dry-run
  ```

  Without `--dry-run` the command sets the permissions; `migrate` does the same.
- **Only superusers manage users, groups and roles.**
- **Groups from an identity provider need a tenant.** Skip this if you manage the groups in koalixcrm.
  1. Add an alias and the issuer under "OIDC Tenants". The issuer must be exactly the value of
     `ADMIN_OIDC_ISSUER`, otherwise no groups are taken over.
  2. Choose this tenant in the workspace.
  3. When a user logs in to the admin the next time, their groups appear as `oidc:<alias>:<name>`. Give each group
     a role under "Roles in Workspace".
- **Time tracking needs a role.** The page and its menu entry are offered to the roles Admin, Project Management
  and Employee only, and the user must be registered as human resource.
- **Removed.** The setting `M2M_MICROSERVICE_GROUP_NAME` is no longer read; remove it from your environment. The
  service account of the microservices gets its rights without a group, see above. The command that used to create the
  groups and their permissions is gone; `project_group_permissions` replaces it.
- **Plugins.** An admin action that does not declare the permissions it needs is offered to superusers only, and
  so is a writing REST action without a declaration. Declare them with
  `koalixcrm.core.admin.action_permissions.requires` and `action_permissions` on the view set.

- **Deletes that used to cascade are refused.** A record that others depend on (for example a product used on a
  document, a currency used by a contract, or a user with documents or bookings) can no longer be deleted.
  Over REST the answer is 409, and the admin lists the blocking records. Deactivate users and workspaces
  instead of deleting them.
- **Shared master data is changed by superusers only.** Units, currencies, classifications, movement
  reason codes and global attribute definitions and groups are shared by all workspaces. Everybody else can
  read them.
- **Every workspace has its own tax rates.** After the upgrade from 1.14.x they are in the `Default Workspace`. On a
  database that already has several workspaces, each of them gets every tax rate. A new workspace starts without.
- **Workspaces and roles are managed by superusers only.** Other users with the model right can read those of
  their own workspaces.
- **New records belong to the active workspace.** This also holds for superusers. Switch the workspace on the
  admin dashboard before you add records.

### Changed calculations and actions

- **Amounts are rounded half up** to the rounding step of the currency; 1.14 cut the rest off. With a step of
  0.05, 23.125 is now 23.15 instead of 23.10. A document can therefore show a total that differs by one step when
  its prices are calculated again.
- **Booking into the accounting** covers invoices with and without tax, credit notes, payments and refunds, see
  [Booking documents](#booking-documents).
- **Credit notes have their own document template.** A credit note made from an invoice takes the "Credit note
  template" of the template set of the contract. Create such a template and enter it in your template sets;
  without it, choose one in the field "Referred Template" of the credit note before you print it.
- **A payment is registered for one invoice at a time**, into an asset account other than the open interest
  account.
- **Invoices and payment reminders need a billing cycle** on the party. Without one, the admin says so.
- **"Create project"** on a document that already has a project leaves the project and its tasks as they are and
  adds a task for every position that has none. A project that an earlier version made from a document without
  positions is not recognised.
- **Work records over REST:** `start_time` and `stop_time` are date-times, for example `2026-01-31T08:00:00Z`.
  Send either both of them or `worked_hours`. To change from one to the other, also send `null` for what you no
  longer use, for example `"worked_hours": null` together with `start_time` and `stop_time`. Records of a closed
  reporting period cannot be created, changed or deleted.

### What the roles may do

"Edit" means create, change and delete unless the text says otherwise. "Read" means view only. A dash means no
access. Everybody with a role reads the shared master data.

| Area | Admin | Sales | Purchasing | Warehouse | Accounting | Product Data | Project Management | Employee | Viewer |
|---|---|---|---|---|---|---|---|---|---|
| Contacts | edit | create, change | create, change | read | create, change | read | read | - | read |
| Assignments of addresses, emails, phones, roles and memberships (who may also delete them) | edit | edit | edit | read | edit | read | read | - | read |
| Payment terms (billing cycles) | edit | read | read | - | create, change | - | - | - | read |
| Contracts | edit | create, change | create, change | read | read | - | read | - | read |
| Quotations, sales orders | edit | create, change | read | read | read | - | read | - | read |
| Despatch advices | edit | create, change | read | create, change | read | - | read | - | read |
| Invoices | edit | create, change | read | - | create, change | - | read | - | read |
| Credit notes, payment reminders | edit | read | - | - | create, change | - | - | - | read |
| Purchase orders | edit | - | create, change | read | read | - | - | - | - |
| Products | edit | read | read | read | read | edit details, create and change products | read | - | read |
| Sales prices | edit | read | read | - | read | edit | read | - | read |
| Purchase prices and suppliers | edit | - | edit | read | read | read | - | - | - |
| Attribute sets, groups, definitions and validation rules | edit | read | read | read | - | read | - | - | read |
| Unit and currency conversion factors | edit | read | read | read | read | edit | read | - | read |
| Stock | edit (movements: create) | read, change reservations | read | create, change | read | read locations and stock levels | - | - | read |
| Projects, tasks, reporting periods | edit | read | - | - | read | - | create, change | read | read |
| Estimations and agreements | edit | - | - | - | read | - | edit | - | - |
| Links of projects and tasks | edit | read | - | - | read | - | edit | read | read |
| Working times | edit | - | - | - | read | - | create, change | own only | - |
| People and hourly rates, costs | edit | - | - | - | read | - | read | - | - |
| Subscriptions | edit | create, change | - | - | read | - | - | - | read |
| Subscription events | edit | edit | - | - | read | - | - | - | read |
| Subscription types | read | read | read | read | read | read | read | read | read |
| Document templates | edit | read | read | read | read | - | read | - | read |
| User profiles (user extensions and their addresses, emails, phones) | edit | - | - | - | - | - | - | - | - |
| Accounting | edit | - | - | - | create, change | - | - | - | - |
| Tax rates | edit | read | read | read | create, change | read | read | read | read |
| PDF jobs | read all | own | own | own | own | - | own | - | own |

Accounting (accounts, bookings, accounting periods, product categories, the accounts of products and tax rates,
accounting settings) follows the roles Admin (edit) and Accounting (create, change); every other role has no access.
Workspaces and identity providers are managed by superusers only.

### Accounting is kept per workspace

Every account, period, booking, product category, account assignment and accounting setting belongs to one
workspace, and every sum and report counts the rows of one workspace only. The migration does the following with
your data:

- **Workspace.** After the upgrade from 1.14.x everything is in the `Default Workspace`. On a database that already
  has several workspaces, the rows go to the workspace that the booked invoices, the assigned products and the
  report templates of the periods refer to. If they refer to more than one workspace, `migrate` stops before it
  changes the books and lists the records per workspace.
- **Open interest account.** A workspace has one. If several accounts carry the flag, the one with the smallest
  account number keeps it; the others are named in the log.
- **Existing bookings** of an invoice are marked as the booking of the document (to the open interest account) or as
  a payment (from it). A booking with an invoice that touches no open interest account gets no mark and is named in
  the log.
- **Deleting** an account or a product category that is used is refused.
- **REST:** the document references of a booking (`booking_reference`, `credit_note_reference`) and `entry_kind`
  are read only; the references are the ID of the document or `null`.

### Booking documents

Before the first booking, every workspace needs in the accounting:

- **Accounting settings** with the booking currency. Only documents in this currency are booked. The currency is
  fixed once a document, a payment or a refund is booked; bookings of 1.14.x that are marked as such count.
- one **open interest account**, the accounting product categories of the products, and for every tax rate the
  **passiva account**;
- exactly one **accounting period** that covers the date of the document (invoice: date of creation, credit note:
  issue date), for payments and refunds the day they are registered.

The booking takes the stored amounts: the net amount per profit account and tax rate, and the tax per tax rate. Each
of these bookings shows its tax rate, so that turnover and tax can be told apart for the tax return. Nothing is
priced again. A document is booked completely or not at all. It is refused, with the reason, if for example a
position has no product or no product category (the message names the positions), or if the positions no longer
give the stored totals; recalculate such a document first. Differences that come from rounding alone, as in
documents calculated with 1.14.x, are accepted, and the stored totals are booked.

**When a tax rate changes**, create a new tax rate with its accounts and give it to the products. A tax rate that
is booked cannot be changed or deleted. Documents calculated before keep the old rate when they are booked. If you
already changed the rate itself in 1.14, older documents that are not booked yet are refused, because no tax rate
gives their tax; create the old rate again and book them.

A booked document no longer changes: its positions, discount, currency and amounts, for a credit note also the
issue date and the corrected invoice. It is not recalculated. Its status and other fields stay editable. This
holds for superusers too; REST answers 409. Correct a booked invoice with a credit note. Bookings that refer to a
document cannot be changed or deleted, and no booking can be given such a reference by hand. The booking list on
the page of a period is read only.

### Products and variants

The upgrade gives every product exactly one variant. Its SKU is the product number, or `PRODUCT-<id>` for a
product without one; if that SKU is taken in the workspace, `-2`, `-3` and so on is appended. Prices and document
positions of the product point to this variant, on booked documents too; no amount of a position or document is
changed. Product numbers are not changed.

1.14 did not require product numbers to be unique. The output of `migrate` lists every product that shares its
number with another one:

```text
Duplicate product number: workspace 1, product 12, number 'A-100', SKU 'A-100-2'
```

The output also lists every GTIN that was emptied because it was invalid or used twice; enter the right one on
the variant. Keep this output. Afterwards, decide for each listed number which product keeps it and give the
others a new one; adjust the SKU of their variant if it should follow the number. Until then these products stay
saveable, but no further product can take the number.

**Positions.** A document position with a product also names one variant of it (`variant`). The only variant of
a product is set by itself; where a product has several, REST and the admin ask for one. Documents created from
another document keep the variant.

**Prices.** A price belongs to a variant, and a position is priced with the prices of its variant only; a variant
without a price gets none from another variant. A price of a price list applies to a document only when the list
has a customer segment the customer is a member of and no channel; all such lists count together, and within them
the lowest price applies. Without a fitting list price the price without a price list applies. Customer group
factors work as before.

A new or changed price is refused when it is negative, ends before it starts, or is valid on a day on which
another price of the same variant, price list, party group, unit and currency is valid. Prices taken over from
1.14 that break these rules stay and keep working until you change them; then they have to satisfy the rules, so
end one of two overlapping prices before you edit the other.

Product families are new in 2.0.0. An installation that ran a development version and has two families of one
name in a workspace finds the second one renamed to `<name> (2)`; `migrate` lists it.

### Stock

Stock is new in 2.0.0: a 1.14 database has no stock rows and nothing is to do. An installation that ran a
development version before the release has them, and `migrate` brings them to the movement rules:

- A movement gets a positive quantity, its unit and `qty_base`. An adjustment keeps one location: the
  destination for a positive quantity, the source for a negative one. A movement with quantity 0 becomes one
  without quantity. Quantities are not converted; on-hand records and balances get the base unit of the product.
- On-hand records of the same variant, location, batch, serial unit and owner are merged and their quantities
  added.
- A reversal reference is removed from a movement that is not the exact mirror of the reversed one, or is its
  second reversal.
- `migrate` stops and lists the records when a serial unit is recorded in several places. Nothing of the stock
  data is changed then. Keep the right record, delete the others in the database and run `migrate` again.

The output lists every changed unit, merged record and removed reference. Keep it.

## Verify the upgrade

1. The log of the last `sync_split_migrations` run states
   `Snapshot of the 1.14 data created: <location>` and the reminder that the snapshot exists.
2. No unapplied migrations are left (exit code 0):

   ```bash
   python manage.py migrate --check
   ```

3. The contact data is complete: the party table holds the legacy contacts plus the legacy persons, i.e. the
   numbers you noted before the upgrade (`crm_contact` plus `crm_person`):

   ```sql
   SELECT count(*) FROM crm_party;
   ```

4. Log in to the admin, open a few customers, contracts and documents, create a PDF with a migrated template.
5. Keep the snapshot and your backup until you are satisfied; then [delete the snapshot](#snapshot-status-and-delete).

## Snapshot status and delete

Show whether a snapshot exists, where it is and how large it is (read only; exit code 0):

```bash
python manage.py v1_snapshot_status
```

Output: `Snapshot file: <path> (<n> bytes)` (SQLite), `Snapshot schema: koalixcrm_v1_snapshot (<n> tables)`
(PostgreSQL), or `No snapshot of the 1.14 data exists.` Leftover files of an aborted snapshot run (SQLite) are
listed separately as `incomplete snapshot file: <path> (<n> bytes)`.

Delete the snapshot (SQLite: every file `<db>.v1.14-backup-*.sqlite3` and every incomplete
`<db>.v1.14-backup-*.partial` file; PostgreSQL: the schema
`koalixcrm_v1_snapshot`; the database with the v2 data is untouched):

```bash
python manage.py v1_snapshot_delete --confirm-delete
```

Without `--confirm-delete` nothing is deleted, the command names the snapshot and exits with an error. After
deleting, later starts no longer log the reminder. If the database is not at v2 yet, the command warns that the
snapshot may be the only fallback besides your own backup, and deletes it anyway (the flag is your
confirmation). Only this command deletes a snapshot.

## Restore

There is no restore command and no downgrade inside the database. Every procedure below ends with the
**1.14.x software** running on the restored data, not v2.0.0. Use the 1.14.x image or package version that ran
before. Restoring the database does not undo anything outside the database (for example files in object
storage). Stop all v2 services first (Django, Celery, PDF service).

Check every restore with the numbers you noted before the upgrade:

```sql
SELECT count(*) FROM crm_contact;
SELECT count(*) FROM django_migrations;
```

Both must equal the values from before the upgrade (for D you can also compare them with the same tables in the schema `koalixcrm_v1_snapshot`). Then start the 1.14.x software and open the application.

### A. SQLite, from the snapshot file

1. Stop all services.
2. Keep the failed v2 database for analysis and put the snapshot in its place (the snapshot file stays):

   ```bash
   mv /path/to/db.sqlite3 /path/to/db.sqlite3.v2-failed
   rm -f /path/to/db.sqlite3-wal /path/to/db.sqlite3-shm
   cp /path/to/db.sqlite3.v1.14-backup-<timestamp>.sqlite3 /path/to/db.sqlite3
   ```

3. Check the counts (above), then start the 1.14.x software.

### B. SQLite, from your own backup

Same as A, with your backup file instead of the snapshot file:
`cp /path/to/db.sqlite3.backup /path/to/db.sqlite3`.

### C. PostgreSQL, from the `pg_dump` backup

1. Stop all services.
2. Restore into a new, empty database (keeps the failed one for analysis):

   ```bash
   createdb koalixcrm_restored
   pg_restore --no-owner --exit-on-error --dbname=koalixcrm_restored koalixcrm-backup.dump
   ```

3. Check the counts (above) in `koalixcrm_restored`.
4. Point `SQL_DATABASE` of the 1.14.x software at `koalixcrm_restored` and start it. (To reuse the original
   database name instead, drop the failed database and restore into a database of that name.)

### D. PostgreSQL, from the schema `koalixcrm_v1_snapshot`

The snapshot holds only the data, not the 1.14 schema (no indexes, constraints, sequences). You rebuild the
1.14 schema with the 1.14.x software and copy the data back. It works in the same database on the same server.
The Django schema is assumed to be `public`; adapt the schema name if yours differs. Run the SQL with `psql`
as the database owner, and add `-v ON_ERROR_STOP=1` so that `psql` stops at the first error.

1. Stop all services. Take a dump of the current state for analysis (optional):
   `pg_dump --format=custom --file=koalixcrm-v2-failed.dump <database>`.
2. Remove the v2 tables from the Django schema (the snapshot schema stays).

   **Warning:** this drops every table in the schema `public`, including tables of other applications in a
   shared database and tables of extensions such as PostGIS. If the schema holds anything besides KoalixCRM,
   do not use this restore; use [Restore C](#c-postgresql-from-the-pg_dump-backup) instead.

   ```sql
   DO $$
   DECLARE t text;
   BEGIN
     FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
       EXECUTE format('DROP TABLE IF EXISTS public.%I CASCADE', t);
     END LOOP;
   END $$;
   ```

3. Create the empty 1.14 schema with the 1.14.x software (its image or package, its own settings):

   ```bash
   python manage.py migrate
   ```

   Check that every snapshot table exists in `public` now; the query lists the snapshot tables that are
   missing:

   ```sql
   SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'koalixcrm_v1_snapshot' AND c.relkind IN ('r', 'p')
      AND NOT EXISTS (SELECT 1 FROM pg_tables p WHERE p.schemaname = 'public' AND p.tablename = c.relname);
   ```

   If it returns any row, stop: the copy in the next step would fail or lose data. Use
   [Restore C](#c-postgresql-from-the-pg_dump-backup) instead.

4. Copy the data from the snapshot into the 1.14 tables, in one transaction (all or nothing). This empties the
   tables first, including rows the 1.14 migrations just seeded, and replaces `django_migrations` by the
   snapshot's content:

   ```sql
   BEGIN;
   SET CONSTRAINTS ALL DEFERRED;
   DO $$
   DECLARE t text; cols text;
   BEGIN
     EXECUTE (SELECT 'TRUNCATE ' || string_agg(format('public.%I', tablename), ', ') || ' CASCADE'
              FROM pg_tables WHERE schemaname = 'public');
     FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE n.nspname = 'koalixcrm_v1_snapshot' AND c.relkind IN ('r', 'p') ORDER BY c.relname LOOP
       SELECT string_agg(format('%I', column_name), ', ' ORDER BY ordinal_position) INTO cols
         FROM information_schema.columns
        WHERE table_schema = 'koalixcrm_v1_snapshot' AND table_name = t;
       EXECUTE format('INSERT INTO public.%1$I (%2$s) SELECT %2$s FROM koalixcrm_v1_snapshot.%1$I', t, cols);
     END LOOP;
   END $$;
   COMMIT;
   ```

5. Reset the sequences with the 1.14.x software (it prints SQL; pipe it into `psql`):

   ```bash
   python manage.py sqlsequencereset crm accounting djangoUserExtension subscriptions auth contenttypes admin sessions | psql <database>
   ```

   Then reset the sequence of `django_migrations`, which `sqlsequencereset` does not cover:

   ```sql
   SELECT setval(pg_get_serial_sequence('django_migrations','id'), (SELECT max(id) FROM django_migrations));
   ```

6. Check the counts (above), then start the 1.14.x software.
7. A later second attempt at the upgrade needs the snapshot schema gone, otherwise it aborts. Drop it once you
   no longer need it: `DROP SCHEMA koalixcrm_v1_snapshot CASCADE;`

## Troubleshooting

All aborts of the upgrade write the message to the error output and end the command with exit code 1; the
container exits with that code before Gunicorn starts. For steps 1 to 4 the database is unchanged.

| Message (start of the text) | Cause | What to do |
| --- | --- | --- |
| `KoalixCRM v2.0.0: The database is at version 1.14.x. The migration is one-way and cannot be rolled back inside the database (no in-place downgrade). Back up the database first:` | The gate variable is missing or has another value | Back up ([step 1](#1-back-up-the-database)), then set the [gate variable](#the-gate-variable) |
| `KoalixCRM v2.0.0: The database is older than version 1.14.x. There is no migration path from this state. Upgrade to version 1.14.x first, then to v2.0.0.` | The database predates 1.14.x | Update to 1.14.x with the 1.14.x software, then upgrade |
| `KoalixCRM v2.0.0: The migration history is missing, but 1.14 data tables are present; nothing was changed. See the guide:` | `django_migrations` is missing or empty, but the table `crm_contact` exists: a populated 1.14 database whose history was lost, or a wrong database | Check that `SQL_DATABASE` points at the right database. Restore the migration history from your backup; do not run the upgrade on this state |
| `KoalixCRM v2.0.0: The state of the database cannot be determined; the migration history is not readable. Nothing was changed.` | The table `django_migrations` cannot be read (rights, connection, damaged database) | Check database connection, user rights and the database; fix and rerun |
| `KoalixCRM v2.0.0: Unexpected error before the first schema change (<ErrorType>). Nothing was changed.` | An unexpected error in steps 1 to 4 | Read the error type, check the database connection; rerun. If it persists, report it with the error type |
| `KoalixCRM v2.0.0: A snapshot already exists (<location>) and is not overwritten. Remove it with 'python manage.py v1_snapshot_delete --confirm-delete' or skip the snapshot with KOALIXCRM_V1_SNAPSHOT=skip. Nothing was changed.` | A snapshot from an earlier attempt exists (PostgreSQL: the schema; SQLite: a file with the same name) | If the earlier attempt is finished with, delete it ([Snapshot status and delete](#snapshot-status-and-delete)); only skip when your own backup is enough. On PostgreSQL the schema survives an aborted earlier attempt. Deleting it is safe while the database is still 1.14: your own backup exists (the gate required it) and the snapshot is only a second copy. Check the state with `python manage.py v1_snapshot_status` and the migration log of the earlier attempt; no applied v2 migrations means the database is still 1.14 |
| `KoalixCRM v2.0.0: The snapshot of the 1.14 data could not be created: another snapshot run is writing '<file>'. ...` | Two starts ran at the same time | Wait for the other start to finish, check `v1_snapshot_status`, rerun |
| `incomplete snapshot file: <path> (<n> bytes)` (output of `v1_snapshot_status`) | A snapshot run was aborted and left a partial file | Remove it with `python manage.py v1_snapshot_delete --confirm-delete` once no start is running |
| `Warning: the database is not at v2 yet (state: <state>). The snapshot may be the only fallback besides your own backup. It is deleted because --confirm-delete is set.` | `v1_snapshot_delete --confirm-delete` was run before the database reached v2 | Warning only; the snapshot is deleted. Make sure your own backup is good |
| `KoalixCRM v2.0.0: The snapshot of the 1.14 data could not be created: <cause>. Fix the cause or skip the snapshot with KOALIXCRM_V1_SNAPSHOT=skip. Nothing was changed.` | The snapshot failed; the cause is in the message: disk full or no write permission in the database directory; `CREATE` or `SELECT` right missing (PostgreSQL); `the row count of table '<table>' differs from the source` (something writes to the database during the snapshot); `the database is not a file` (in-memory or URI SQLite name); `an outer transaction is open`; `no schema of the search_path exists` | Fix the cause and rerun. Make sure no other process writes to the database. Skip only if your own backup is enough |
| `No snapshot possible for the database system '<vendor>'.` (inside the message above) | Your database is neither SQLite nor PostgreSQL | Take your own backup and set `KOALIXCRM_V1_SNAPSHOT=skip` |
| `KOALIXCRM_V1_SNAPSHOT=skip is set: no snapshot of the 1.14 data is created. Returning to 1.14.x is only possible from the operator's own backup.` | Warning only; the run continues | Make sure your own backup is good |
| `A snapshot of the 1.14 data exists (<location>) and takes up storage. Once you have checked v2, remove it with 'python manage.py v1_snapshot_delete --confirm-delete'.` | Reminder only; the run succeeded | Verify v2, then delete the snapshot |
| `The snapshot of the 1.14 data could not be checked (<ErrorType>); the run continues.` | The reminder check failed; the upgrade itself is not affected | Run `python manage.py v1_snapshot_status` to see the problem |
| `Nothing was deleted. Snapshot: <location>. To delete it, run 'python manage.py v1_snapshot_delete --confirm-delete' (flag --confirm-delete).` | `v1_snapshot_delete` without the flag | Add `--confirm-delete` |
| `BackfillVerificationError` during `migrate` | The contact data of 1.14.x cannot be mapped completely | See [test on a copy](#2-test-the-upgrade-on-a-copy-of-the-database); restore and fix in 1.14.x |
| Any other failure in step 5 to 7 or in `migrate` | The schema may be partly migrated and is not rolled back | Do not rerun blindly. Keep the snapshot, [restore](#restore), find the cause on a copy |
| Container exits at once with `The environment variable SECRET_KEY is required and must not be empty.` | `SECRET_KEY` is missing or empty | Set `SECRET_KEY` |

## Where the pieces live

| Concern | Path |
| --- | --- |
| Gate, snapshot, reconcile command | `koalixcrm/core/management/commands/sync_split_migrations.py` |
| Snapshot status and delete | `koalixcrm/core/management/commands/v1_snapshot_status.py`, `koalixcrm/core/management/commands/v1_snapshot_delete.py` |
| Message texts, variable names and values | `koalixcrm/upgrade_safeguard/messages.py` |
| Contact data verification | `koalixcrm/contacts/management/commands/contacts_backfill_reconcile.py` |
| Idempotent migration operations | `koalixcrm/migration_utils.py` |
| Production entrypoint | `docker/prod/entrypoint.sh` |
| Built-in production settings | `projectsettings/settings/production_docker_postgres_settings.py`, `projectsettings/settings/v2_service_settings.py` |
| XSL migration tool | `tools/migrate_xsl_v1_to_v2.py` |

## XSLT template migration

### Symptom, cause, scope

**Symptom.** PDFs are empty, or the PDF export fails with `Document is empty`.

**Cause.** In 1.14.x the XML for the PDF had the root `<django-objects>` and was a serialization of the database
objects (`<object model="crm.salesdocument" pk="45"><field name="description">...`). v2.0.0 sends the PDF
service a domain-shaped XML with the root `<koalixcrm-export>`. An XSL-FO template that starts with
`<xsl:template match="django-objects">` matches nothing and produces no output.

**Affected.** Every XSL template of your 1.14.x installation, and the default templates shipped with releases
before v2.0.0. Templates are rewritten once per file. The rules below cover templates for commercial documents
(invoice, quotation, sales order, purchase order, despatch advice, payment reminder, credit note). Templates for
accounting, project and work reports use other XML and need their own rewrite.

### The new XML

One example, shaped like the XML of an invoice (values are illustrative; elements without a value are left out
of the XML). Save it as `koalixcrm-export-example.xml` if you want to try a template offline.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<koalixcrm-export>
  <commercial_document type="Invoice" id="17">
    <contract>12</contract>
    <staff>5</staff>
    <template_set>3</template_set>
    <external_reference>EXT-1</external_reference>
    <description>Integration test invoice</description>
    <discount>0</discount>
    <last_calculated_price>1200.00</last_calculated_price>
    <last_calculated_tax>97.20</last_calculated_tax>
    <date_of_creation>2025-01-31T10:15:00Z</date_of_creation>
    <currency id="1"><short_name>CHF</short_name><description>Swiss Franc</description></currency>
    <party id="42" type="organization">
      <display_name>ACME SA</display_name>
      <organization>
        <legal_name>ACME SA</legal_name>
        <legal_form>ag</legal_form>
        <legal_seat_country>CH</legal_seat_country>
      </organization>
      <postal_address purpose="billing" is_primary="true">
        <address_line_1>Bahnhofstrasse 1</address_line_1>
        <zip_code>8001</zip_code>
        <town>Zurich</town>
        <country>CH</country>
      </postal_address>
      <phone_number purpose="primary" is_primary="true">+41441234567</phone_number>
      <email_address purpose="billing" is_primary="true">billing@acme.example</email_address>
    </party>
    <items>
      <position id="201">
        <position_number>10</position_number>
        <description>Consulting hour</description>
        <quantity>10.00</quantity>
        <discount>0</discount>
        <position_price_per_unit>120.00</position_price_per_unit>
        <last_calculated_price>1200.00</last_calculated_price>
        <last_calculated_tax>97.20</last_calculated_tax>
        <product id="301">
          <title>Consulting hour</title>
          <product_type_identifier>CONS-H</product_type_identifier>
          <tax_rate>8.1</tax_rate>
        </product>
      </position>
    </items>
    <tax_summary>
      <tax_bucket rate="8.1"><taxable_amount>1200.00</taxable_amount><tax_amount>97.20</tax_amount></tax_bucket>
    </tax_summary>
    <text_paragraphs>
      <text_paragraph purpose="BS">Dear Sir or Madam</text_paragraph>
      <text_paragraph purpose="AT">Thank you for your order.</text_paragraph>
    </text_paragraphs>
    <extra>
      <payable_until>2025-02-15</payable_until>
    </extra>
  </commercial_document>
  <user_extension id="8">
    <user id="6">
      <username>b.muster</username><first_name>Beat</first_name><last_name>Muster</last_name><email>b@example.com</email>
    </user>
    <default_template_set>3</default_template_set>
    <default_currency id="1"><short_name>CHF</short_name></default_currency>
    <postal_address purpose="primary" is_primary="true">
      <valid_from>2024-01-01</valid_from>
      <address_line_1>c/o QuantalQ AG</address_line_1>
      <address_line_2>Technopark</address_line_2>
      <address_line_3>Floor 4</address_line_3>
      <address_line_4>Room 42</address_line_4>
      <zip_code>8005</zip_code>
      <town>Zurich</town>
      <state>ZH</state>
      <country>CH</country>
      <subdivision_code>CH-ZH</subdivision_code>
    </postal_address>
    <phone_address purpose="primary" is_primary="true">+41441234567</phone_address>
    <email_address purpose="primary" is_primary="true">b@example.com</email_address>
  </user_extension>
  <document_meta>
    <addresser>Example AG, Example Street 12, CH-8000 Zurich</addresser>
    <page_footer_left>Example AG</page_footer_left>
    <page_footer_middle>www.example.org</page_footer_middle>
    <banking_account_reference>CHF IBAN CH00 0000 0000 0000 0000 0</banking_account_reference>
    <logo_filename>logo</logo_filename>
  </document_meta>
</koalixcrm-export>
```

Notes on the shape:

- `commercial_document/@type` is `Invoice`, `Quotation`, `PurchaseOrder`, `DespatchAdvice`, `PaymentReminder` or
  `CreditNote`.
- `purpose` and `is_primary` are **attributes** (`is_primary` is the text `true` or `false`). `purpose` is one
  of `primary`, `billing`, `shipping`, `legal`, `visit`, `other`.
- `<document_meta>` appears when the document has a template; `<logo_filename>` only when the template has a
  logo. `<user_extension>` appears when the issuing user has a user extension.
- The XML carries only what the example shows. Contract fields other than the primary key
  (`commercial_document/contract`) are not included, and neither are per-position fields such as
  `last_pricing_date` (the tax rate is `product/tax_rate`). A template that needs other texts keeps them
  fixed in the XSL.

### Rewrite rules

Apply the rules to every XSL file. Each shows the expression before (1.14.x) and after (v2.0.0). The
[tool](#the-tool) does the mechanical ones; the others stay manual work at the marked places.

1. **Root.** `<xsl:template match="django-objects">` becomes `<xsl:template match="koalixcrm-export">`.
2. **Document fields.**
   - `object[@model='crm.salesdocument']/field[@name='description']` becomes `commercial_document/description`.
     The same for `contract`, `staff`, `template_set`, `discount`, `last_pricing_date`,
     `last_calculated_price`, `last_calculated_tax`, `date_of_creation`, `last_modification`, `custom_date_field`.
   - `object[@model='crm.salesdocument']/@pk` becomes `commercial_document/@id`.
   - `object[@model='crm.salesdocument']/field[@name='external_reference']` becomes
     `commercial_document/external_reference` (the element keeps its name; it carries the document's party
     reference).
3. **Fields of one document kind** are in `extra`:
   - `object[@model='crm.invoice']/field[@name='payable_until']` becomes `commercial_document/extra/payable_until`.
   - The same for `payment_bank_reference` and `status` (invoice), `iteration_number` (payment reminder),
     `valid_until` (quotation), `corrects_invoice`, `issue_date`, `reason` (credit note),
     `tracking_reference` (despatch advice), and `status` of every kind.
4. **Currency.**
   - `object[@model='crm.currency']/field[@name='short_name']` becomes `commercial_document/currency/short_name`.
   - `object[@model='crm.currency']/field[@name='description']` becomes `commercial_document/currency/description`.
   - `object[@model='crm.currency']/@pk` becomes `commercial_document/currency/@id`.
5. **Party** (was contact): see [the table](#party-contact-becomes-party) below.
6. **Addresses, phones, emails of the party.**
   - `object[@model='crm.postaladdress']/field[@name='town']` becomes
     `commercial_document/party/postal_address[@purpose='billing'][1]/town`. The same for `address_line_1` to
     `address_line_4`, `zip_code`, `state`, `country`; new is `subdivision_code`.
   - `object[@model='crm.postaladdressforcontact']/field[@name='purpose']` becomes
     `commercial_document/party/postal_address/@purpose`.
   - `object[@model='crm.phoneaddress']/field[@name='phone']` becomes `commercial_document/party/phone_number[1]`.
   - The e-mail address of the party is `commercial_document/party/email_address[1]`.
   - `pre_name`, `name` and `prefix` of the address are gone: take the name from the party (rule 5).
   - To choose the address, see the filter in [Choosing addresses](#choosing-addresses-and-validity).
7. **Issuing user.**
   - `object[@model='auth.user']/field[@name='first_name']` becomes `user_extension/user/first_name`; the same
     for `last_name` and `email`.
   - `object[@model='crm.phoneaddress']/field[@name='phone']` of the issuing user becomes
     `user_extension/phone_address[1]`.
   - The address of the issuer is `user_extension/postal_address[...]/FIELD` (see
     [Issuing user's address](#issuing-users-address-user_extensionpostal_address)).
8. **Template header, footer and logo.**
   - `object[@model='djangoUserExtension.templateset']/field[@name='addresser']` becomes `document_meta/addresser`.
   - `object[@model='djangoUserExtension.documenttemplate']/field[@name='pagefooterleft']` becomes
     `document_meta/page_footer_left`; `pagefootermiddle` becomes `document_meta/page_footer_middle`;
     `bankingaccountref` becomes `document_meta/banking_account_reference`.
   - The logo: `object[@model='djangoUserExtension.documenttemplate']/field[@name='logo']` plus the
     `filebrowser_directory` prefix becomes the file name in `document_meta/logo_filename`. The PDF service places
     the logo file next to the XSL:

     ```xml
     <xsl:if test="document_meta/logo_filename">
       <fo:external-graphic>
         <xsl:attribute name="src"><xsl:value-of select="document_meta/logo_filename"/></xsl:attribute>
       </fo:external-graphic>
     </xsl:if>
     ```
9. **Text paragraphs.**
   - `object[@model='crm.textparagraphinsalesdocument']` becomes `commercial_document/text_paragraphs/text_paragraph`.
   - `field[@name='purpose']='BS'` becomes `@purpose='BS'`; `field[@name='text_paragraph']` becomes `.`:

     ```xml
     <xsl:for-each select="commercial_document/text_paragraphs/text_paragraph[@purpose='BS']">
       <fo:block><xsl:value-of select="."/></fo:block>
     </xsl:for-each>
     ```
10. **Positions** (the wrapper `items` is new).
    - `<xsl:for-each select="object[@model='crm.position']">` becomes
      `<xsl:for-each select="commercial_document/items/position">`.
    - Inside: `field[@name='quantity']` becomes `quantity`; the same for `position_number`, `description`,
      `discount`, `position_price_per_unit`, `last_calculated_price`, `last_calculated_tax`.
    - The sort `<xsl:sort select="field[@name=position_number]"/>` (the quotes are missing in 1.14.x) becomes
      `<xsl:sort select="position_number" data-type="number"/>`.
11. **Product and unit lookups are gone.**
    - `../object[@model='crm.product' and @pk=$p]/field[@name='title']` becomes `product/title`; the same
      for `description` and `product_type_identifier`; the tax rate is `product/tax_rate`.
    - `../object[@model='crm.unit' and @pk=$u]/field[@name='short_name']` becomes `unit/short_name`
      (`unit/description` likewise).
12. **Currency inside the position loop.** `../object[@model='crm.currency']/field[@name='short_name']` becomes
    `../../currency/short_name` (or the absolute `/koalixcrm-export/commercial_document/currency/short_name`).
13. **Tests for empty values.** `field[@name='X']/None` becomes `not(X) or string(X)=''`. Empty values are left
    out of the XML, so test for the element's absence.
14. **Totals per tax rate.** For a row "tax at 8.1 %" use
    `commercial_document/tax_summary/tax_bucket[@rate='8.1']/taxable_amount` and `.../tax_amount`; the
    document totals are `commercial_document/last_calculated_price` and `commercial_document/last_calculated_tax`.
15. **Dates.** `substring(date, 9, 2)` and similar keep working: dates are ISO text (`YYYY-MM-DD...`).

### Party: contact becomes party

Counterparty of the document. `<contact>` is replaced by `<party id type="organization|contact">`. For
`type="organization"` the name block is `organization`, for `type="contact"` (a natural person) it is `contact`
(this `contact` is a child of `party`, not the old element).

| 1.14.x XPath | v2.0.0 XPath |
| --- | --- |
| `object[@model='crm.contact']` | `commercial_document/party` |
| `object[@model='crm.contact']/@pk` | `commercial_document/party/@id` |
| `object[@model='crm.contact']/field[@name='name']` | `commercial_document/party/display_name` |
| name of a company (the `name` of the contact) | `commercial_document/party/organization/legal_name` |
| legal form | `commercial_document/party/organization/legal_form` (the stored key, for example `ag`) |
| registration number | `commercial_document/party/organization/registration_number` |
| country of the legal seat | `commercial_document/party/organization/legal_seat_country` |
| person: `object[@model='crm.postaladdress']/field[@name='prefix']` | `commercial_document/party/contact/prefix` |
| person: `field[@name='pre_name']` of the address | `commercial_document/party/contact/given_name` |
| person: `field[@name='name']` of the address | `commercial_document/party/contact/family_name` |
| `object[@model='crm.postaladdress']/field[@name='X']` | `commercial_document/party/postal_address[@purpose='billing'][1]/X` |
| `object[@model='crm.phoneaddress']/field[@name='phone']` | `commercial_document/party/phone_number[1]` |
| e-mail address | `commercial_document/party/email_address[1]` |

Addressee line for both kinds (XSLT 1.0; the last branch covers a party without a name block):

```xml
<xsl:template name="party-name">
  <xsl:param name="party"/>
  <xsl:choose>
    <xsl:when test="$party/@type='organization'">
      <xsl:value-of select="$party/organization/legal_name"/>
    </xsl:when>
    <xsl:when test="$party/@type='contact'">
      <xsl:value-of select="$party/contact/prefix"/><xsl:text> </xsl:text>
      <xsl:value-of select="$party/contact/given_name"/><xsl:text> </xsl:text>
      <xsl:value-of select="$party/contact/family_name"/>
    </xsl:when>
    <xsl:otherwise>
      <xsl:value-of select="$party/display_name"/>
    </xsl:otherwise>
  </xsl:choose>
</xsl:template>
```

Call it with `<xsl:call-template name="party-name"><xsl:with-param name="party" select="commercial_document/party"/></xsl:call-template>`.

### Issuing user's address (`user_extension/postal_address`)

The block describes the company of the issuing user. Its person-name child elements `prefix`, `pre_name` and
`name` do not exist; read the name of the issuing user from `user_extension/user/first_name` and
`user_extension/user/last_name`.

1.14.x had no `user_extension` element (its templates read `auth.user`, rule 7). The table is for templates
written against pre-release v2 builds:

| Before | v2.0.0 |
| --- | --- |
| `user_extension/postal_address/prefix`, `pre_name`, `name` | `user_extension/user/first_name`, `user_extension/user/last_name` |
| (not present) | `@is_primary` (attribute), `state`, `subdivision_code`, `address_line_3`, `address_line_4`, `valid_from`, `valid_to` |
| `zip_code` as a number (1.14.x: integer) | `zip_code` as text, leading zeros kept |

`zip_code` is text. Print it with `<xsl:value-of select="zip_code"/>` and do no arithmetic on it (no
`number()`, no `format-number`), or leading zeros disappear.

### Phone and e-mail

`<phone_address>` and `<email_address>` of `user_extension`, and `<phone_number>` and `<email_address>` of the
party, carry `purpose` and `is_primary` as attributes. The phone number is the E.164 text (for example
`+41441234567`). Pick one by attribute:

```xml
<xsl:value-of select="user_extension/phone_address[@is_primary='true'][1]"/>
<xsl:value-of select="commercial_document/party/email_address[@purpose='billing'][1]"/>
```

### Choosing addresses and validity

Billing address first, then the primary one, then any (XPath 1.0 returns union members in document order, so
the priority is spelled out):

```xml
<xsl:variable name="party" select="commercial_document/party"/>
<xsl:variable name="billing" select="$party/postal_address[@purpose='billing']"/>
<xsl:variable name="primary" select="$party/postal_address[@is_primary='true']"/>
<xsl:variable name="addr"
              select="$billing[1] | $primary[not($billing)][1]
                      | $party/postal_address[not($billing) and not($primary)][1]"/>
<xsl:value-of select="$addr/zip_code"/><xsl:text> </xsl:text><xsl:value-of select="$addr/town"/>
```

Optional filter on the validity period of the issuer's address: print only an address that is valid on the
date of the document. `valid_from` and `valid_to` are ISO dates (`YYYY-MM-DD`) and may be missing; with the
dashes removed they compare as numbers. Put this inside `<xsl:template match="koalixcrm-export">`:

```xml
<xsl:variable name="docdate"
              select="translate(substring(commercial_document/date_of_creation, 1, 10), '-', '')"/>
<xsl:for-each select="user_extension/postal_address[
    $docdate = '' or
    ((not(valid_from) or translate(valid_from, '-', '') &lt;= $docdate) and
     (not(valid_to)   or translate(valid_to,   '-', '') &gt;= $docdate))][1]">
  <xsl:value-of select="address_line_1"/>
</xsl:for-each>
```

### The tool

`tools/migrate_xsl_v1_to_v2.py` rewrites the mechanical rules in place: rules 1 to 4 and 6 to 13, the user
fields of rule 7, and the paths of rule 5 (the addressee names of a person stay manual). It also replaces the
addressee block (name and address lines, rule 6) and the logo by the v2 form, and it removes a trailing
`<xsl:apply-templates/>` that would copy the text of the document into the page. The phone number of
`crm.phoneaddress` is translated to the party (rule 6); where the template prints the phone of the issuing user,
change it to `user_extension/phone_address[1]` (rule 7). It needs only Python 3 and runs from a checkout of this
repository at the v2.0.0 tag; it is not part of the Docker images or the wheel. **It overwrites the files**: work
on copies or look at the diff first with `--dry-run`.

```bash
python tools/migrate_xsl_v1_to_v2.py --dry-run templates/invoice.xsl
python tools/migrate_xsl_v1_to_v2.py templates/invoice.xsl templates/quote.xsl
```

For your own templates outside the repository pass the files as arguments (`FILE...`), or point
`KOALIXCRM_LEGACY_TEMPLATE_DIR` at the directory that holds them:

```bash
export KOALIXCRM_LEGACY_TEMPLATE_DIR=/path/to/your/templatefiles
python tools/migrate_xsl_v1_to_v2.py --all
```

`--all` processes every `*.xsl` in that directory and in the two default-template directories of the
repository (`projectsettings/static/default_templates/de` and `.../en`), which the tool finds relative to its own
location. The tool prints per file which rules it applied.

**After the tool, finish by hand.** The tool marks places that need a decision with `MIGRATION_TODO`; find them
with:

```bash
grep -n MIGRATION_TODO templates/*.xsl
```

| Marker in the XPath | Replace by |
| --- | --- |
| `_MIGRATION_TODO_addressee_pre_name`, `_MIGRATION_TODO_addressee_name` | the addressee [snippet](#party-contact-becomes-party) (rule 5) |
| `_MIGRATION_TODO_number_is_part_of_address_line_1` | nothing: street and number are one value in `address_line_1` (rule 6) |
| `_MIGRATION_TODO_documenttemplate_...`, `_MIGRATION_TODO_templateset_...` | the `document_meta` element of rule 8 for that field, if there is one |

A marker is an element name that selects nothing, so an unfinished template renders without error but leaves
the text out.

### Check a migrated template

Before you install it:

1. Optional offline check against the example XML above (`xsltproc` is XSLT 1.0, like the PDF service); the
   result must be a non-empty XSL-FO tree:

   ```bash
   xsltproc invoice.xsl koalixcrm-export-example.xml > invoice.fo
   ```

2. Install the template (next section) on a test template set, open an invoice that uses it and run the action
   **Create PDF** (document list in the Django admin). Open the PDF.

The template passes when the PDF is not empty, shows the addressee (name and address), the positions with
quantities and prices, and the totals and tax.

### Install a migrated template

In the Django admin open the document template (for example **Invoice templates**) and replace the **XSL
File** with the migrated file; the same place holds the **FOP Configuration File** and the **Logo**. The files are
stored in the object storage (`templates/`). The PDF service fetches the template through the REST interface of
the document templates: `GET /koalixcrm_core/api/v1/<workspace_id>/document-templates/<id>/xsl/` answers with a
short-lived redirect to the file (`.../fop-config/` and `.../logo/` likewise). Nothing else needs a restart.

The FOP configuration and logo files of templates carried over from 1.14.x are not in the object storage yet.
Upload them in the admin, or put the old template files in a directory, set `KOALIXCRM_LEGACY_TEMPLATE_DIR` to
it and run `python manage.py seed_document_template_files`, which uploads the files the template rows point to
when the storage lacks them.

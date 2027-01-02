# KoalixCRM v2.0.0 release notes

v2.0.0 is a major release. It restructures the application, moves contacts into the party model, and adds
infrastructure that operators must provide. **Read "Breaking changes for operators" before you upgrade.**

- Upgrade guide (backup, gate, snapshot, restore): [migration-v1.14.0-to-v2.0.0.md](migration-v1.14.0-to-v2.0.0.md)
- Your own XSL-FO document templates: [XSLT template migration](migration-v1.14.0-to-v2.0.0.md#xslt-template-migration)

## Breaking changes for operators

### Upgrade path and gate

- Only 1.14.x installations can be upgraded in place; an older database is refused ("upgrade to 1.14.x first").
  Action: update older installations to 1.14.x first.
- The upgrade is one-way. There is no in-place downgrade. Action: take a backup and test on a copy.
- Containers do not start against a 1.14.x database unless you confirm the backup. Action: set the variable
  below for the upgrade run. The gate belongs to `sync_split_migrations` only; a direct `migrate` is not guarded.

  ```bash
  KOALIXCRM_V1_BACKUP_CONFIRMED=i-made-a-backup-before-upgrade-and-stored-it-safely
  ```

- Before the first schema change an automatic snapshot of the 1.14 data is taken (SQLite: a file next to the
  database; PostgreSQL: the schema `koalixcrm_v1_snapshot`). Action: keep it until you have checked v2, then remove it
  with `python manage.py v1_snapshot_delete --confirm-delete`. `KOALIXCRM_V1_SNAPSHOT=skip` skips the snapshot;
  then only your own backup brings you back.
- Details, restore procedures and troubleshooting: [upgrade guide](migration-v1.14.0-to-v2.0.0.md).

### Operating model

- v2.0.0 ships images for Django and Celery with a built-in production settings module,
  `projectsettings.settings.production_docker_postgres_settings`, configured only by environment variables
  (`SECRET_KEY` is mandatory, `DEBUG` is off by default, `DJANGO_ALLOWED_HOSTS` defaults to `localhost`).
  Action: set the variables listed in the [upgrade guide](migration-v1.14.0-to-v2.0.0.md#environment-variables-of-the-django-image).
- Orchestration is yours. v2.0.0 ships no Compose or Terraform files for production operation. Action: build
  your own deployment from the images.
- `koalixcrm-prod-container` stays at version 1.14 and does not update itself to v2. Action: operators of that
  image follow
  [the section for koalixcrm-prod-container](migration-v1.14.0-to-v2.0.0.md#operators-of-koalixcrm-prod-container-114);
  the variables `SQL_ENGINE`, `SQL_DATABASE`, `SQL_USER`, `SQL_PASSWORD`, `SQL_HOST`, `SQL_PORT`, `SECRET_KEY`,
  `DJANGO_ALLOWED_HOSTS` and `DEBUG` carry over.

### Roles decide the permissions (required step after the upgrade)

- Every user needs a role in a workspace. Until then only superusers have any rights: the REST API answers 403
  and the admin shows nothing. Action: after the upgrade, add your users to the role groups
  `koalixcrm:<workspace id>:<role>` that the upgrade creates.
- Permissions given by hand no longer give rights on the data of a workspace. A group with a role gets its
  permissions from the role, and renaming a group to a `koalixcrm:` or `oidc:` name removes its hand-given
  permissions at once. Action: do not rename 1.14 groups; move the users to the role groups.
- Only superusers manage users, groups and roles.
- Plugins: an admin action or a writing REST action without a declaration of its permissions is offered to
  superusers only. Action: declare them.

Details and the table of what each role may do:
[upgrade guide](migration-v1.14.0-to-v2.0.0.md#after-the-upgrade-roles-and-changed-behaviour).

### New infrastructure

| Service | Required for | Operator action |
| --- | --- | --- |
| Celery worker and beat (image `koalixcrm_celery`) | background processing | Run the worker image; set `CELERY_BROKER_URL`, `CELERY_SQS`, `AWS_REGION` (and `SQS_ENDPOINT_URL` for ElasticMQ) |
| Message queue: SQS (for development and test ElasticMQ) | PDF export commands and Celery | Provide the queues; set `KOALIXCRM_MICROSERVICE_SQS` and `SQS_ENDPOINT_URL` for ElasticMQ |
| FOP/PDF service (Java, `koalixcrm-fop-service`) | every PDF output | Run the service, give it the queue and the API access; register its service account once with `python manage.py grant_service_account` ([upgrade guide](migration-v1.14.0-to-v2.0.0.md#after-the-upgrade-roles-and-changed-behaviour)); migrate your XSL templates |
| S3-compatible object storage | PDFs, media and document template files | Provide the buckets; set `S3_ENDPOINT_URL`, `S3_PDF_BUCKET`, `S3_MEDIA_BUCKET`, `S3_PUBLIC_ENDPOINT_URL` as needed |
| OIDC provider | OIDC login, REST API authentication and the service account of the workers | Register clients; set `ADMIN_OIDC_ISSUER`, `ADMIN_OIDC_CLIENT_ID`, `ADMIN_OIDC_CLIENT_SECRET`, `CELERY_WORKER_M2M_OIDC_ISSUER`, `CELERY_WORKER_M2M_CLIENT_ID`, `CELERY_WORKER_M2M_CLIENT_SECRET`, `OIDC_ISSUER`, `OIDC_ACCEPTED_AUDIENCES`, `SITE_URL` |

Data is organised in **workspaces**: every REST resource lives under a workspace. Setup: see
[Local setup with Docker Desktop](setup-local-docker-desktop.md) and [Linux server install](setup-linux-server.md);
the full variable table is in the [upgrade guide](migration-v1.14.0-to-v2.0.0.md#environment-variables-of-the-django-image).

### Settings for pip installations

`pip install koalix-crm` does not contain the package `projectsettings`; your settings module stays yours and must be
updated. Python 3.11 or newer is required. Action: follow
[pip installations](migration-v1.14.0-to-v2.0.0.md#pip-installations); run `sync_split_migrations` before
`migrate` to get the gate and the snapshot.

#### INSTALLED_APPS for pip installations

| Entry | App label |
| --- | --- |
| `koalixcrm.core` | `core` |
| `koalixcrm.contacts` | `contacts` |
| `koalixcrm.products` | `products` |
| `koalixcrm.stock` | `stock` |
| `koalixcrm.contracts` | `contract_object_management` |
| `koalixcrm.reporting` | `reporting` |
| `koalixcrm.accounting` | `accounting` |
| `koalixcrm.djangoUserExtension` | `djangoUserExtension` |
| `koalixcrm.subscriptions` | `subscriptions` |

Also required: `grappelli.dashboard`, `grappelli`, `filebrowser`, `rest_framework`, `django_filters`,
`drf_spectacular`, `storages`.

The app `crm` is removed. Its content moved to `contacts` (contacts, addresses), `core` (shared value objects such
as currency, unit, tax, and cross-cutting infrastructure), `products`, `contract_object_management`
(`koalixcrm.contracts`) and `reporting`; `stock` is new. Database table names keep the `crm_` prefix.
Action: remove `koalixcrm.crm` from `INSTALLED_APPS`, add the entries above.

New or changed settings keys a pip installation sets:

- `MIDDLEWARE`: `koalixcrm.core.middleware.workspace_context.WorkspaceContextMiddleware` (new) and
  `koalixcrm.core.middleware.timezoneMiddleware.TimezoneMiddleware` (moved from `koalixcrm.crm`)
- `TEMPLATES`: context processor `koalixcrm.core.context_processors.workspace_context`
- `AUTHENTICATION_BACKENDS`, `REST_FRAMEWORK` (authentication, pagination, filters), `SPECTACULAR_SETTINGS`,
  `LOGIN_URL`
- `OIDC_ISSUER`, `OIDC_ACCEPTED_AUDIENCES`
- the keys of `projectsettings/settings/v2_service_settings.py`: `S3_ENDPOINT_URL`, `S3_PDF_BUCKET`,
  `S3_MEDIA_BUCKET`, `S3_PUBLIC_ENDPOINT_URL`, `PRESIGNED_DOWNLOAD_URL_EXPIRY`, `ADMIN_OIDC_ISSUER`,
  `ADMIN_OIDC_CLIENT_ID`, `ADMIN_OIDC_CLIENT_SECRET`, `CELERY_WORKER_M2M_OIDC_ISSUER`,
  `CELERY_WORKER_M2M_CLIENT_ID`, `CELERY_WORKER_M2M_CLIENT_SECRET`, `SITE_URL`

koalixcrm puts its backend `koalixcrm.core.auth_backends.WorkspaceRoleBackend` first in
`AUTHENTICATION_BACKENDS`, also if your settings do not list it. The project then has at least two backends if it
had one before, so a call of `django.contrib.auth.login()` for a user that did not come from `authenticate()` needs
the argument `backend=`, for example `backend='django.contrib.auth.backends.ModelBackend'`. Action: check your
code and your plugins for such calls.

Use `koalixcrm.shared.renderers.BrowsableAPIRendererWithoutForms` as browsable API renderer in
`REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES']`, as `base_settings.py` does. The renderer of Django REST framework
fills the select boxes of its HTML forms with rows that the user may not read.

#### REST paths

Every REST path now has a workspace segment: `/<service>/api/v1/<workspace_id>/...`, for example
`/koalixcrm_contacts/api/v1/<workspace_id>/...`; the services are `koalixcrm_accounting`, `koalixcrm_contacts`,
`koalixcrm_products`, `koalixcrm_stock`, `koalixcrm_core`, `koalixcrm_contracts` and `koalixcrm_reporting`.
Action: change the URLs of your clients.

### Accounting

- Accounting data belongs to a workspace; sums and reports count one workspace only. Action: check the books after
  the upgrade ([upgrade guide](migration-v1.14.0-to-v2.0.0.md#accounting-is-kept-per-workspace)).
- The roles Admin (edit) and Accounting (create and change) give access to accounting.
- Credit notes have their own document template. Action: create one and enter it in your template sets.
- Tax rates belong to a workspace, and a booked tax rate no longer changes. Action: for a new rate create a new tax
  rate and give it to the products ([upgrade guide](migration-v1.14.0-to-v2.0.0.md#booking-documents)).
- Documents are booked per tax rate; the field `tax` of a booking names it.
- REST: the document references of a booking are IDs and, like `entry_kind` and `tax`, read only.
- Invoices with tax, credit notes and refunds can be booked. Action: set the booking currency of every workspace
  and the passiva account of every tax rate ([upgrade guide](migration-v1.14.0-to-v2.0.0.md#booking-documents)).
- Booked documents and their bookings can no longer be changed; REST answers 409.
- Plugins: the booking methods of invoices and credit notes are gone; use
  `koalixcrm.accounting.document_booking`.
- `koalixcrm.accounting` requires `core`, `djangoUserExtension`, `contracts` and `products`. Action (pip
  installations): decide before the first `migrate` whether you install it
  ([optional apps](architecture/optional_apps.md#accounting-is-chosen-before-the-first-migrate)).

### XSL templates

Every XSL-FO template of 1.14.x (your own and the default templates of releases before v2.0.0) must be migrated
for v2.0.0; the PDF service otherwise ends with "Document is empty". Action: follow
[XSLT template migration](migration-v1.14.0-to-v2.0.0.md#xslt-template-migration).

### Data model and API

- Contacts, customers and suppliers live in the party model; the legacy contact tables are removed by the
  migrations. Action: verify the data on a copy before the upgrade (see the guide).
- The REST API has no backward compatibility with 1.14.x. Action: adapt every API client.
- The nested PDF-export JSON names the product's unit and tax `base_uom` and `tax_class` (there is no
  `default_unit` or `tax`). In the PDF-export XML the product of a position is the element `product`.
- Every product has at least one variant, and SKU, GTIN and MPN are fields of the variant. SKU and GTIN are
  unique within a workspace; a GTIN is checked and stored with 14 digits. The upgrade creates the variants and
  lists products that share a product number. Action: see "Products and variants" in the upgrade guide.
- A product number that another product of the workspace has is refused. The product list filters by `sku`.
- Products in REST: `manufacturer_party` and `product_family` are ids, `base_uom` and `tax_class` stay nested,
  and `kit_mode`, `product_family` and `manufacturer_party` are writable. The kind of a product stays fixed once it
  has stock, movements, a bill of materials, a service profile or a kit mode. Action: adapt API clients.
- The REST API of products and stock answers a faulty write with HTTP 400 and the field: duplicate values,
  references to rows that do not exist, unknown fields and read-only fields with a changed value. Actions report
  errors by field, no longer under `detail`. Action: send only the fields of the resource and read field errors.
- The name of a product family is unique within a workspace, and all products of a family have the same kind. A
  product has one value of an attribute, unless the attribute is marked as multivalued.
- A document position with a product names a variant of it (REST field `variant`). It is set by itself for a
  product with one variant; otherwise a write without it is refused with HTTP 400. The upgrade fills existing
  positions. Action: let API clients send `variant` for products with several variants.
- Positions are priced with the prices of their variant only. A price list applies by itself only through the
  customer segment, never when it has a channel. `Product.get_price` is gone; use
  `koalixcrm.products.services.price_resolution.resolve_price`.
- A new or changed price that is negative, ends before it starts or overlaps a price of the same variant, price
  list, party group, unit and currency is refused. Existing prices stay until they are changed.
- Stock movements: the quantity is greater than zero and the source and destination location give the direction,
  for adjustments too. It is converted into the base unit of the product (`qty_base`) and stock is kept in that
  unit; a missing conversion is refused. A movement can carry a cost per base unit with its currency, and keeps
  the document reference sent over REST. Action: send positive quantities.
- A movement with `compensates` reverses another one and takes its fields over from it; a movement is reversed
  once. A serial unit is in stock at one location at most.
- On-hand records and stock balances are read-only, over REST (HTTP 405) and in the admin, for superusers too.
  Action: correct stock with a movement or an inventory count.
- The base unit of a product is fixed once it has a movement, the tracking mode of a variant while it has stock
  or a movement.
- A scanned code without GS1 prefix that fits several records is answered with HTTP 409 and the `candidates`;
  a GTIN is found in every spelling.

from django.apps import AppConfig


class AccountingConfig(AppConfig):
    name = "koalixcrm.accounting"
    label = "accounting"
    default_auto_field = "django.db.models.BigAutoField"
    required_peers: tuple[str, ...] = (
        "koalixcrm.core", "koalixcrm.djangoUserExtension", "koalixcrm.contracts", "koalixcrm.products")
    optional_peers: tuple[str, ...] = ()

    def ready(self) -> None:
        from koalixcrm.core.app_checks import register_peer_check

        register_peer_check(self)
        from koalixcrm.accounting import admin_hooks  # noqa: F401
        from koalixcrm.accounting.admin.document_booking_actions import add_booking_actions
        from koalixcrm.accounting.document_booking import document_is_booked
        from koalixcrm.accounting.signals import locks  # noqa: F401
        from koalixcrm.contracts.booked import register_booked_answer

        register_booked_answer(document_is_booked)
        add_booking_actions()

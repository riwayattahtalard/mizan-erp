from django.apps import AppConfig


class AccountingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.accounting'
    verbose_name = 'Comptabilité'

    def ready(self):
        # Comptabilisation automatique des documents de gestion.
        from apps.accounting import signals

        signals.register()

from django.apps import AppConfig


class CustomFieldsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.customfields'
    verbose_name = 'Champs personnalisés'

    def ready(self):
        """Charge les déclarations ``<app>/customfields.py`` de chaque application."""
        from django.utils.module_loading import autodiscover_modules

        autodiscover_modules('customfields')

from django.apps import AppConfig


class PublicApiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.publicapi'
    verbose_name = 'API publique'

    def ready(self):
        from apps.publicapi import events   # noqa: F401  branche les émetteurs
        events.register()

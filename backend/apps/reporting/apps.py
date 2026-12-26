from django.apps import AppConfig


class ReportingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.reporting'
    verbose_name = 'Rapports'

    def ready(self):
        from django.utils.module_loading import autodiscover_modules

        autodiscover_modules('datasets')

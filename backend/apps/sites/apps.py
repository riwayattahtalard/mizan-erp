from django.apps import AppConfig


class SitesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.sites'
    verbose_name = 'Sites'
    
    def ready(self):
        # Import signals
        try:
            import apps.sites.signals
        except ImportError:
            pass
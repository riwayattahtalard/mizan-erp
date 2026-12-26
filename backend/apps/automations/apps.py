from django.apps import AppConfig


class AutomationsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.automations'
    verbose_name = 'Automatisations'

    def ready(self):
        from django.utils.module_loading import autodiscover_modules

        # Déclarations des applications : quels objets sont automatisables et
        # quels champs y sont exposés.
        autodiscover_modules('automations')
        # Branche les signaux une fois le registre peuplé — sans quoi on
        # écouterait des modèles dont on ne sait rien.
        from apps.automations import engine

        engine.connect_signals()

from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.core'
    verbose_name = 'Core'
    
    def ready(self):
        # Import signals
        try:
            import apps.core.signals
        except ImportError:
            pass

        # Traçabilité automatique : signaux sur les modèles suivis.
        import apps.core.audit  # noqa: F401

        # Inaltérabilité des pièces légales (factures, écritures, paie).
        import apps.core.retention  # noqa: F401

        # Contrôles de démarrage : secrets et clés de chiffrement (core.E00x).
        import apps.core.checks  # noqa: F401

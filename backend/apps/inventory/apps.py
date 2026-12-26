from django.apps import AppConfig


class InventoryConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.inventory'
    verbose_name = 'Gestion de stock'

    def ready(self):
        # Mouvements de stock produits par les factures d'achat et de vente.
        from apps.inventory import signals

        signals.register()

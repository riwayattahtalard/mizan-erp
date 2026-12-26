from django.apps import AppConfig


class ApprovalsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.approvals'
    verbose_name = 'Validations'

    def ready(self):
        """Charge les adaptateurs ``<app>/approvals.py`` de chaque application.

        Le moteur ne connaît aucune application métier : ce sont les achats, les
        congés ou la paie qui viennent se déclarer ici. Sans cette inversion,
        ajouter un onzième document à valider obligerait à modifier le moteur —
        et le moteur finirait par importer la moitié du projet.
        """
        from django.utils.module_loading import autodiscover_modules

        autodiscover_modules('approvals')

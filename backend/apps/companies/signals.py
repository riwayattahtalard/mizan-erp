# backend/apps/companies/signals.py
from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Company


@receiver(post_save, sender=Company)
def seed_company_defaults(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created:
        # Unités de mesure par défaut (l'utilisateur peut en ajouter d'autres).
        from apps.articles.defaults import seed_default_units
        seed_default_units(instance)
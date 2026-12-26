# backend/apps/core/signals.py
from django.db import connection
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from django.contrib.postgres.search import SearchVector
from apps.contacts.models import Contact
from apps.sites.models import Site


def _is_postgres():
    """SearchVector is PostgreSQL-only; skip it on other backends (e.g. SQLite tests)."""
    return connection.vendor == 'postgresql'


@receiver(post_save, sender=Contact)
def update_contact_search_vector(sender, instance, **kwargs):
    """Update search vector when contact is saved"""
    if not _is_postgres():
        return
    if not kwargs.get('update_fields') or 'search_vector' not in kwargs.get('update_fields', []):
        Contact.objects.filter(pk=instance.pk).update(
            search_vector=SearchVector(
                'name', weight='A', config='french'
            ) + SearchVector(
                'company_name', weight='A', config='french'
            ) + SearchVector(
                'email', weight='B', config='french'
            ) + SearchVector(
                'phone', weight='C', config='french'
            ) + SearchVector(
                'mobile', weight='C', config='french'
            )
        )


@receiver(post_save, sender=Site)
def update_site_search_vector(sender, instance, **kwargs):
    """Update search vector when site is saved"""
    if not _is_postgres():
        return
    if not kwargs.get('update_fields') or 'search_vector' not in kwargs.get('update_fields', []):
        Site.objects.filter(pk=instance.pk).update(
            search_vector=SearchVector(
                'code', weight='A', config='french'
            ) + SearchVector(
                'designation', weight='A', config='french'
            ) + SearchVector(
                'address', weight='B', config='french'
            ) + SearchVector(
                'city', weight='C', config='french'
            )
        )
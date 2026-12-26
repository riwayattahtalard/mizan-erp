# backend/apps/core/filters.py
import re

import django_filters
from django import forms
from django.db.models import Case, IntegerField, Q, Value, When
from django.db.models.functions import Replace, Upper
from rest_framework.filters import SearchFilter

from apps.contracts.models import Contract

# Séparateurs ignorés par la recherche « compacte » : les sigles saisis
# « A B C D », « X.Y.Z » ou « A-B-C-D » doivent sortir sur « ABCD » / « XYZ ».
_COMPACT_SEPARATORS = (' ', '.', '-', '_', '/', "'")


def _compact_expr(field):
    expr = Upper(field)
    for sep in _COMPACT_SEPARATORS:
        expr = Replace(expr, Value(sep), Value(''))
    return expr


class CompactSearchFilter(SearchFilter):
    """SearchFilter de DRF + correspondance sans espaces ni ponctuation sur
    ``compact_search_fields`` de la vue, avec ces correspondances EN TÊTE.

    Le classement compte : DRF découpe « A B C D » en quatre lettres isolées
    qui matchent presque tout le répertoire, et les listes qui n'affichent
    que les premiers résultats (panneau d'affectation du planning) noyaient
    le bon client. Rang 0 = nom compact identique, 1 = contenu, 2 = le reste.
    À placer APRÈS OrderingFilter : l'ordre choisi départage chaque rang.
    """

    def filter_queryset(self, request, queryset, view):
        results = super().filter_queryset(request, queryset, view)
        fields = getattr(view, 'compact_search_fields', ())
        compact = re.sub(r"[\s.\-_/']", '', ''.join(self.get_search_terms(request))).upper()
        if not fields or len(compact) < 2:
            return results
        ordering = list(queryset.query.order_by) or list(queryset.model._meta.ordering)
        exact, partial = Q(), Q()
        for f in fields:
            exact |= Q(**{f'_compact_{f}': compact})
            partial |= Q(**{f'_compact_{f}__contains': compact})
        return (queryset
                .annotate(**{f'_compact_{f}': _compact_expr(f) for f in fields})
                .filter(Q(pk__in=results.values('pk')) | partial)
                .annotate(_compact_rank=Case(
                    When(exact, then=Value(0)), When(partial, then=Value(1)),
                    default=Value(2), output_field=IntegerField()))
                .order_by('_compact_rank', *ordering))


class CompanyFilter(django_filters.FilterSet):
    """Base filter for company-scoped models"""

    # Removed search field to avoid conflicts with DRF SearchFilter
    created_after = django_filters.DateFilter(field_name='created_at', lookup_expr='gte')
    created_before = django_filters.DateFilter(field_name='created_at', lookup_expr='lte')

    class Meta:
        fields = ['created_after', 'created_before']


class ContactFilter(CompanyFilter):
    """Filter for contacts"""
    
    is_company = django_filters.BooleanFilter()
    is_customer = django_filters.BooleanFilter()
    is_supplier = django_filters.BooleanFilter()
    status = django_filters.ChoiceFilter(choices=[
        ('customer', 'Customer'),
        ('occasional', 'Occasional'),
        ('terminated', 'Terminated'),
        ('inactive', 'Inactive'),
        ('archived', 'Archived'),
    ])
    assigned_to_me = django_filters.BooleanFilter(method='filter_assigned_to_me')
    city = django_filters.CharFilter(field_name='city', lookup_expr='icontains')
    country = django_filters.NumberFilter(field_name='country_id')
    

    
    def filter_assigned_to_me(self, queryset, name, value):
        if value and hasattr(self.request, 'user'):
            return queryset.filter(assigned_user=self.request.user)
        return queryset
    
    class Meta:
        fields = ['is_company', 'is_customer', 'is_supplier',
                 'status', 'assigned_to_me', 'city', 'country',
                 'created_after', 'created_before']


class SiteFilter(CompanyFilter):
    """Filter for sites"""
    
    site_type = django_filters.ChoiceFilter(choices=[
        ('office', 'Office'),
        ('warehouse', 'Warehouse'),
        ('shop', 'Shop'),
        ('factory', 'Factory'),
        ('branch', 'Branch'),
    ])
    status = django_filters.ChoiceFilter(choices=[
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('maintenance', 'Under Maintenance'),
        ('closed', 'Closed'),
    ])
    contact = django_filters.NumberFilter(field_name='contacts')
    assigned_to_me = django_filters.BooleanFilter(method='filter_assigned_to_me')
    

    
    def filter_assigned_to_me(self, queryset, name, value):
        if value and hasattr(self.request, 'user'):
            return queryset.filter(assigned_user=self.request.user)
        return queryset
    
    class Meta:
        fields = ['site_type', 'status', 'contact', 'assigned_to_me',
                 'created_after', 'created_before']


class ContractFilter(CompanyFilter):
    """Filter for contracts"""

    # Choix lus sur le modèle : une liste recopiée ici avait perdu la moitié
    # des types et des statuts (filtrer « abonnement » répondait 400).
    contract_type = django_filters.ChoiceFilter(choices=Contract.CONTRACT_TYPES)
    status = django_filters.ChoiceFilter(choices=Contract.STATUS_CHOICES)
    contact = django_filters.NumberFilter(field_name='contact_id')
    assigned_to_me = django_filters.BooleanFilter(method='filter_assigned_to_me')
    expiring_soon = django_filters.BooleanFilter(method='filter_expiring_soon')
    

    
    def filter_assigned_to_me(self, queryset, name, value):
        if value and hasattr(self.request, 'user'):
            return queryset.filter(assigned_user=self.request.user)
        return queryset
    
    def filter_expiring_soon(self, queryset, name, value):
        if value:
            from django.utils import timezone
            from datetime import timedelta
            
            next_month = timezone.now().date() + timedelta(days=30)
            return queryset.filter(
                end_date__lte=next_month,
                status='active'
            )
        return queryset
    
    class Meta:
        fields = ['contract_type', 'status', 'contact',
                 'assigned_to_me', 'expiring_soon',
                 'created_after', 'created_before']


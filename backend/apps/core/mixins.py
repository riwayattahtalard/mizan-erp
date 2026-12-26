# backend/apps/core/mixins.py
from contextlib import contextmanager

from django.db import IntegrityError
from django.db.models import Q
from rest_framework import serializers, viewsets
from apps.users.models import UserCompanyRole
from apps.core.tenant import get_request_company_id


@contextmanager
def _integrity_as_validation_error():
    """
    Traduit une violation d'unicité en erreur 400 plutôt qu'en 500.

    Les modèles multi-tenants portent des contraintes du type
    ``unique_together = ['name', 'company']``. Comme ``company`` est injecté
    par le mixin et reste ``read_only`` dans les serializers, DRF ne peut pas
    construire son ``UniqueTogetherValidator`` : le doublon remonte alors en
    ``IntegrityError`` non gérée. On la convertit ici en erreur de validation.
    """
    try:
        yield
    except IntegrityError as exc:
        message = str(exc)
        if 'unique' in message.lower() or 'duplicate key' in message.lower():
            raise serializers.ValidationError({
                'non_field_errors': [
                    "Un enregistrement portant ces valeurs existe déjà "
                    "pour cette société."
                ]
            }) from exc
        raise


class PeriodLockedDeleteMixin:
    """
    Traduit le refus du verrou comptable en 400 plutôt qu'en 500.

    Supprimer un document comptabilisé dans une période figée est bloqué au
    niveau du modèle (voir ``apps.accounting.signals``) : la donnée est
    protégée dans tous les cas, ce mixin ne fait qu'expliquer le refus à
    l'utilisateur au lieu de lui montrer une erreur serveur.
    """

    def perform_destroy(self, instance):
        from django.core.exceptions import ValidationError as DjangoValidationError

        try:
            super().perform_destroy(instance)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({'error': '; '.join(exc.messages)}) from exc


class CompanyFilterMixin:
    """
    Mixin to automatically filter queries by the user's validated company.
    """

    def get_queryset(self):
        queryset = super().get_queryset()

        if not (hasattr(self.request, 'user') and self.request.user.is_authenticated):
            return queryset.none()

        company_id = get_request_company_id(self.request)

        # Only scope models that actually carry a company column.
        model = getattr(queryset, 'model', None)
        if model is not None and hasattr(model, 'company'):
            if not company_id:
                # No valid company in context -> never leak rows.
                return queryset.none()
            queryset = queryset.filter(company_id=company_id)

        return queryset

    def perform_create(self, serializer):
        """Ensure new objects are created within the user's validated company."""
        company_id = get_request_company_id(self.request, raise_exception=True)

        with _integrity_as_validation_error():
            if hasattr(serializer.Meta.model, 'company'):
                serializer.save(company_id=company_id)
            else:
                serializer.save()

    def perform_update(self, serializer):
        """Same unique-constraint translation on update."""
        with _integrity_as_validation_error():
            serializer.save()


class UserAssignmentMixin:
    """
    Mixin to filter objects based on user assignment
    """
    
    def get_queryset(self):
        queryset = super().get_queryset()
        
        if not hasattr(self.request, 'user') or not self.request.user.is_authenticated:
            return queryset.none()

        company_id = get_request_company_id(self.request)
        if not company_id:
            return queryset.none()

        # Check if user can see all records
        try:
            role = UserCompanyRole.objects.get(
                user=self.request.user,
                company_id=company_id,
                is_active=True
            )
            
            if role.can_see_all_contacts:
                return queryset
            
            # Filter to only assigned records
            return queryset.filter(
                Q(assigned_user=self.request.user) |
                Q(created_by=self.request.user)
            )
            
        except UserCompanyRole.DoesNotExist:
            return queryset.none()

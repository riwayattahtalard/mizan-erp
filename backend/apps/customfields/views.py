"""API de paramétrage des champs personnalisés.

Réservée à l'administration de la société : un champ ajouté apparaît sur la
fiche de tout le monde, et un champ rendu obligatoire bloque la saisie de tout
le monde. Ce n'est pas un réglage personnel.
"""
from django.db.models import Count
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, IsCompanyAdmin
from apps.core.tenant import get_request_company_id
from apps.customfields import registry
from apps.customfields.models import CustomFieldDefinition
from apps.customfields.serializers import CustomFieldDefinitionSerializer


class CustomFieldDefinitionViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = CustomFieldDefinitionSerializer
    permission_classes = BASE_PERMISSIONS + [IsCompanyAdmin]
    required_features = ['platform.custom_fields']
    queryset = CustomFieldDefinition.objects.all()
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['target', 'is_active', 'field_type']
    ordering = ['target', 'position']

    @action(detail=False, methods=['get'])
    def targets(self, request):
        """Fiches extensibles, avec le nombre de champs déjà définis.

        Le compteur évite l'aller-retour que ferait l'écran de paramétrage pour
        savoir lesquelles montrer en premier.
        """
        company_id = get_request_company_id(request)
        comptes = {}
        if company_id:
            comptes = dict(
                CustomFieldDefinition.objects
                .filter(company_id=company_id)
                .values_list('target')
                .annotate(n=Count('id'))
            )

        return Response([
            {
                'key': t.key,
                'label': t.label,
                'module': t.module,
                'field_count': comptes.get(t.key, 0),
            }
            for t in registry.all_targets()
        ])

"""API des règles d'automatisation.

Réservée à l'administration : une règle agit sur les enregistrements de toute la
société et peut écrire dans leurs champs. Ce n'est pas un réglage personnel.
"""
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.automations import engine, registry
from apps.automations.models import AutomationRule, AutomationRun
from apps.automations.serializers import (
    AutomationRuleSerializer, AutomationRunSerializer,
)
from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, IsCompanyAdmin
from apps.core.tenant import get_request_company_id


class AutomationRuleViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = AutomationRuleSerializer
    permission_classes = BASE_PERMISSIONS + [IsCompanyAdmin]
    required_features = ['platform.automations']
    queryset = AutomationRule.objects.prefetch_related('actions', 'runs')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['target', 'trigger', 'is_active']
    ordering = ['target', 'name']

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id, created_by=self.request.user)

    @action(detail=False, methods=['get'])
    def targets(self, request):
        """Objets automatisables et champs exposés.

        C'est cette réponse qui construit l'éditeur de règle : les opérateurs et
        la saisie de valeur dépendent de la nature du champ, et la modification
        n'est proposée que sur les champs déclarés modifiables.
        """
        return Response([
            {
                'key': t.key,
                'label': t.label,
                'fields': [
                    {
                        'name': f.name, 'label': f.label, 'kind': f.kind,
                        'choices': list(f.choices), 'writable': f.writable,
                    }
                    for f in t.fields
                ],
            }
            for t in registry.all_targets()
        ])

    @action(detail=False, methods=['get'])
    def operators(self, request):
        return Response([
            {'value': v, 'label': l} for v, l in AutomationRule.OPERATORS])

    @action(detail=True, methods=['post'])
    def run_now(self, request, pk=None):
        """Passe une règle de date immédiatement, sans attendre le lendemain.

        Sans ce bouton, régler un rappel d'échéance se vérifie en attendant
        vingt-quatre heures — donc ne se vérifie pas, et l'utilisateur découvre
        son erreur le jour où l'alerte n'arrive pas.
        """
        rule = self.get_object()
        if rule.trigger != 'date_reached':
            return Response(
                {'error': "Seules les règles à déclencheur de date se passent à la demande."},
                status=status.HTTP_400_BAD_REQUEST)

        joues = engine.executer_regles_de_date(company_id=rule.company_id)
        return Response({'triggered': joues})


class AutomationRunViewSet(CompanyFilterMixin, viewsets.ReadOnlyModelViewSet):
    """Journal des déclenchements — le seul moyen de diagnostiquer une règle."""

    serializer_class = AutomationRunSerializer
    permission_classes = BASE_PERMISSIONS + [IsCompanyAdmin]
    queryset = AutomationRun.objects.select_related('rule')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['rule', 'status']
    ordering = ['-ran_at']

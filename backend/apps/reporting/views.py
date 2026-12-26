"""API des rapports paramétrables."""
from django.http import HttpResponse
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.tenant import get_request_company_id
from apps.reporting import engine, registry
from apps.reporting.models import ReportDefinition
from apps.reporting.serializers import ReportDefinitionSerializer


def _datasets_autorises(request, company_id):
    """Jeux de données dont l'utilisateur a la section.

    Un utilisateur cantonné aux passages ne doit pas pouvoir bâtir un rapport
    sur la paie : c'est exactement le genre de contournement qu'un constructeur
    de rapports ouvrirait si son accès ne suivait pas les sections.
    """
    from apps.users.modules import get_user_modules

    modules = get_user_modules(request.user, company_id)
    if modules is None:
        return list(registry.all_datasets())
    return [d for d in registry.all_datasets() if d.module in modules]


class ReportDefinitionViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = ReportDefinitionSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['platform.reports']
    queryset = ReportDefinition.objects.select_related('owner')
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['dataset', 'is_shared']
    search_fields = ['name', 'description']
    ordering = ['name']
    pagination_class = None

    def get_queryset(self):
        qs = super().get_queryset()
        # Un rapport non partagé n'appartient qu'à son auteur : les rapports
        # d'un collègue encombrent la liste sans jamais servir.
        from django.db.models import Q

        return qs.filter(Q(is_shared=True) | Q(owner=self.request.user))

    def perform_create(self, serializer):
        serializer.save(
            company_id=get_request_company_id(self.request, raise_exception=True),
            owner=self.request.user)

    @action(detail=False, methods=['get'])
    def datasets(self, request):
        """Jeux de données et colonnes proposables, selon les droits."""
        company_id = get_request_company_id(request, raise_exception=True)
        return Response([
            {
                'key': d.key,
                'label': d.label,
                'module': d.module,
                'date_field': d.date_field,
                'default_columns': list(d.default_columns),
                'columns': [
                    {'key': c.key, 'label': c.label, 'kind': c.kind,
                     'choices': list(c.choices), 'aggregatable': c.aggregatable}
                    for c in d.columns
                ],
            }
            for d in _datasets_autorises(request, company_id)
        ])

    @action(detail=True, methods=['get'])
    def run(self, request, pk=None):
        """Exécute le rapport enregistré."""
        definition = self.get_object()
        company_id = get_request_company_id(request, raise_exception=True)

        dataset = registry.get(definition.dataset)
        autorises = {d.key for d in _datasets_autorises(request, company_id)}
        if dataset is None or dataset.key not in autorises:
            return Response({'error': "Vous n'avez pas accès à ces données."},
                            status=status.HTTP_403_FORBIDDEN)

        supplementaires = _bornes_de_periode(request, dataset)
        try:
            return Response(engine.run(definition, company_id, supplementaires))
        except engine.ReportError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['get'])
    def export(self, request, pk=None):
        """Le rapport en tableur — c'est là que finissent les gros volumes."""
        from apps.accounting.services import export as export_service

        definition = self.get_object()
        company_id = get_request_company_id(request, raise_exception=True)
        dataset = registry.get(definition.dataset)
        autorises = {d.key for d in _datasets_autorises(request, company_id)}
        if dataset is None or dataset.key not in autorises:
            return Response({'error': "Vous n'avez pas accès à ces données."},
                            status=status.HTTP_403_FORBIDDEN)

        try:
            resultat = engine.run(definition, company_id,
                                  _bornes_de_periode(request, dataset), limit=5000)
        except engine.ReportError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        entetes = [c['label'] for c in resultat['columns']]
        cles = [c['key'] for c in resultat['columns']]
        lignes = [[('' if l.get(k) is None else l[k]) for k in cles]
                  for l in resultat['rows']]
        colonnes_monetaires = {
            i for i, c in enumerate(resultat['columns']) if c['aggregatable']}

        table = export_service._table(definition.name, entetes, lignes,
                                      colonnes_monetaires)
        contenu = export_service.to_xlsx(definition.name, [table])
        reponse = HttpResponse(
            contenu,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        nom = ''.join(c if c.isalnum() else '_' for c in definition.name)[:50]
        reponse['Content-Disposition'] = f'attachment; filename="{nom}.xlsx"'
        return reponse


def _bornes_de_periode(request, dataset):
    """Filtres de période, quand le jeu de données a une date de référence."""
    if not dataset.date_field:
        return []
    conditions = []
    if request.query_params.get('date_from'):
        conditions.append({'field': dataset.date_field, 'op': 'gte',
                           'value': request.query_params['date_from']})
    if request.query_params.get('date_to'):
        conditions.append({'field': dataset.date_field, 'op': 'lte',
                           'value': request.query_params['date_to']})
    return conditions

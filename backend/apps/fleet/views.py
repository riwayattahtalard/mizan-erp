"""API du parc automobile."""
from datetime import date as date_cls

from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.tenant import get_request_company_id
from apps.fleet import services
from apps.fleet.models import Vehicle, VehicleEvent
from apps.fleet.serializers import VehicleEventSerializer, VehicleSerializer


def _bornes(request):
    def lire(nom):
        brut = request.query_params.get(nom)
        try:
            return date_cls.fromisoformat(brut) if brut else None
        except ValueError:
            return None
    return lire('date_from'), lire('date_to')


class VehicleViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = VehicleSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['fleet.core']
    queryset = Vehicle.objects.select_related('assigned_to', 'fixed_asset')
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'kind', 'assigned_to', 'fuel']
    search_fields = ['registration', 'name', 'make', 'model']
    ordering = ['registration']

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get('view') == 'active':
            qs = qs.exclude(status__in=('sold', 'scrapped'))
        return qs

    @action(detail=True, methods=['get'])
    def cost(self, request, pk=None):
        """Coût du véhicule sur la période, et coût au kilomètre."""
        debut, fin = _bornes(request)
        return Response(services.vehicle_cost(self.get_object(), debut, fin))

    @action(detail=True, methods=['get'])
    def events(self, request, pk=None):
        evenements = self.get_object().events.select_related('supplier')
        return Response(VehicleEventSerializer(evenements, many=True).data)


class VehicleEventViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = VehicleEventSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['fleet.core']
    queryset = VehicleEvent.objects.select_related('vehicle', 'supplier')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['vehicle', 'kind']
    ordering = ['-date']

    def perform_create(self, serializer):
        serializer.save(
            company_id=get_request_company_id(self.request, raise_exception=True),
            created_by=self.request.user)


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def fleet_summary(request):
    """Vue d'ensemble : coûts par véhicule, alertes, véhicules sans conducteur."""
    company_id = get_request_company_id(request, raise_exception=True)
    debut, fin = _bornes(request)
    return Response(services.fleet_summary(company_id, debut, fin))


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def fleet_expiring(request):
    """Assurances, visites techniques et vignettes à traiter."""
    company_id = get_request_company_id(request, raise_exception=True)
    jours = int(request.query_params.get('days', 30))
    return Response(services.expiring(company_id, within_days=jours))

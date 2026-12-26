# backend/apps/inventory/views.py
from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.permissions import BASE_PERMISSIONS, HasCompanyAccess, HasModuleAccess, SharedReadMixin
from apps.core.tenant import get_request_company_id
from apps.inventory.counts import StockCountError, open_count, validate_count
from apps.inventory.models import StockCount, StockCountLine, Warehouse, StockLot, StockMove
from apps.inventory.serializers import (
    StockCountLineSerializer, StockCountSerializer,
    WarehouseSerializer, StockLotSerializer, StockMoveSerializer,
)
from apps.inventory import services


class _CompanyScopedViewSet(viewsets.ModelViewSet):
    permission_classes = BASE_PERMISSIONS

    def perform_create(self, serializer):
        serializer.save(company_id=get_request_company_id(self.request))


class WarehouseViewSet(SharedReadMixin, _CompanyScopedViewSet):
    serializer_class = WarehouseSerializer
    owner_modules = {'stock'}
    # Une caisse se rattache au dépôt qu'elle déstocke (réglages de caisse).
    reader_modules = {'pos'}
    search_fields = ['name', 'code']

    def get_queryset(self):
        return Warehouse.objects.filter(company_id=get_request_company_id(self.request))


class StockLotViewSet(_CompanyScopedViewSet):
    serializer_class = StockLotSerializer
    filterset_fields = ['article']
    search_fields = ['lot_number', 'article__name']

    def get_queryset(self):
        return StockLot.objects.filter(
            company_id=get_request_company_id(self.request)).select_related('article')


class StockMoveViewSet(_CompanyScopedViewSet):
    serializer_class = StockMoveSerializer
    http_method_names = ['get', 'post', 'delete']
    filterset_fields = ['article', 'warehouse', 'move_type']
    search_fields = ['reference', 'notes', 'article__name']

    def get_queryset(self):
        return StockMove.objects.filter(
            company_id=get_request_company_id(self.request)
        ).select_related('article', 'warehouse', 'warehouse_dest', 'lot', 'created_by')

    def perform_create(self, serializer):
        serializer.save(company_id=get_request_company_id(self.request),
                        created_by=self.request.user)


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasCompanyAccess, HasModuleAccess])
def stock_levels(request):
    """Niveaux de stock par article (+ détail dépôts, CUMP, valeur, alerte bas)."""
    company_id = get_request_company_id(request)
    warehouse_id = request.query_params.get('warehouse')
    levels = services.stock_levels(company_id, warehouse_id=warehouse_id or None)
    warehouses = {w.id: w.name for w in Warehouse.objects.filter(company_id=company_id)}
    for row in levels:
        for wh in row['by_warehouse']:
            wh['warehouse'] = warehouses.get(wh['warehouse_id'], '')
    return Response(levels)


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasCompanyAccess, HasModuleAccess])
def expiring_lots(request):
    """Lots avec stock restant, triés par péremption. ?within=60 (jours)."""
    company_id = get_request_company_id(request)
    within = request.query_params.get('within')
    data = services.lot_levels(company_id, within_days=int(within) if within else None)
    return Response(data)


class StockCountViewSet(_CompanyScopedViewSet):
    """Campagnes d'inventaire physique."""

    serializer_class = StockCountSerializer
    filterset_fields = ['status', 'warehouse']
    search_fields = ['reference', 'notes']

    def get_queryset(self):
        return (StockCount.objects
                .filter(company_id=get_request_company_id(self.request))
                .select_related('warehouse')
                .prefetch_related('lines'))

    def perform_create(self, serializer):
        serializer.save(company_id=get_request_company_id(self.request),
                        created_by=self.request.user)

    def perform_destroy(self, instance):
        """Un inventaire validé ne se supprime pas.

        Ses ajustements sont déjà écrits en stock : effacer la campagne
        laisserait des mouvements sans justification, ce qu'un contrôle des
        écarts ne saurait plus expliquer.
        """
        if instance.status == 'validated':
            from rest_framework import serializers as drf

            raise drf.ValidationError(
                {'error': "Un inventaire validé ne se supprime pas. Ses écarts "
                          "sont déjà passés en stock."})
        super().perform_destroy(instance)

    @action(detail=True, methods=['post'])
    def open(self, request, pk=None):
        """Fige la liste des articles et leur quantité théorique."""
        inventaire = self.get_object()
        try:
            open_count(inventaire, articles=request.data.get('articles'))
        except StockCountError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        inventaire.refresh_from_db()
        return Response(self.get_serializer(inventaire).data)

    @action(detail=True, methods=['get'])
    def lines(self, request, pk=None):
        inventaire = self.get_object()
        lignes = inventaire.lines.select_related('article', 'count')
        return Response(StockCountLineSerializer(lignes, many=True).data)

    @action(detail=True, methods=['post'])
    def count_line(self, request, pk=None):
        """Enregistre une quantité comptée."""
        inventaire = self.get_object()
        if not inventaire.is_open:
            return Response({'error': "Cet inventaire n'est plus modifiable."},
                            status=status.HTTP_400_BAD_REQUEST)

        ligne = StockCountLine.objects.filter(
            count=inventaire, pk=request.data.get('line')).first()
        if ligne is None:
            return Response({'error': 'Ligne introuvable.'},
                            status=status.HTTP_400_BAD_REQUEST)

        from decimal import Decimal, InvalidOperation
        from django.utils import timezone as tz

        try:
            ligne.counted_quantity = Decimal(str(request.data.get('quantity')))
        except (InvalidOperation, TypeError, ValueError):
            return Response({'error': 'Quantité invalide.'},
                            status=status.HTTP_400_BAD_REQUEST)

        ligne.note = (request.data.get('note') or '')[:250]
        ligne.counted_by = request.user
        ligne.counted_at = tz.now()
        ligne.save(update_fields=['counted_quantity', 'note', 'counted_by', 'counted_at'])
        return Response(StockCountLineSerializer(ligne).data)

    @action(detail=True, methods=['post'])
    def validate_count(self, request, pk=None):
        """Écrit les ajustements et clôt la campagne."""
        inventaire = self.get_object()
        try:
            ecrits = validate_count(inventaire, user=request.user)
        except StockCountError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        inventaire.refresh_from_db()
        return Response({
            'count': self.get_serializer(inventaire).data,
            'adjustments': ecrits,
        })

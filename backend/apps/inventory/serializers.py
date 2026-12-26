# backend/apps/inventory/serializers.py
from rest_framework import serializers

from apps.inventory.models import StockCount, StockCountLine, Warehouse, StockLot, StockMove


class WarehouseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Warehouse
        fields = ['id', 'name', 'code', 'address', 'is_active', 'created_at']
        read_only_fields = ['id', 'created_at']


class StockLotSerializer(serializers.ModelSerializer):
    article_name = serializers.CharField(source='article.name', read_only=True)

    class Meta:
        model = StockLot
        fields = ['id', 'article', 'article_name', 'lot_number', 'expiry_date', 'notes']
        read_only_fields = ['id']


class StockMoveSerializer(serializers.ModelSerializer):
    article_name = serializers.CharField(source='article.name', read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)
    warehouse_dest_name = serializers.CharField(source='warehouse_dest.name', read_only=True)
    lot_number = serializers.CharField(source='lot.lot_number', read_only=True)
    created_by_name = serializers.CharField(source='created_by.get_full_name', read_only=True)

    class Meta:
        model = StockMove
        fields = ['id', 'article', 'article_name', 'warehouse', 'warehouse_name',
                  'warehouse_dest', 'warehouse_dest_name', 'lot', 'lot_number',
                  'move_type', 'quantity', 'unit_cost', 'date', 'reference', 'notes',
                  'created_by_name', 'created_at']
        read_only_fields = ['id', 'created_by_name', 'created_at']

    def validate(self, attrs):
        move_type = attrs.get('move_type')
        qty = attrs.get('quantity')
        if move_type in ('in', 'out', 'transfer') and (qty is None or qty <= 0):
            raise serializers.ValidationError('La quantité doit être positive.')
        if move_type == 'adjust' and (qty is None or qty == 0):
            raise serializers.ValidationError("L'ajustement doit être non nul (delta signé).")
        if move_type == 'transfer':
            if not attrs.get('warehouse_dest'):
                raise serializers.ValidationError('Un transfert nécessite un dépôt destination.')
            if attrs.get('warehouse_dest') == attrs.get('warehouse'):
                raise serializers.ValidationError('Les dépôts source et destination doivent différer.')
        else:
            attrs['warehouse_dest'] = None
        lot = attrs.get('lot')
        if lot and attrs.get('article') and lot.article_id != attrs['article'].id:
            raise serializers.ValidationError("Le lot n'appartient pas à cet article.")
        return attrs


class StockCountLineSerializer(serializers.ModelSerializer):
    """Ligne de comptage.

    ``expected_quantity`` et ``variance`` disparaissent tant que l'inventaire
    est à l'aveugle : les exposer suffirait à ce qu'un compteur les recopie, et
    le comptage ne mesurerait plus rien.
    """

    article_name = serializers.CharField(source='article.name', read_only=True)
    variance = serializers.SerializerMethodField()
    expected_quantity = serializers.SerializerMethodField()

    class Meta:
        model = StockCountLine
        fields = [
            'id', 'article', 'article_name', 'expected_quantity',
            'counted_quantity', 'variance', 'note', 'counted_at',
        ]
        read_only_fields = ['article', 'counted_at']

    def _masquer(self, obj):
        return obj.count.blind and obj.count.is_open

    def get_expected_quantity(self, obj):
        return None if self._masquer(obj) else str(obj.expected_quantity)

    def get_variance(self, obj):
        if self._masquer(obj):
            return None
        ecart = obj.variance
        return None if ecart is None else str(ecart)


class StockCountSerializer(serializers.ModelSerializer):
    warehouse_name = serializers.CharField(
        source='warehouse.name', read_only=True, default='Tous les dépôts')
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    line_count = serializers.SerializerMethodField()
    counted_count = serializers.SerializerMethodField()
    variance_count = serializers.SerializerMethodField()

    class Meta:
        model = StockCount
        fields = [
            'id', 'reference', 'warehouse', 'warehouse_name', 'date', 'status',
            'status_display', 'blind', 'notes', 'line_count', 'counted_count',
            'variance_count', 'validated_at', 'created_at',
        ]
        read_only_fields = ['reference', 'status', 'validated_at', 'created_at']

    def get_line_count(self, obj):
        return obj.lines.count()

    def get_counted_count(self, obj):
        return obj.lines.filter(counted_quantity__isnull=False).count()

    def get_variance_count(self, obj):
        """Nombre de lignes en écart — masqué tant que le comptage est à l'aveugle."""
        if obj.blind and obj.is_open:
            return None
        return sum(1 for l in obj.lines.all() if l.variance)

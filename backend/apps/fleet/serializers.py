import os

from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin

from apps.customfields.serializers import CustomDataSerializerMixin
from apps.fleet.models import Vehicle, VehicleEvent


class VehicleSerializer(BoundsValidationMixin, CustomDataSerializerMixin, serializers.ModelSerializer):
    non_negative_fields = ('purchase_price',)
    label = serializers.CharField(read_only=True)
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    assigned_to_name = serializers.CharField(
        source='assigned_to.get_full_name', read_only=True, default='')
    expiries = serializers.SerializerMethodField()
    has_alert = serializers.BooleanField(read_only=True)

    class Meta:
        model = Vehicle
        fields = [
            'id', 'registration', 'name', 'label', 'kind', 'kind_display',
            'make', 'model', 'year', 'fuel', 'status', 'status_display',
            'assigned_to', 'assigned_to_name', 'odometer',
            'purchase_date', 'purchase_price', 'fixed_asset',
            'insurance_expiry', 'inspection_expiry', 'vignette_expiry',
            'expiries', 'has_alert', 'notes', 'custom_data', 'created_at',
        ]
        # Le kilométrage suit les relevés : le laisser saisir librement
        # rendrait tout coût kilométrique invérifiable.
        read_only_fields = ['odometer', 'created_at']

    def get_expiries(self, obj):
        return obj.expiries()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        instance = Vehicle(
            purchase_date=attrs.get(
                'purchase_date', getattr(self.instance, 'purchase_date', None)),
            year=attrs.get('year', getattr(self.instance, 'year', None)))
        instance.clean()
        return attrs


class VehicleEventSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)
    vehicle_label = serializers.CharField(source='vehicle.label', read_only=True)
    supplier_name = serializers.CharField(
        source='supplier.name', read_only=True, default='')
    receipt_name = serializers.SerializerMethodField()

    class Meta:
        model = VehicleEvent
        fields = [
            'id', 'vehicle', 'vehicle_label', 'kind', 'kind_display', 'date',
            'amount', 'odometer', 'liters', 'supplier', 'supplier_name',
            'reference', 'note', 'renews_until', 'receipt', 'receipt_name',
            'created_at',
        ]
        read_only_fields = ['created_at', 'receipt_name']

    def get_receipt_name(self, obj):
        return os.path.basename(obj.receipt.name) if obj.receipt else None

    def validate(self, attrs):
        vehicule = attrs.get('vehicle') or getattr(self.instance, 'vehicle', None)
        instance = VehicleEvent(
            pk=self.instance.pk if self.instance else None,
            vehicle=vehicule,
            kind=attrs.get('kind', getattr(self.instance, 'kind', 'fuel')),
            date=attrs.get('date', getattr(self.instance, 'date', None)),
            odometer=attrs.get('odometer', getattr(self.instance, 'odometer', None)),
            liters=attrs.get('liters', getattr(self.instance, 'liters', None)))
        instance.clean()
        return attrs

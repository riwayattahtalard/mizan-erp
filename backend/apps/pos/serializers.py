"""Sérialiseurs du point de vente."""
from rest_framework import serializers

from apps.customfields.serializers import CustomDataSerializerMixin
from apps.pos.models import (
    CashMovement, Floor, Order, OrderLine, OrderPayment, Register, RegisterSession, Table,
)


class RegisterSerializer(serializers.ModelSerializer):
    open_session_id = serializers.SerializerMethodField()

    class Meta:
        model = Register
        fields = [
            'id', 'name', 'code', 'mode', 'warehouse', 'cash_account', 'bank_account',
            'default_contact', 'is_active', 'open_session_id',
        ]

    def get_open_session_id(self, obj):
        session = next(
            (s for s in obj.sessions.all() if s.status == 'open'), None,
        ) if hasattr(obj, '_prefetched_objects_cache') else obj.sessions.filter(
            status='open',
        ).first()
        return session.id if session else None


class RegisterSessionSerializer(serializers.ModelSerializer):
    register_name = serializers.CharField(source='register.name', read_only=True)
    opened_by_name = serializers.CharField(source='opened_by.get_full_name', read_only=True)

    class Meta:
        model = RegisterSession
        fields = [
            'id', 'register', 'register_name', 'number', 'status', 'opened_at',
            'opened_by', 'opened_by_name', 'opening_float', 'closed_at', 'closed_by',
            'counted_cash', 'expected_cash', 'cash_difference', 'closing_note',
        ]
        read_only_fields = fields


class CashMovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = CashMovement
        fields = ['id', 'session', 'kind', 'amount', 'reason', 'counterpart_account',
                  'created_at']
        read_only_fields = ['id', 'created_at']


class OrderLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderLine
        fields = [
            'id', 'article', 'label', 'quantity', 'unit_price_ttc', 'discount_percent',
            'tax_rate', 'line_ttc', 'line_ht', 'tax_amount', 'discount_amount',
            'course', 'note', 'sent_at',
        ]
        read_only_fields = ['line_ttc', 'line_ht', 'tax_amount', 'discount_amount', 'sent_at']


class OrderPaymentSerializer(serializers.ModelSerializer):
    change = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)

    class Meta:
        model = OrderPayment
        fields = ['id', 'method', 'amount', 'tendered', 'change', 'reference', 'created_at']


class OrderSerializer(CustomDataSerializerMixin, serializers.ModelSerializer):
    lines = OrderLineSerializer(many=True, read_only=True)
    payments = OrderPaymentSerializer(many=True, read_only=True)
    contact_name = serializers.CharField(source='contact.name', read_only=True)
    table_name = serializers.CharField(source='table.name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    due_amount = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)

    class Meta:
        model = Order
        fields = [
            'id', 'number', 'status', 'session', 'contact', 'contact_name', 'table',
            'table_name', 'covers', 'is_refund', 'refund_of', 'invoice', 'invoice_number',
            'total_ttc', 'total_ht', 'total_tax', 'total_discount', 'due_amount',
            'note', 'created_at', 'paid_at', 'lines', 'payments', 'custom_data',
        ]
        read_only_fields = [
            'number', 'status', 'total_ttc', 'total_ht', 'total_tax', 'total_discount',
            'is_refund', 'refund_of', 'invoice', 'paid_at',
        ]


class OrderListSerializer(serializers.ModelSerializer):
    """Vue allégée pour la liste des tickets : pas de lignes ni de règlements."""

    contact_name = serializers.CharField(source='contact.name', read_only=True)
    table_name = serializers.CharField(source='table.name', read_only=True)

    class Meta:
        model = Order
        fields = [
            'id', 'number', 'status', 'contact_name', 'table_name', 'is_refund',
            'invoice', 'total_ttc', 'created_at', 'paid_at',
        ]


class FloorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Floor
        fields = ['id', 'register', 'name', 'position']


class TableSerializer(serializers.ModelSerializer):
    floor_name = serializers.CharField(source='floor.name', read_only=True)

    class Meta:
        model = Table
        fields = ['id', 'floor', 'floor_name', 'name', 'seats', 'position', 'is_active']

import os

from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin

from .models import (
    ArticleSupplier, PurchaseInvoice, PurchaseInvoiceItem, SupplierPayment,
    PurchaseOrder, PurchaseOrderItem,
)


class ArticleSupplierSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('cost',)
    article_name = serializers.CharField(source='article.name', read_only=True)
    supplier_name = serializers.CharField(source='supplier.name', read_only=True)

    class Meta:
        model = ArticleSupplier
        fields = [
            'id', 'article', 'article_name', 'supplier', 'supplier_name',
            'cost', 'supplier_reference', 'is_preferred', 'created_at', 'updated_at',
        ]
        read_only_fields = ['company', 'article_name', 'supplier_name', 'created_at', 'updated_at']


class PurchaseInvoiceItemSerializer(serializers.ModelSerializer):
    article_name = serializers.CharField(source='article.name', read_only=True)

    class Meta:
        model = PurchaseInvoiceItem
        fields = ['id', 'article', 'article_name', 'description', 'quantity', 'unit_cost',
                  'tax_rate', 'tax_amount', 'line_total']
        read_only_fields = ['tax_amount', 'line_total', 'article_name']


class SupplierPaymentSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source='supplier.name', read_only=True)
    net_paid = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)

    class Meta:
        model = SupplierPayment
        fields = ['id', 'supplier', 'supplier_name', 'purchase_invoice', 'amount',
                  'withholding_rate', 'withholding_amount', 'net_paid',
                  'payment_method', 'payment_date', 'reference', 'notes', 'created_at']
        read_only_fields = ['company', 'supplier', 'recorded_by', 'supplier_name', 'created_at']


class PurchaseInvoiceSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source='supplier.name', read_only=True)
    line_items = PurchaseInvoiceItemSerializer(many=True, required=False)
    payments = SupplierPaymentSerializer(many=True, read_only=True)
    attachment_name = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseInvoice
        fields = [
            'id', 'supplier', 'supplier_name', 'invoice_number', 'invoice_date', 'due_date',
            'subtotal_ht', 'total_tax', 'stamp_duty', 'total_amount', 'paid_amount',
            'remaining_amount',
            'status', 'notes', 'attachment', 'attachment_name', 'line_items', 'payments',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'company', 'created_by', 'subtotal_ht', 'total_tax', 'total_amount',
            'paid_amount', 'remaining_amount', 'supplier_name', 'attachment_name',
            'payments', 'created_at', 'updated_at',
        ]

    def get_attachment_name(self, obj):
        return os.path.basename(obj.attachment.name) if obj.attachment else None

    def validate_attachment(self, uploaded):
        # Même plafond que le scan OCR : au-delà, c'est une photo non compressée.
        if uploaded and uploaded.size > 15 * 1024 * 1024:
            raise serializers.ValidationError("Justificatif trop volumineux (max 15 Mo).")
        return uploaded

    def _save_items(self, invoice, items_data):
        invoice.line_items.all().delete()
        for it in items_data:
            PurchaseInvoiceItem.objects.create(
                purchase_invoice=invoice,
                article=it.get('article'),
                description=it.get('description', ''),
                quantity=it.get('quantity') or 1,
                unit_cost=it.get('unit_cost') or 0,
                tax_rate=it.get('tax_rate') if it.get('tax_rate') is not None else 0,
            )

    def create(self, validated_data):
        items = validated_data.pop('line_items', [])
        invoice = PurchaseInvoice.objects.create(**validated_data)
        self._save_items(invoice, items)
        invoice.refresh_from_db()
        return invoice

    def update(self, instance, validated_data):
        items = validated_data.pop('line_items', None)
        for k, v in validated_data.items():
            setattr(instance, k, v)
        instance.save()
        if items is not None:
            self._save_items(instance, items)
        instance.refresh_from_db()
        return instance


class PurchaseOrderItemSerializer(serializers.ModelSerializer):
    article_name = serializers.CharField(source='article.name', read_only=True)

    class Meta:
        model = PurchaseOrderItem
        fields = ['id', 'article', 'article_name', 'description', 'quantity', 'received_quantity',
                  'unit_cost', 'tax_rate', 'tax_amount', 'line_total']
        read_only_fields = ['tax_amount', 'line_total', 'article_name']


class PurchaseOrderSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source='supplier.name', read_only=True)
    line_items = PurchaseOrderItemSerializer(many=True, required=False)
    converted_invoice_number = serializers.CharField(source='converted_invoice.invoice_number', read_only=True)

    class Meta:
        model = PurchaseOrder
        fields = [
            'id', 'supplier', 'supplier_name', 'order_number', 'order_date', 'expected_date',
            'subtotal_ht', 'total_tax', 'total_amount', 'status', 'notes',
            'received_at', 'converted_invoice', 'converted_invoice_number', 'line_items',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'company', 'created_by', 'order_number', 'subtotal_ht', 'total_tax', 'total_amount',
            'status', 'received_at', 'converted_invoice', 'converted_invoice_number',
            'supplier_name', 'created_at', 'updated_at',
        ]

    def _save_items(self, order, items_data):
        order.line_items.all().delete()
        for it in items_data:
            PurchaseOrderItem.objects.create(
                purchase_order=order,
                article=it.get('article'),
                description=it.get('description', ''),
                quantity=it.get('quantity') or 1,
                unit_cost=it.get('unit_cost') or 0,
                tax_rate=it.get('tax_rate') if it.get('tax_rate') is not None else 0,
            )

    def create(self, validated_data):
        items = validated_data.pop('line_items', [])
        order = PurchaseOrder.objects.create(**validated_data)
        self._save_items(order, items)
        order.refresh_from_db()
        return order

    def update(self, instance, validated_data):
        items = validated_data.pop('line_items', None)
        for k, v in validated_data.items():
            setattr(instance, k, v)
        instance.save()
        if items is not None:
            self._save_items(instance, items)
        instance.refresh_from_db()
        return instance

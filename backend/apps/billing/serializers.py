# backend/apps/billing/serializers.py
from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin
from django.db import transaction
from django.utils import timezone
from decimal import Decimal
from .models import (Invoice, InvoiceItem, Payment, SalesOrder, SalesOrderItem,
                     RecurringInvoice, RecurringInvoiceItem, DeliveryNote, DeliveryNoteItem)
from apps.fiscal.models import TaxRate
from apps.core.tenant import get_request_company_id


class InvoiceItemSerializer(serializers.ModelSerializer):
    """Serializer for invoice line items"""
    
    article_name = serializers.CharField(source='article.name', read_only=True)
    # Description optionnelle (remplie depuis l'article par InvoiceItem.save()).
    description = serializers.CharField(required=False, allow_blank=True, default='')
    # Prix optionnel : sans lui, la grille tarifaire du client tranche (voir
    # ``validate``). Le rendre facultatif est ce qui permet à un client d'API —
    # ou à la facturation des passages — d'obtenir le bon prix sans réimplémenter
    # la politique tarifaire de son côté.
    unit_price = serializers.DecimalField(
        max_digits=12, decimal_places=3, required=False)
    line_total_with_tax = serializers.SerializerMethodField()
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Set the queryset dynamically to avoid circular imports
        from apps.articles.models import Article
        self.fields['article'] = serializers.PrimaryKeyRelatedField(
            queryset=Article.objects.all(), 
            required=False, 
            allow_null=True
        )
    
    class Meta:
        model = InvoiceItem
        fields = [
            'id', 'article', 'article_name', 'description', 'quantity', 
            'unit_price', 'discount_percent', 'discount_amount', 'tax_rate', 
            'tax_amount', 'fodec_rate', 'fodec_amount', 'apply_fodec',
            'line_subtotal', 'line_total', 'line_total_with_tax', 
            'sequence', 'created_at'
        ]
        read_only_fields = ['discount_amount', 'tax_amount', 'fodec_amount', 'line_subtotal', 'line_total']
    
    def get_line_total_with_tax(self, obj):
        return obj.get_total_with_tax()

    def validate(self, attrs):
        """Complète le prix manquant depuis la grille tarifaire du client.

        Le prix explicitement transmis n'est jamais écrasé : une remise
        négociée à la main doit tenir, et une facture rééditée doit conserver
        le prix qu'elle portait. La grille ne fait que combler un vide.
        """
        errors = {}
        if attrs.get('quantity') is not None and attrs['quantity'] <= 0:
            errors['quantity'] = "La quantité doit être strictement positive."
        if attrs.get('unit_price') is not None and attrs['unit_price'] < 0:
            errors['unit_price'] = "Le prix unitaire ne peut pas être négatif."
        if not 0 <= attrs.get('discount_percent', 0) <= 100:
            errors['discount_percent'] = "La remise doit être comprise entre 0 et 100 %."
        if not 0 <= attrs.get('tax_rate', 0) <= 1:
            errors['tax_rate'] = "Taux de TVA invalide (0 à 1, ex. 0.19)."
        if errors:
            raise serializers.ValidationError(errors)

        if attrs.get('unit_price') is not None or not attrs.get('article'):
            if attrs.get('unit_price') is None and not attrs.get('article'):
                raise serializers.ValidationError({
                    'unit_price': "Prix requis pour une ligne sans article."})
            return attrs

        from apps.core.tenant import get_request_company_id
        from apps.pricing import engine

        request = self.context.get('request')
        company_id = get_request_company_id(request) if request else None
        if not company_id:
            raise serializers.ValidationError({
                'unit_price': "Prix requis : société non déterminée."})

        resolution = engine.resolve(
            company_id, attrs['article'], self._contact_du_document(company_id),
            attrs.get('quantity') or 1)
        attrs['unit_price'] = resolution.unit_price
        return attrs

    def _contact_du_document(self, company_id):
        """Client du document auquel appartient la ligne.

        Il faut le chercher à trois endroits, parce qu'une ligne peut être
        validée avant que sa facture n'existe : en création imbriquée, la ligne
        n'a ni instance ni parent enregistré, et seul le corps de la requête
        porte le client. Sans lui, toute grille par segment serait ignorée à la
        création — c'est-à-dire dans le cas le plus courant.
        """
        from apps.contacts.models import Contact

        facture = self.context.get('invoice')
        if facture is not None and getattr(facture, 'contact_id', None):
            return facture.contact

        racine = self
        while getattr(racine, 'parent', None) is not None:
            racine = racine.parent

        instance = getattr(racine, 'instance', None)
        if instance is not None and getattr(instance, 'contact_id', None):
            return instance.contact

        brut = getattr(racine, 'initial_data', None) or {}
        identifiant = brut.get('contact') if isinstance(brut, dict) else None
        if identifiant:
            return Contact.objects.filter(
                pk=identifiant, company_id=company_id).first()
        return None


class PaymentSerializer(serializers.ModelSerializer):
    """Serializer for payments"""
    
    contact_name = serializers.CharField(source='contact.name', read_only=True)
    currency_symbol = serializers.CharField(source='currency.symbol', read_only=True)
    recorded_by_name = serializers.CharField(source='recorded_by.get_full_name', read_only=True)
    invoice_details = serializers.SerializerMethodField()
    
    net_received = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)

    class Meta:
        model = Payment
        fields = [
            'id', 'payment_number', 'amount', 'currency', 'currency_symbol',
            'exchange_rate',
            'withholding_rate', 'withholding_amount', 'net_received',
            'payment_method', 'status', 'payment_date', 'processed_at',
            'reference', 'check_number', 'bank_name', 'notes', 'invoice', 'invoice_details',
            'contact', 'contact_name',
            'recorded_by', 'recorded_by_name', 'created_at'
        ]
        read_only_fields = ['payment_number', 'processed_at']
    
    def get_invoice_details(self, obj):
        """Get invoice information"""
        if obj.invoice:
            return {
                'id': obj.invoice.id,
                'number': obj.invoice.invoice_number,
                'contact': {
                    'id': obj.invoice.contact.id,
                    'name': obj.invoice.contact.name,
                }
            }
        return None


class InvoiceListSerializer(serializers.ModelSerializer):
    """Simplified serializer for invoice lists"""
    
    contact_name = serializers.CharField(source='contact.name', read_only=True)
    contact_company = serializers.CharField(source='contact.company_name', read_only=True)
    currency_symbol = serializers.CharField(source='currency.symbol', read_only=True)
    days_until_due = serializers.SerializerMethodField()
    is_overdue = serializers.BooleanField(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    issue_date = serializers.DateField(source='invoice_date', read_only=True)
    
    document_type_display = serializers.CharField(source='get_document_type_display', read_only=True)

    class Meta:
        model = Invoice
        fields = [
            'id', 'invoice_number', 'document_type', 'document_type_display',
            'reversed_invoice', 'contact', 'contact_name', 'contact_company',
            'invoice_date', 'issue_date', 'due_date', 'status', 'status_display',
            'total_amount', 'paid_amount', 'credited_amount', 'remaining_amount',
            'currency', 'currency_symbol', 'days_until_due', 'is_overdue',
            'ttn_status', 'ttn_reference', 'created_at'
        ]
    
    def get_days_until_due(self, obj):
        return obj.days_until_due()


class InvoiceDetailSerializer(serializers.ModelSerializer):
    """Detailed serializer for invoice detail view"""
    
    contact_name = serializers.CharField(source='contact.name', read_only=True)
    contact_details = serializers.SerializerMethodField()
    company_details = serializers.SerializerMethodField()
    currency_details = serializers.SerializerMethodField()
    line_items = InvoiceItemSerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    days_until_due = serializers.SerializerMethodField()
    is_overdue = serializers.BooleanField(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    assigned_user_name = serializers.CharField(source='assigned_user.get_full_name', read_only=True)
    issue_date = serializers.DateField(source='invoice_date', read_only=True)

    # Avoirs : la facture porte la liste de ceux qui la corrigent, l'avoir porte
    # le numéro de la facture d'origine. Les deux sens sont nécessaires à l'écran.
    credit_notes = serializers.SerializerMethodField()
    reversed_invoice_number = serializers.CharField(
        source='reversed_invoice.invoice_number', read_only=True, default=None)
    creditable_amount = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = [
            'id', 'invoice_number', 'document_type', 'reversed_invoice',
            'reversed_invoice_number', 'credit_notes', 'credited_amount', 'creditable_amount',
            'journal_reference', 'contact', 'contact_name',
            'contact_details', 'company_details', 'currency', 'currency_details',
            'exchange_rate',
            'invoice_date', 'issue_date', 'due_date', 'status', 'status_display',
            'subtotal_ht', 'total_tax', 'fodec_amount', 'stamp_duty', 'total_discount', 'total_amount',
            'paid_amount', 'remaining_amount', 'notes', 'internal_notes',
            'sales_team', 'assigned_user', 'assigned_user_name',
            'client_order_ref', 'client_order_date',
            'sent_at', 'payment_registered_at', 'days_until_due', 'is_overdue',
            'line_items', 'payments', 'ttn_status', 'ttn_reference', 'ttn_validated_at',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'invoice_number', 'journal_reference', 'subtotal_ht', 'total_tax',
            'fodec_amount', 'stamp_duty', 'total_discount', 'total_amount', 'paid_amount',
            'credited_amount', 'remaining_amount', 'sent_at', 'payment_registered_at',
            'ttn_status', 'ttn_reference', 'ttn_validated_at',
        ]

    def get_credit_notes(self, obj):
        """Avoirs émis sur cette facture, du plus ancien au plus récent."""
        if obj.document_type != 'invoice':
            return []
        return [
            {
                'id': note.id,
                'invoice_number': note.invoice_number,
                'invoice_date': note.invoice_date,
                'total_amount': note.total_amount,
                'status': note.status,
                'notes': note.notes,
            }
            for note in obj.credit_notes.exclude(status='cancelled').order_by('invoice_date', 'id')
        ]

    def get_creditable_amount(self, obj):
        """Ce qu'il reste possible d'avoirer (total TTC hors timbre, net des avoirs)."""
        if obj.document_type != 'invoice':
            return None
        return max(obj.creditable_base() - (obj.credited_amount or 0), 0)

    def get_contact_details(self, obj):
        """Get detailed contact information"""
        contact = obj.contact
        return {
            'id': contact.id,
            'name': contact.name,
            'company_name': contact.company_name,
            'email': contact.email,
            'phone': contact.phone,
            'mobile': contact.mobile,
            'street': contact.street,
            'street2': contact.street2,
            'city': contact.city,
            'zip_code': contact.zip_code,
            'state': contact.state,
            'country': contact.country.name if contact.country else None,
        }
    
    def get_company_details(self, obj):
        """Get company information"""
        company = obj.company
        return {
            'id': company.id,
            'name': company.name,
            'legal_name': company.legal_name,
            'registration_number': company.registration_number,
            'tax_id': company.tax_id,
            'email': company.email,
            'phone': company.phone,
            'street': company.street,
            'city': company.city,
            'zip_code': company.zip_code,
            'state': company.state,
            'country': company.country.name if company.country else None,
        }
    
    def get_currency_details(self, obj):
        """Get currency information"""
        if not obj.currency:
            return None
        return {
            'id': obj.currency.id,
            'code': obj.currency.code,
            'name': obj.currency.name,
            'symbol': obj.currency.symbol,
        }
    
    def get_days_until_due(self, obj):
        return obj.days_until_due()


class InvoiceCreateUpdateSerializer(serializers.ModelSerializer):
    """Serializer for creating and updating invoices"""
    
    line_items = InvoiceItemSerializer(many=True, required=False)
    
    class Meta:
        model = Invoice
        fields = [
            'id', 'invoice_number', 'contact', 'issue_date', 'due_date', 'currency',
            'notes', 'internal_notes', 'sales_team', 'assigned_user',
            'client_order_ref', 'client_order_date',
            'subtotal_ht', 'total_tax', 'stamp_duty', 'total_amount', 'status',
            'line_items', 'items'
        ]
        read_only_fields = ['invoice_number', 'subtotal_ht', 'total_tax', 'total_amount', 'status']
    
    # Add field mapping to handle the different field names
    issue_date = serializers.DateField(source='invoice_date')
    items = serializers.ListField(source='line_items', write_only=True, required=False)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        emission = attrs.get('invoice_date') or getattr(self.instance, 'invoice_date', None)
        echeance = attrs.get('due_date') or getattr(self.instance, 'due_date', None)
        if emission and echeance and echeance < emission:
            raise serializers.ValidationError(
                {'due_date': "L'échéance ne peut pas précéder la date d'émission."})
        if attrs.get('stamp_duty') is not None and attrs['stamp_duty'] < 0:
            raise serializers.ValidationError(
                {'stamp_duty': "Le droit de timbre ne peut pas être négatif."})
        return attrs

    def validate_items(self, value):
        # ``items`` (clé envoyée par le front) doit passer par les mêmes règles
        # que ``line_items`` : sans ça, quantités négatives et prix « abc »
        # arrivaient tels quels jusqu'au modèle.
        lignes = InvoiceItemSerializer(many=True, data=value, context=self.context)
        lignes.parent = self  # pour que la grille tarifaire retrouve le client
        lignes.is_valid(raise_exception=True)
        return lignes.validated_data
    
    @transaction.atomic
    def create(self, validated_data):
        """Create invoice with line items"""
        line_items_data = validated_data.pop('line_items', [])
        items_data = validated_data.pop('items', [])
        
        # Handle both 'items' and 'line_items' for backwards compatibility
        if items_data and not line_items_data:
            line_items_data = items_data
        
        # Add company from the authenticated user's context
        request = self.context.get('request')
        if request:
            company_id = get_request_company_id(request)
            if company_id:
                from apps.companies.models import Company
                validated_data['company'] = Company.objects.get(id=company_id)
        
        invoice = Invoice.objects.create(**validated_data)
        
        # Create line items
        for i, item_data in enumerate(line_items_data):
            item_data['sequence'] = i + 1
            # Handle field mapping for items
            if 'unit_price' not in item_data and 'unitPrice' in item_data:
                item_data['unit_price'] = item_data.pop('unitPrice')
            if 'quantity' not in item_data and 'qty' in item_data:
                item_data['quantity'] = item_data.pop('qty')
            # Map 'total' to 'line_total' if provided  
            if 'total' in item_data:
                item_data.pop('total')  # Remove 'total' as it's calculated automatically
            
            # Handle article field conversion
            if 'article' in item_data and item_data['article'] and not hasattr(item_data['article'], 'pk'):
                from apps.articles.models import Article
                try:
                    item_data['article'] = Article.objects.get(id=item_data['article'])
                except (Article.DoesNotExist, ValueError, TypeError):
                    item_data['article'] = None
            elif 'article' in item_data:
                item_data['article'] = None
            
            InvoiceItem.objects.create(invoice=invoice, **item_data)

        # Ré-applique le droit de timbre : il a été remis à 0 quand la facture
        # était encore vide (sans lignes), on le restaure maintenant.
        if 'stamp_duty' in validated_data and invoice.line_items.exists():
            invoice.stamp_duty = validated_data['stamp_duty']
            invoice.save()

        return invoice

    # Champs encore modifiables sur une facture verrouillée (émise/payée) :
    # tout le reste — dates, client, lignes, montants — passe par un avoir.
    _EDITABLE_WHEN_LOCKED = {'notes', 'internal_notes', 'due_date',
                             'sales_team', 'assigned_user', 'client_order_ref', 'client_order_date'}

    @transaction.atomic
    def update(self, instance, validated_data):
        """Update invoice with line items"""
        line_items_data = validated_data.pop('line_items', [])

        if instance.is_locked:
            forbidden = set(validated_data) - self._EDITABLE_WHEN_LOCKED
            if forbidden or line_items_data:
                raise serializers.ValidationError(
                    f"La facture {instance.invoice_number} est verrouillée "
                    f"(émise ou payée) : créez un avoir pour la corriger."
                )

        # Update invoice fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        
        # Remplace les lignes uniquement si le payload en fournit : un PATCH
        # partiel (notes, échéance...) ne doit pas effacer les lignes.
        if line_items_data:
            # Remove existing line items
            instance.line_items.all().delete()
            
            # Create new line items
            for i, item_data in enumerate(line_items_data):
                item_data['sequence'] = i + 1
                # Handle field mapping for items
                if 'unit_price' not in item_data and 'unitPrice' in item_data:
                    item_data['unit_price'] = item_data.pop('unitPrice')
                if 'quantity' not in item_data and 'qty' in item_data:
                    item_data['quantity'] = item_data.pop('qty')
                # Map 'total' to 'line_total' if provided  
                if 'total' in item_data:
                    item_data.pop('total')  # Remove 'total' as it's calculated automatically
                
                # Handle article field conversion
                if 'article' in item_data and item_data['article'] and not hasattr(item_data['article'], 'pk'):
                    from apps.articles.models import Article
                    try:
                        item_data['article'] = Article.objects.get(id=item_data['article'])
                    except (Article.DoesNotExist, ValueError, TypeError):
                        item_data['article'] = None
                elif 'article' in item_data:
                    item_data['article'] = None
                
                InvoiceItem.objects.create(invoice=instance, **item_data)

        # Ré-applique le droit de timbre après recréation des lignes.
        if 'stamp_duty' in validated_data:
            instance.stamp_duty = validated_data['stamp_duty']
            instance.save()

        return instance


class PaymentCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating payments"""

    class Meta:
        model = Payment
        # ``id`` et ``payment_number`` sont en lecture seule mais bien présents
        # dans la réponse : sans eux, la création renvoyait un règlement que
        # l'appelant ne pouvait plus désigner — impossible d'enchaîner sur son
        # certificat de retenue à la source sans le rechercher dans la liste.
        fields = [
            'id', 'payment_number',
            'invoice', 'amount', 'currency', 'exchange_rate', 'payment_method',
            'payment_date', 'reference', 'notes',
            'withholding_rate', 'withholding_amount',
        ]
        read_only_fields = ['id', 'payment_number']

    def validate(self, attrs):
        amount = attrs.get('amount') or 0
        withholding = attrs.get('withholding_amount') or 0
        if withholding and withholding > amount:
            raise serializers.ValidationError(
                "La retenue à la source ne peut pas dépasser le montant du règlement.")
        return attrs
    
    def create(self, validated_data):
        """Create payment and update invoice"""
        request = self.context.get('request')
        
        # Add company and contact from invoice
        invoice = validated_data['invoice']
        validated_data['company'] = invoice.company
        validated_data['contact'] = invoice.contact
        
        # Add recorded_by from request
        if request and request.user:
            validated_data['recorded_by'] = request.user
        
        return super().create(validated_data)


class TaxRateSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    """Serializer for tax rates"""
    non_negative_fields = ('rate',)
    date_ranges = (('effective_from', 'effective_to'),)
    
    rate_percentage = serializers.SerializerMethodField()
    is_currently_valid = serializers.SerializerMethodField()

    class Meta:
        model = TaxRate
        fields = [
            'id', 'name', 'rate', 'rate_percentage', 'tax_type',
            'effective_from', 'effective_to', 'is_active',
            'description', 'legal_reference', 'is_currently_valid'
        ]

    def get_rate_percentage(self, obj):
        """Get rate as percentage"""
        return float(obj.rate * 100)

    def get_is_currently_valid(self, obj):
        """Le taux s'applique-t-il aujourd'hui (période de validité + actif) ?"""
        return obj.is_valid_for_date(timezone.now().date())
    
    def create(self, validated_data):
        """Create tax rate for current company"""
        request = self.context.get('request')
        if request:
            company_id = get_request_company_id(request)
            if company_id:
                from apps.companies.models import Company
                validated_data['company'] = Company.objects.get(id=company_id)
        return super().create(validated_data)


class InvoiceStatsSerializer(serializers.Serializer):
    """Serializer for invoice statistics"""
    
    total_invoices = serializers.IntegerField()
    total_amount = serializers.DecimalField(max_digits=15, decimal_places=3)
    paid_amount = serializers.DecimalField(max_digits=15, decimal_places=3)
    outstanding_amount = serializers.DecimalField(max_digits=15, decimal_places=3)
    overdue_count = serializers.IntegerField()
    overdue_amount = serializers.DecimalField(max_digits=15, decimal_places=3)
    draft_count = serializers.IntegerField()
    open_count = serializers.IntegerField()
    paid_count = serializers.IntegerField()
    currency = serializers.CharField()


class SalesOrderItemSerializer(serializers.ModelSerializer):
    """Serializer for sales order line items"""

    article_name = serializers.CharField(source='article.name', read_only=True)
    # Description optionnelle : si un article est choisi, le modèle la remplit
    # automatiquement à partir du nom de l'article (cf. SalesOrderItem.save()).
    description = serializers.CharField(required=False, allow_blank=True, default='')
    line_total_with_all_taxes = serializers.SerializerMethodField()
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Set the queryset dynamically to avoid circular imports
        from apps.articles.models import Article
        self.fields['article'] = serializers.PrimaryKeyRelatedField(
            queryset=Article.objects.all(), 
            required=False, 
            allow_null=True
        )
    
    class Meta:
        model = SalesOrderItem
        fields = [
            'id', 'article', 'article_name', 'description', 'quantity', 
            'unit_price', 'discount_percent', 'discount_amount', 'tax_rate', 
            'tax_amount', 'fodec_rate', 'fodec_amount', 'apply_fodec',
            'line_subtotal', 'line_total', 'line_total_with_all_taxes', 
            'sequence', 'created_at'
        ]
        read_only_fields = ['discount_amount', 'tax_amount', 'fodec_amount', 'line_subtotal', 'line_total']
    
    def get_line_total_with_all_taxes(self, obj):
        return obj.get_total_with_all_taxes()


class SalesOrderListSerializer(serializers.ModelSerializer):
    """Simplified serializer for sales order lists"""
    
    contact_name = serializers.CharField(source='contact.name', read_only=True)
    contact_company = serializers.CharField(source='contact.company_name', read_only=True)
    currency_symbol = serializers.CharField(source='currency.symbol', read_only=True)
    is_expired = serializers.BooleanField(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    days_until_expiry = serializers.SerializerMethodField()
    
    class Meta:
        model = SalesOrder
        fields = [
            'id', 'order_number', 'contact', 'contact_name', 'contact_company',
            'order_date', 'validity_date', 'status', 'status_display', 
            'total_amount', 'currency', 'currency_symbol', 
            'days_until_expiry', 'is_expired', 'created_at'
        ]
    
    def get_days_until_expiry(self, obj):
        if obj.validity_date:
            from django.utils import timezone
            delta = obj.validity_date - timezone.now().date()
            return delta.days
        return None


class SalesOrderDetailSerializer(serializers.ModelSerializer):
    """Detailed serializer for sales order detail view"""
    
    contact_name = serializers.CharField(source='contact.name', read_only=True)
    contact_details = serializers.SerializerMethodField()
    company_details = serializers.SerializerMethodField()
    currency_details = serializers.SerializerMethodField()
    line_items = SalesOrderItemSerializer(many=True, read_only=True)
    is_expired = serializers.BooleanField(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    vendor_name = serializers.CharField(source='vendor.get_full_name', read_only=True)
    days_until_expiry = serializers.SerializerMethodField()
    tax_regime_display = serializers.CharField(source='get_tax_regime_display', read_only=True)
    can_convert_to_invoice = serializers.BooleanField(read_only=True)
    
    class Meta:
        model = SalesOrder
        fields = [
            'id', 'order_number', 'contact', 'contact_name', 'contact_details',
            'company_details', 'currency', 'currency_details',
            'order_date', 'validity_date', 'status', 'status_display',
            'payment_terms', 'delivery_policy', 'deliver_on_availability',
            'vendor', 'vendor_name', 'sales_team', 'client_reference',
            'tax_regime', 'tax_regime_display',
            'subtotal_ht', 'total_tax', 'fodec_amount', 'stamp_duty', 
            'total_discount', 'total_amount', 'notes', 'internal_notes',
            'sent_at', 'confirmed_at', 'days_until_expiry', 'is_expired',
            'can_convert_to_invoice', 'converted_invoice', 'converted_at',
            'line_items', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'order_number', 'subtotal_ht', 'total_tax', 'fodec_amount',
            'stamp_duty', 'total_discount', 'total_amount', 
            'sent_at', 'confirmed_at', 'converted_at'
        ]
    
    def get_contact_details(self, obj):
        """Get detailed contact information"""
        contact = obj.contact
        return {
            'id': contact.id,
            'name': contact.name,
            'company_name': contact.company_name,
            'client_type': contact.client_type,
            'email': contact.email,
            'phone': contact.phone,
            'mobile': contact.mobile,
            'street': contact.street,
            'street2': contact.street2,
            'city': contact.city,
            'zip_code': contact.zip_code,
            'state': contact.state,
            'country': contact.country.name if contact.country else None,
            'sales_team': contact.sales_team,
        }
    
    def get_company_details(self, obj):
        """Get company information"""
        company = obj.company
        return {
            'id': company.id,
            'name': company.name,
            'legal_name': company.legal_name,
            'registration_number': company.registration_number,
            'tax_id': company.tax_id,
            'email': company.email,
            'phone': company.phone,
            'street': company.street,
            'city': company.city,
            'zip_code': company.zip_code,
            'state': company.state,
            'country': company.country.name if company.country else None,
        }
    
    def get_currency_details(self, obj):
        """Get currency information"""
        if not obj.currency:
            return None
        return {
            'id': obj.currency.id,
            'code': obj.currency.code,
            'name': obj.currency.name,
            'symbol': obj.currency.symbol,
        }
    
    def get_days_until_expiry(self, obj):
        if obj.validity_date:
            from django.utils import timezone
            delta = obj.validity_date - timezone.now().date()
            return delta.days
        return None


class SalesOrderCreateUpdateSerializer(serializers.ModelSerializer):
    """Serializer for creating and updating sales orders"""
    
    line_items = SalesOrderItemSerializer(many=True, required=False)
    
    class Meta:
        model = SalesOrder
        fields = [
            'id', 'contact', 'order_date', 'validity_date', 'currency',
            'payment_terms', 'delivery_policy', 'deliver_on_availability',
            'vendor', 'sales_team', 'client_reference', 'tax_regime',
            'stamp_duty', 'notes', 'internal_notes', 'line_items'
        ]
    
    @transaction.atomic
    def create(self, validated_data):
        """Create sales order with line items"""
        line_items_data = validated_data.pop('line_items', [])
        
        # Add company from the authenticated user's context
        request = self.context.get('request')
        if request:
            company_id = get_request_company_id(request)
            if company_id:
                from apps.companies.models import Company
                validated_data['company'] = Company.objects.get(id=company_id)
        
        sales_order = SalesOrder.objects.create(**validated_data)
        
        # Create line items. ``article`` est déjà un objet Article (ou None),
        # converti par le PrimaryKeyRelatedField lors de la validation.
        for i, item_data in enumerate(line_items_data):
            item_data['sequence'] = i + 1
            SalesOrderItem.objects.create(sales_order=sales_order, **item_data)

        # Ré-applique le droit de timbre choisi : il a été remis à 0 quand le
        # devis était encore vide (sans lignes), on le restaure maintenant.
        if 'stamp_duty' in validated_data and sales_order.line_items.exists():
            sales_order.stamp_duty = validated_data['stamp_duty']
            sales_order.save()

        return sales_order
    
    @transaction.atomic
    def update(self, instance, validated_data):
        """Update sales order with line items"""
        line_items_data = validated_data.pop('line_items', [])
        
        # Update sales order fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        
        # Remplace les lignes uniquement si le payload en fournit : un PATCH
        # partiel (notes, échéance...) ne doit pas effacer les lignes.
        if line_items_data:
            # Remove existing line items
            instance.line_items.all().delete()
            
            # Create new line items (``article`` déjà résolu en objet par le serializer).
            for i, item_data in enumerate(line_items_data):
                item_data['sequence'] = i + 1
                SalesOrderItem.objects.create(sales_order=instance, **item_data)

        # Ré-applique le droit de timbre choisi après recréation des lignes.
        if 'stamp_duty' in validated_data:
            instance.stamp_duty = validated_data['stamp_duty']
            instance.save()

        return instance


class SalesOrderConvertSerializer(serializers.Serializer):
    """Serializer for converting sales order to invoice"""
    
    def validate(self, attrs):
        sales_order = self.instance
        if not sales_order.can_convert_to_invoice():
            raise serializers.ValidationError(
                "Ce devis ne peut pas être converti : il est déjà converti ou annulé."
            )
        return attrs

class RecurringInvoiceItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecurringInvoiceItem
        fields = ['id', 'article', 'description', 'quantity', 'unit_price',
                  'discount_percent', 'tax_rate', 'fodec_rate', 'apply_fodec', 'sequence']


class RecurringInvoiceSerializer(serializers.ModelSerializer):
    line_items = RecurringInvoiceItemSerializer(many=True, required=False)
    contact_name = serializers.CharField(source='contact.name', read_only=True)

    class Meta:
        model = RecurringInvoice
        fields = ['id', 'title', 'contact', 'contact_name', 'currency', 'frequency',
                  'interval', 'next_run', 'end_date', 'due_days', 'auto_send',
                  'is_active', 'notes', 'last_generated_at', 'generated_count',
                  'line_items', 'created_at']
        read_only_fields = ['last_generated_at', 'generated_count', 'created_at']

    def _company(self):
        request = self.context.get('request')
        if request:
            cid = get_request_company_id(request)
            if cid:
                from apps.companies.models import Company
                return Company.objects.get(id=cid)
        return None

    def _sync_items(self, rec, items):
        for i, it in enumerate(items, 1):
            it = dict(it)
            it.pop('sequence', None)
            RecurringInvoiceItem.objects.create(recurring=rec, sequence=i, **it)

    @transaction.atomic
    def create(self, validated_data):
        items = validated_data.pop('line_items', [])
        company = self._company()
        if company:
            validated_data['company'] = company
        if not validated_data.get('currency'):
            from apps.core.money import get_tnd_currency
            validated_data['currency'] = get_tnd_currency()
        rec = RecurringInvoice.objects.create(**validated_data)
        self._sync_items(rec, items)
        return rec

    @transaction.atomic
    def update(self, instance, validated_data):
        items = validated_data.pop('line_items', None)
        for k, v in validated_data.items():
            setattr(instance, k, v)
        instance.save()
        if items is not None:
            instance.line_items.all().delete()
            self._sync_items(instance, items)
        return instance


class DeliveryNoteItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryNoteItem
        fields = ['id', 'description', 'quantity', 'unit']


class DeliveryNoteSerializer(serializers.ModelSerializer):
    items = DeliveryNoteItemSerializer(many=True)
    contact_name = serializers.CharField(source='contact.name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)

    class Meta:
        model = DeliveryNote
        fields = ['id', 'contact', 'contact_name', 'invoice', 'invoice_number', 'number',
                  'delivery_date', 'delivery_address', 'notes', 'items', 'created_at']
        read_only_fields = ['number', 'created_at']

    def _write_items(self, note, items_data):
        note.items.all().delete()
        for item in items_data:
            DeliveryNoteItem.objects.create(delivery_note=note, **item)

    def create(self, validated_data):
        items = validated_data.pop('items', [])
        note = DeliveryNote.objects.create(**validated_data)
        self._write_items(note, items)
        return note

    def update(self, instance, validated_data):
        items = validated_data.pop('items', None)
        instance = super().update(instance, validated_data)
        if items is not None:
            self._write_items(instance, items)
        return instance

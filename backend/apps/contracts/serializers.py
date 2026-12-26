# backend/apps/contracts/serializers.py
from datetime import date

from django.db import transaction
from rest_framework import serializers

from apps.core.numbering import next_number
from apps.core.tenant import get_request_company_id
from .models import Contract, ContractLine


class ContractLineSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    article_name = serializers.SerializerMethodField()
    site_name = serializers.SerializerMethodField()

    class Meta:
        model = ContractLine
        fields = [
            'id', 'article', 'article_name', 'site', 'site_name', 'description',
            'quantity', 'unit_price', 'discount_percent', 'line_total',
            'service_frequency', 'special_instructions'
        ]
        read_only_fields = ['line_total', 'article_name', 'site_name']

    def get_article_name(self, obj):
        return obj.article.name

    def get_site_name(self, obj):
        return obj.site.designation if obj.site else None


class ContractSerializer(serializers.ModelSerializer):
    contact_name = serializers.SerializerMethodField()
    currency_code = serializers.SerializerMethodField()
    duration_months = serializers.SerializerMethodField()
    monthly_value = serializers.SerializerMethodField()
    is_renewable = serializers.SerializerMethodField()
    days_until_expiry = serializers.SerializerMethodField()
    # Modifiables : sans écriture des lignes, un contrat créé depuis l'API
    # restait vide et son ``total_value`` n'était qu'un chiffre saisi.
    lines = ContractLineSerializer(many=True, required=False)
    assigned_user_name = serializers.SerializerMethodField()
    # Laissé vide, il est attribué à la création (CTR26/0001).
    contract_number = serializers.CharField(max_length=50, required=False, allow_blank=True)

    class Meta:
        model = Contract
        fields = [
            'id', 'contract_number', 'title', 'description', 'contact',
            'contact_name', 'contract_type', 'start_date', 'end_date',
            'renewal_date', 'auto_renewal', 'renewal_period_months',
            'renewal_notice_days', 'total_value', 'currency', 'currency_code',
            'payment_frequency', 'payment_terms_days',
            'status', 'total_invoiced', 'total_paid', 'outstanding_amount',
            'assigned_user', 'assigned_user_name', 'approved_by', 'approved_at',
            'performance_rating', 'client_satisfaction', 'terms_and_conditions',
            'special_clauses', 'cancellation_terms', 'notes', 'internal_notes',
            'duration_months', 'monthly_value', 'is_renewable', 'days_until_expiry',
            'lines', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'company', 'created_by', 'total_invoiced', 'total_paid',
            'outstanding_amount', 'approved_by', 'approved_at', 'contact_name',
            'currency_code', 'duration_months', 'monthly_value', 'is_renewable',
            'days_until_expiry', 'assigned_user_name', 'created_at', 'updated_at'
        ]

    def get_contact_name(self, obj):
        return obj.contact.get_display_name()

    def get_currency_code(self, obj):
        return obj.currency.code if obj.currency else None

    def get_duration_months(self, obj):
        return obj.get_duration_months()

    def get_monthly_value(self, obj):
        return float(obj.get_monthly_value())

    def get_is_renewable(self, obj):
        return obj.is_renewable()

    def get_days_until_expiry(self, obj):
        return obj.days_until_expiry()

    def get_assigned_user_name(self, obj):
        return obj.assigned_user.get_full_name() if obj.assigned_user else None

    # ---- Validation ------------------------------------------------------

    def _company_id(self):
        request = self.context.get('request')
        if self.instance is not None:
            return self.instance.company_id
        return get_request_company_id(request) if request else None

    def validate(self, attrs):
        company_id = self._company_id()
        # Un identifiant d'une autre société passerait la validation DRF (la
        # clé existe) : on vérifie l'appartenance de chaque référence.
        contact = attrs.get('contact')
        if contact is not None and contact.company_id != company_id:
            raise serializers.ValidationError({'contact': 'Client introuvable.'})
        for line in attrs.get('lines') or []:
            article, site = line.get('article'), line.get('site')
            if article is not None and article.company_id != company_id:
                raise serializers.ValidationError({'lines': 'Article introuvable.'})
            if site is not None and site.company_id != company_id:
                raise serializers.ValidationError({'lines': 'Site introuvable.'})

        start = attrs.get('start_date', getattr(self.instance, 'start_date', None))
        end = attrs.get('end_date', getattr(self.instance, 'end_date', None))
        if start and end and end <= start:
            raise serializers.ValidationError(
                {'end_date': 'La date de fin doit suivre la date de début.'})
        return attrs

    # ---- Écriture ----------------------------------------------------------

    def _write_lines(self, contract, lines):
        """Remplace les lignes : celles absentes de la saisie sont supprimées."""
        keep = []
        for data in lines:
            line_id = data.pop('id', None)
            line = contract.lines.filter(pk=line_id).first() if line_id else None
            if line is None:
                line = ContractLine(contract=contract)
            for key, value in data.items():
                setattr(line, key, value)
            line.save()
            keep.append(line.pk)
        for line in contract.lines.exclude(pk__in=keep):
            line.delete()   # une à une : le signal recalcule le total
        # Le contrat a pu être chargé avec ses lignes préchargées : la réponse
        # doit montrer les nouvelles, pas le cache.
        getattr(contract, '_prefetched_objects_cache', {}).pop('lines', None)
        contract.refresh_from_db(fields=['total_value'])

    @transaction.atomic
    def create(self, validated_data):
        lines = validated_data.pop('lines', None)
        if not validated_data.get('contract_number'):
            yy = date.today().year % 100
            validated_data['contract_number'] = next_number(
                Contract, 'contract_number', f'CTR{yy:02d}/',
                company_id=validated_data['company_id'], width=4)
        contract = super().create(validated_data)
        if lines is not None:
            self._write_lines(contract, lines)
        return contract

    @transaction.atomic
    def update(self, instance, validated_data):
        lines = validated_data.pop('lines', None)
        if validated_data.get('contract_number') == '':
            validated_data.pop('contract_number')
        contract = super().update(instance, validated_data)
        if lines is not None:
            self._write_lines(contract, lines)
        return contract

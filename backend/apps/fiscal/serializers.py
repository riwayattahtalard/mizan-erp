# backend/apps/fiscal/serializers.py
from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin
from apps.core.tenant import get_request_company_id
from .models import FiscalData, FiscalYear, TaxRate


class FiscalDataSerializer(serializers.ModelSerializer):
    formatted_fiscal_number = serializers.SerializerMethodField()
    formatted_vat_number = serializers.SerializerMethodField()
    contact_name = serializers.SerializerMethodField()
    
    class Meta:
        model = FiscalData
        fields = [
            'id', 'unique_identifier', 'control_key', 'tva_code', 'category_code',
            'establishment_number', 'fiscal_registration', 'vat_number',
            'formatted_fiscal_number', 'formatted_vat_number', 'commerce_register',
            'cnss_number', 'customs_code', 'tax_regime', 'vat_regime',
            'fiscal_year_start', 'fiscal_year_end', 'is_vat_registered',
            'is_tax_resident', 'is_active', 'validated_at', 'validated_by',
            'contact_name', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'contact', 'company', 'fiscal_registration', 'vat_number',
            'formatted_fiscal_number', 'formatted_vat_number', 'contact_name',
            'validated_at', 'validated_by', 'created_at', 'updated_at'
        ]
    
    def validate(self, attrs):
        # FiscalData.save() concatène ces parties dans des colonnes de 50 caractères.
        parts = ['unique_identifier', 'control_key', 'tva_code',
                 'category_code', 'establishment_number']
        if sum(len(str(attrs.get(p, getattr(self.instance, p, '')) or '')) for p in parts) > 50:
            raise serializers.ValidationError("Matricule fiscal invalide (trop long).")
        return attrs

    def get_formatted_fiscal_number(self, obj):
        return obj.get_formatted_fiscal_number()
    
    def get_formatted_vat_number(self, obj):
        return obj.get_formatted_vat_number()
    
    def get_contact_name(self, obj):
        return obj.contact.get_display_name() if obj.contact else None


class FiscalYearSerializer(serializers.ModelSerializer):
    quarters = serializers.SerializerMethodField()
    months = serializers.SerializerMethodField()
    
    class Meta:
        model = FiscalYear
        fields = [
            'id', 'name', 'start_date', 'end_date', 'is_current', 'is_closed',
            'closed_at', 'closed_by', 'declaration_frequency', 'quarters', 'months',
            'created_at', 'updated_at'
        ]
        # La clôture passe par la comptabilité (accounting/closing/) : elle
        # solde les comptes de gestion et pose le verrou. Cocher « clôturé »
        # ici fermait l'exercice sans aucune de ces écritures.
        read_only_fields = [
            'company', 'is_closed', 'closed_at', 'closed_by', 'quarters', 'months',
            'created_at', 'updated_at'
        ]
    
    def validate(self, attrs):
        # Les contrôles de FiscalYear.clean() levaient une erreur 500 depuis save().
        debut = attrs.get('start_date', getattr(self.instance, 'start_date', None))
        fin = attrs.get('end_date', getattr(self.instance, 'end_date', None))
        if debut and fin and fin <= debut:
            raise serializers.ValidationError(
                {'end_date': "La date de fin doit être postérieure à la date de début."})
        if attrs.get('is_current'):
            request = self.context.get('request')
            company_id = get_request_company_id(request) if request else None
            autres = FiscalYear.objects.filter(company_id=company_id, is_current=True)
            if self.instance is not None:
                autres = autres.exclude(pk=self.instance.pk)
            if autres.exists():
                raise serializers.ValidationError(
                    {'is_current': "Un seul exercice peut être l'exercice en cours."})
        return attrs

    def get_quarters(self, obj):
        return obj.get_quarters()
    
    def get_months(self, obj):
        return obj.get_months()


class TaxRateSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('rate',)
    date_ranges = (('effective_from', 'effective_to'),)
    percentage = serializers.SerializerMethodField()
    
    class Meta:
        model = TaxRate
        fields = [
            'id', 'tax_type', 'name', 'rate', 'percentage', 'effective_from',
            'effective_to', 'is_active', 'description', 'legal_reference',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'company', 'percentage', 'created_at', 'updated_at'
        ]
    
    def get_percentage(self, obj):
        return obj.get_percentage()

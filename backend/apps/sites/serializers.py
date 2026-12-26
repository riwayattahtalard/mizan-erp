# backend/apps/sites/serializers.py
from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin
from .models import Site, SiteCategory, SiteEquipment
from apps.customfields.serializers import CustomDataSerializerMixin


class SiteCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = SiteCategory
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class SiteSerializer(BoundsValidationMixin, CustomDataSerializerMixin, serializers.ModelSerializer):
    non_negative_fields = ('capacity', 'area_sqm', 'unit_price_per_passage_per_month', 'monthly_rent', 'security_deposit')
    full_address = serializers.SerializerMethodField()
    country_name = serializers.SerializerMethodField()
    contacts_details = serializers.SerializerMethodField()
    category_name = serializers.SerializerMethodField()
    assigned_user_name = serializers.SerializerMethodField()
    coordinates = serializers.SerializerMethodField()
    is_open_now = serializers.SerializerMethodField()
    monthly_revenue = serializers.SerializerMethodField()
    visits_count = serializers.SerializerMethodField()
    
    class Meta:
        model = Site
        fields = [
            'custom_data',
            'id', 'code', 'designation', 'description', 'contacts', 'contacts_details', 
            'address', 'street', 'street2', 'city', 'zip_code', 'state',
            'country', 'country_name', 'full_address', 'latitude', 'longitude',
            'coordinates', 'phone', 'email', 'contact_person', 'site_type',
            'category', 'category_name', 'opening_hours', 'capacity', 'area_sqm',
            'unit_price_per_passage_per_month', 'monthly_rent', 'security_deposit',
            'service_frequency', 'has_security', 'has_parking', 'has_wifi',
            'has_ac', 'equipment_list', 'assigned_user', 'assigned_user_name',
            'status', 'activation_date', 'deactivation_date', 'last_visit_date',
            'next_visit_date', 'notes', 'internal_notes', 'is_open_now',
            'monthly_revenue', 'visits_count', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'company', 'created_by', 'full_address', 'country_name', 'contacts_details',
            'category_name', 'assigned_user_name', 'coordinates', 'is_open_now',
            'monthly_revenue', 'visits_count', 'created_at', 'updated_at'
        ]
    
    def get_full_address(self, obj):
        return obj.get_full_address()
    
    def get_country_name(self, obj):
        return obj.country.name if obj.country else None
    
    def get_contacts_details(self, obj):
        contacts = obj.contacts.all()
        if not contacts:
            return []
        
        return [
            {
                'id': contact.id,
                'display_name': contact.get_display_name(),
                'email': contact.email,
                'phone': contact.phone,
                'mobile': contact.mobile,
                'address': contact.get_primary_address() if hasattr(contact, 'get_primary_address') else None,
                'client_type': contact.client_type if hasattr(contact, 'client_type') else None
            }
            for contact in contacts
        ]
    
    def get_category_name(self, obj):
        return obj.category.name if obj.category else None
    
    def get_assigned_user_name(self, obj):
        return obj.assigned_user.get_full_name() if obj.assigned_user else None
    
    def get_coordinates(self, obj):
        return obj.get_coordinates()
    
    def get_is_open_now(self, obj):
        return obj.is_open_now()
    
    def get_monthly_revenue(self, obj):
        return float(obj.get_monthly_revenue())
    
    def get_visits_count(self, obj):
        # Les « visites » d'un site sont ses passages : SiteVisit décrivait la
        # même chose qu'Appointment sans jamais être branché au produit.
        return obj.appointments.filter(status__in=['planned', 'in_progress']).count()



from rest_framework import serializers

from .models import Appointment, AppointmentProduct, PassageRequest


def _build_address(site, client):
    """Adresse à afficher pour un rendez-vous : celle du site si renseignée,
    sinon repli sur l'adresse du siège (client)."""
    if site:
        parts = [site.street, site.city]
        joined = ', '.join([p for p in parts if p])
        if joined:
            return joined
        if site.address:
            return site.address
    parts = [client.street, client.city] if client else []
    return ', '.join([p for p in parts if p])


class AppointmentProductSerializer(serializers.ModelSerializer):
    article_name = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = AppointmentProduct
        fields = ['id', 'article', 'article_name', 'quantity']


class AppointmentSerializer(serializers.ModelSerializer):
    agent_name = serializers.SerializerMethodField()
    client_name = serializers.CharField(source='client.name', read_only=True)
    client_address = serializers.SerializerMethodField()
    client_identifier = serializers.SerializerMethodField()
    site_name = serializers.CharField(source='site.designation', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    planned_duration_minutes = serializers.IntegerField(read_only=True)
    actual_duration_minutes = serializers.IntegerField(read_only=True)
    products_used = AppointmentProductSerializer(many=True, read_only=True)

    class Meta:
        model = Appointment
        fields = [
            'id', 'agent', 'agent_name', 'client', 'client_name', 'client_address',
            'client_identifier', 'site', 'site_name', 'invoice', 'invoice_number',
            'date', 'start_time', 'end_time',
            'check_in_at', 'check_out_at', 'status', 'notes',
            'planned_duration_minutes', 'actual_duration_minutes', 'products_used',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'company', 'created_by', 'check_in_at', 'check_out_at',
            'agent_name', 'client_name', 'client_address', 'client_identifier', 'site_name',
            'invoice_number', 'planned_duration_minutes', 'actual_duration_minutes', 'products_used',
            'created_at', 'updated_at',
        ]

    def get_client_identifier(self, obj):
        fiscal = getattr(obj.client, 'fiscal_data', None) if obj.client else None
        if fiscal:
            return fiscal.unique_identifier or fiscal.vat_number or fiscal.fiscal_registration or ''
        return ''

    def get_agent_name(self, obj):
        if obj.agent:
            full = obj.agent.get_full_name()
            return full or obj.agent.username
        return None

    def get_client_address(self, obj):
        return _build_address(obj.site if obj.site_id else None, obj.client)


class PassageRequestSerializer(serializers.ModelSerializer):
    agent_name = serializers.SerializerMethodField()
    client = serializers.IntegerField(source='appointment.client_id', read_only=True)
    client_name = serializers.CharField(source='appointment.client.name', read_only=True)
    client_address = serializers.SerializerMethodField()
    date = serializers.DateField(source='appointment.date', read_only=True)
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = PassageRequest
        fields = [
            'id', 'appointment', 'agent', 'agent_name', 'client', 'client_name',
            'client_address', 'date', 'kind', 'kind_display', 'status',
            'resolved_at', 'created_at',
        ]
        read_only_fields = fields

    def get_agent_name(self, obj):
        if obj.agent:
            return obj.agent.get_full_name() or obj.agent.username
        return None

    def get_client_address(self, obj):
        appt = obj.appointment
        if not appt:
            return ''
        return _build_address(appt.site if appt.site_id else None, appt.client)


class AgentSerializer(serializers.Serializer):
    """Lightweight agent representation for the planning dropdowns/columns."""
    id = serializers.IntegerField()
    name = serializers.SerializerMethodField()
    email = serializers.EmailField()
    phone = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    region = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    city = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    avatar = serializers.SerializerMethodField()

    def get_name(self, obj):
        full = obj.get_full_name()
        return full or obj.username

    def get_avatar(self, obj):
        avatar = getattr(obj, 'avatar', None)
        if avatar:
            request = self.context.get('request')
            url = avatar.url
            return request.build_absolute_uri(url) if request else url
        return None

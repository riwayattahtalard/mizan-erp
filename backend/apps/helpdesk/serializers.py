from rest_framework import serializers

from apps.customfields.serializers import CustomDataSerializerMixin
from apps.helpdesk.models import SlaPolicy, Ticket


class SlaPolicySerializer(serializers.ModelSerializer):
    priority_display = serializers.CharField(source='get_priority_display', read_only=True)

    class Meta:
        model = SlaPolicy
        fields = ['id', 'priority', 'priority_display',
                  'first_response_hours', 'resolution_hours']


class TicketSerializer(CustomDataSerializerMixin, serializers.ModelSerializer):
    contact_name = serializers.CharField(source='contact.name', read_only=True, default='')
    site_name = serializers.CharField(source='site.designation', read_only=True, default='')
    assigned_to_name = serializers.CharField(
        source='assigned_to.get_full_name', read_only=True, default='')
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    priority_display = serializers.CharField(source='get_priority_display', read_only=True)
    source_display = serializers.CharField(source='get_source_display', read_only=True)

    is_open = serializers.BooleanField(read_only=True)
    is_breached = serializers.BooleanField(read_only=True)
    response_breached = serializers.BooleanField(read_only=True)
    resolution_breached = serializers.BooleanField(read_only=True)

    class Meta:
        model = Ticket
        fields = [
            'id', 'number', 'contact', 'contact_name', 'site', 'site_name',
            'equipment', 'contract', 'subject', 'description', 'category',
            'priority', 'priority_display', 'status', 'status_display',
            'source', 'source_display', 'assigned_to', 'assigned_to_name',
            'response_due_at', 'resolution_due_at', 'first_response_at',
            'resolved_at', 'closed_at', 'resolution', 'appointment',
            'is_billable', 'is_open', 'is_breached', 'response_breached',
            'resolution_breached', 'custom_data', 'created_at', 'updated_at',
        ]
        # Tout ce qui mesure le délai est en lecture seule : un horodatage
        # transmis par le client de l'API est un horodatage qui ment, et rien
        # ne viendrait le contredire.
        read_only_fields = [
            'number', 'response_due_at', 'resolution_due_at', 'first_response_at',
            'resolved_at', 'closed_at', 'appointment', 'created_at', 'updated_at',
        ]

    def validate(self, attrs):
        instance = Ticket(
            company_id=getattr(self.instance, 'company_id', None),
            contact=attrs.get('contact', getattr(self.instance, 'contact', None)),
            site=attrs.get('site', getattr(self.instance, 'site', None)))
        instance.clean()
        return attrs

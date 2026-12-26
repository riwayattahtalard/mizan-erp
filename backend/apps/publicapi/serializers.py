from rest_framework import serializers

from apps.publicapi.models import ApiKey, WebhookDelivery, WebhookEndpoint


class ApiKeySerializer(serializers.ModelSerializer):
    status = serializers.CharField(read_only=True)
    user_name = serializers.CharField(source='user.get_full_name', read_only=True)
    # Exposée en texte : la version de DRF installée ne sait pas construire
    # de champ IP sur ce Django (``ip_address_validators`` a changé de forme).
    last_used_ip = serializers.CharField(read_only=True)

    class Meta:
        model = ApiKey
        fields = [
            'id', 'name', 'token_id', 'user', 'user_name', 'scope',
            'allowed_modules', 'expires_at', 'revoked_at', 'last_used_at',
            'last_used_ip', 'status', 'created_at',
        ]
        # Le secret n'est jamais relu : seule son empreinte est conservée.
        read_only_fields = ['token_id', 'revoked_at', 'last_used_at', 'last_used_ip']
        # Titulaire facultatif : omis, la clé agit au nom de qui l'émet. C'est
        # le cas courant, et l'obliger ferait choisir une identité au hasard.
        extra_kwargs = {'user': {'required': False}}


class WebhookEndpointSerializer(serializers.ModelSerializer):
    # Le secret ne sort qu'à la création, dans la réponse dédiée.
    secret = serializers.CharField(read_only=True)

    class Meta:
        model = WebhookEndpoint
        fields = [
            'id', 'name', 'url', 'events', 'is_active', 'secret',
            'consecutive_failures', 'disabled_reason', 'created_at',
        ]
        read_only_fields = ['consecutive_failures', 'disabled_reason']

    def to_representation(self, instance):
        donnees = super().to_representation(instance)
        donnees.pop('secret', None)
        return donnees


class WebhookDeliverySerializer(serializers.ModelSerializer):
    endpoint_name = serializers.CharField(source='endpoint.name', read_only=True)

    class Meta:
        model = WebhookDelivery
        fields = [
            'id', 'endpoint', 'endpoint_name', 'event', 'status', 'attempts',
            'response_status', 'response_body', 'error', 'next_attempt_at',
            'delivered_at', 'created_at', 'payload',
        ]
        read_only_fields = fields

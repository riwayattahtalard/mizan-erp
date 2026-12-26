"""
Administration de l'API publique : clés, webhooks, journal de livraison.

Ces écrans sont réservés aux personnes qui gèrent les utilisateurs : une clé
d'API est un accès permanent à la société, au même titre qu'un compte.
"""
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, CanManageUsers
from apps.core.tenant import get_request_company_id
from apps.publicapi import events
from apps.publicapi.models import ApiKey, WebhookDelivery, WebhookEndpoint
from apps.publicapi.serializers import (
    ApiKeySerializer, WebhookDeliverySerializer, WebhookEndpointSerializer,
)
from apps.publicapi.tasks import deliver_webhook
from apps.users.modules import APP_MODULES


class ApiKeyViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = ApiKeySerializer
    permission_classes = BASE_PERMISSIONS + [CanManageUsers]
    required_features = ['platform.api']
    queryset = ApiKey.objects.select_related('user')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['scope']
    http_method_names = ['get', 'post', 'delete', 'head', 'options']

    def create(self, request, *args, **kwargs):
        """
        Émet une clé. **Le secret n'est renvoyé qu'ici.**

        Il n'est pas conservé en clair : pouvoir le relire en base signifierait
        qu'une fuite de la base est une fuite de toutes les intégrations.
        """
        company_id = get_request_company_id(request, raise_exception=True)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        donnees = serializer.validated_data

        titulaire = donnees.get('user') or request.user
        from apps.core.tenant import user_has_company_access
        if not user_has_company_access(titulaire, company_id):
            return Response(
                {'error': "Le titulaire de la clé doit appartenir à cette société."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        inconnus = set(donnees.get('allowed_modules') or []) - set(APP_MODULES)
        if inconnus:
            return Response(
                {'error': f"Sections inconnues : {', '.join(sorted(inconnus))}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cle, secret = ApiKey.issue(
            company_id=company_id,
            name=donnees['name'],
            user=titulaire,
            scope=donnees.get('scope', 'read'),
            allowed_modules=donnees.get('allowed_modules') or [],
            expires_at=donnees.get('expires_at'),
            created_by=request.user,
        )
        sortie = ApiKeySerializer(cle).data
        sortie['secret'] = secret
        sortie['warning'] = (
            "Copiez cette clé maintenant : elle ne sera plus jamais affichée."
        )
        return Response(sortie, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        # Révoquée, pas supprimée : la trace de ce qui a existé et de sa
        # dernière utilisation est ce qui permet d'enquêter après un incident.
        instance.revoke()


class WebhookEndpointViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = WebhookEndpointSerializer
    permission_classes = BASE_PERMISSIONS + [CanManageUsers]
    required_features = ['platform.api']
    queryset = WebhookEndpoint.objects.all()
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['is_active']

    def create(self, request, *args, **kwargs):
        company_id = get_request_company_id(request, raise_exception=True)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        connus = {e['key'] for e in events.catalogue()}
        inconnus = set(serializer.validated_data.get('events') or []) - connus
        if inconnus:
            return Response(
                {'error': f"Événements inconnus : {', '.join(sorted(inconnus))}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        endpoint = serializer.save(
            company_id=company_id,
            secret=WebhookEndpoint.new_secret(),
            created_by=request.user,
        )
        sortie = WebhookEndpointSerializer(endpoint).data
        sortie['secret'] = endpoint.secret
        sortie['warning'] = (
            "Copiez ce secret : il sert à vérifier la signature de chaque envoi "
            "et ne sera plus affiché."
        )
        return Response(sortie, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def test(self, request, pk=None):
        """Envoie un événement d'essai, pour vérifier l'URL et la signature."""
        endpoint = self.get_object()
        envoi = WebhookDelivery.objects.create(
            endpoint=endpoint, event='ping',
            payload={'message': "Essai depuis Mizan", 'company': endpoint.company_id},
        )
        deliver_webhook.delay(envoi.id)
        return Response(WebhookDeliverySerializer(envoi).data,
                        status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None):
        endpoint = self.get_object()
        endpoint.is_active = True
        endpoint.consecutive_failures = 0
        endpoint.disabled_reason = ''
        endpoint.save(update_fields=[
            'is_active', 'consecutive_failures', 'disabled_reason', 'updated_at',
        ])
        return Response(WebhookEndpointSerializer(endpoint).data)


class WebhookDeliveryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = WebhookDeliverySerializer
    permission_classes = BASE_PERMISSIONS + [CanManageUsers]
    required_features = ['platform.api']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['endpoint', 'status', 'event']

    def get_queryset(self):
        # Le journal se filtre par la société de l'abonnement : la livraison
        # elle-même n'en porte pas, elle appartient à son destinataire.
        return WebhookDelivery.objects.filter(
            endpoint__company_id=get_request_company_id(self.request),
        ).select_related('endpoint')

    @action(detail=True, methods=['post'])
    def retry(self, request, pk=None):
        envoi = self.get_object()
        envoi.status = 'pending'
        envoi.attempts = 0
        envoi.save(update_fields=['status', 'attempts', 'updated_at'])
        deliver_webhook.delay(envoi.id)
        return Response(WebhookDeliverySerializer(envoi).data,
                        status=status.HTTP_202_ACCEPTED)


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def api_events(request):
    """Catalogue des événements auxquels un webhook peut s'abonner."""
    return Response(events.catalogue())


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def api_modules(request):
    """Sections utilisables pour restreindre la portée d'une clé."""
    return Response(sorted(APP_MODULES))

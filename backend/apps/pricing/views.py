"""API des grilles tarifaires.

Deux surfaces : la configuration, réservée à l'administration, et la résolution
d'un prix, ouverte à quiconque saisit un document commercial — c'est elle que
l'écran de devis appelle à chaque ligne.
"""
from decimal import Decimal, InvalidOperation

from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.articles.models import Article
from apps.contacts.models import Contact
from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, IsCompanyAdmin
from apps.core.tenant import get_request_company_id
from apps.pricing import engine
from apps.pricing.models import PriceList
from apps.pricing.serializers import PriceListSerializer


class PriceListViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = PriceListSerializer
    permission_classes = BASE_PERMISSIONS + [IsCompanyAdmin]
    required_features = ['billing.pricelists']
    queryset = PriceList.objects.prefetch_related('rules', 'categories', 'contacts')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['is_active']
    ordering = ['-priority', 'name']


class PriceResolutionViewSet(viewsets.ViewSet):
    """Résolution d'un prix pour une ligne de document.

    Volontairement ouverte aux mêmes droits que la saisie d'un devis : refuser
    la résolution à un commercial qui a le droit de saisir la ligne
    l'obligerait à retomber sur le prix catalogue, c'est-à-dire à facturer au
    mauvais prix.
    """

    permission_classes = BASE_PERMISSIONS

    def create(self, request):
        company_id = get_request_company_id(request, raise_exception=True)

        try:
            article = Article.objects.get(
                pk=request.data.get('article'), company_id=company_id)
        except (Article.DoesNotExist, ValueError, TypeError):
            return Response({'error': 'Article introuvable.'},
                            status=status.HTTP_400_BAD_REQUEST)

        contact = None
        if request.data.get('contact'):
            contact = Contact.objects.filter(
                pk=request.data['contact'], company_id=company_id).first()

        try:
            quantite = Decimal(str(request.data.get('quantity') or 1))
        except (InvalidOperation, ValueError):
            quantite = Decimal('1')

        resolution = engine.resolve(company_id, article, contact, quantite)
        return Response({
            'unit_price': str(resolution.unit_price),
            'catalog_price': str(resolution.catalog_price),
            'discount_percent': str(resolution.discount_percent),
            'source': resolution.source,
            'label': resolution.label,
            'price_list': resolution.price_list_id,
            'floored': resolution.floored,
        })

    @action(detail=False, methods=['post'])
    def batch(self, request):
        """Résout plusieurs lignes d'un coup — un devis se saisit rarement ligne à ligne."""
        company_id = get_request_company_id(request, raise_exception=True)
        contact = None
        if request.data.get('contact'):
            contact = Contact.objects.filter(
                pk=request.data['contact'], company_id=company_id).first()

        demandes = request.data.get('lines') or []
        articles = {
            a.pk: a for a in Article.objects.filter(
                company_id=company_id,
                pk__in=[d.get('article') for d in demandes if d.get('article')])
        }

        resultats = []
        for demande in demandes:
            article = articles.get(demande.get('article'))
            if article is None:
                resultats.append({'article': demande.get('article'), 'error': 'introuvable'})
                continue
            try:
                quantite = Decimal(str(demande.get('quantity') or 1))
            except (InvalidOperation, ValueError):
                quantite = Decimal('1')
            r = engine.resolve(company_id, article, contact, quantite)
            resultats.append({
                'article': article.pk,
                'unit_price': str(r.unit_price),
                'catalog_price': str(r.catalog_price),
                'discount_percent': str(r.discount_percent),
                'source': r.source, 'label': r.label, 'floored': r.floored,
            })
        return Response(resultats)

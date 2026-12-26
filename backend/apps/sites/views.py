# backend/apps/sites/views.py
from django.db.models import Count
from rest_framework import viewsets, status, filters
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from .models import Site, SiteCategory
from .serializers import SiteSerializer, SiteCategorySerializer
from apps.core.permissions import BASE_PERMISSIONS, HasCompanyAccess, CanManageSites, HasModuleAccess, SharedReadMixin
from apps.core.mixins import CompanyFilterMixin, UserAssignmentMixin
from apps.core.filters import SiteFilter
from apps.core.utils import ActivityLogger
from apps.core.tenant import get_request_company_id


class SiteViewSet(SharedReadMixin, CompanyFilterMixin, UserAssignmentMixin, viewsets.ModelViewSet):
    queryset = Site.objects.all()
    serializer_class = SiteSerializer
    permission_classes = BASE_PERMISSIONS + [CanManageSites]
    owner_modules = {'sites'}
    # Le site se choisit à l'affectation d'un passage, s'affiche sur la fiche
    # client et se rattache à un contrat (que la facturation consulte).
    reader_modules = {'planning', 'contacts', 'companies', 'billing'}
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_class = SiteFilter
    search_fields = ['code', 'designation', 'address', 'city']
    ordering_fields = ['code', 'designation', 'city', 'site_type', 'created_at', 'next_visit_date']
    ordering = ['code']
    
    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related(
            'country', 'category', 'assigned_user'
        ).prefetch_related('appointments', 'contacts')
    
    def _manual_geo_kwargs(self, instance, data):
        """Si les coordonnées saisies changent, marque la position 'manuelle'
        (l'utilisateur l'a placée). N'altère pas geo_source si les coords sont
        inchangées (édition d'un autre champ) — pour ne pas dégrader un GPS/région."""
        if 'latitude' not in data and 'longitude' not in data:
            return {}

        def norm(v):
            try:
                return round(float(v), 6)
            except (TypeError, ValueError):
                return None
        new = (norm(data.get('latitude')), norm(data.get('longitude')))
        old = (norm(getattr(instance, 'latitude', None)), norm(getattr(instance, 'longitude', None))) if instance else (None, None)
        if new == old:
            return {}
        from django.utils import timezone
        if new[0] is not None and new[1] is not None:
            return {'geo_source': 'manual', 'geo_updated_at': timezone.now()}
        return {'geo_source': '', 'geo_updated_at': None}

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        site = serializer.save(
            company_id=company_id,
            created_by=self.request.user,
            **self._manual_geo_kwargs(None, self.request.data),
        )

        # Log activity
        ActivityLogger.log_site_created(
            user=self.request.user,
            company=site.company,
            site=site,
            request=self.request
        )

    def perform_update(self, serializer):
        site = serializer.save(**self._manual_geo_kwargs(serializer.instance, self.request.data))
        ActivityLogger.log_site_updated(
            user=self.request.user, company=site.company, site=site, request=self.request,
        )

    def perform_destroy(self, instance):
        company = instance.company
        name = instance.designation
        super().perform_destroy(instance)
        ActivityLogger.log_site_deleted(
            user=self.request.user, company=company, name=name, request=self.request,
        )

    @staticmethod
    def _site_identifier(site):
        """Identifiant encodé dans le QR du site.

        On encode ``SITE-<id>`` : garanti unique et sans collision avec les
        identifiants clients (matricule fiscal / code client) lus au scan.
        """
        return f'SITE-{site.id}'

    @action(detail=False, methods=['get'])
    def geo(self, request):
        """Sites géolocalisés + couverture géo de la société (pour la carte).

        `by_source` : répartition des positions (gps précis / région approx. /
        manuel). Sert de base à la carte et à l'optimisation de tournées.
        """
        company_id = get_request_company_id(request)
        qs = Site.objects.filter(company_id=company_id)
        total = qs.count()
        located = qs.filter(latitude__isnull=False, longitude__isnull=False)
        by_source = {}
        for row in located.values('geo_source').annotate(n=Count('id')):
            by_source[row['geo_source'] or 'unknown'] = row['n']
        sites = [{
            'id': s.id,
            'code': s.code,
            'designation': s.designation,
            'lat': float(s.latitude),
            'lng': float(s.longitude),
            'geo_source': s.geo_source,
        } for s in located.only('id', 'code', 'designation', 'latitude', 'longitude', 'geo_source')]
        return Response({
            'total': total,
            'located': located.count(),
            'unlocated': total - located.count(),
            'by_source': by_source,
            'sites': sites,
        })

    @action(detail=True, methods=['get'], url_path='qrcode')
    def qr_code(self, request, pk=None):
        """Renvoie un QR code PNG identifiant le site (scanné au pointage)."""
        import io
        import qrcode
        from qrcode.image.pil import PilImage
        from django.http import HttpResponse

        site = self.get_object()
        identifier = self._site_identifier(site)

        img = qrcode.make(identifier, box_size=8, border=2, image_factory=PilImage)
        buffer = io.BytesIO()
        img.save(buffer, format='PNG')

        resp = HttpResponse(buffer.getvalue(), content_type='image/png')
        resp['Content-Disposition'] = f'inline; filename="qrcode_site_{site.id}.png"'
        # Code lisible affiché sous le QR (repli sur l'identifiant encodé).
        resp['X-Site-Identifier'] = site.code or identifier
        return resp



class SiteCategoryViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """ViewSet for managing site categories"""
    serializer_class = SiteCategorySerializer
    permission_classes = BASE_PERMISSIONS + [CanManageSites]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['name', 'description']
    ordering_fields = ['name', 'created_at']
    ordering = ['name']

    def get_queryset(self):
        company_id = get_request_company_id(self.request)
        if not company_id:
            return SiteCategory.objects.none()
        return SiteCategory.objects.filter(company_id=company_id)

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(
            company_id=company_id
        )

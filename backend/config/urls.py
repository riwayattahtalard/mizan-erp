# backend/config/urls.py (Updated)
from django.contrib import admin
from django.urls import path, include

from apps.billing import portal as portal_views
from apps.recruitment import views as recruitment_views
from django.conf import settings
from django.conf.urls.static import static
from django.http import JsonResponse

urlpatterns = [
    # Admin
    path('admin/', admin.site.urls),

    # API Endpoints
    path('api/v1/auth/', include('apps.users.urls')),
    path('api/v1/companies/', include('apps.companies.urls')),
    path('api/v1/contacts/', include('apps.contacts.urls')),
    path('api/v1/sites/', include('apps.sites.urls')),
    path('api/v1/contracts/', include('apps.contracts.urls')),
    path('api/v1/fiscal/', include('apps.fiscal.urls')),
    path('api/v1/billing/', include('apps.billing.urls')),
    path('api/v1/articles/', include('apps.articles.urls')),
    path('api/v1/accounting/', include('apps.accounting.urls')),
    path('api/v1/ai/', include('apps.ai.urls')),
    path('api/v1/hr/', include('apps.hr.urls')),
    path('api/v1/approvals/', include('apps.approvals.urls')),
    path('api/v1/custom-fields/', include('apps.customfields.urls')),
    path('api/v1/automations/', include('apps.automations.urls')),
    path('api/v1/pricing/', include('apps.pricing.urls')),
    path('api/v1/comments/', include('apps.comments.urls')),
    path('api/v1/helpdesk/', include('apps.helpdesk.urls')),
    path('api/v1/fleet/', include('apps.fleet.urls')),
    path('api/v1/recruitment/', include('apps.recruitment.urls')),
    path('api/v1/reporting/', include('apps.reporting.urls')),
    path('api/v1/pos/', include('apps.pos.urls')),
    path('api/v1/platform/', include('apps.publicapi.urls')),
    # Annonce publique : pas de compte pour postuler, sinon personne ne postule.
    path('api/v1/jobs/<str:token>/', recruitment_views.public_job, name='public-job'),
    # Portail client — surfaces au-delà de la facturation (tickets, contrats,
    # interventions, pièces). Les routes de facturation restent dans billing.
    path('api/v1/portal/', include('apps.portal.urls')),
    path('api/v1/inventory/', include('apps.inventory.urls')),
    # Portail client public (jeton secret, lecture seule)
    path('api/v1/portal/<str:token>/', portal_views.portal_summary),
    path('api/v1/portal/<str:token>/invoices/<int:invoice_id>/pdf/', portal_views.portal_invoice_pdf),
    path('api/v1/portal/<str:token>/quotes/', portal_views.portal_quotes),
    path('api/v1/portal/<str:token>/quotes/<int:quote_id>/pdf/', portal_views.portal_quote_pdf),
    path('api/v1/portal/<str:token>/quotes/<int:quote_id>/accept/', portal_views.portal_quote_accept),
    # Paiement en ligne (Phase 2) : session de paiement + webhooks passerelles.
    path('api/v1/portal/<str:token>/invoices/<int:invoice_id>/pay/', portal_views.portal_pay_invoice),

    # Lien de signature propre à un devis : n'expose que ce devis, contrairement
    # au portail client qui ouvre tout le dossier du contact.
    path('api/v1/signature/<str:token>/', portal_views.signature_view),
    path('api/v1/signature/<str:token>/pdf/', portal_views.signature_pdf),
    path('api/v1/signature/<str:token>/sign/', portal_views.signature_sign),
    path('api/v1/signature/<str:token>/refuse/', portal_views.signature_refuse),
    path('api/v1/billing/online-payments/konnect/webhook/', portal_views.konnect_webhook),
    path('api/v1/billing/online-payments/paymee/webhook/', portal_views.paymee_webhook),
    path('api/v1/scheduling/', include('apps.scheduling.urls')),
    path('api/v1/projects/', include('apps.projects.urls')),
    path('api/v1/purchasing/', include('apps.purchasing.urls')),
    path('api/v1/messaging/', include('apps.messaging.urls')),
    path('api/v1/crm/', include('apps.crm.urls')),
    path('', include('apps.notifications.urls')),
    path('api/v1/', include('apps.core.urls')),
    
    # Health check
    path('api/v1/health/', lambda request: JsonResponse({'status': 'healthy'})),
]

# Documentation API (swagger/redoc) : exposée uniquement en développement ou
# si ENABLE_API_DOCS=True — jamais publiquement en production (elle décrit
# toute la surface d'attaque de l'API).
if settings.DEBUG or getattr(settings, 'ENABLE_API_DOCS', False):
    from rest_framework import permissions
    from drf_yasg.views import get_schema_view
    from drf_yasg import openapi

    schema_view = get_schema_view(
        openapi.Info(
            title="Mizan API",
            default_version='v1',
            description="Multi-company ERP platform for managing companies, contacts, sites, contracts, and users",
            terms_of_service="https://mizan.tn/terms/",
            contact=openapi.Contact(email="contact@mizan.tn"),
            license=openapi.License(name="MIT License"),
        ),
        public=True,
        permission_classes=[permissions.AllowAny],
    )
    urlpatterns += [
        path('swagger.json', schema_view.without_ui(cache_timeout=0), name='schema-json'),
        path('swagger/', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
        path('redoc/', schema_view.with_ui('redoc', cache_timeout=0), name='schema-redoc'),
    ]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    
    if 'debug_toolbar' in settings.INSTALLED_APPS:
        import debug_toolbar
        urlpatterns = [path('__debug__/', include(debug_toolbar.urls))] + urlpatterns
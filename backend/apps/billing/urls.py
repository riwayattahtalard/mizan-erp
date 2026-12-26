# backend/apps/billing/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (InvoiceViewSet, InvoiceItemViewSet, PaymentViewSet, TaxRateViewSet,
                    SalesOrderViewSet, billing_stats, mobile_dashboard, reminders_preview,
                    reminders_send_now, client_statement, RecurringInvoiceViewSet,
                    DeliveryNoteViewSet)
from . import portal
from .einvoice import views as einvoice

router = DefaultRouter()
router.register(r'invoices', InvoiceViewSet, basename='invoice')
router.register(r'invoice-items', InvoiceItemViewSet, basename='invoice-item')
router.register(r'payments', PaymentViewSet, basename='payment')
router.register(r'tax-rates', TaxRateViewSet, basename='tax-rate')
router.register(r'sales-orders', SalesOrderViewSet, basename='sales-order')
router.register(r'recurring-invoices', RecurringInvoiceViewSet, basename='recurring-invoice')
router.register(r'delivery-notes', DeliveryNoteViewSet, basename='delivery-note')

urlpatterns = [
    path('', include(router.urls)),
    path('stats/', billing_stats, name='billing-stats'),
    # Tableau de bord de l'app mobile Admin (un seul appel, cf. mobile_dashboard).
    path('mobile-dashboard/', mobile_dashboard, name='billing-mobile-dashboard'),
    path('reminders/preview/', reminders_preview, name='reminders-preview'),
    path('reminders/send-now/', reminders_send_now, name='reminders-send-now'),
    # Portail client (génération/révocation du lien — authentifié)
    path('contacts/<int:contact_id>/portal-link/', portal.generate_portal_link, name='portal-link'),
    path('contacts/<int:contact_id>/portal-revoke/', portal.revoke_portal_link, name='portal-revoke'),
    # Relevé de compte client (PDF)
    path('contacts/<int:contact_id>/statement/', client_statement, name='client-statement'),
    # Facture électronique TTN (El Fatoora)
    path('einvoice/config/', einvoice.ConfigView.as_view(), name='einvoice-config'),
    path('einvoice/config/certificate/', einvoice.CertificateView.as_view(), name='einvoice-certificate'),
    path('einvoice/config/test-connection/', einvoice.ConnectionTestView.as_view(), name='einvoice-test'),
    path('einvoice/batch-submit/', einvoice.BatchSubmitView.as_view(), name='einvoice-batch'),
    path('einvoice/digigo/complete/', einvoice.DigigoCompleteView.as_view(), name='einvoice-digigo-complete'),
    path('einvoice/documents/sign/', einvoice.DocumentSignView.as_view(), name='einvoice-document-sign'),
    path('einvoice/documents/verify/', einvoice.DocumentVerifyAnyView.as_view(), name='einvoice-document-verify-any'),
    path('einvoice/invoices/<int:pk>/signed-pdf/', einvoice.SignedPdfView.as_view(), name='einvoice-signed-pdf'),
    path('einvoice/invoices/<int:pk>/', einvoice.InvoiceStatusView.as_view(), name='einvoice-status'),
    path('einvoice/invoices/<int:pk>/preview/', einvoice.InvoicePreviewView.as_view(), name='einvoice-preview'),
    path('einvoice/invoices/<int:pk>/submit/', einvoice.InvoiceSubmitView.as_view(), name='einvoice-submit'),
    path('einvoice/invoices/<int:pk>/refresh/', einvoice.InvoiceRefreshView.as_view(), name='einvoice-refresh'),
    path('einvoice/invoices/<int:pk>/documents/<int:doc_id>/', einvoice.DocumentDownloadView.as_view(),
         name='einvoice-document'),
    path('einvoice/invoices/<int:pk>/documents/<int:doc_id>/verify/', einvoice.DocumentVerifyView.as_view(),
         name='einvoice-document-verify'),
]
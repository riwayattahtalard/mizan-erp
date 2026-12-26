from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    ActivityViewSet, EmailTemplateViewSet, LeadFormViewSet,
    OpportunityTaskViewSet, OpportunityViewSet, PipelineStageViewSet, SalesTargetViewSet,
    SequenceViewSet, contact_summary, crm_reports, crm_stats, email_open_pixel,
    enroll_opportunity, lead_form_public, lead_form_submit, opportunity_enrollments,
    send_opportunity_email, unenroll_opportunity,
)

router = DefaultRouter()
router.register(r'opportunities', OpportunityViewSet, basename='opportunity')
router.register(r'tasks', OpportunityTaskViewSet, basename='crm-task')
router.register(r'activities', ActivityViewSet, basename='crm-activity')
router.register(r'targets', SalesTargetViewSet, basename='crm-target')
router.register(r'stages', PipelineStageViewSet, basename='crm-stage')
router.register(r'email-templates', EmailTemplateViewSet, basename='crm-email-template')
router.register(r'lead-forms', LeadFormViewSet, basename='crm-lead-form')
router.register(r'sequences', SequenceViewSet, basename='crm-sequence')

urlpatterns = [
    path('stats/', crm_stats, name='crm-stats'),
    path('reports/', crm_reports, name='crm-reports'),
    path('opportunities/<int:pk>/send-email/', send_opportunity_email, name='crm-send-email'),
    path('opportunities/<int:pk>/enroll/', enroll_opportunity, name='crm-enroll'),
    path('opportunities/<int:pk>/unenroll/', unenroll_opportunity, name='crm-unenroll'),
    path('opportunities/<int:pk>/enrollments/', opportunity_enrollments, name='crm-enrollments'),
    # Endpoints PUBLICS (sans authentification) : formulaire de capture + pixel.
    path('lead-form/<str:token>/', lead_form_public, name='crm-lead-form-public'),
    path('lead-form/<str:token>/submit/', lead_form_submit, name='crm-lead-form-submit'),
    path('email-open/<str:token>.png', email_open_pixel, name='crm-email-open'),
    path('contact-summary/<int:contact_id>/', contact_summary, name='crm-contact-summary'),
    path('', include(router.urls)),
]

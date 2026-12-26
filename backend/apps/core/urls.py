from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.core.documents import DocumentFolderViewSet, DocumentViewSet
from . import views

# GED centrale : montée sous /api/v1/documents/ (core est inclus sans préfixe).
ged = DefaultRouter()
ged.register(r'folders', DocumentFolderViewSet, basename='document-folder')
ged.register(r'', DocumentViewSet, basename='document')

urlpatterns = [
    path('currencies/', views.currencies_list, name='currencies-list'),
    path('dashboard/stats/', views.dashboard_stats, name='dashboard-stats'),
    path('dashboard/overview/', views.dashboard_overview, name='dashboard-overview'),
    path('dashboard/activities/', views.dashboard_activities, name='dashboard-activities'),
    # Fichiers uploadés servis derrière authentification (voir serve_protected_media).
    path('media/<path:path>', views.serve_protected_media, name='protected-media'),
    path('documents/', include(ged.urls)),
]

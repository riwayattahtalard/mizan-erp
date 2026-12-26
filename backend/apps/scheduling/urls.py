from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    AppointmentViewSet, PassageRequestViewSet, agents_list, scan, stats, agent_report, team_month_planning,
    optimize_route, geo_points, apply_route, client_planning_mail, client_planning_mail_send,
    scheduling_settings, copy_planning,
)

router = DefaultRouter()
router.register(r'appointments', AppointmentViewSet, basename='appointment')
router.register(r'passage-requests', PassageRequestViewSet, basename='passage-request')

urlpatterns = [
    path('agents/', agents_list, name='scheduling-agents'),
    path('scan/', scan, name='scheduling-scan'),
    path('stats/', stats, name='scheduling-stats'),
    path('agent-report/', agent_report, name='scheduling-agent-report'),
    path('team-month-planning/', team_month_planning, name='scheduling-team-month-planning'),
    path('copy-planning/', copy_planning, name='scheduling-copy-planning'),
    path('settings/', scheduling_settings, name='scheduling-settings'),
    path('client-planning-mail/', client_planning_mail, name='scheduling-client-planning-mail'),
    path('client-planning-mail/send/', client_planning_mail_send, name='scheduling-client-planning-mail-send'),
    path('optimize-route/', optimize_route, name='scheduling-optimize-route'),
    path('geo-points/', geo_points, name='scheduling-geo-points'),
    path('apply-route/', apply_route, name='scheduling-apply-route'),
    path('', include(router.urls)),
]

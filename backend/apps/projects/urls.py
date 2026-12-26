# backend/apps/projects/urls.py
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views
from .views import (
    ExpenseCategoryViewSet, ExpenseViewSet, LabourRateViewSet, ProjectTaskViewSet,
    ProjectViewSet, TimeEntryViewSet, portfolio, time_consistency,
)

router = DefaultRouter()
router.register(r'projects', ProjectViewSet, basename='project')
router.register(r'tasks', ProjectTaskViewSet, basename='project-task')
router.register(r'time-entries', TimeEntryViewSet, basename='time-entry')
router.register(r'labour-rates', LabourRateViewSet, basename='labour-rate')
router.register(r'expenses', ExpenseViewSet, basename='expense')
router.register(r'expense-categories', ExpenseCategoryViewSet, basename='expense-category')

urlpatterns = [
    path('client-profitability/', views.client_profitability,
         name='client-profitability'),
    path('portfolio/', portfolio, name='projects-portfolio'),
    path('time-consistency/', time_consistency, name='projects-time-consistency'),
    path('', include(router.urls)),
]

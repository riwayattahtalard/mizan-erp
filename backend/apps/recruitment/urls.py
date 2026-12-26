from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.recruitment import views

router = DefaultRouter()
router.register('postings', views.JobPostingViewSet, basename='job-posting')
router.register('applications', views.JobApplicationViewSet, basename='job-application')
router.register('onboarding-templates', views.OnboardingTemplateViewSet,
                basename='onboarding-template')
router.register('onboarding-tasks', views.OnboardingTaskViewSet,
                basename='onboarding-task')

urlpatterns = [path('', include(router.urls))]

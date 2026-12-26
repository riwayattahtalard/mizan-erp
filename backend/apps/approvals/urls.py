from rest_framework.routers import DefaultRouter

from apps.approvals.views import ApprovalPolicyViewSet, ApprovalRequestViewSet

router = DefaultRouter()
router.register('policies', ApprovalPolicyViewSet, basename='approval-policy')
router.register('requests', ApprovalRequestViewSet, basename='approval-request')

urlpatterns = router.urls

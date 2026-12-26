# backend/apps/hr/urls.py
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.hr import views

router = DefaultRouter()
router.register(r'schedules', views.WorkScheduleViewSet, basename='hr-schedule')
router.register(r'employees', views.EmployeeViewSet, basename='hr-employee')
router.register(r'punches', views.AttendancePunchViewSet, basename='hr-punch')
router.register(r'attendance', views.AttendanceDayViewSet, basename='hr-attendance')
router.register(r'holidays', views.PublicHolidayViewSet, basename='hr-holiday')
router.register(r'leave-types', views.LeaveTypeViewSet, basename='hr-leave-type')
router.register(r'leave-requests', views.LeaveRequestViewSet, basename='hr-leave-request')
router.register(r'leave-balances', views.LeaveBalanceViewSet, basename='hr-leave-balance')
router.register(r'employee-requests', views.EmployeeRequestViewSet,
                basename='hr-employee-request')
router.register(r'contributions', views.SocialContributionViewSet, basename='hr-contribution')
router.register(r'tax-brackets', views.IncomeTaxBracketViewSet, basename='hr-tax-bracket')
router.register(r'periods', views.PayrollPeriodViewSet, basename='hr-period')
router.register(r'payslips', views.PayslipViewSet, basename='hr-payslip')

urlpatterns = [
    path('', include(router.urls)),
    path('payroll-settings/', views.PayrollSettingsView.as_view(), name='hr-payroll-settings'),
    path('declarations/', views.SocialDeclarationView.as_view(), name='hr-declarations'),

    # Libre-service : l'employé n'accède qu'à ses propres données.
    path('me/', views.MyProfileView.as_view(), name='hr-me'),
    path('me/punch/', views.MyPunchView.as_view(), name='hr-me-punch'),
    path('me/leave/', views.MyLeaveView.as_view(), name='hr-me-leave'),
    path('me/leave-types/', views.MyLeaveTypesView.as_view(), name='hr-me-leave-types'),
    path('me/leave/preview/', views.MyLeavePreviewView.as_view(), name='hr-me-leave-preview'),
    path('me/leave/<int:leave_id>/cancel/', views.MyLeaveCancelView.as_view(),
         name='hr-me-leave-cancel'),
    path('me/attendance/', views.MyAttendanceView.as_view(), name='hr-me-attendance'),
    path('me/payslips/<int:payslip_id>/pdf/', views.MyPayslipPdfView.as_view(),
         name='hr-me-payslip-pdf'),
    path('me/documents/', views.MyDocumentsView.as_view(), name='hr-me-documents'),
    path('me/requests/', views.MyRequestsView.as_view(), name='hr-me-requests'),
    path('me/contact-details/', views.MyContactDetailsView.as_view(),
         name='hr-me-contact-details'),
]

# backend/apps/contracts/views.py
from django.utils import timezone
from rest_framework import viewsets, status, filters
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from .models import Contract
from .serializers import ContractSerializer
from apps.core.permissions import BASE_PERMISSIONS, CanManageContracts
from apps.core.mixins import CompanyFilterMixin, UserAssignmentMixin
from apps.core.filters import ContractFilter
from apps.core.utils import ActivityLogger
from apps.core.tenant import get_request_company_id


class ContractViewSet(CompanyFilterMixin, UserAssignmentMixin, viewsets.ModelViewSet):
    queryset = Contract.objects.all()
    serializer_class = ContractSerializer
    permission_classes = BASE_PERMISSIONS + [CanManageContracts]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_class = ContractFilter
    search_fields = ['contract_number', 'title', 'description']
    ordering_fields = ['contract_number', 'start_date', 'end_date', 'total_value']
    ordering = ['-created_at']
    
    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related(
            'contact', 'currency', 'assigned_user'
        ).prefetch_related('lines__article', 'lines__site')
    
    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        contract = serializer.save(
            company_id=company_id,
            created_by=self.request.user
        )
        
        # Log activity
        ActivityLogger.log_contract_created(
            user=self.request.user,
            company=contract.company,
            contract=contract,
            request=self.request
        )

    def perform_destroy(self, instance):
        company = instance.company
        number = instance.contract_number
        super().perform_destroy(instance)
        ActivityLogger.log_contract_deleted(
            user=self.request.user, company=company, number=number, request=self.request,
        )

    @action(detail=True, methods=['get'], url_path='payment-schedule')
    def payment_schedule(self, request, pk=None):
        """Get payment schedule for this contract"""
        contract = self.get_object()
        schedule = contract.get_payment_schedule()
        return Response({'schedule': schedule})
    
    @action(detail=True, methods=['post'], url_path='activate')
    def activate(self, request, pk=None):
        """Activate a contract"""
        contract = self.get_object()
        
        if contract.status != 'draft':
            return Response(
                {'error': 'Only draft contracts can be activated'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        contract.status = 'active'
        contract.approved_by = request.user
        contract.approved_at = timezone.now()
        contract.save()
        
        # Log activity
        ActivityLogger.log_activity(
            user=request.user,
            company=contract.company,
            activity_type='contract_updated',
            description=f'Activated contract: {contract.contract_number}',
            related_object=contract,
            request=request
        )
        
        return Response({
            'message': 'Contract activated successfully',
            'contract': ContractSerializer(contract).data
        })

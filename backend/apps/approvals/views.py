"""API des circuits de validation.

Deux surfaces distinctes, parce que ce sont deux métiers différents :
la **configuration** des circuits, réservée à l'administration de la société, et
la **file de travail** personnelle, ouverte à quiconque a quelque chose à
trancher. Les mélanger obligerait à donner des droits d'administration à tout
approbateur.
"""
from django.db.models import Q
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.approvals import engine, registry
from apps.approvals.models import ApprovalPolicy, ApprovalRequest
from apps.approvals.serializers import (
    ApprovalPolicySerializer, ApprovalRequestSerializer,
)
from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, IsCompanyAdmin
from apps.core.tenant import get_request_company_id


def _is_company_admin(request):
    from apps.users.models import UserCompanyRole

    if request.user.is_superuser:
        return True
    company_id = get_request_company_id(request)
    if not company_id:
        return False
    return UserCompanyRole.objects.filter(
        user=request.user, company_id=company_id, is_active=True,
        role__in=['super_admin', 'company_admin'],
    ).exists()


class ApprovalPolicyViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Circuits de validation de la société (configuration)."""

    serializer_class = ApprovalPolicySerializer
    permission_classes = BASE_PERMISSIONS + [IsCompanyAdmin]
    required_features = ['platform.approvals']
    queryset = ApprovalPolicy.objects.prefetch_related('steps__approver_user')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['document_type', 'is_active']
    ordering = ['document_type', '-priority']

    @action(detail=False, methods=['get'])
    def document_types(self, request):
        """Types de documents validables, tels que déclarés par les applications.

        C'est cette liste que propose l'éditeur de circuit : elle suit les
        applications réellement installées, sans liste figée à maintenir.
        """
        return Response([
            {
                'key': d.key,
                'label': d.label,
                # Une politique à seuil n'a de sens que sur un document chiffré.
                'has_amount': d.amount is not None,
            }
            for d in registry.all_types()
        ])


class ApprovalRequestViewSet(CompanyFilterMixin, viewsets.ReadOnlyModelViewSet):
    """Demandes de validation : consultation et prise de décision.

    Aucune création par l'API : une demande naît d'un acte métier (soumettre un
    bon de commande, déposer un congé), jamais d'un formulaire. Ouvrir la
    création reviendrait à permettre des demandes sans document.
    """

    serializer_class = ApprovalRequestSerializer
    permission_classes = BASE_PERMISSIONS
    queryset = (
        ApprovalRequest.objects
        .select_related('policy', 'requested_by', 'content_type')
        .prefetch_related('policy__steps', 'decisions__approver')
    )
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['document_type', 'state']
    ordering = ['-created_at']

    def get_queryset(self):
        # Le cloisonnement par société vient du mixin ; ce qui suit ne fait
        # que restreindre davantage, à l'intérieur de la société.
        qs = super().get_queryset()
        if _is_company_admin(self.request):
            return qs

        # Un approbateur ne voit que ce qui le concerne : ses propres demandes,
        # celles qu'il doit trancher, et celles sur lesquelles il s'est déjà
        # prononcé — sans quoi la file de validation exposerait à chacun tous
        # les achats et tous les congés de la société.
        a_trancher = [
            a.id for a in qs.filter(state='pending')
            if engine.can_decide(a, self.request.user)
        ]
        return qs.filter(
            Q(requested_by=self.request.user)
            | Q(id__in=a_trancher)
            | Q(decisions__approver=self.request.user)
        ).distinct()

    @action(detail=False, methods=['get'])
    def pending(self, request):
        """Ma file de validation : ce que j'ai à trancher, maintenant."""
        company_id = get_request_company_id(request)
        if not company_id:
            return Response([])
        demandes = engine.pending_for(request.user, company_id)
        return Response(
            self.get_serializer(demandes, many=True).data)

    def _decide(self, request, decision):
        approval = self.get_object()
        try:
            engine.decide(
                approval, request.user, decision,
                comment=request.data.get('comment', ''))
        except engine.ApprovalError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        approval.refresh_from_db()
        return Response(self.get_serializer(approval).data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._decide(request, 'approved')

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._decide(request, 'rejected')

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """Retire la demande du circuit sans la trancher.

        Réservé au demandeur et à l'administration : c'est la porte de sortie
        d'un circuit bloqué, et c'est pourquoi elle laisse une trace visible
        plutôt que de permettre à un administrateur d'approuver à la place des
        approbateurs.
        """
        approval = self.get_object()
        if not (_is_company_admin(request)
                or approval.requested_by_id == request.user.id):
            return Response(
                {'error': "Seuls le demandeur et l'administration peuvent annuler."},
                status=status.HTTP_403_FORBIDDEN)
        try:
            engine.cancel(approval, request.user,
                          comment=request.data.get('comment', ''))
        except engine.ApprovalError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        approval.refresh_from_db()
        return Response(self.get_serializer(approval).data)

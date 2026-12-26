"""API de l'assistance."""
from django.db.models import Avg, Count, F, Q
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.tenant import get_request_company_id
from apps.helpdesk import services
from apps.helpdesk.models import Ticket, SlaPolicy
from apps.helpdesk.serializers import SlaPolicySerializer, TicketSerializer


class SlaPolicyViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = SlaPolicySerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['helpdesk.core']
    queryset = SlaPolicy.objects.all()
    pagination_class = None

    def list(self, request, *args, **kwargs):
        """Crée les délais de référence au premier affichage.

        Un tableau vide laisserait croire qu'aucun engagement ne s'applique,
        alors que le moteur retombe sur des valeurs par défaut. Mieux vaut les
        montrer, modifiables.
        """
        company_id = get_request_company_id(request)
        if company_id and not self.get_queryset().exists():
            from apps.companies.models import Company

            societe = Company.objects.filter(pk=company_id).first()
            if societe is not None:
                services.seed_sla_defaults(societe)
        return super().list(request, *args, **kwargs)


class TicketViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = TicketSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['helpdesk.core']
    queryset = Ticket.objects.select_related(
        'contact', 'site', 'assigned_to', 'contract', 'appointment')
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'priority', 'contact', 'site', 'assigned_to',
                        'contract', 'is_billable', 'source']
    search_fields = ['number', 'subject', 'description', 'contact__name']
    ordering = ['-created_at']

    def get_queryset(self):
        qs = super().get_queryset()

        vue = self.request.query_params.get('view')
        if vue == 'open':
            qs = qs.exclude(status__in=Ticket.ETATS_FERMES)
        elif vue == 'mine':
            qs = qs.filter(assigned_to=self.request.user).exclude(
                status__in=Ticket.ETATS_FERMES)
        elif vue == 'unassigned':
            qs = qs.filter(assigned_to__isnull=True).exclude(
                status__in=Ticket.ETATS_FERMES)
        elif vue == 'breached':
            # Hors délai : soit la résolution a débordé, soit la réponse n'est
            # toujours pas venue. On compare en base plutôt qu'en Python pour
            # que le filtre reste utilisable sur plusieurs milliers de tickets.
            maintenant = timezone.now()
            qs = qs.filter(
                Q(resolved_at__isnull=True, resolution_due_at__lt=maintenant)
                | Q(resolved_at__gt=F('resolution_due_at'))
                | Q(first_response_at__isnull=True, response_due_at__lt=maintenant)
                | Q(first_response_at__gt=F('response_due_at'))
            )
        return qs

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id, created_by=self.request.user)

    def perform_update(self, serializer):
        """La priorité passe par le service, qui recalcule les échéances."""
        ancienne = self.get_object().priority
        ticket = serializer.save()
        nouvelle = serializer.validated_data.get('priority')
        if nouvelle and nouvelle != ancienne:
            services.change_priority(ticket, nouvelle, user=self.request.user)

    # ---- Transitions ----------------------------------------------------

    def _transition(self, fonction, request, **kwargs):
        ticket = self.get_object()
        try:
            fonction(ticket, user=request.user, **kwargs)
        except services.TicketError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        ticket.refresh_from_db()
        return Response(self.get_serializer(ticket).data)

    @action(detail=True, methods=['post'])
    def respond(self, request, pk=None):
        return self._transition(services.mark_responded, request)

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        return self._transition(
            services.resolve, request, resolution=request.data.get('resolution', ''))

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        return self._transition(services.close, request)

    @action(detail=True, methods=['post'])
    def reopen(self, request, pk=None):
        return self._transition(services.reopen, request)

    @action(detail=True, methods=['post'])
    def dispatch_visit(self, request, pk=None):
        """Crée l'intervention qui répond au ticket."""
        ticket = self.get_object()
        agent_id = request.data.get('agent')
        try:
            intervention = services.dispatch(
                ticket,
                date=request.data.get('date'),
                start_time=request.data.get('start_time'),
                end_time=request.data.get('end_time'),
                agent_id=agent_id,
                user=request.user)
        except services.TicketError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:   # noqa: BLE001 — données de planning invalides
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        ticket.refresh_from_db()
        return Response({
            'ticket': self.get_serializer(ticket).data,
            'appointment_id': intervention.pk,
        })

    # ---- Pilotage --------------------------------------------------------

    @action(detail=False, methods=['get'])
    def stats(self, request):
        """Ce qui se pilote : la charge, le retard, et le coût par client."""
        qs = self.filter_queryset(super().get_queryset())
        maintenant = timezone.now()
        ouverts = qs.exclude(status__in=Ticket.ETATS_FERMES)

        en_retard = ouverts.filter(
            Q(resolution_due_at__lt=maintenant)
            | Q(first_response_at__isnull=True, response_due_at__lt=maintenant)
        ).count()

        # Délai moyen de résolution, en heures, sur les tickets clos.
        resolus = qs.filter(resolved_at__isnull=False)
        moyenne = resolus.annotate(
            duree=F('resolved_at') - F('created_at')).aggregate(m=Avg('duree'))['m']

        return Response({
            'open': ouverts.count(),
            'unassigned': ouverts.filter(assigned_to__isnull=True).count(),
            'breached': en_retard,
            'resolved_total': resolus.count(),
            'avg_resolution_hours': round(moyenne.total_seconds() / 3600, 1) if moyenne else None,
            'by_priority': list(
                ouverts.values('priority').annotate(n=Count('id')).order_by()),
        })

    @action(detail=False, methods=['get'])
    def by_contract(self, request):
        """Charge de support par contrat — le chiffre qui manquait à la renégociation."""
        qs = self.filter_queryset(super().get_queryset()).filter(contract__isnull=False)
        lignes = (qs.values('contract', 'contract__contract_number', 'contract__title')
                  .annotate(
                      total=Count('id'),
                      billable=Count('id', filter=Q(is_billable=True)),
                      dispatched=Count('id', filter=Q(appointment__isnull=False)))
                  .order_by('-total'))
        return Response(list(lignes))

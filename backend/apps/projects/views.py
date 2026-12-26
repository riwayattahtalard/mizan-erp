# backend/apps/projects/views.py
"""
API du module Projets : projets, tâches, temps passé, taux, rentabilité.

Chaque section déclare la fonctionnalité qu'elle exige (``required_features``) :
c'est l'abonnement qui ouvre le module, pas une condition dispersée dans le
code. Voir apps/companies/features.py et OFFRE_ET_ABONNEMENTS.md.
"""
from datetime import date, timedelta

from django.core.exceptions import PermissionDenied
from django.db.models import Count, Sum
from django.utils.timezone import now
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.companies.features import company_has_feature
from apps.core.mixins import CompanyFilterMixin, PeriodLockedDeleteMixin
from apps.core.permissions import BASE_PERMISSIONS, HasFeature, module_access
from apps.core.tenant import get_request_company_id

from .expense_workflow import ExpenseWorkflowError, can_review, reimburse, review, submit
from .models import (
    Expense, ExpenseCategory, LabourRate, Project, ProjectTask, TimeEntry,
    ensure_expense_categories,
)
from .receipts import analyse
from .serializers import (
    ExpenseCategorySerializer, ExpenseSerializer, LabourRateSerializer,
    ProjectDetailSerializer, ProjectSerializer, ProjectTaskSerializer, TimeEntrySerializer,
)
from .services import portfolio_summary, project_financials

# Déclarées explicitement plutôt que laissées aux permissions par défaut : le
# module vit et meurt avec l'abonnement, et les réglages de test remplacent les
# valeurs par défaut du projet. Un gate qu'aucun test ne peut vérifier n'est pas
# un gate.


class ProjectViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Chantiers et missions. Filtres : ``?status=``, ``?client=``, ``?billing_mode=``."""

    queryset = (Project.objects
                .select_related('client', 'site', 'manager')
                .prefetch_related('tasks'))
    serializer_class = ProjectSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['projects.core']
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = {'status': ['exact', 'in'], 'client': ['exact'],
                        'billing_mode': ['exact'], 'manager': ['exact'], 'site': ['exact']}
    search_fields = ['code', 'name', 'description', 'client__name']
    ordering_fields = ['start_date', 'end_date', 'name', 'code', 'created_at']

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return ProjectDetailSerializer
        return ProjectSerializer

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id, created_by=self.request.user)

    @action(detail=True, methods=['get'], url_path='financials')
    def financials(self, request, pk=None):
        """Rentabilité détaillée d'un projet.

        Exposée à part de la fiche pour rester rafraîchissable seule : c'est le
        bloc qui bouge à chaque heure saisie.
        """
        return Response(project_financials(self.get_object()))

    @action(detail=True, methods=['post'], url_path='close')
    def close(self, request, pk=None):
        """Clôture le projet. Refusée s'il reste du temps facturable non facturé.

        On préfère une clôture qui résiste à une marge fausse découverte trois
        mois plus tard.
        """
        project = self.get_object()
        financials = project_financials(project)
        pending = financials['pending_billing']
        force = bool(request.data.get('force'))

        if pending['basis'] == 'unbilled_time' and pending['amount'] > 0 and not force:
            return Response({
                'error': 'unbilled_time',
                'detail': (f"{pending['hours']} h facturables n'ont pas été facturées "
                           f"({pending['amount']} DT). Facturez-les ou forcez la clôture."),
                'pending_billing': pending,
            }, status=status.HTTP_400_BAD_REQUEST)

        project.status = 'done'
        project.closed_at = date.today()
        project.save(update_fields=['status', 'closed_at', 'updated_at'])
        return Response(ProjectDetailSerializer(project, context={'request': request}).data)

    @action(detail=True, methods=['get'], url_path='timesheet')
    def timesheet(self, request, pk=None):
        """Temps passé sur le projet, ventilé par personne."""
        project = self.get_object()
        rows = (project.time_entries
                .values('user', 'user__first_name', 'user__last_name')
                .annotate(minutes=Sum('minutes'))
                .order_by('-minutes'))
        return Response([{
            'user': row['user'],
            'name': f"{row['user__first_name']} {row['user__last_name']}".strip(),
            'hours': round((row['minutes'] or 0) / 60, 2),
        } for row in rows])


class ProjectTaskViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Tâches et jalons. Filtres : ``?project=``, ``?status=``, ``?assignee=``."""

    queryset = (ProjectTask.objects
                .select_related('assignee', 'project')
                .prefetch_related('time_entries'))
    serializer_class = ProjectTaskSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['projects.tasks']
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['project', 'status', 'assignee', 'kind']
    search_fields = ['name', 'description']
    ordering_fields = ['due_date', 'position', 'created_at']

    def perform_update(self, serializer):
        """Horodate le passage à « terminée », et l'annule si on rouvre la tâche."""
        previous = serializer.instance.status
        task = serializer.save()
        if task.status == 'done' and previous != 'done':
            task.done_at = now()
            task.save(update_fields=['done_at', 'updated_at'])
        elif task.status != 'done' and task.done_at:
            task.done_at = None
            task.save(update_fields=['done_at', 'updated_at'])


class TimeEntryViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """
    Temps passé. Filtres : ``?project=``, ``?user=``, ``?date_from=``, ``?date_to=``.

    Le chronomètre vit ici : ``POST start/``, ``POST {id}/stop/`` et
    ``GET running/`` — un seul compteur à la fois par personne, garanti en base.
    """

    queryset = TimeEntry.objects.select_related('project', 'task', 'user')
    serializer_class = TimeEntrySerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['projects.time']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['project', 'task', 'user', 'is_billable', 'source', 'date']
    ordering_fields = ['date', 'created_at', 'minutes']

    def get_queryset(self):
        queryset = super().get_queryset()
        params = self.request.query_params
        if params.get('date_from'):
            queryset = queryset.filter(date__gte=params['date_from'])
        if params.get('date_to'):
            queryset = queryset.filter(date__lte=params['date_to'])
        if params.get('unbilled') == 'true':
            queryset = queryset.filter(is_billable=True, invoice__isnull=True)
        return queryset

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        # Sans utilisateur explicite, on saisit pour soi : le cas de loin le
        # plus fréquent, et le seul que l'agent terrain puisse faire.
        serializer.save(
            company_id=company_id,
            user=serializer.validated_data.get('user') or self.request.user,
        )

    def perform_destroy(self, instance):
        if instance.invoice_id:
            from rest_framework.exceptions import ValidationError
            raise ValidationError("Ce temps est facturé : il ne peut plus être supprimé.")
        instance.delete()

    @action(detail=False, methods=['get'], url_path='running')
    def running(self, request):
        """Chronomètre en cours de l'utilisateur, s'il y en a un."""
        entry = self.get_queryset().filter(
            user=request.user, started_at__isnull=False, stopped_at__isnull=True,
        ).first()
        if not entry:
            return Response(None)
        data = self.get_serializer(entry).data
        data['elapsed_minutes'] = int((now() - entry.started_at).total_seconds() // 60)
        return Response(data)

    @action(detail=False, methods=['post'], url_path='start')
    def start(self, request):
        """Démarre un chronomètre. Un compteur déjà lancé est arrêté d'abord.

        Basculer d'une tâche à l'autre est le geste normal sur le terrain ; le
        refuser obligerait à deux clics pour ce qui en mérite un.
        """
        company_id = get_request_company_id(request, raise_exception=True)
        project_id = request.data.get('project')
        if not project_id:
            return Response({'error': "Projet requis."}, status=status.HTTP_400_BAD_REQUEST)

        project = Project.objects.filter(company_id=company_id, id=project_id).first()
        if not project:
            return Response({'error': "Projet inconnu."}, status=status.HTTP_404_NOT_FOUND)

        previous = TimeEntry.objects.filter(
            user=request.user, started_at__isnull=False, stopped_at__isnull=True,
        ).first()
        stopped = self._stop(previous) if previous else None

        entry = TimeEntry.objects.create(
            company_id=company_id, project=project,
            task_id=request.data.get('task') or None,
            user=request.user, date=date.today(), minutes=0,
            note=request.data.get('note', ''), source='timer', started_at=now(),
        )
        return Response({
            'started': self.get_serializer(entry).data,
            'stopped': self.get_serializer(stopped).data if stopped else None,
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='stop')
    def stop(self, request, pk=None):
        """Arrête le chronomètre et convertit le temps écoulé en minutes."""
        entry = self.get_object()
        if not entry.is_running:
            return Response({'error': "Ce chronomètre n'est pas en cours."},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(self._stop(entry)).data)

    @staticmethod
    def _stop(entry):
        entry.stopped_at = now()
        elapsed = int((entry.stopped_at - entry.started_at).total_seconds() // 60)
        # Une minute minimum : un compteur lancé puis arrêté aussitôt reste une
        # trace de travail, et une ligne à zéro n'aide personne à comprendre.
        entry.minutes = max(1, elapsed)
        entry.save(update_fields=['stopped_at', 'minutes', 'updated_at'])
        return entry


class LabourRateViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """
    Grille des taux horaires (coût interne et prix de vente), historisée.

    Rattachée à la rentabilité et non au module Temps : c'est une donnée de
    marge, réservée aux profils qui voient les chiffres.
    """

    queryset = LabourRate.objects.select_related('user')
    serializer_class = LabourRateSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['projects.profitability']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['user']
    ordering_fields = ['effective_from']


class ExpenseCategoryViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Catégories de frais de la société, créées au premier accès."""

    queryset = ExpenseCategory.objects.all()
    serializer_class = ExpenseCategorySerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['projects.expenses']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['is_active']

    def list(self, request, *args, **kwargs):
        ensure_expense_categories(get_request_company_id(request, raise_exception=True))
        return super().list(request, *args, **kwargs)


class ExpenseViewSet(PeriodLockedDeleteMixin, CompanyFilterMixin, viewsets.ModelViewSet):
    """
    Notes de frais. Filtres : ``?status=``, ``?project=``, ``?user=``, ``?mine=true``.

    Le circuit de validation passe par les actions ``submit``, ``review`` et
    ``reimburse`` — jamais par un PATCH sur ``status``.
    """

    queryset = Expense.objects.select_related(
        'category', 'project', 'user', 'reviewed_by', 'company',
    )
    serializer_class = ExpenseSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['projects.expenses']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['status', 'project', 'user', 'category', 'is_billable']
    ordering_fields = ['date', 'amount_ttc', 'created_at']

    def get_queryset(self):
        queryset = super().get_queryset()
        params = self.request.query_params
        if params.get('mine') == 'true':
            queryset = queryset.filter(user=self.request.user)
        if params.get('date_from'):
            queryset = queryset.filter(date__gte=params['date_from'])
        if params.get('date_to'):
            queryset = queryset.filter(date__lte=params['date_to'])

        # Sans droit de validation, on ne voit que ses propres notes : le
        # montant des frais d'un collègue ne regarde personne d'autre.
        if not can_review(self.request.user, get_request_company_id(self.request)):
            queryset = queryset.filter(user=self.request.user)
        return queryset

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        category = serializer.validated_data.get('category')
        serializer.save(
            company_id=company_id,
            user=serializer.validated_data.get('user') or self.request.user,
            is_billable=serializer.validated_data.get(
                'is_billable', category.is_billable_default if category else True),
        )

    def perform_destroy(self, instance):
        if not instance.is_editable:
            raise DRFValidationError("Cette note est validée : elle ne peut plus être supprimée.")
        instance.delete()

    @action(detail=True, methods=['post'], url_path='submit')
    def submit_expense(self, request, pk=None):
        """Envoie la note à validation."""
        expense = self.get_object()
        try:
            submit(expense)
        except ExpenseWorkflowError as exc:
            return Response({'error': exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(expense).data)

    @action(detail=True, methods=['post'], url_path='review')
    def review_expense(self, request, pk=None):
        """Valide (``approved: true``) ou refuse (avec ``note``) une note soumise."""
        expense = self.get_object()
        try:
            review(
                expense, request.user,
                approved=bool(request.data.get('approved')),
                note=request.data.get('note', ''),
            )
        except PermissionDenied as exc:
            return Response({'error': str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ExpenseWorkflowError as exc:
            return Response({'error': exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(expense).data)

    @action(detail=False, methods=['post'], url_path='reimburse')
    def reimburse_expenses(self, request):
        """Marque un lot de notes validées comme remboursées."""
        company_id = get_request_company_id(request, raise_exception=True)
        if not can_review(request.user, company_id):
            return Response({'error': "Droit insuffisant."}, status=status.HTTP_403_FORBIDDEN)

        ids = request.data.get('ids') or []
        expenses = list(Expense.objects.filter(company_id=company_id, pk__in=ids))
        try:
            count = reimburse(expenses, reference=request.data.get('reference', ''))
        except ExpenseWorkflowError as exc:
            return Response({'error': exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'reimbursed': count})

    @action(detail=False, methods=['post'], url_path='analyse-receipt',
            parser_classes=[MultiPartParser, FormParser])
    def analyse_receipt(self, request):
        """
        Lit un justificatif et propose montant, date, commerçant et catégorie.

        Ne crée rien : la réponse est une proposition que le formulaire
        pré-remplit et que l'utilisateur valide. Le recours au modèle de langue
        n'a lieu que si la société a souscrit ``ai.categorization`` et que le
        lexique n'a pas tranché.
        """
        company_id = get_request_company_id(request, raise_exception=True)
        uploaded = request.FILES.get('receipt')
        if not uploaded:
            return Response({'error': "Justificatif manquant."},
                            status=status.HTTP_400_BAD_REQUEST)

        categories = ensure_expense_categories(company_id).filter(is_active=True)
        result = analyse(
            uploaded.read(), uploaded.name, categories,
            use_ai=company_has_feature(company_id, 'ai.categorization'),
        )
        return Response(result)

    @action(detail=False, methods=['get'], url_path='summary')
    def summary(self, request):
        """Compteurs pour la file de validation et le suivi des remboursements."""
        queryset = self.get_queryset()
        rows = queryset.values('status').annotate(count=Count('id'), total=Sum('amount_ttc'))
        by_status = {
            row['status']: {'count': row['count'], 'total': row['total'] or 0}
            for row in rows
        }
        return Response({
            'by_status': by_status,
            'can_review': can_review(request.user, get_request_company_id(request)),
        })


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS + [HasFeature('projects.profitability')])
def portfolio(request):
    """
    Rentabilité du portefeuille de projets, classée du plus fragile au plus sain.

    ``?status=`` restreint le périmètre (défaut : projets ouverts).
    ``?days=`` limite aux projets actifs sur la période.
    """
    company_id = get_request_company_id(request, raise_exception=True)
    statuses = request.query_params.getlist('status') or ['active', 'on_hold']
    queryset = Project.objects.filter(
        company_id=company_id, status__in=statuses,
    ).select_related('client')

    days = request.query_params.get('days')
    if days and days.isdigit():
        since = date.today() - timedelta(days=int(days))
        queryset = queryset.filter(time_entries__date__gte=since).distinct()

    return Response(portfolio_summary(company_id, queryset))


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def time_consistency(request):
    """
    Journées où le temps imputé à un projet dépasse le temps réellement pointé.

    Trois mesures du temps cohabitent dans l'application — pointage (payé),
    imputation (affecté), passage (présence client) — et c'est voulu. Ce
    rapprochement est le contrôle qui manquait : il ne bloque rien, il montre
    les journées qui ne peuvent pas être vraies en même temps, avant que la
    facture ne parte.

    Paramètres : ``?from=YYYY-MM-DD&to=YYYY-MM-DD&employee=<id>``.
    Par défaut, le mois glissant.
    """
    from apps.projects import time_consistency as coherence

    company_id = get_request_company_id(request, raise_exception=True)
    aujourdhui = date.today()
    defaut_debut, defaut_fin = coherence.fenetre_par_defaut(aujourdhui)

    debut = _parse_date_param(request.query_params.get('from'), defaut_debut)
    fin = _parse_date_param(request.query_params.get('to'), defaut_fin)
    employee = request.query_params.get('employee')

    return Response(coherence.resume_ecarts(
        company_id, debut, fin,
        employee_id=int(employee) if employee and employee.isdigit() else None,
    ))


def _parse_date_param(valeur, defaut):
    if not valeur:
        return defaut
    try:
        return date.fromisoformat(valeur)
    except ValueError:
        return defaut


# Lu aussi depuis l'espace cabinet (section Comptabilité) : la rentabilité
# d'un dossier client est la première question de l'expert-comptable.
@module_access('projects', 'accounting')
@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def client_profitability(request):
    """Rentabilité par client : honoraires facturés contre coût du temps passé.

    Répond à « ce client me rapporte-t-il quelque chose », question d'une
    activité récurrente — cabinet, maintenance sous contrat, agence au forfait.
    La rentabilité par projet, elle, répond à « ce chantier a-t-il été
    rentable » : ce n'est pas la même unité, et additionner les projets ne
    donne pas la réponse.
    """
    from datetime import date as date_cls

    from apps.projects import services

    company_id = get_request_company_id(request, raise_exception=True)

    def _borne(nom):
        brut = request.query_params.get(nom)
        if not brut:
            return None
        try:
            return date_cls.fromisoformat(brut)
        except ValueError:
            return None

    contacts = request.query_params.get('contacts')
    ids = [int(c) for c in contacts.split(',') if c.strip().isdigit()] if contacts else None

    return Response(services.client_profitability(
        company_id, date_from=_borne('date_from'), date_to=_borne('date_to'),
        contact_ids=ids))

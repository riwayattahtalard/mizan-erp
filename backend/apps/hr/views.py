# backend/apps/hr/views.py
"""API du module RH : personnel, pointage, congés, paie.

Deux gardes s'appliquent partout : ``HasModuleAccess`` (l'utilisateur a-t-il la
section RH ?) et ``HasFeatureAccess`` (la société a-t-elle souscrit ?). Le
premier relève des droits internes du client, le second de son abonnement.

Les endpoints ``/me/…`` sont le libre-service : un employé y pointe, demande un
congé et consulte ses bulletins **sans jamais voir ceux des autres**. Ils
résolvent l'employé depuis le compte connecté, jamais depuis un identifiant
fourni par le client.
"""
from datetime import date, datetime, timedelta

from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.mixins import CompanyFilterMixin
from apps.approvals import engine as approvals_engine
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.tenant import get_request_company_id
from apps.core.utils import parse_iso_date as _parse_date
from apps.hr import leave as leave_service
from apps.hr import notifications as hr_notifications
from apps.hr import payroll as payroll_service
from apps.hr.attendance import rebuild_day, rebuild_range
from apps.hr.models import (
    AttendanceDay, AttendancePunch, Employee, IncomeTaxBracket, LeaveBalance,
    LeaveRequest, LeaveType, PayrollPeriod, PayrollSettings, Payslip,
    PublicHoliday, SocialContribution, WorkSchedule,
)
from apps.hr.serializers import (
    EmployeeRequestSerializer,
    AttendanceDaySerializer, AttendancePunchSerializer, EmployeeSerializer,
    IncomeTaxBracketSerializer, LeaveBalanceSerializer, LeaveRequestSerializer,
    LeaveTypeSerializer, PayrollPeriodSerializer, PayrollSettingsSerializer,
    PayslipSerializer, PublicHolidaySerializer, SocialContributionSerializer,
    WorkScheduleSerializer,
)



def _as_bool(value):
    """Booléen d'une requête, quel que soit son encodage.

    ``bool()`` seul ne suffit pas : en multipart — le format imposé dès qu'un
    justificatif est joint — les valeurs arrivent en texte, et ``bool('false')``
    vaut ``True``. Une demande de congé partait alors en demi-journée sans que
    personne l'ait demandé.
    """
    if isinstance(value, str):
        return value.strip().lower() in ('true', '1', 'on', 'yes')
    return bool(value)


class WorkScheduleViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = WorkScheduleSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.employees']
    queryset = WorkSchedule.objects.all()
    search_fields = ['name']


class EmployeeViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = EmployeeSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.employees']
    queryset = Employee.objects.select_related('work_schedule', 'user')
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['is_active', 'contract_type', 'work_schedule']
    search_fields = ['matricule', 'first_name', 'last_name', 'cin', 'cnss_number', 'job_title']
    ordering_fields = ['last_name', 'matricule', 'hire_date', 'base_salary']

    @action(detail=True, methods=['get'])
    def balances(self, request, pk=None):
        """Soldes de congé de l'employé pour une année."""
        employee = self.get_object()
        annee = int(request.query_params.get('year', date.today().year))

        soldes = []
        for lt in LeaveType.objects.filter(company_id=employee.company_id, is_active=True):
            if lt.monthly_accrual_days > 0 or lt.annual_quota_days > 0:
                soldes.append(leave_service.accrue(employee, lt, annee))
            else:
                soldes.append(leave_service.get_balance(employee, lt, annee))
        return Response(LeaveBalanceSerializer(soldes, many=True).data)

    @action(detail=True, methods=['post'])
    def grant_access(self, request, pk=None):
        """Ouvre un accès applicatif à un employé.

        Rattache un compte existant (même email) ou en crée un. Le rôle par
        défaut n'ouvre AUCUN module du back-office : le salarié accède à son
        espace personnel — pointage, congés, bulletins — et à rien d'autre.
        Le libre-service ``/hr/me/`` ne dépend pas des modules, uniquement de
        l'appartenance à la société.
        """
        from django.contrib.auth import get_user_model

        from apps.users.models import UserCompanyRole

        User = get_user_model()
        employee = self.get_object()

        if employee.user_id:
            return Response({'error': "Cet employé a déjà un compte."},
                            status=status.HTTP_400_BAD_REQUEST)

        email = (request.data.get('email') or employee.email or '').strip().lower()
        if not email:
            return Response({'error': "Une adresse email est requise pour créer le compte."},
                            status=status.HTTP_400_BAD_REQUEST)

        role = request.data.get('role', 'user')
        # « agent » voit le planning et les passages ; « user » n'a que son
        # espace personnel. Tout autre rôle serait une élévation de privilège
        # déguisée en création de fiche employé.
        if role not in ('user', 'agent'):
            return Response({'error': "Rôle non autorisé depuis la fiche employé."},
                            status=status.HTTP_400_BAD_REQUEST)

        compte = User.objects.filter(email__iexact=email).first()
        cree = False
        if not compte:
            compte = User.objects.create_user(
                username=email, email=email,
                first_name=employee.first_name, last_name=employee.last_name,
                is_active=True,
            )
            # Sans mot de passe utilisable : l'employé passe par « mot de passe
            # oublié ». On ne fabrique pas un secret qu'il faudrait transmettre.
            compte.set_unusable_password()
            compte.save(update_fields=['password'])
            cree = True
        elif Employee.objects.filter(user=compte).exclude(pk=employee.pk).exists():
            return Response({'error': "Ce compte est déjà rattaché à un autre employé."},
                            status=status.HTTP_400_BAD_REQUEST)

        UserCompanyRole.objects.update_or_create(
            user=compte, company_id=employee.company_id,
            defaults={
                'role': role, 'is_active': True,
                # Aucun module : l'espace personnel suffit. Un responsable
                # élargira depuis la gestion des utilisateurs si nécessaire.
                'allowed_modules': ['planning', 'passages', 'scan'] if role == 'agent' else [],
            },
        )
        employee.user = compte
        employee.save(update_fields=['user', 'updated_at'])

        return Response({
            'employee': self.get_serializer(employee).data,
            'account_created': cree,
            'email': email,
            'message': ("Compte créé. L'employé doit définir son mot de passe via "
                        "« mot de passe oublié »." if cree
                        else 'Compte existant rattaché à cet employé.'),
        }, status=status.HTTP_201_CREATED if cree else status.HTTP_200_OK)

    @action(detail=True, methods=['post'])
    def revoke_access(self, request, pk=None):
        """Détache le compte applicatif sans supprimer ni la fiche ni le compte."""
        employee = self.get_object()
        if not employee.user_id:
            return Response({'error': "Cet employé n'a pas de compte."},
                            status=status.HTTP_400_BAD_REQUEST)

        from apps.users.models import UserCompanyRole

        UserCompanyRole.objects.filter(
            user_id=employee.user_id, company_id=employee.company_id,
        ).update(is_active=False)
        employee.user = None
        employee.save(update_fields=['user', 'updated_at'])
        return Response(self.get_serializer(employee).data)

    @action(detail=True, methods=['post'])
    def rebuild_attendance(self, request, pk=None):
        """Reconstruit les journées de l'employé sur une période."""
        employee = self.get_object()
        debut = _parse_date(request.data.get('start_date'))
        fin = _parse_date(request.data.get('end_date'))
        if not debut or not fin:
            return Response({'error': 'start_date et end_date sont requis.'},
                            status=status.HTTP_400_BAD_REQUEST)
        jours = rebuild_range(employee, debut, fin)
        return Response({'rebuilt': len(jours)})


class AttendancePunchViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = AttendancePunchSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.attendance']
    queryset = AttendancePunch.objects.select_related('employee', 'site')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['employee', 'direction', 'source']
    ordering_fields = ['punched_at']

    def perform_create(self, serializer):
        # Un pointage saisi depuis l'administration est une correction : on le
        # trace, sinon rien ne distingue une donnée relevée d'une donnée écrite
        # à la main.
        source = serializer.validated_data.get('source', 'mobile')
        extra = {'corrected_by': self.request.user} if source == 'manual' else {}
        punch = serializer.save(company_id=get_request_company_id(self.request), **extra)
        rebuild_day(punch.employee, timezone.localtime(punch.punched_at).date())


class AttendanceDayViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = AttendanceDaySerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.attendance']
    queryset = AttendanceDay.objects.select_related('employee')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['employee', 'status', 'date', 'is_paid']
    ordering_fields = ['date']

    @action(detail=True, methods=['post'])
    def validate_day(self, request, pk=None):
        """Fige la journée : elle ne sera plus recalculée depuis les pointages."""
        day = self.get_object()
        day.validated_by = request.user
        day.validated_at = timezone.now()
        if 'comment' in request.data:
            day.comment = request.data['comment'][:250]
        day.save(update_fields=['validated_by', 'validated_at', 'comment', 'updated_at'])
        return Response(self.get_serializer(day).data)

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Synthèse d'une période : présents, absents, congés, retards."""
        from django.db.models import Count, Sum

        debut = _parse_date(request.query_params.get('start_date'), date.today())
        fin = _parse_date(request.query_params.get('end_date'), date.today())
        qs = self.get_queryset().filter(date__gte=debut, date__lte=fin)

        return Response({
            'period': {'start': debut, 'end': fin},
            'by_status': list(qs.values('status').annotate(count=Count('id'))),
            'total_worked_hours': round(
                (qs.aggregate(s=Sum('worked_minutes'))['s'] or 0) / 60, 2),
            'total_overtime_hours': round(
                (qs.aggregate(s=Sum('overtime_minutes'))['s'] or 0) / 60, 2),
            'late_days': qs.filter(late_minutes__gt=0).count(),
        })


    @action(detail=False, methods=['get'])
    def team(self, request):
        """Présence de l'équipe à une date, un salarié par ligne.

        Volontairement séparé de la liste des journées : celle-ci ne contient
        que les employés qui ont une ligne, donc jamais celui qui n'a pas
        pointé — précisément la personne qu'un responsable cherche. On part
        donc de l'effectif actif, et l'absence de journée devient un état à
        part entière plutôt qu'un trou dans la liste.

        Répondre à la même question en composant ``/employees/`` et
        ``/attendance/`` côté application enverrait les salaires de toute la
        société sur un téléphone pour afficher des heures d'arrivée.
        """
        jour = _parse_date(request.query_params.get('date'), timezone.localtime().date())

        employes = Employee.objects.filter(
            company_id=get_request_company_id(request), is_active=True,
        ).order_by('last_name', 'first_name')
        journees = {
            d.employee_id: d
            for d in AttendanceDay.objects.filter(
                company_id=get_request_company_id(request), date=jour)
        }

        lignes, compteurs = [], {'present': 0, 'absent': 0, 'leave': 0, 'not_punched': 0}
        for employe in employes:
            journee = journees.get(employe.id)
            if journee is None:
                etat = 'not_punched'
            elif journee.status in ('leave', 'sick'):
                etat = 'leave'
            elif journee.status == 'present' and journee.worked_minutes > 0:
                etat = 'present'
            elif journee.status in ('holiday', 'rest'):
                etat = journee.status
            else:
                etat = 'absent'
            if etat in compteurs:
                compteurs[etat] += 1

            lignes.append({
                'employee_id': employe.id,
                'full_name': employe.full_name,
                'job_title': employe.job_title,
                'state': etat,
                'day_status': journee.status if journee else None,
                'first_in': journee.first_in if journee else None,
                'last_out': journee.last_out if journee else None,
                'worked_hours': str(journee.worked_hours) if journee else '0.00',
                'late_minutes': journee.late_minutes if journee else 0,
            })

        return Response({'date': jour, 'counts': compteurs, 'employees': lignes})


class PublicHolidayViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = PublicHolidaySerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.attendance']
    queryset = PublicHoliday.objects.all()
    filterset_fields = ['date']


class LeaveTypeViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = LeaveTypeSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.leave']
    queryset = LeaveType.objects.all()
    filterset_fields = ['is_active', 'is_paid']


class LeaveRequestViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = LeaveRequestSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.leave']
    queryset = LeaveRequest.objects.select_related('employee', 'leave_type')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['employee', 'status', 'leave_type']
    ordering_fields = ['start_date', 'created_at']

    def perform_create(self, serializer):
        demande = serializer.save(
            company_id=get_request_company_id(self.request),
            requested_by=self.request.user)
        try:
            leave_service.submit(demande)
        except leave_service.LeaveError as exc:
            demande.delete()
            from rest_framework.exceptions import ValidationError

            raise ValidationError({'detail': str(exc)})
        # Ouvre un circuit de validation si la société en a configuré un. Sans
        # politique, rien ne se passe et la demande reste approuvable
        # directement par le responsable, comme avant.
        circuit = approvals_engine.submit(demande, user=self.request.user)
        # Sous circuit, le moteur a déjà prévenu les approbateurs : prévenir
        # aussi d'ici ferait sonner deux fois pour la même demande.
        if circuit is None:
            hr_notifications.notify_submitted(demande)

    def _decide(self, request, action_fn):
        demande = self.get_object()
        try:
            action_fn(demande, user=request.user,
                      note=request.data.get('note', '')[:250])
        except leave_service.LeaveError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        # La décision ne vaut que si elle parvient à l'intéressé : sans cet
        # envoi, il devait rouvrir l'application pour découvrir sa réponse.
        hr_notifications.notify_decided(demande)
        return Response(self.get_serializer(demande).data)

    def _decide_under_circuit(self, request, action_fn):
        """Décision directe, refusée tant qu'un circuit est en cours.

        Sans ce garde-fou, un responsable pourrait approuver depuis la fiche une
        demande qui attend encore un second visa : le circuit paraîtrait
        respecté alors qu'il aurait été contourné.
        """
        demande = self.get_object()
        if approvals_engine.is_blocked(demande):
            return Response(
                {'error': "Cette demande suit un circuit de validation : "
                          "la décision se prend depuis la file de validation."},
                status=status.HTTP_409_CONFLICT)
        return self._decide(request, action_fn)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._decide_under_circuit(request, leave_service.approve)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._decide_under_circuit(request, leave_service.reject)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        # L'annulation reste ouverte au demandeur même sous circuit : c'est le
        # retrait de la demande, pas une décision à sa place. Le circuit se
        # ferme avec elle pour ne pas laisser une validation sans objet.
        response = self._decide(request, leave_service.cancel)
        if response.status_code < 400:
            approvals_engine.cancel_for(self.get_object(), request.user)
        return response


class LeaveBalanceViewSet(CompanyFilterMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = LeaveBalanceSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.leave']
    queryset = LeaveBalance.objects.select_related('employee', 'leave_type')
    filterset_fields = ['employee', 'leave_type', 'year']


# --------------------------------------------------------------------------- #
# Paramétrage de paie
# --------------------------------------------------------------------------- #
class SocialContributionViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = SocialContributionSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.payroll']
    queryset = SocialContribution.objects.all()
    filterset_fields = ['code']


class IncomeTaxBracketViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = IncomeTaxBracketSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.payroll']
    queryset = IncomeTaxBracket.objects.all()
    filterset_fields = ['effective_from']


class PayrollSettingsView(APIView):
    """Paramètres de paie de la société : un seul enregistrement."""

    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.payroll']

    def _settings(self, request):
        from apps.companies.models import Company

        company = Company.objects.filter(id=get_request_company_id(request)).first()
        return payroll_service.get_settings(company) if company else None

    def get(self, request):
        settings = self._settings(request)
        if not settings:
            return Response({'error': 'No company selected'}, status=400)
        return Response(PayrollSettingsSerializer(settings).data)

    def patch(self, request):
        settings = self._settings(request)
        if not settings:
            return Response({'error': 'No company selected'}, status=400)
        serializer = PayrollSettingsSerializer(settings, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PayrollPeriodViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = PayrollPeriodSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.payroll']
    queryset = PayrollPeriod.objects.all()
    filterset_fields = ['year', 'month', 'status']

    @action(detail=True, methods=['post'])
    def calculate(self, request, pk=None):
        """Calcule les bulletins de la période.

        Un employé en échec n'interrompt pas la série : on renvoie la liste des
        erreurs pour que le gestionnaire corrige les fiches concernées.
        """
        period = self.get_object()
        employees = None
        if request.data.get('employee_ids'):
            employees = Employee.objects.filter(
                company_id=period.company_id, id__in=request.data['employee_ids'])
        try:
            resultat = payroll_service.compute_period(period, employees)
        except payroll_service.PayrollError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({
            'computed': len(resultat['payslips']),
            'errors': resultat['errors'],
            'period': self.get_serializer(period).data,
        })

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        period = self.get_object()
        try:
            payroll_service.close_period(period, request.user)
        except payroll_service.PayrollError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(period).data)


class PayslipViewSet(CompanyFilterMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = PayslipSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.payroll']
    queryset = Payslip.objects.select_related('employee', 'period').prefetch_related('lines')
    filterset_fields = ['employee', 'period', 'is_locked']

    @action(detail=True, methods=['get'])
    def pdf(self, request, pk=None):
        """Bulletin au format PDF, prêt à remettre au salarié."""
        from django.http import HttpResponse

        from apps.hr.payslip_pdf import payslip_filename, render_payslip_pdf

        payslip = self.get_object()
        try:
            contenu = render_payslip_pdf(payslip)
        except RuntimeError as exc:
            return Response({'error': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)

        reponse = HttpResponse(contenu, content_type='application/pdf')
        reponse['Content-Disposition'] = f'attachment; filename="{payslip_filename(payslip)}"'
        return reponse

    @action(detail=False, methods=['get'])
    def totals(self, request):
        """Masse salariale d'une période : brut, cotisations, net, coût total."""
        from django.db.models import Sum

        qs = self.get_queryset()
        if request.query_params.get('period'):
            qs = qs.filter(period_id=request.query_params['period'])

        agg = qs.aggregate(
            gross=Sum('gross_salary'), employee_contrib=Sum('employee_contributions'),
            employer_contrib=Sum('employer_contributions'), tax=Sum('income_tax'),
            net=Sum('net_salary'), cost=Sum('total_cost'))
        return Response({
            'payslips': qs.count(),
            'gross': agg['gross'] or 0,
            'employee_contributions': agg['employee_contrib'] or 0,
            'employer_contributions': agg['employer_contrib'] or 0,
            'income_tax': agg['tax'] or 0,
            'net': agg['net'] or 0,
            'total_cost': agg['cost'] or 0,
        })


# --------------------------------------------------------------------------- #
# Libre-service employé
# --------------------------------------------------------------------------- #
class MyEmployeeMixin:
    """Résout l'employé depuis le compte connecté, jamais depuis la requête."""

    permission_classes = BASE_PERMISSIONS
    # Exemption assumée du cloisonnement par section : un ouvrier n'a aucun
    # module coché, et doit malgré tout pouvoir pointer et consulter ses congés.
    # Exiger le module « hr » ici reviendrait à lui donner accès au back-office
    # RH — bulletins et salaires de toute la société — pour qu'il puisse
    # pointer. L'ensemble vide dit à HasModuleAccess que c'est une décision,
    # pas un oubli ; chaque vue reste par ailleurs limitée à l'employé connecté
    # par ``get_employee``.
    required_modules = set()

    def get_employee(self, request):
        return Employee.objects.filter(
            user=request.user, company_id=get_request_company_id(request),
        ).first()


class MyProfileView(MyEmployeeMixin, APIView):
    """Fiche, soldes de congé et derniers bulletins de l'employé connecté."""

    def get(self, request):
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        annee = date.today().year
        soldes = []
        for lt in LeaveType.objects.filter(company_id=employee.company_id, is_active=True):
            if lt.monthly_accrual_days > 0 or lt.annual_quota_days > 0:
                soldes.append(leave_service.accrue(employee, lt, annee))

        return Response({
            'employee': EmployeeSerializer(employee).data,
            'balances': LeaveBalanceSerializer(soldes, many=True).data,
            'recent_payslips': PayslipSerializer(
                employee.payslips.select_related('period')[:6], many=True).data,
        })


class MyPunchView(MyEmployeeMixin, APIView):
    """Pointage depuis l'application mobile.

    Le sens (entrée ou sortie) est déduit du dernier pointage du jour : demander
    à l'employé de le choisir produirait des séquences incohérentes dès la
    première erreur de manipulation.
    """

    def post(self, request):
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        maintenant = timezone.now()
        aujourd_hui = timezone.localtime(maintenant).date()
        dernier = AttendancePunch.objects.filter(
            employee=employee, punched_at__date=aujourd_hui,
        ).order_by('-punched_at').first()
        sens = 'out' if (dernier and dernier.direction == 'in') else 'in'

        punch = AttendancePunch.objects.create(
            company_id=employee.company_id, employee=employee,
            punched_at=maintenant, direction=sens,
            latitude=request.data.get('latitude'),
            longitude=request.data.get('longitude'),
            accuracy_m=request.data.get('accuracy_m'),
            source=request.data.get('source', 'mobile'),
            device=request.data.get('device', '')[:120],
            note=request.data.get('note', '')[:200],
        )
        day = rebuild_day(employee, aujourd_hui)

        return Response({
            'punch': AttendancePunchSerializer(punch).data,
            'day': AttendanceDaySerializer(day).data,
        }, status=status.HTTP_201_CREATED)

    def get(self, request):
        """État du jour : a-t-il pointé, et depuis quand ?"""
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        aujourd_hui = timezone.localtime().date()
        punches = AttendancePunch.objects.filter(
            employee=employee, punched_at__date=aujourd_hui).order_by('punched_at')
        day = AttendanceDay.objects.filter(employee=employee, date=aujourd_hui).first()

        return Response({
            'date': aujourd_hui,
            'punches': AttendancePunchSerializer(punches, many=True).data,
            'next_direction': 'out' if (punches and punches.last().direction == 'in') else 'in',
            'day': AttendanceDaySerializer(day).data if day else None,
        })


class MyLeaveTypesView(MyEmployeeMixin, APIView):
    """Types de congé proposés au formulaire de demande de l'employé.

    Le référentiel complet (/hr/leave-types/) appartient à la section RH, que
    l'ouvrier n'a pas : son formulaire de congé restait sans type, donc
    impossible à envoyer. On n'expose ici que ce qu'il faut pour choisir.
    """

    def get(self, request):
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)
        types = LeaveType.objects.filter(
            company_id=employee.company_id, is_active=True).order_by('name')
        return Response([
            {'id': t.id, 'code': t.code, 'name': t.name,
             'requires_certificate': t.requires_certificate}
            for t in types
        ])


class MyLeaveView(MyEmployeeMixin, APIView):
    """Demandes de congé de l'employé connecté."""

    def get(self, request):
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)
        demandes = LeaveRequest.objects.filter(
            employee=employee).select_related('leave_type')[:50]
        return Response(LeaveRequestSerializer(demandes, many=True).data)

    def post(self, request):
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        leave_type = LeaveType.objects.filter(
            company_id=employee.company_id, id=request.data.get('leave_type'),
        ).first()
        if not leave_type:
            return Response({'error': 'Type de congé inconnu.'},
                            status=status.HTTP_400_BAD_REQUEST)

        demande = LeaveRequest(
            company_id=employee.company_id, employee=employee, leave_type=leave_type,
            start_date=_parse_date(request.data.get('start_date')),
            end_date=_parse_date(request.data.get('end_date')),
            half_day_start=_as_bool(request.data.get('half_day_start')),
            half_day_end=_as_bool(request.data.get('half_day_end')),
            reason=request.data.get('reason', ''),
            certificate=request.data.get('certificate'),
            requested_by=request.user,
        )
        if not demande.start_date or not demande.end_date:
            return Response({'error': 'Dates de début et de fin requises.'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            leave_service.submit(demande)
        except leave_service.LeaveError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        # Le circuit de validation s'ouvre aussi pour une demande venue du
        # téléphone. Il ne s'ouvrait que depuis le back-office : une société
        # ayant configuré une politique la voyait contournée par l'application,
        # c'est-à-dire par le canal d'où viennent presque toutes les demandes.
        circuit = approvals_engine.submit(demande, user=request.user)
        if circuit is None:
            hr_notifications.notify_submitted(demande)
        return Response(LeaveRequestSerializer(demande).data,
                        status=status.HTTP_201_CREATED)


class MyAttendanceView(MyEmployeeMixin, APIView):
    """Journées travaillées de l'employé connecté.

    Le libre-service ne servirait à rien s'il s'arrêtait au bouton de pointage :
    un salarié doit pouvoir vérifier ses heures avant de les découvrir sur son
    bulletin. La fenêtre par défaut couvre 30 jours, assez pour retrouver un
    oubli sans charger un historique entier sur un téléphone.
    """

    def get(self, request):
        from django.db.models import Sum

        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        aujourd_hui = timezone.localtime().date()
        fin = _parse_date(request.query_params.get('end_date'), aujourd_hui)
        debut = _parse_date(request.query_params.get('start_date'), fin - timedelta(days=29))

        jours = AttendanceDay.objects.filter(
            employee=employee, date__gte=debut, date__lte=fin).order_by('-date')
        totaux = jours.aggregate(
            travaille=Sum('worked_minutes'), sup=Sum('overtime_minutes'),
            retard=Sum('late_minutes'))

        return Response({
            'period': {'start': debut, 'end': fin},
            'days': AttendanceDaySerializer(jours, many=True).data,
            'total_worked_hours': round((totaux['travaille'] or 0) / 60, 2),
            'total_overtime_hours': round((totaux['sup'] or 0) / 60, 2),
            'total_late_minutes': totaux['retard'] or 0,
            'worked_days': jours.filter(worked_minutes__gt=0).count(),
        })


class MyLeavePreviewView(MyEmployeeMixin, APIView):
    """Décompte d'une demande avant envoi : combien de jours, et en reste-t-il ?

    Le calcul appartient au serveur : le téléphone ne connaît ni les repos
    hebdomadaires du régime de travail, ni les jours fériés de la société. Un
    décompte fait à l'aveugle dans l'application afficherait un nombre de jours
    faux, que le salarié ne découvrirait qu'après l'envoi.
    """

    def get(self, request):
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        leave_type = LeaveType.objects.filter(
            company_id=employee.company_id, id=request.query_params.get('leave_type'),
        ).first()
        debut = _parse_date(request.query_params.get('start_date'))
        fin = _parse_date(request.query_params.get('end_date'))
        if not leave_type or not debut or not fin:
            return Response({'error': 'Type de congé et dates requis.'},
                            status=status.HTTP_400_BAD_REQUEST)

        demande = LeaveRequest(
            company_id=employee.company_id, employee=employee, leave_type=leave_type,
            start_date=debut, end_date=fin,
            half_day_start=_as_bool(request.query_params.get('half_day_start')),
            half_day_end=_as_bool(request.query_params.get('half_day_end')),
        )

        # Un aperçu ne rejette pas : les motifs de blocage reviennent en 200
        # pour s'afficher dans le formulaire. Les renvoyer en 400 obligerait
        # l'application à lire une erreur pour peindre un écran normal.
        try:
            jours = leave_service.compute_days(demande)
        except leave_service.LeaveError as exc:
            return Response({'days_count': '0', 'remaining_days': None,
                             'blocking_reason': str(exc)})

        demande.days_count = jours
        solde = None
        if leave_type.annual_quota_days > 0 or leave_type.monthly_accrual_days > 0:
            solde = leave_service.accrue(employee, leave_type, debut.year)

        raison = ''
        if jours <= 0:
            raison = 'La période ne contient aucun jour ouvrable.'
        elif LeaveRequest.objects.filter(
                employee=employee, status__in=['pending', 'approved'],
                start_date__lte=fin, end_date__gte=debut).exists():
            raison = 'Une autre demande couvre déjà tout ou partie de cette période.'
        elif solde is not None and jours > solde.remaining_days:
            raison = (f'Solde insuffisant : {solde.remaining_days} j restants '
                      f'pour {jours} j demandés.')

        return Response({
            'days_count': str(jours),
            'remaining_days': str(solde.remaining_days) if solde else None,
            'requires_certificate': leave_type.requires_certificate,
            'blocking_reason': raison,
        })


class MyLeaveCancelView(MyEmployeeMixin, APIView):
    """Retrait par le salarié de sa propre demande de congé.

    Une demande déjà commencée n'est plus retirable depuis le téléphone : à ce
    stade l'absence a été organisée et les journées écrites, et la défaire est
    une décision de l'employeur, pas un bouton dans l'application.
    """

    def post(self, request, leave_id):
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        demande = LeaveRequest.objects.filter(employee=employee, id=leave_id).first()
        if not demande:
            return Response({'error': 'Demande introuvable.'},
                            status=status.HTTP_404_NOT_FOUND)
        if demande.status not in ('pending', 'approved'):
            return Response({'error': 'Cette demande est déjà close.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if demande.status == 'approved' and demande.start_date <= timezone.localtime().date():
            return Response(
                {'error': 'Ce congé a déjà commencé : son annulation passe par '
                          'votre responsable.'},
                status=status.HTTP_400_BAD_REQUEST)

        try:
            leave_service.cancel(demande, user=request.user,
                                 note=(request.data.get('note') or '')[:250])
        except leave_service.LeaveError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        # Referme le circuit de validation éventuel : le laisser ouvert
        # afficherait au responsable une demande à trancher qui n'existe plus.
        approvals_engine.cancel_for(demande, request.user)
        hr_notifications.notify_withdrawn(demande, request.user)
        return Response(LeaveRequestSerializer(demande).data)


class SocialDeclarationView(APIView):
    """États CNSS et employeur : les montants à reporter sur le portail.

    Ce ne sont pas des télédéclarations — l'app produit les chiffres et le
    détail, le dépôt reste manuel. Prétendre le contraire serait dangereux.
    """

    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.declarations']

    def get(self, request):
        from apps.companies.models import Company
        from apps.hr.declarations import cnss_declaration, employer_declaration

        company = Company.objects.filter(id=get_request_company_id(request)).first()
        if not company:
            return Response({'error': 'No company selected'},
                            status=status.HTTP_400_BAD_REQUEST)

        genre = request.query_params.get('type', 'cnss')
        annee = int(request.query_params.get('year', date.today().year))

        if genre == 'employer':
            return Response(employer_declaration(company, annee))

        trimestre = int(request.query_params.get('quarter', (date.today().month - 1) // 3 + 1))
        try:
            return Response(cnss_declaration(company, annee, trimestre))
        except ValueError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

class MyPayslipPdfView(MyEmployeeMixin, APIView):
    """Bulletin de paie de l'employé connecté, au format PDF.

    Le back-office expose déjà cette route, mais derrière le module RH — c'est-
    à-dire derrière l'accès aux salaires de toute la société. Un salarié ne peut
    pas l'obtenir de cette façon : il lui faut une porte qui ne s'ouvre que sur
    son propre bulletin.
    """

    def get(self, request, payslip_id):
        from django.http import HttpResponse

        from apps.hr.payslip_pdf import payslip_filename, render_payslip_pdf

        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        bulletin = Payslip.objects.filter(pk=payslip_id, employee=employee).first()
        if bulletin is None:
            return Response({'error': 'Bulletin introuvable.'},
                            status=status.HTTP_404_NOT_FOUND)

        try:
            contenu = render_payslip_pdf(bulletin)
        except RuntimeError as exc:
            return Response({'error': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)

        reponse = HttpResponse(contenu, content_type='application/pdf')
        reponse['Content-Disposition'] = f'attachment; filename="{payslip_filename(bulletin)}"'
        return reponse


class MyDocumentsView(MyEmployeeMixin, APIView):
    """Pièces déposées sur la fiche du salarié connecté.

    Les documents confidentiels sont exclus. La confidentialité protège d'ordinaire
    des autres collaborateurs, pas de la personne concernée — mais la même case
    sert aussi à ranger des pièces qui ne lui sont pas destinées (note
    disciplinaire, évaluation en cours de rédaction). Le doute se tranche dans le
    sens qui ne fuit pas.
    """

    def get(self, request):
        from django.contrib.contenttypes.models import ContentType

        from apps.core.models import Document

        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        pieces = Document.objects.filter(
            company_id=employee.company_id,
            content_type=ContentType.objects.get_for_model(Employee),
            object_id=employee.pk,
            is_confidential=False).order_by('-created_at')

        return Response([{
            'id': d.id, 'title': d.title, 'document_type': d.document_type,
            'file': d.file.url if d.file else '',
            'issue_date': d.issue_date, 'expiry_date': d.expiry_date,
            'created_at': d.created_at,
        } for d in pieces])


class MyRequestsView(MyEmployeeMixin, APIView):
    """Demandes du salarié : attestation, avance, changement de coordonnées."""

    def get(self, request):
        from apps.hr.serializers import EmployeeRequestSerializer

        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)
        demandes = employee.requests.select_related('decided_by')
        return Response(EmployeeRequestSerializer(demandes, many=True).data)

    def post(self, request):
        from apps.hr.models import EmployeeRequest
        from apps.hr.serializers import EmployeeRequestSerializer

        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        nature = request.data.get('kind')
        if nature not in dict(EmployeeRequest.KINDS):
            return Response({'error': 'Nature de demande inconnue.'},
                            status=status.HTTP_400_BAD_REQUEST)

        demande = EmployeeRequest.objects.create(
            company_id=employee.company_id, employee=employee, kind=nature,
            message=(request.data.get('message') or '')[:2000],
            amount=request.data.get('amount') or None)
        return Response(EmployeeRequestSerializer(demande).data,
                        status=status.HTTP_201_CREATED)


class MyContactDetailsView(MyEmployeeMixin, APIView):
    """Mise à jour par le salarié de ses propres coordonnées.

    Volontairement limitée au téléphone, à l'adresse et à l'e-mail. Le RIB en
    est exclu : c'est le vecteur de fraude classique en paie, et un changement
    qui ne passe devant personne est un salaire qui part ailleurs. Il se demande
    (``EmployeeRequest``), il ne se saisit pas.
    """

    CHAMPS_AUTORISES = ('phone', 'address', 'email')

    def patch(self, request):
        employee = self.get_employee(request)
        if not employee:
            return Response({'error': "Aucune fiche employé n'est liée à votre compte."},
                            status=status.HTTP_404_NOT_FOUND)

        modifies = []
        for champ in self.CHAMPS_AUTORISES:
            if champ in request.data:
                setattr(employee, champ, request.data[champ] or '')
                modifies.append(champ)

        if not modifies:
            return Response(
                {'error': 'Aucune coordonnée modifiable transmise. '
                          'Le RIB se change par une demande.'},
                status=status.HTTP_400_BAD_REQUEST)

        employee.save(update_fields=modifies + ['updated_at'])
        return Response({champ: getattr(employee, champ) for champ in modifies})

class EmployeeRequestViewSet(CompanyFilterMixin, viewsets.ReadOnlyModelViewSet):
    """Demandes des salariés, côté employeur.

    En lecture seule : une demande naît du salarié, l'employeur la tranche. La
    créer depuis le back-office reviendrait à écrire une demande à la place de
    quelqu'un, ce qui vide la trace de son sens.
    """

    serializer_class = EmployeeRequestSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.employees']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['status', 'kind', 'employee']
    ordering = ['-created_at']

    def get_queryset(self):
        from apps.hr.models import EmployeeRequest

        qs = EmployeeRequest.objects.select_related('employee', 'decided_by')
        company_id = get_request_company_id(self.request)
        return qs.filter(company_id=company_id) if company_id else qs.none()

    def _decider(self, request, statut):
        demande = self.get_object()
        if demande.is_decided:
            return Response({'error': 'Cette demande a déjà été tranchée.'},
                            status=status.HTTP_400_BAD_REQUEST)
        demande.decide(statut, user=request.user,
                       note=request.data.get('note', ''))
        return Response(self.get_serializer(demande).data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._decider(request, 'approved')

    @action(detail=True, methods=['post'])
    def refuse(self, request, pk=None):
        return self._decider(request, 'refused')

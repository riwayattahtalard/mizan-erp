"""API du recrutement et de l'intégration."""
from datetime import date as date_cls

from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.tenant import get_request_company_id
from apps.recruitment import services
from apps.recruitment.models import (
    JobApplication, JobPosting, OnboardingTask, OnboardingTemplate,
)
from apps.recruitment.serializers import (
    JobApplicationSerializer, JobPostingSerializer, OnboardingTaskSerializer,
    OnboardingTemplateSerializer,
)


class JobPostingViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = JobPostingSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.recruitment']
    queryset = JobPosting.objects.prefetch_related('applications')
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'department']
    search_fields = ['title', 'department', 'location']
    ordering = ['-created_at']

    @action(detail=True, methods=['post'])
    def regenerate_link(self, request, pk=None):
        """Régénère le lien public — l'ancien cesse aussitôt de fonctionner."""
        import secrets

        poste = self.get_object()
        poste.token = secrets.token_urlsafe(24)
        poste.save(update_fields=['token', 'updated_at'])
        return Response(self.get_serializer(poste).data)


class JobApplicationViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = JobApplicationSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.recruitment']
    queryset = JobApplication.objects.select_related('posting', 'employee')
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['stage', 'posting', 'source']
    search_fields = ['first_name', 'last_name', 'email', 'phone']
    ordering = ['-created_at']

    def get_queryset(self):
        qs = super().get_queryset()
        vue = self.request.query_params.get('view')
        if vue == 'open':
            qs = qs.exclude(stage__in=JobApplication.ETAPES_FINALES)
        elif vue == 'pool':
            qs = qs.filter(stage='pool')
        return qs

    def perform_update(self, serializer):
        """Horodate la décision au passage en étape finale.

        Sans cela, le délai de traitement continuerait de courir sur un dossier
        pourtant tranché, et le délai moyen croîtrait sans que rien ne se passe.
        """
        ancienne = self.get_object().stage
        candidature = serializer.save()
        if (candidature.stage in JobApplication.ETAPES_FINALES
                and ancienne not in JobApplication.ETAPES_FINALES
                and candidature.decided_at is None):
            candidature.decided_at = timezone.now()
            candidature.save(update_fields=['decided_at', 'updated_at'])

    @action(detail=True, methods=['post'])
    def hire(self, request, pk=None):
        """Crée la fiche employé et démarre le parcours d'intégration."""
        candidature = self.get_object()
        modele = None
        if request.data.get('template'):
            modele = OnboardingTemplate.objects.filter(
                pk=request.data['template'], company_id=candidature.company_id).first()

        try:
            jour = (date_cls.fromisoformat(request.data['hire_date'])
                    if request.data.get('hire_date') else None)
        except ValueError:
            return Response({'error': "Date d'embauche invalide."},
                            status=status.HTTP_400_BAD_REQUEST)

        try:
            employe, taches = services.hire(
                candidature, hire_date=jour, user=request.user,
                matricule=request.data.get('matricule') or None,
                base_salary=request.data.get('base_salary') or None,
                template=modele)
        except services.RecruitmentError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        candidature.refresh_from_db()
        return Response({
            'application': self.get_serializer(candidature).data,
            'employee_id': employe.id,
            'employee_matricule': employe.matricule,
            'onboarding_tasks': len(taches),
        })

    @action(detail=False, methods=['get'])
    def stats(self, request):
        company_id = get_request_company_id(request, raise_exception=True)
        poste = request.query_params.get('posting')
        return Response(services.pipeline_stats(
            company_id, posting_id=int(poste) if poste and poste.isdigit() else None))


class OnboardingTemplateViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = OnboardingTemplateSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.recruitment']
    queryset = OnboardingTemplate.objects.prefetch_related('steps')
    pagination_class = None


class OnboardingTaskViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Tâches d'intégration. Pas de création directe : elles naissent d'une embauche."""

    serializer_class = OnboardingTaskSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['hr.employees']
    queryset = OnboardingTask.objects.select_related('employee', 'assigned_to')
    http_method_names = ['get', 'patch', 'delete', 'head', 'options']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['employee', 'done', 'owner_role']
    ordering = ['due_date']

    def perform_update(self, serializer):
        tache = serializer.save()
        if tache.done and tache.done_by_id is None:
            tache.done_by = self.request.user
            tache.save(update_fields=['done_by'])


# --------------------------------------------------------------------------- #
# Candidature publique
# --------------------------------------------------------------------------- #
class ApplyThrottle(ScopedRateThrottle):
    """Débit du formulaire public.

    Une page de candidature ouverte sans limite se remplit de robots en une
    nuit, et le vivier devient inexploitable — le dégât n'est pas la fuite mais
    le bruit.
    """
    scope = 'public_apply'


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
@throttle_classes([ApplyThrottle])
def public_job(request, token):
    """Annonce publique et dépôt de candidature, sans compte."""
    poste = JobPosting.objects.filter(
        token=token, is_public=True, status='open').select_related('company').first()
    if poste is None:
        return Response({'error': 'Offre introuvable ou clôturée.'},
                        status=status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        return Response({
            'title': poste.title,
            'company': poste.company.name,
            'department': poste.department,
            'contract_type': poste.contract_type,
            'location': poste.location,
            'description': poste.description,
        })

    prenom = (request.data.get('first_name') or '').strip()
    nom = (request.data.get('last_name') or '').strip()
    if not prenom or not nom:
        return Response({'error': 'Nom et prénom requis.'},
                        status=status.HTTP_400_BAD_REQUEST)

    candidature = JobApplication.objects.create(
        company=poste.company, posting=poste,
        first_name=prenom[:80], last_name=nom[:80],
        email=(request.data.get('email') or '')[:254],
        phone=(request.data.get('phone') or '')[:30],
        resume=request.FILES.get('resume'),
        source='form')
    return Response({'id': candidature.id, 'message': 'Candidature enregistrée.'},
                    status=status.HTTP_201_CREATED)

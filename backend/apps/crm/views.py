"""
CRM léger : pipeline d'opportunités (kanban), tâches de relance, statistiques
de conversion des devis et prévision de vente pondérée.
"""
from datetime import date

from django.db.models import Count, F, Q
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, HasModuleAccess
from apps.core.tenant import get_request_company_id

from .models import (
    STAGE_DEFAULT_PROBABILITY, Activity, EmailTemplate, LeadForm, Opportunity,
    OpportunityTask, PipelineStage, SalesTarget, Sequence,
    SequenceEnrollment, get_company_stages,
)
from .serializers import (
    ActivitySerializer, EmailTemplateSerializer, LeadFormSerializer,
    OpportunitySerializer, OpportunityTaskSerializer,
    PipelineStageSerializer, SalesTargetSerializer, SequenceEnrollmentSerializer,
    SequenceSerializer,
)


def _stage_probability(company_id, stage, fallback=None):
    """Probabilité par défaut d'une étape : config société, sinon défauts figés."""
    if stage == 'won':
        return 100
    if stage == 'lost':
        return 0
    row = PipelineStage.objects.filter(company_id=company_id, key=stage).values_list(
        'default_probability', flat=True).first()
    if row is not None:
        return row
    return STAGE_DEFAULT_PROBABILITY.get(stage, fallback if fallback is not None else 10)


class OpportunityViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Pipeline d'opportunités. Filtres : ``?stage=``, ``?contact=``, ``?assigned_to=``."""
    queryset = Opportunity.objects.all()
    serializer_class = OpportunitySerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['stage', 'contact', 'assigned_to']
    search_fields = ['title', 'contact__name', 'notes']
    ordering = ['position', '-created_at']

    def get_queryset(self):
        from django.db.models import Max
        return (super().get_queryset()
                .select_related('contact', 'assigned_to', 'sales_order')
                .annotate(open_tasks_count=Count('tasks', filter=Q(tasks__done=False)),
                          last_activity_at=Max('activities__happened_at')))

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        data = serializer.validated_data
        # Probabilité par défaut selon l'étape (config société) si non fournie.
        if 'probability' not in data:
            data['probability'] = _stage_probability(company_id, data.get('stage', 'prospect'))
        serializer.save(company_id=company_id, created_by=self.request.user)

    def perform_update(self, serializer):
        # Changement d'étape sans probabilité explicite -> probabilité par défaut
        # de la nouvelle étape (le kanban glisse les cartes sans ouvrir le détail).
        data = serializer.validated_data
        new_stage = data.get('stage')
        if new_stage and new_stage != serializer.instance.stage and 'probability' not in data:
            data['probability'] = _stage_probability(
                serializer.instance.company_id, new_stage, serializer.instance.probability)
        serializer.save()


class OpportunityTaskViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Tâches / rappels de relance. Filtres : ``?done=``, ``?opportunity=``, ``?due=today|overdue``."""
    queryset = OpportunityTask.objects.all()
    serializer_class = OpportunityTaskSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['done', 'opportunity', 'contact', 'assigned_to']
    ordering = ['done', 'due_date', 'id']

    def get_queryset(self):
        qs = super().get_queryset().select_related('contact', 'opportunity__contact', 'assigned_to')
        due = self.request.query_params.get('due')
        today = date.today()
        if due == 'today':
            qs = qs.filter(due_date=today, done=False)
        elif due == 'overdue':
            qs = qs.filter(due_date__lt=today, done=False)
        elif due == 'upcoming':
            qs = qs.filter(due_date__lte=today, done=False)
        return qs

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id, created_by=self.request.user)


def _month_key(d):
    return f'{d.year:04d}-{d.month:02d}'


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def crm_stats(request):
    """
    Statistiques du CRM :
      - ``pipeline`` : par étape, nombre + montant + montant pondéré ;
      - ``forecast`` : prévision pondérée par mois d'échéance (opportunités ouvertes) ;
      - ``quotes`` : taux de transformation des devis (SalesOrder) + délai moyen de signature ;
      - ``tasks`` : rappels du jour et en retard.
    """
    from apps.billing.models import SalesOrder

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

    opps = Opportunity.objects.filter(company_id=company_id)

    # --- Pipeline par étape (config société + won/lost structurels) ---------
    stages = get_company_stages(company_id)
    stage_keys = [st.key for st in stages] + ['won', 'lost']
    stage_labels = {st.key: st.label for st in stages}
    stage_labels.update({'won': 'Gagné', 'lost': 'Perdu'})
    pipeline = {k: {'stage': k, 'label': stage_labels[k], 'count': 0, 'amount': 0.0, 'weighted': 0.0}
                for k in stage_keys}
    for o in opps.only('stage', 'amount', 'probability'):
        # Étape désactivée mais encore portée par d'anciennes opportunités :
        # on l'affiche quand même pour ne rien perdre.
        p = pipeline.setdefault(o.stage, {'stage': o.stage, 'label': o.stage,
                                          'count': 0, 'amount': 0.0, 'weighted': 0.0})
        if o.stage not in stage_keys:
            stage_keys.insert(len(stage_keys) - 2, o.stage)
        p['count'] += 1
        p['amount'] += float(o.amount)
        p['weighted'] += float(o.weighted_amount)

    won = pipeline['won']['count']
    lost = pipeline['lost']['count']
    closed = won + lost

    # --- Prévision pondérée par mois (opportunités ouvertes) ----------------
    forecast = {}
    no_date = 0.0
    for o in opps.exclude(stage__in=('won', 'lost')).only('amount', 'probability', 'expected_close'):
        w = float(o.weighted_amount)
        if o.expected_close:
            forecast[_month_key(o.expected_close)] = forecast.get(_month_key(o.expected_close), 0.0) + w
        else:
            no_date += w
    forecast_rows = [{'month': m, 'weighted': round(v, 3)} for m, v in sorted(forecast.items())]

    # --- Transformation des devis (statuts existants de SalesOrder) ---------
    quotes = SalesOrder.objects.filter(company_id=company_id)
    q_total = quotes.count()
    q_by_status = dict(quotes.values_list('status').annotate(n=Count('id')).values_list('status', 'n'))
    q_sent = sum(n for s, n in q_by_status.items() if s != 'draft')  # sortis du brouillon
    q_won = q_by_status.get('confirmed', 0) + q_by_status.get('converted', 0)
    # Délai moyen de signature : envoi -> confirmation/signature/conversion.
    delays = []
    for so in quotes.filter(sent_at__isnull=False).only('sent_at', 'signed_at', 'confirmed_at', 'converted_at'):
        end = so.signed_at or so.confirmed_at or so.converted_at
        if end and end >= so.sent_at:
            delays.append((end - so.sent_at).days)
    avg_days = round(sum(delays) / len(delays), 1) if delays else None

    # --- Tâches -------------------------------------------------------------
    today = date.today()
    tasks = OpportunityTask.objects.filter(company_id=company_id, done=False)
    t_today = tasks.filter(due_date=today).count()
    t_overdue = tasks.filter(due_date__lt=today).count()

    return Response({
        'pipeline': [pipeline[k] for k in stage_keys],
        'stages': PipelineStageSerializer(stages, many=True).data,
        'open_total': round(sum(v['amount'] for k, v in pipeline.items() if k not in ('won', 'lost')), 3),
        'open_weighted': round(sum(v['weighted'] for k, v in pipeline.items() if k not in ('won', 'lost')), 3),
        'win_rate': round(100 * won / closed) if closed else None,
        'forecast': forecast_rows,
        'forecast_no_date': round(no_date, 3),
        'quotes': {
            'total': q_total,
            'by_status': q_by_status,
            'sent': q_sent,
            'won': q_won,
            'conversion_rate': round(100 * q_won / q_sent) if q_sent else None,
            'avg_days_to_sign': avg_days,
        },
        'tasks': {'today': t_today, 'overdue': t_overdue},
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def contact_summary(request, contact_id):
    """Historique commercial d'un client : opportunités, devis, taux de gain."""
    from apps.billing.models import SalesOrder

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

    opps = (Opportunity.objects.filter(company_id=company_id, contact_id=contact_id)
            .select_related('sales_order').order_by('-created_at'))
    won = sum(1 for o in opps if o.stage == 'won')
    lost = sum(1 for o in opps if o.stage == 'lost')
    closed = won + lost

    quotes = (SalesOrder.objects.filter(company_id=company_id, contact_id=contact_id)
              .order_by('-order_date').values('id', 'order_number', 'status', 'total_amount', 'order_date')[:10])

    # Timeline : les 10 derniers échanges avec ce client.
    activities = (Activity.objects.filter(company_id=company_id, contact_id=contact_id)
                  .select_related('created_by', 'opportunity')[:10])

    return Response({
        'opportunities': OpportunitySerializer(opps, many=True).data,
        'won': won,
        'lost': lost,
        'win_rate': round(100 * won / closed) if closed else None,
        'open_amount': round(float(sum(o.amount for o in opps if o.is_open)), 3),
        'quotes': list(quotes),
        'activities': ActivitySerializer(activities, many=True).data,
    })


class ActivityViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Timeline d'activité. Filtres : ``?contact=``, ``?opportunity=``, ``?kind=``."""
    queryset = Activity.objects.all()
    serializer_class = ActivitySerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['contact', 'opportunity', 'kind']
    ordering = ['-happened_at', '-id']

    def get_queryset(self):
        return super().get_queryset().select_related('contact', 'opportunity__contact', 'created_by')

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        data = serializer.validated_data
        # Complète le contact depuis l'opportunité pour une timeline client complète.
        if not data.get('contact') and data.get('opportunity'):
            data['contact'] = data['opportunity'].contact
        serializer.save(company_id=company_id, created_by=self.request.user)


class SalesTargetViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Objectifs mensuels par commercial. Filtres : ``?year=``, ``?month=``, ``?user=``."""
    queryset = SalesTarget.objects.all()
    serializer_class = SalesTargetSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['year', 'month', 'user']

    def get_queryset(self):
        return super().get_queryset().select_related('user')

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        # Upsert implicite : un objectif par (commercial, mois).
        existing = SalesTarget.objects.filter(
            company_id=company_id, user=serializer.validated_data['user'],
            year=serializer.validated_data['year'], month=serializer.validated_data['month'],
        ).first()
        if existing:
            existing.amount = serializer.validated_data['amount']
            existing.save(update_fields=['amount', 'updated_at'])
            serializer.instance = existing
        else:
            serializer.save(company_id=company_id)


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def crm_reports(request):
    """
    Rapports commerciaux sur une période (défaut : 90 derniers jours) :
      - ``funnel`` : opportunités créées sur la période, réparties par étape atteinte ;
      - ``lost_reasons`` : raisons de perte agrégées ;
      - ``avg_cycle_days`` : durée moyenne création -> Gagné ;
      - ``by_seller`` : par commercial — en cours, gagné sur la période,
        taux de gain, objectif du mois courant et réalisé.
    """
    from datetime import timedelta

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

    today = date.today()
    date_from = _parse_report_date(request.query_params.get('date_from')) or (today - timedelta(days=90))
    date_to = _parse_report_date(request.query_params.get('date_to')) or today

    opps = (Opportunity.objects.filter(company_id=company_id)
            .select_related('assigned_to'))
    in_period = [o for o in opps if date_from <= o.created_at.date() <= date_to]

    # Entonnoir : où en sont les opportunités créées sur la période.
    # L'ordre des étapes (config société) montre la progression ; Gagné/Perdu ferment.
    stages = get_company_stages(company_id)
    stage_keys = [st.key for st in stages] + ['won', 'lost']
    stage_labels = {st.key: st.label for st in stages}
    stage_labels.update({'won': 'Gagné', 'lost': 'Perdu'})
    funnel = {k: 0 for k in stage_keys}
    for o in in_period:
        if o.stage not in funnel:
            stage_keys.insert(len(stage_keys) - 2, o.stage)
            funnel[o.stage] = 0
            stage_labels.setdefault(o.stage, o.stage)
        funnel[o.stage] += 1

    # Raisons de perte (période, sur la date de clôture).
    lost = [o for o in opps
            if o.stage == 'lost' and o.closed_at and date_from <= o.closed_at.date() <= date_to]
    reasons = {}
    for o in lost:
        key = (o.lost_reason or '').strip() or '—'
        reasons[key] = reasons.get(key, 0) + 1

    # Cycle moyen : création -> Gagné (période, sur la date de clôture).
    won = [o for o in opps
           if o.stage == 'won' and o.closed_at and date_from <= o.closed_at.date() <= date_to]
    cycles = [(o.closed_at - o.created_at).days for o in won]
    avg_cycle = round(sum(cycles) / len(cycles), 1) if cycles else None

    # Par commercial : pipeline en cours + gagné sur la période + objectif du mois.
    targets = {t.user_id: float(t.amount) for t in SalesTarget.objects.filter(
        company_id=company_id, year=today.year, month=today.month)}
    sellers = {}
    for o in opps:
        uid = o.assigned_to_id or 0
        s = sellers.setdefault(uid, {
            'user_id': o.assigned_to_id,
            'user_name': ((o.assigned_to.get_full_name() or o.assigned_to.username)
                          if o.assigned_to else '—'),
            'open_count': 0, 'open_amount': 0.0, 'open_weighted': 0.0,
            'won_period_count': 0, 'won_period_amount': 0.0, 'lost_period_count': 0,
            'won_month_amount': 0.0,
        })
        if o.is_open:
            s['open_count'] += 1
            s['open_amount'] += float(o.amount)
            s['open_weighted'] += float(o.weighted_amount)
        elif o.closed_at and date_from <= o.closed_at.date() <= date_to:
            if o.stage == 'won':
                s['won_period_count'] += 1
                s['won_period_amount'] += float(o.amount)
            else:
                s['lost_period_count'] += 1
        # Réalisé du mois courant (pour l'objectif).
        if (o.stage == 'won' and o.closed_at
                and o.closed_at.year == today.year and o.closed_at.month == today.month):
            s['won_month_amount'] += float(o.amount)

    for s in sellers.values():
        closed = s['won_period_count'] + s['lost_period_count']
        s['win_rate'] = round(100 * s['won_period_count'] / closed) if closed else None
        s['target_month'] = targets.get(s['user_id'])
        s['target_pct'] = (round(100 * s['won_month_amount'] / s['target_month'])
                           if s.get('target_month') else None)

    return Response({
        'period': {'start': date_from, 'end': date_to},
        'funnel': [{'stage': k, 'label': stage_labels.get(k, k), 'count': funnel[k]} for k in stage_keys],
        'created_count': len(in_period),
        'lost_reasons': sorted(({'reason': r, 'count': n} for r, n in reasons.items()),
                               key=lambda x: -x['count']),
        'avg_cycle_days': avg_cycle,
        'won_period': {'count': len(won), 'amount': round(sum(float(o.amount) for o in won), 3)},
        'by_seller': sorted(sellers.values(), key=lambda x: -x['open_weighted']),
        'month': {'year': today.year, 'month': today.month},
    })


def _parse_report_date(value):
    from datetime import datetime
    if not value:
        return None
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return None


class PipelineStageViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Étapes du pipeline, personnalisables par société (Gagné/Perdu exclus)."""
    queryset = PipelineStage.objects.all()
    serializer_class = PipelineStageSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['is_active']

    def list(self, request, *args, **kwargs):
        # Sème les étapes par défaut à la première consultation.
        company_id = get_request_company_id(request)
        if company_id:
            get_company_stages(company_id)
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id)

    def perform_destroy(self, instance):
        # Ne supprime jamais une étape encore portée par des opportunités :
        # on la désactive (les cartes existantes restent visibles).
        if Opportunity.objects.filter(company_id=instance.company_id, stage=instance.key).exists():
            instance.is_active = False
            instance.save(update_fields=['is_active', 'updated_at'])
        else:
            instance.delete()


class EmailTemplateViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Modèles d'email commerciaux de la société."""
    queryset = EmailTemplate.objects.all()
    serializer_class = EmailTemplateSerializer
    permission_classes = BASE_PERMISSIONS

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id)


def _render_email(text, opportunity, user):
    """Remplace les variables {client}, {titre}, {montant}, {societe}, {utilisateur}."""
    company = opportunity.company
    values = {
        '{client}': opportunity.contact.name if opportunity.contact_id else '',
        '{titre}': opportunity.title,
        '{montant}': f'{opportunity.amount} TND',
        '{societe}': company.legal_name or company.name,
        '{utilisateur}': (user.get_full_name() or user.username) if user else '',
    }
    for k, v in values.items():
        text = text.replace(k, str(v))
    return text


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def send_opportunity_email(request, pk):
    """
    Envoie un email commercial au client de l'opportunité, via l'email configuré
    de la société, et trace l'envoi dans la timeline (suivi d'envoi).
    Body : {subject, body} — les variables {client}/{titre}/{montant}/{societe}/
    {utilisateur} sont remplacées côté serveur.
    """
    from apps.core.emailing import EmailNotConfigured, send_company_email

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)
    opportunity = Opportunity.objects.filter(company_id=company_id, pk=pk).select_related(
        'contact', 'company').first()
    if not opportunity:
        return Response({'error': 'Opportunité introuvable.'}, status=status.HTTP_404_NOT_FOUND)

    to_email = (opportunity.contact.email or '').strip() if opportunity.contact_id else ''
    if not to_email:
        return Response({'error': "Ce client n'a pas d'adresse email."},
                        status=status.HTTP_400_BAD_REQUEST)
    subject = (request.data.get('subject') or '').strip()
    body = (request.data.get('body') or '').strip()
    if not subject or not body:
        return Response({'error': 'Sujet et message sont requis.'}, status=status.HTTP_400_BAD_REQUEST)

    subject = _render_email(subject, opportunity, request.user)
    body = _render_email(body, opportunity, request.user)
    try:
        # Envoi HTML avec pixel de suivi d'ouverture + trace en timeline.
        _send_tracked_email(opportunity.company, opportunity, subject, body, user=request.user)
    except EmailNotConfigured as e:
        return Response({'error': str(e) or "L'email de la société n'est pas configuré."},
                        status=status.HTTP_400_BAD_REQUEST)
    except Exception:
        return Response({'error': "Échec de l'envoi. Vérifiez la configuration email de la société."},
                        status=status.HTTP_502_BAD_GATEWAY)
    return Response({'message': f'Email envoyé à {to_email}.', 'to': to_email})


# --------------------------------------------------------------------------- #
# Niveau 3 : capture de leads, séquences, suivi d'ouverture
# --------------------------------------------------------------------------- #

def _email_html(body, token=None):
    """Corps HTML d'un email CRM : texte -> paragraphes + pixel de suivi si
    l'URL publique du backend est configurée (sinon aucun pixel, pas d'erreur)."""
    import html as html_mod
    from django.conf import settings
    paragraphs = ''.join(f'<p>{html_mod.escape(line) or "&nbsp;"}</p>'
                         for line in body.split('\n'))
    pixel = ''
    base = (getattr(settings, 'PUBLIC_BACKEND_URL', '') or '').rstrip('/')
    if token and base:
        pixel = f'<img src="{base}/api/v1/crm/email-open/{token}.png" width="1" height="1" alt="" />'
    return f'<div style="font-family:Arial,sans-serif;font-size:14px;color:#111">{paragraphs}</div>{pixel}'


def _send_tracked_email(company, opportunity, subject, body, user=None):
    """Envoie un email HTML avec pixel de suivi et le trace en Activity.
    Retourne l'Activity créée. Lève les mêmes erreurs que send_company_email."""
    from apps.core.emailing import send_company_email
    from .models import _new_token

    token = _new_token()
    to_email = opportunity.contact.email.strip()
    send_company_email(company, [to_email], subject, _email_html(body, token), html=True)
    return Activity.objects.create(
        company=company, contact=opportunity.contact, opportunity=opportunity,
        kind='email', summary=f'Email envoyé : {subject}'[:250], details=body,
        email_token=token, created_by=user,
    )


from rest_framework.permissions import AllowAny  # noqa: E402


@api_view(['GET'])
@permission_classes([AllowAny])
def email_open_pixel(request, token):
    """Pixel 1×1 : marque l'email comme ouvert à la première consultation."""
    from django.http import HttpResponse
    from django.utils import timezone

    Activity.objects.filter(email_token=token, opened_at__isnull=True).update(
        opened_at=timezone.now())
    # GIF transparent 1x1 (43 octets), aucune donnée personnelle.
    gif = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!'
           b'\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00'
           b'\x00\x02\x02D\x01\x00;')
    return HttpResponse(gif, content_type='image/gif')


class LeadFormViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Formulaires publics de capture de leads (gestion côté société)."""
    queryset = LeadForm.objects.all()
    serializer_class = LeadFormSerializer
    permission_classes = BASE_PERMISSIONS

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id)


@api_view(['GET'])
@permission_classes([AllowAny])
def lead_form_public(request, token):
    """Métadonnées publiques d'un formulaire de capture (page /lead/<token>)."""
    form = LeadForm.objects.filter(token=token, is_active=True).select_related('company').first()
    if not form:
        return Response({'error': 'Formulaire introuvable.'}, status=status.HTTP_404_NOT_FOUND)
    return Response({'title': form.title,
                     'company': form.company.legal_name or form.company.name})


@api_view(['POST'])
@permission_classes([AllowAny])
def lead_form_submit(request, token):
    """
    Soumission publique d'un lead : crée (ou retrouve par email/téléphone) le
    contact prospect et ouvre une opportunité en première étape du pipeline.
    """
    from django_ratelimit.core import is_ratelimited
    from apps.contacts.models import Contact

    # Anti-abus : 10 soumissions / heure / IP (le formulaire est public).
    if is_ratelimited(request, group='crm-lead-submit', key='ip',
                      rate='10/h', method=['POST'], increment=True):
        return Response({'error': 'Trop de soumissions. Réessayez plus tard.'},
                        status=status.HTTP_429_TOO_MANY_REQUESTS)

    form = LeadForm.objects.filter(token=token, is_active=True).select_related('company').first()
    if not form:
        return Response({'error': 'Formulaire introuvable.'}, status=status.HTTP_404_NOT_FOUND)

    name = (request.data.get('name') or '').strip()[:200]
    email = (request.data.get('email') or '').strip()[:200]
    phone = (request.data.get('phone') or '').strip()[:50]
    company_name = (request.data.get('company_name') or '').strip()[:200]
    message = (request.data.get('message') or '').strip()[:2000]
    if not name or not (email or phone):
        return Response({'error': 'Nom et email ou téléphone sont requis.'},
                        status=status.HTTP_400_BAD_REQUEST)

    # Rapprochement d'un contact existant (email prioritaire, sinon téléphone).
    contact = None
    if email:
        contact = Contact.objects.filter(company=form.company, email__iexact=email).first()
    if not contact and phone:
        contact = Contact.objects.filter(company=form.company, phone=phone).first()
    if not contact:
        contact = Contact.objects.create(
            company=form.company, name=company_name or name, is_customer=True,
            is_company=bool(company_name), contact_person_name=name if company_name else '',
            email=email, phone=phone,
        )

    first_stage = get_company_stages(form.company_id)[0].key
    opportunity = Opportunity.objects.create(
        company=form.company, contact=contact,
        title=(message[:80] or f'{form.name} — {name}') if message else f'{form.name} — {name}',
        stage=first_stage,
        probability=STAGE_DEFAULT_PROBABILITY.get(first_stage, 10),
        notes=message,
    )
    Activity.objects.create(
        company=form.company, contact=contact, opportunity=opportunity, kind='note',
        summary=f'Lead reçu via « {form.name} »'[:250],
        details=f'{name}{" — " + company_name if company_name else ""}\n{email} {phone}\n\n{message}',
    )
    LeadForm.objects.filter(pk=form.pk).update(leads_count=F('leads_count') + 1)
    return Response({'message': 'Merci ! Votre demande a bien été transmise.'},
                    status=status.HTTP_201_CREATED)



class SequenceViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Séquences de relance (étapes imbriquées dans le même payload)."""
    queryset = Sequence.objects.all()
    serializer_class = SequenceSerializer
    permission_classes = BASE_PERMISSIONS

    def get_queryset(self):
        return super().get_queryset().prefetch_related('steps', 'enrollments')

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id)


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def enroll_opportunity(request, pk):
    """Inscrit une opportunité à une séquence (body: {sequence}) — idempotent."""
    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)
    opportunity = Opportunity.objects.filter(company_id=company_id, pk=pk).first()
    sequence = Sequence.objects.filter(company_id=company_id, pk=request.data.get('sequence'),
                                       is_active=True).first()
    if not opportunity or not sequence:
        return Response({'error': 'Opportunité ou séquence introuvable.'},
                        status=status.HTTP_404_NOT_FOUND)
    if not opportunity.is_open:
        return Response({'error': 'Cette opportunité est déjà clôturée.'},
                        status=status.HTTP_400_BAD_REQUEST)
    enrollment, created = SequenceEnrollment.objects.get_or_create(
        company_id=company_id, sequence=sequence, opportunity=opportunity)
    if not created and enrollment.is_done:
        # Ré-inscription : on repart du début.
        enrollment.is_done = False
        enrollment.stopped_reason = ''
        enrollment.last_step_done = -1
        enrollment.started_on = date.today()
        enrollment.save()
    return Response(SequenceEnrollmentSerializer(enrollment).data,
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def unenroll_opportunity(request, pk):
    """Arrête toutes les séquences en cours d'une opportunité."""
    company_id = get_request_company_id(request)
    n = SequenceEnrollment.objects.filter(
        company_id=company_id, opportunity_id=pk, is_done=False,
    ).update(is_done=True, stopped_reason='Arrêtée manuellement')
    return Response({'stopped': n})


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def opportunity_enrollments(request, pk):
    """Séquences (actives ou passées) d'une opportunité."""
    company_id = get_request_company_id(request)
    rows = SequenceEnrollment.objects.filter(
        company_id=company_id, opportunity_id=pk).select_related('sequence')
    return Response(SequenceEnrollmentSerializer(rows, many=True).data)

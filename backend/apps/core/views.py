from django.db.models import Count, Sum
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from datetime import datetime, timedelta
from django.utils import timezone

from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.sites.models import Site
from apps.contracts.models import Contract
from apps.core.models import ActivityLog, Currency
from apps.core.permissions import HasModuleAccess
from apps.core.tenant import get_request_company_id

import logging

logger = logging.getLogger(__name__)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def currencies_list(request):
    """Active currencies, used by the company configuration form."""
    currencies = Currency.objects.filter(is_active=True).values('id', 'code', 'name', 'symbol')
    return Response(list(currencies))


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def dashboard_overview(request):
    """Cockpit opérationnel : argent, opérations et alertes actionnables."""
    from datetime import date, timedelta
    from django.db.models import Sum, Count, Q
    from apps.billing.models import Invoice

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        company = Company.objects.get(id=company_id)
    except Company.DoesNotExist:
        return Response({'error': 'Company not found'}, status=status.HTTP_404_NOT_FOUND)

    today = date.today()
    month_end = (today.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    open_inv = Invoice.objects.filter(
        company=company, document_type='invoice',
        status__in=('open', 'partially_paid', 'overdue'), remaining_amount__gt=0)

    overdue = open_inv.filter(due_date__lt=today).aggregate(
        amount=Sum('remaining_amount'), count=Count('id'))
    due_this_month = open_inv.filter(due_date__gte=today, due_date__lte=month_end).aggregate(
        amount=Sum('remaining_amount'), count=Count('id'))
    total_receivable = open_inv.aggregate(amount=Sum('remaining_amount'))['amount'] or 0

    # Encaissé ce mois-ci (paiements clients).
    from apps.billing.models import Payment
    collected_month = Payment.objects.filter(
        company=company, status='completed',
        payment_date__gte=today.replace(day=1), payment_date__lte=month_end
    ).aggregate(a=Sum('amount'))['a'] or 0

    # Top 5 clients débiteurs.
    top_debtors = list(open_inv.values('contact__id', 'contact__name')
                       .annotate(due=Sum('remaining_amount'), nb=Count('id'))
                       .order_by('-due')[:5])
    top_debtors = [{'id': d['contact__id'], 'name': d['contact__name'],
                    'due': str(d['due'] or 0), 'count': d['nb']} for d in top_debtors]

    # Opérations : passages de la semaine.
    passages = {}
    try:
        from apps.scheduling.models import Appointment
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=6)
        wk = Appointment.objects.filter(company=company, date__gte=week_start, date__lte=week_end)
        passages = {
            'week_total': wk.count(),
            'done': wk.filter(status='done').count(),
            'planned': wk.filter(status='planned').count(),
            'today': Appointment.objects.filter(company=company, date=today).count(),
        }
    except Exception:
        passages = {}

    # Alertes stock.
    stock_alerts = {'low_stock': 0, 'expiring': 0, 'expired': 0}
    try:
        from apps.inventory import services as inv_services
        levels = inv_services.stock_levels(company_id)
        stock_alerts['low_stock'] = sum(1 for l in levels if l['low_stock'])
        lots = inv_services.lot_levels(company_id, within_days=90)
        stock_alerts['expiring'] = sum(1 for e in lots if not e['expired'])
        stock_alerts['expired'] = sum(1 for e in lots if e['expired'])
    except Exception:
        # Le tableau de bord ne doit pas tomber pour une brique secondaire,
        # mais un « pass » muet fait qu'on n'apprend jamais qu'elle est cassée :
        # la tuile affiche 0 et tout le monde la croit exacte.
        logger.exception("Alertes de stock indisponibles pour la société %s", company_id)

    # Rappels de relance commerciale (CRM) du jour et en retard.
    crm_reminders = {'today': 0, 'overdue': 0}
    try:
        from apps.crm.models import OpportunityTask
        open_tasks = OpportunityTask.objects.filter(company_id=company_id, done=False)
        crm_reminders['today'] = open_tasks.filter(due_date=today).count()
        crm_reminders['overdue'] = open_tasks.filter(due_date__lt=today).count()
    except Exception:
        logger.exception("Rappels CRM indisponibles pour la société %s", company_id)

    return Response({
        'money': {
            'overdue_amount': str(overdue['amount'] or 0),
            'overdue_count': overdue['count'] or 0,
            'due_this_month_amount': str(due_this_month['amount'] or 0),
            'due_this_month_count': due_this_month['count'] or 0,
            'total_receivable': str(total_receivable),
            'collected_this_month': str(collected_month),
        },
        'top_debtors': top_debtors,
        'passages': passages,
        'stock_alerts': stock_alerts,
        'crm_reminders': crm_reminders,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def dashboard_stats(request):
    """Get dashboard statistics for the current company"""

    # Resolve and validate the user's company (never trust the raw header).
    company_id = get_request_company_id(request)

    if not company_id:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        company = Company.objects.get(id=company_id)
    except Company.DoesNotExist:
        return Response({'error': 'Company not found'}, status=status.HTTP_404_NOT_FOUND)
    
    # Get statistics for the company
    stats = {
        'companies': 1,  # Current company
        'contacts': Contact.objects.filter(company=company).count(),
        'sites': Site.objects.filter(company=company).count(),
        'contracts': Contract.objects.filter(company=company).count(),
        'revenue_trend': get_revenue_trend(company),
        'contract_distribution': get_contract_distribution(company),
        'invoice_distribution': get_invoice_distribution(company),
    }
    
    return Response(stats)


def get_revenue_trend(company):
    """Get aggregated monthly revenue for the last 6 months"""
    from apps.billing.models import Invoice, accounted_invoices, signed_amount
    from django.db.models.functions import TruncMonth
    
    end_date = timezone.now().date()
    start_date = end_date - timedelta(days=180)
    
    # Query invoices for the last 6 months
    # Toutes les factures qui existent comptablement — y compris celles soldées
    # par un avoir, sans quoi l'avoir resterait seul et creuserait la courbe.
    revenue_data = accounted_invoices(Invoice.objects.filter(
        company=company,
        invoice_date__gte=start_date,
        is_archived=False,
    )).annotate(
        month=TruncMonth('invoice_date')
    ).values('month').annotate(
        # Avoirs en négatif : sans signe, une facture annulée gonflait la
        # courbe deux fois au lieu de la laisser à plat.
        total=signed_amount('total_amount')
    ).order_by('month')
    
    # Format for frontend
    result = []
    current_month = start_date.replace(day=1)
    
    # Create a map of existing data
    data_map = {item['month'].strftime('%Y-%m'): item['total'] for item in revenue_data if item['month']}
    
    # Fill in missing months with 0
    for i in range(7):
        month_key = current_month.strftime('%Y-%m')
        month_label = current_month.strftime('%b')
        
        result.append({
            'month': month_label,
            'amount': data_map.get(month_key, 0)
        })
        
        # Move to next month
        if current_month.month == 12:
            current_month = current_month.replace(year=current_month.year + 1, month=1)
        else:
            current_month = current_month.replace(month=current_month.month + 1)
            
    return result


def get_contract_distribution(company):
    """Get contract status distribution"""
    from apps.contracts.models import Contract
    
    distribution = Contract.objects.filter(
        company=company
    ).values('status').annotate(
        count=Count('id')
    ).order_by('status')
    
    return [
        {'name': item['status'].capitalize(), 'value': item['count']} 
        for item in distribution
    ]


def get_invoice_distribution(company):
    """Get invoice status distribution"""
    from apps.billing.models import Invoice
    
    distribution = Invoice.objects.filter(
        company=company
    ).values('status').annotate(
        count=Count('id')
    ).order_by('status')
    
    # ``status`` est la clé brute : c'est elle qui porte l'identité de la série
    # côté graphique (une couleur suit un statut, jamais son rang dans le tri).
    # ``name`` reste renvoyé pour les clients déjà déployés.
    return [
        {
            'status': item['status'],
            'name': item['status'].replace('_', ' ').capitalize(),
            'value': item['count'],
        }
        for item in distribution
    ]


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def dashboard_activities(request):
    """Get recent activities for the current company"""

    # Resolve and validate the user's company (never trust the raw header).
    company_id = get_request_company_id(request)

    if not company_id:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    
    try:
        company = Company.objects.get(id=company_id)
    except Company.DoesNotExist:
        return Response({'error': 'Company not found'}, status=status.HTTP_404_NOT_FOUND)
    
    # Get recent activities for the company (last 10)
    activities = ActivityLog.objects.filter(company=company).select_related('user').order_by('-timestamp')[:10]
    
    activities_data = []
    for activity in activities:
        activities_data.append({
            'id': activity.id,
            'description': activity.description,
            'activity_type': activity.activity_type,
            'user': {
                'id': activity.user.id,
                'first_name': activity.user.first_name,
                'last_name': activity.user.last_name,
            },
            'timestamp': activity.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
        })
    
    return Response(activities_data)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def serve_protected_media(request, path):
    """
    Sert les fichiers uploadés (MEDIA) derrière l'authentification.

    En production le répertoire /media/ n'est plus exposé publiquement par
    nginx (documents fiscaux, CIN, contrats...). Cette vue vérifie le JWT puis
    délègue l'envoi du fichier à nginx via X-Accel-Redirect (MEDIA_USE_X_ACCEL)
    ou le streame directement en développement.
    """
    import posixpath
    from pathlib import Path

    from django.conf import settings
    from django.http import FileResponse, Http404, HttpResponse
    from urllib.parse import quote

    # Neutralise toute tentative de traversée de répertoire.
    clean = posixpath.normpath(path).lstrip('/')
    if clean != path.rstrip('/') or any(part in ('..', '') for part in clean.split('/')):
        raise Http404

    if getattr(settings, 'MEDIA_USE_X_ACCEL', False):
        response = HttpResponse()
        # Laisse nginx déterminer le Content-Type et servir le fichier.
        del response['Content-Type']
        response['X-Accel-Redirect'] = '/protected-media/' + quote(clean)
        return response

    file_path = Path(settings.MEDIA_ROOT) / clean
    if not file_path.is_file():
        raise Http404
    return FileResponse(open(file_path, 'rb'))

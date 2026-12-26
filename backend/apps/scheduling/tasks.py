from celery import shared_task
from django.utils import timezone


@shared_task
def cancel_overdue_appointments():
    """
    Annule (statut 'cancelled') tous les passages planifiés dont la date est
    dépassée et qui n'ont pas été pointés. Exécutée quotidiennement par Celery
    beat — couvre les passages même si personne n'ouvre le planning.
    """
    from apps.scheduling.models import Appointment
    from apps.scheduling.views import overdue_cancel_update

    today = timezone.now().date()
    # Sociétés qui clôturent leurs passages depuis le web : rien n'est annulé.
    return Appointment.objects.filter(
        status='planned', date__lt=today, check_in_at__isnull=True,
        company__auto_cancel_overdue_passages=True,
    ).update(**overdue_cancel_update())


@shared_task
def send_monthly_client_plannings():
    """
    Envoi automatique du planning du mois suivant aux clients, pour les
    sociétés qui l'ont ACTIVÉ (désactivé par défaut). Exécutée chaque jour :
    rien ne part avant le jour choisi, et les jours suivants ne rattrapent que
    les clients pas encore servis (voir apps.scheduling.client_planning).
    """
    from apps.companies.models import Company
    from apps.scheduling.client_planning import send_due_plannings

    totals = {'sent': 0, 'failed': 0}
    for company in Company.objects.filter(is_active=True).exclude(planning_mail_settings={}):
        result = send_due_plannings(company)
        if result:
            totals['sent'] += result['sent']
            totals['failed'] += result['failed']
    return totals

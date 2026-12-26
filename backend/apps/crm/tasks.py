# backend/apps/crm/tasks.py
"""Tâche quotidienne des séquences de relance commerciale (Celery beat)."""
import logging
from datetime import date

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def run_crm_sequences():
    """
    Exécute les étapes de séquence arrivées à échéance (J+N depuis l'inscription) :
      - étape « email » : envoi automatique via l'email configuré de la société
        (avec pixel de suivi), tracé dans la timeline ;
      - étape « rappel » : crée une tâche à faire aujourd'hui pour l'équipe.

    Une inscription s'arrête d'elle-même quand l'opportunité est gagnée/perdue,
    et se termine quand toutes les étapes ont été exécutées. Chaque étape n'est
    jouée qu'une fois (curseur ``last_step_done``). Idempotent : relancer la
    tâche le même jour ne renvoie rien deux fois.
    """
    from apps.core.emailing import EmailNotConfigured
    from .models import OpportunityTask, SequenceEnrollment
    from .views import _render_email, _send_tracked_email

    today = date.today()
    sent = tasks_created = stopped = 0

    enrollments = (SequenceEnrollment.objects.filter(is_done=False)
                   .select_related('sequence', 'opportunity__contact', 'opportunity__company')
                   .prefetch_related('sequence__steps__email_template'))
    for enr in enrollments:
        opp = enr.opportunity
        # L'affaire est clôturée : la séquence s'arrête toute seule.
        if not opp.is_open:
            enr.is_done = True
            enr.stopped_reason = 'Opportunité clôturée'
            enr.save(update_fields=['is_done', 'stopped_reason', 'updated_at'])
            stopped += 1
            continue

        steps = list(enr.sequence.steps.all())
        for idx, step in enumerate(steps):
            if idx <= enr.last_step_done:
                continue  # déjà exécutée
            if (today - enr.started_on).days < step.day_offset:
                break  # pas encore échue (les suivantes non plus : tri par J+N)

            if step.kind == 'email' and step.email_template:
                if opp.contact and (opp.contact.email or '').strip():
                    try:
                        subject = _render_email(step.email_template.subject, opp, None)
                        body = _render_email(step.email_template.body, opp, None)
                        _send_tracked_email(opp.company, opp, subject, body)
                        sent += 1
                    except (EmailNotConfigured, Exception) as e:  # noqa: BLE001
                        # Email société non configuré / SMTP en panne : on
                        # n'avance pas le curseur, on retentera demain.
                        logger.warning('Séquence %s / opp %s : envoi impossible (%s)',
                                       enr.sequence_id, opp.id, e)
                        break
                # Sans email client : étape sautée (curseur avancé quand même).
            elif step.kind == 'task':
                OpportunityTask.objects.create(
                    company=opp.company, opportunity=opp, contact=opp.contact,
                    title=step.task_title or 'Relance (séquence)',
                    due_date=today, assigned_to=opp.assigned_to,
                )
                tasks_created += 1

            enr.last_step_done = idx
            enr.save(update_fields=['last_step_done', 'updated_at'])

        if enr.last_step_done >= len(steps) - 1:
            enr.is_done = True
            enr.stopped_reason = 'Terminée'
            enr.save(update_fields=['is_done', 'stopped_reason', 'updated_at'])

    logger.info('Séquences CRM : %d emails, %d rappels, %d arrêts.', sent, tasks_created, stopped)
    return {'emails': sent, 'tasks': tasks_created, 'stopped': stopped}

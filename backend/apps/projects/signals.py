# backend/apps/projects/signals.py
"""
Pont entre le terrain et la rentabilité.

Un passage rattaché à un projet et pointé de bout en bout (scan d'entrée et
scan de sortie) produit automatiquement sa ligne de temps. C'est tout l'intérêt
du module : les heures sont déjà collectées sur le terrain, personne n'a à les
ressaisir le dernier jour du mois.

Trois garde-fous :

* **idempotence** — un passage produit au plus une ligne (relation un-à-un) ;
* **non-destruction** — une ligne corrigée à la main (``source`` changée) n'est
  jamais réécrite par un nouveau scan ;
* **réversibilité** — dérattacher un passage de son projet supprime la ligne
  générée, pas les saisies manuelles.
"""
import logging

from django.db.models.signals import post_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)


def sync_appointment_time_entry(appointment):
    """Crée, met à jour ou retire la ligne de temps issue d'un passage.

    Retourne la ligne concernée, ou ``None`` si le passage n'en justifie pas.
    """
    from .models import TimeEntry

    existing = TimeEntry.objects.filter(appointment_id=appointment.id).first()

    # Une ligne reprise à la main sort du pilotage automatique : l'humain a
    # tranché, le scan n'a pas à le contredire.
    if existing and existing.source != 'passage':
        return existing

    duration = appointment.actual_duration_minutes
    eligible = bool(appointment.project_id) and appointment.status != 'cancelled' and duration

    if not eligible:
        if existing:
            existing.delete()
        return None

    if existing:
        # Un temps déjà facturé ne bouge plus : la facture ferait référence à
        # des heures qui ne correspondraient plus à rien.
        if existing.invoice_id:
            return existing
        existing.project_id = appointment.project_id
        existing.minutes = duration
        existing.date = appointment.date
        existing.user_id = appointment.agent_id
        existing.save(update_fields=['project', 'minutes', 'date', 'user', 'updated_at'])
        return existing

    return TimeEntry.objects.create(
        company_id=appointment.company_id,
        project_id=appointment.project_id,
        user_id=appointment.agent_id,
        date=appointment.date,
        minutes=duration,
        source='passage',
        appointment_id=appointment.id,
        note="Passage terrain",
    )


@receiver(post_save, sender='scheduling.Appointment', dispatch_uid='projects_sync_time_entry')
def on_appointment_saved(sender, instance, **kwargs):
    """Synchronise la ligne de temps à chaque écriture du passage.

    Une erreur ici ne doit jamais faire échouer un pointage terrain : l'agent
    est sur place, son scan prime sur la comptabilité analytique.
    """
    try:
        sync_appointment_time_entry(instance)
    except Exception:  # pragma: no cover - garde-fou
        logger.exception("Synchronisation du temps impossible pour le passage %s", instance.pk)

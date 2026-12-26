# backend/apps/hr/attendance.py
"""Consolidation des pointages en journées de travail.

Le calcul répond à une règle simple et volontairement conservatrice : **on paie
le temps de présence, pas la somme des interventions**. Un agent qui pointe à
8 h, réalise deux interventions de 45 minutes et repointe à 17 h a travaillé sa
journée — les trajets, l'attente et la préparation en font partie. Confondre les
deux produirait des paies fausses, et illégales.

Les pointages sont appariés dans l'ordre chronologique (entrée → sortie). Une
entrée sans sortie ne compte aucun temps : mieux vaut une journée visiblement
incomplète, qu'un responsable corrigera, qu'un temps inventé.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.hr.models import AttendanceDay, AttendancePunch


def _local(dt):
    return timezone.localtime(dt) if timezone.is_aware(dt) else dt


def pair_punches(punches):
    """Apparie les pointages en couples (entrée, sortie).

    Renvoie ``(paires, anomalies)``. Les anomalies sont les pointages qui n'ont
    pas trouvé leur pendant : deux entrées d'affilée (oubli de sortie), une
    sortie sans entrée. On les signale plutôt que de les deviner.
    """
    paires, anomalies = [], []
    entree = None

    for p in sorted(punches, key=lambda x: x.punched_at):
        if p.direction == 'in':
            if entree is not None:
                anomalies.append(entree)   # entrée jamais refermée
            entree = p
        else:
            if entree is None:
                anomalies.append(p)        # sortie sans entrée
            else:
                paires.append((entree, p))
                entree = None

    if entree is not None:
        anomalies.append(entree)
    return paires, anomalies


def compute_day(employee, jour, punches=None):
    """Calcule les compteurs d'une journée sans rien enregistrer.

    Renvoie un dict prêt à être appliqué sur ``AttendanceDay``.
    """
    if punches is None:
        debut = timezone.make_aware(datetime.combine(jour, time.min))
        fin = debut + timedelta(days=1)
        punches = list(AttendancePunch.objects.filter(
            employee=employee, punched_at__gte=debut, punched_at__lt=fin,
        ))

    paires, anomalies = pair_punches(punches)

    presence = sum(
        ((sortie.punched_at - entree.punched_at).total_seconds() for entree, sortie in paires),
        0.0,
    )
    minutes_presence = int(presence // 60)

    schedule = employee.schedule
    pause = schedule.break_minutes if schedule else 0
    tolerance = schedule.late_tolerance_minutes if schedule else 0

    # La pause n'est déduite que si la présence la dépasse : sinon une demi-heure
    # de présence deviendrait un temps négatif.
    minutes_travaillees = max(minutes_presence - pause, 0) if minutes_presence > pause else minutes_presence

    premier = min((e.punched_at for e, _ in paires), default=None)
    dernier = max((s.punched_at for _, s in paires), default=None)

    retard = depart_anticipe = heures_sup = 0
    if schedule:
        if premier:
            theorique = timezone.make_aware(datetime.combine(jour, schedule.start_time))
            ecart = int((_local(premier) - _local(theorique)).total_seconds() // 60)
            retard = max(ecart - tolerance, 0)
        if dernier:
            theorique = timezone.make_aware(datetime.combine(jour, schedule.end_time))
            ecart = int((_local(theorique) - _local(dernier)).total_seconds() // 60)
            depart_anticipe = max(ecart - tolerance, 0)

        quotidien = int(schedule.daily_hours * Decimal('60'))
        heures_sup = max(minutes_travaillees - quotidien, 0)

    return {
        'first_in': premier,
        'last_out': dernier,
        'worked_minutes': minutes_travaillees,
        'late_minutes': retard,
        'early_leave_minutes': depart_anticipe,
        'overtime_minutes': heures_sup,
        'anomalies': anomalies,
    }


@transaction.atomic
def rebuild_day(employee, jour):
    """(Re)construit la journée d'un employé depuis ses pointages.

    Une journée déjà validée par un responsable n'est PAS écrasée : sa
    validation est un acte de gestion, pas un état dérivé.
    """
    day, _ = AttendanceDay.objects.get_or_create(
        employee=employee, date=jour,
        defaults={'company_id': employee.company_id},
    )
    if day.is_validated:
        return day

    calcul = compute_day(employee, jour)
    calcul.pop('anomalies', None)
    for champ, valeur in calcul.items():
        setattr(day, champ, valeur)

    # Une journée sans aucune présence n'est pas automatiquement une absence :
    # elle peut être un congé ou un férié, posés ailleurs. On ne requalifie que
    # ce qui était « présent ».
    if day.worked_minutes > 0:
        day.status = 'present'
    elif day.status == 'present':
        day.status = 'absent'
        day.is_paid = False

    day.save()
    return day


def rebuild_range(employee, debut, fin):
    """Reconstruit toutes les journées d'une période (bornes incluses)."""
    jours = []
    jour = debut
    while jour <= fin:
        if employee.is_employed_on(jour):
            jours.append(rebuild_day(employee, jour))
        jour += timedelta(days=1)
    return jours

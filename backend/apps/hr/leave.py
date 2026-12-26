# backend/apps/hr/leave.py
"""Congés : décompte des jours, soldes, effet sur les journées de travail.

Deux règles gouvernent le décompte.

**On ne décompte que les jours ouvrables.** Un congé du vendredi au lundi ne
coûte pas quatre jours à l'employé si le dimanche est son repos et le samedi un
jour férié. Compter les jours calendaires reviendrait à lui prendre des droits
qu'il n'a pas consommés.

**Une demande approuvée écrit les journées.** Sans cela, l'employé apparaîtrait
en absence injustifiée et perdrait sa paie — c'est le lien indispensable entre
la demande et le bulletin.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.hr.models import (
    AttendanceDay, LeaveBalance, LeaveRequest, LeaveType, PublicHoliday,
)


class LeaveError(Exception):
    """Demande de congé irrecevable."""


def _rest_weekdays(schedule):
    """Jours de repos hebdomadaire déduits du régime.

    En 6 jours travaillés, seul le dimanche est chômé ; en 5 jours, samedi et
    dimanche. ``date.weekday()`` : lundi = 0, dimanche = 6.
    """
    if not schedule or schedule.days_per_week >= 7:
        return set()
    if schedule.days_per_week >= 6:
        return {6}
    return {5, 6}


def working_days(employee, debut, fin, leave_type=None):
    """Jours décomptés entre deux dates, bornes incluses.

    Exclut repos hebdomadaires et jours fériés, sauf si le type de congé impose
    de les compter (certains congés exceptionnels se comptent en calendaire).
    """
    if fin < debut:
        raise LeaveError('La date de fin précède la date de début.')

    if leave_type is not None and leave_type.counts_rest_days:
        return Decimal((fin - debut).days + 1)

    repos = _rest_weekdays(employee.schedule)
    feries = set(PublicHoliday.objects.filter(
        company_id=employee.company_id, date__gte=debut, date__lte=fin,
    ).values_list('date', flat=True))

    total = 0
    jour = debut
    while jour <= fin:
        if jour.weekday() not in repos and jour not in feries:
            total += 1
        jour += timedelta(days=1)
    return Decimal(total)


def compute_days(request):
    """Jours à décompter pour une demande, demi-journées comprises."""
    total = working_days(
        request.employee, request.start_date, request.end_date, request.leave_type)
    if total <= 0:
        return Decimal('0')
    # Une demi-journée au départ et une au retour ne peuvent pas se cumuler sur
    # une demande d'une seule journée : elles la ramèneraient à zéro.
    demi = Decimal('0')
    if request.half_day_start:
        demi += Decimal('0.5')
    if request.half_day_end and total > 1:
        demi += Decimal('0.5')
    return max(total - demi, Decimal('0.5'))


def get_balance(employee, leave_type, annee=None):
    """Solde de l'employé, créé à la volée s'il n'existe pas encore."""
    annee = annee or date.today().year
    solde, _ = LeaveBalance.objects.get_or_create(
        employee=employee, leave_type=leave_type, year=annee,
        defaults={'company_id': employee.company_id},
    )
    return solde


def accrue(employee, leave_type, annee=None, as_of=None):
    """Met à jour les droits acquis au prorata des mois travaillés.

    Le congé annuel s'acquiert mois par mois (un jour ouvrable par mois de
    travail effectif). Un employé embauché en septembre n'a donc pas droit à
    l'année pleine.
    """
    annee = annee or date.today().year
    as_of = as_of or date.today()
    solde = get_balance(employee, leave_type, annee)

    if leave_type.monthly_accrual_days <= 0:
        return solde

    debut = max(date(annee, 1, 1), employee.hire_date)
    fin = min(date(annee, 12, 31), as_of)
    if employee.departure_date:
        fin = min(fin, employee.departure_date)
    if fin < debut:
        solde.acquired_days = Decimal('0')
        solde.save(update_fields=['acquired_days', 'updated_at'])
        return solde

    mois = (fin.year - debut.year) * 12 + (fin.month - debut.month) + 1
    acquis = leave_type.monthly_accrual_days * Decimal(mois)
    if leave_type.annual_quota_days > 0:
        acquis = min(acquis, leave_type.annual_quota_days)

    solde.acquired_days = acquis.quantize(Decimal('0.1'))
    solde.save(update_fields=['acquired_days', 'updated_at'])
    return solde


def check_available(request):
    """Vérifie qu'il reste assez de droits. Renvoie le solde concerné.

    Les congés sans quota (maladie, sans solde) ne sont jamais bloqués : on ne
    refuse pas un arrêt maladie parce qu'un compteur est à zéro.
    """
    lt = request.leave_type
    if lt.annual_quota_days <= 0 and lt.monthly_accrual_days <= 0:
        return None

    solde = accrue(request.employee, lt, request.start_date.year)
    jours = request.days_count or compute_days(request)
    if jours > solde.remaining_days:
        raise LeaveError(
            f'Solde insuffisant : {solde.remaining_days} j restants '
            f'pour {jours} j demandés ({lt.name}).')
    return solde


def _overlapping(request):
    """Demandes approuvées ou en attente qui chevauchent la période."""
    qs = LeaveRequest.objects.filter(
        employee=request.employee, status__in=['pending', 'approved'],
        start_date__lte=request.end_date, end_date__gte=request.start_date,
    )
    return qs.exclude(pk=request.pk) if request.pk else qs


@transaction.atomic
def submit(request):
    """Enregistre une demande : calcule les jours et contrôle la recevabilité."""
    if request.end_date < request.start_date:
        raise LeaveError('La date de fin précède la date de début.')
    if _overlapping(request).exists():
        raise LeaveError('Une autre demande couvre déjà tout ou partie de cette période.')

    request.days_count = compute_days(request)
    if request.days_count <= 0:
        raise LeaveError('La période ne contient aucun jour ouvrable.')

    check_available(request)
    request.status = 'pending'
    request.save()
    return request


@transaction.atomic
def approve(request, user=None, note=''):
    """Approuve une demande, débite le solde et écrit les journées.

    L'écriture dans ``AttendanceDay`` est le point essentiel : une journée de
    congé approuvée doit apparaître comme telle, payée ou non selon le type,
    sinon la paie la traitera en absence injustifiée.
    """
    if request.status == 'approved':
        return request
    if request.leave_type.requires_certificate and not request.certificate:
        raise LeaveError(
            f'Un justificatif est requis pour {request.leave_type.name}.')

    if not request.days_count:
        request.days_count = compute_days(request)

    solde = check_available(request)
    if solde is not None:
        solde.taken_days = (solde.taken_days or Decimal('0')) + request.days_count
        solde.save(update_fields=['taken_days', 'updated_at'])

    request.status = 'approved'
    request.decided_by = user
    request.decided_at = timezone.now()
    request.decision_note = note
    request.save()

    _write_attendance(request)
    return request


def _write_attendance(request):
    """Marque les journées couvertes par un congé approuvé."""
    lt = request.leave_type
    statut = 'sick' if lt.cnss_covered and 'MAL' in lt.code.upper() else 'leave'
    repos = _rest_weekdays(request.employee.schedule)
    feries = set(PublicHoliday.objects.filter(
        company_id=request.company_id,
        date__gte=request.start_date, date__lte=request.end_date,
    ).values_list('date', flat=True))

    jour = request.start_date
    while jour <= request.end_date:
        # Les repos et fériés gardent leur nature : un congé ne les consomme pas.
        if jour in feries:
            statut_jour, paye = 'holiday', True
        elif jour.weekday() in repos:
            statut_jour, paye = 'rest', True
        else:
            statut_jour, paye = statut, lt.is_paid

        day, _ = AttendanceDay.objects.get_or_create(
            employee=request.employee, date=jour,
            defaults={'company_id': request.company_id},
        )
        # On ne réécrit pas une journée déjà validée par un responsable.
        if not day.is_validated:
            day.status = statut_jour
            day.is_paid = paye
            day.comment = f'{lt.code} — demande #{request.pk}'
            day.save(update_fields=['status', 'is_paid', 'comment', 'updated_at'])
        jour += timedelta(days=1)


@transaction.atomic
def reject(request, user=None, note=''):
    request.status = 'rejected'
    request.decided_by = user
    request.decided_at = timezone.now()
    request.decision_note = note
    request.save()
    return request


@transaction.atomic
def cancel(request, user=None, note=''):
    """Annule une demande et restitue le solde si elle avait été approuvée."""
    if request.status == 'approved':
        solde = LeaveBalance.objects.filter(
            employee=request.employee, leave_type=request.leave_type,
            year=request.start_date.year,
        ).first()
        if solde:
            solde.taken_days = max(
                (solde.taken_days or Decimal('0')) - request.days_count, Decimal('0'))
            solde.save(update_fields=['taken_days', 'updated_at'])

        # Les journées repassent en absence : elles seront recalculées depuis
        # les pointages, et redeviendront « présent » s'il y en a.
        AttendanceDay.objects.filter(
            employee=request.employee, validated_at__isnull=True,
            date__gte=request.start_date, date__lte=request.end_date,
            status__in=['leave', 'sick'],
        ).update(status='absent', is_paid=False, comment='')

    request.status = 'cancelled'
    request.decided_by = user
    request.decided_at = timezone.now()
    request.decision_note = note
    request.save()
    return request


def sick_leave_split(request):
    """Répartit un arrêt maladie entre carence et prise en charge CNSS.

    La caisse n'indemnise qu'après un délai de carence ; les premiers jours
    restent à la charge de l'employeur ou de l'employé selon la convention. Le
    bulletin doit distinguer les deux, d'où ce découpage.
    """
    lt = request.leave_type
    if not lt.cnss_covered:
        return {'waiting_days': Decimal('0'), 'covered_days': Decimal('0')}

    total = request.days_count or compute_days(request)
    carence = min(Decimal(lt.waiting_days), total)
    return {'waiting_days': carence, 'covered_days': total - carence}


DEFAULT_LEAVE_TYPES = [
    # code, nom, payé, quota annuel, acquisition/mois, justificatif, CNSS, carence
    ('CP', 'Congé annuel payé', True, Decimal('12'), Decimal('1.00'), False, False, 0),
    ('MAL', 'Congé maladie', False, Decimal('0'), Decimal('0'), True, True, 5),
    ('MAT', 'Congé de maternité', False, Decimal('0'), Decimal('0'), True, True, 0),
    ('SS', 'Congé sans solde', False, Decimal('0'), Decimal('0'), False, False, 0),
    ('EXC', 'Congé exceptionnel (événement familial)', True, Decimal('0'), Decimal('0'), False, False, 0),
]


def seed_leave_types(company):
    """Crée les types de congé usuels d'une société tunisienne.

    Valeurs de départ, à ajuster : les conventions collectives majorent souvent
    le congé annuel selon l'ancienneté, et le délai de carence maladie dépend du
    régime. Rien ici n'est figé dans le code.
    """
    crees = []
    for code, nom, paye, quota, accrual, justif, cnss, carence in DEFAULT_LEAVE_TYPES:
        lt, cree = LeaveType.objects.get_or_create(
            company=company, code=code,
            defaults={
                'name': nom, 'is_paid': paye, 'annual_quota_days': quota,
                'monthly_accrual_days': accrual, 'requires_certificate': justif,
                'cnss_covered': cnss, 'waiting_days': carence,
            },
        )
        if cree:
            crees.append(lt)
    return crees

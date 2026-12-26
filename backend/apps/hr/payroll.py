# backend/apps/hr/payroll.py
"""Calcul du bulletin de paie (Tunisie).

Enchaînement, dans cet ordre — il compte, car chaque étape consomme la
précédente :

    1. Temps        jours payés et heures supplémentaires
                    (mois entier par défaut ; depuis le pointage si la
                     société l'a activé — voir ``collect_time``)
    2. Brut         base au prorata + ancienneté + heures sup + primes
    3. Cotisations  part salariale et part patronale, taux versionnés
    4. Imposable    brut − cotisations salariales − frais professionnels
                    − déductions familiales
    5. IRPP         barème progressif annualisé, puis ramené au mois
    6. Net          brut − cotisations − IRPP − avances et retenues

**Aucun taux n'est écrit dans ce fichier.** Cotisations, barème IRPP,
abattements et majorations viennent de la base, versionnés par date d'effet. Un
bulletin de janvier reste ainsi recalculable avec les règles de janvier, même
après une réforme votée en mars — et adapter une loi de finances ne demande pas
de toucher au code.

⚠️ Les valeurs semées par ``seed_payroll_defaults`` sont un point de départ à
faire valider par un comptable avant toute paie réelle.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from apps.hr.models import (
    AttendanceDay, IncomeTaxBracket, Payslip, PayslipLine, PayrollSettings,
    SocialContribution,
)

CENT = Decimal('100')
MILLIME = Decimal('0.001')


class PayrollError(Exception):
    """Bulletin impossible à calculer."""


def _m(value):
    """Arrondit au millime — l'unité légale du dinar."""
    return Decimal(value).quantize(MILLIME, rounding=ROUND_HALF_UP)


def get_settings(company):
    """Paramètres de paie de la société, créés avec les valeurs par défaut."""
    settings, _ = PayrollSettings.objects.get_or_create(company=company)
    return settings


def active_contributions(company, jour):
    """Cotisations en vigueur à cette date.

    Si plusieurs versions d'un même code se chevauchent, la plus récemment
    entrée en vigueur l'emporte : c'est la réforme la plus fraîche qui
    s'applique.
    """
    retenues = {}
    for c in SocialContribution.objects.filter(company=company).order_by('code', 'effective_from'):
        if c.applies_on(jour):
            retenues[c.code] = c
    return list(retenues.values())


def tax_brackets(company, jour):
    """Barème IRPP en vigueur, trié par tranche croissante."""
    versions = IncomeTaxBracket.objects.filter(
        company=company, effective_from__lte=jour,
    ).order_by('-effective_from')
    if not versions.exists():
        return []
    derniere = versions.first().effective_from
    return list(IncomeTaxBracket.objects.filter(
        company=company, effective_from=derniere,
    ).order_by('from_amount'))


# --------------------------------------------------------------------------- #
# 1. Temps
# --------------------------------------------------------------------------- #
def theoretical_working_days(employee, period):
    """Jours ouvrables du mois selon le régime de l'employé.

    Base de la paie quand l'entreprise ne pointe pas : repos hebdomadaires et
    jours fériés exclus, comme pour le décompte d'un congé.
    """
    from datetime import timedelta

    from apps.hr.models import PublicHoliday

    schedule = employee.schedule
    if not schedule:
        return Decimal('0')

    repos = set()
    if schedule.days_per_week < 7:
        repos = {6} if schedule.days_per_week >= 6 else {5, 6}

    feries = set(PublicHoliday.objects.filter(
        company_id=employee.company_id,
        date__gte=period.start_date, date__lte=period.end_date,
    ).values_list('date', flat=True))

    total = 0
    jour = period.start_date
    while jour <= period.end_date:
        if (jour.weekday() not in repos and jour not in feries
                and employee.is_employed_on(jour)):
            total += 1
        jour += timedelta(days=1)
    return Decimal(total)


def collect_time(employee, period, settings=None):
    """Agrège les journées du mois : payées, absences, heures supplémentaires.

    Deux régimes, selon ``PayrollSettings.attendance_drives_pay`` :

    **Sans pointage (défaut).** Le salarié est payé son mois entier ; seules
    les journées explicitement enregistrées comme non payées (congé sans solde,
    absence saisie par un responsable) sont retenues. Beaucoup de clients
    veulent la paie sans imposer un badge à leurs équipes — leur facturer une
    journée d'absence parce que personne n'a pointé serait absurde.

    **Avec pointage.** L'absence de pointage vaut absence. Les heures viennent
    alors de ``AttendanceDay``, jamais des passages : un agent qui a fait deux
    courtes interventions mais pointé sa journée est payé pour sa journée.
    """
    settings = settings or get_settings(employee.company)

    jours = AttendanceDay.objects.filter(
        employee=employee, date__gte=period.start_date, date__lte=period.end_date,
    )

    payes = travailles = absences = 0
    minutes_sup = 0
    for j in jours:
        if j.status in ('rest', 'holiday'):
            continue                      # ni travaillés ni décomptés
        if j.is_paid:
            payes += 1
        else:
            absences += 1
        if j.status == 'present':
            travailles += 1
        minutes_sup += j.overtime_minutes

    if not settings.attendance_drives_pay:
        # Le mois est dû en entier : on ne retient que les absences réellement
        # constatées, jamais les journées simplement dépourvues de pointage.
        ouvrables = theoretical_working_days(employee, period)
        payes = max(ouvrables - Decimal(absences), Decimal('0'))
        travailles = payes
        return {
            'worked_days': payes,
            'paid_days': payes,
            'absence_days': Decimal(absences),
            'overtime_hours': (Decimal(minutes_sup) / Decimal('60')).quantize(Decimal('0.01')),
        }

    return {
        'worked_days': Decimal(travailles),
        'paid_days': Decimal(payes),
        'absence_days': Decimal(absences),
        'overtime_hours': (Decimal(minutes_sup) / Decimal('60')).quantize(Decimal('0.01')),
    }


# --------------------------------------------------------------------------- #
# 2. Brut
# --------------------------------------------------------------------------- #
def compute_gross(employee, period, temps, settings, extras=None):
    """Salaire brut et lignes de gain associées."""
    extras = extras or {}
    schedule = employee.schedule
    lignes = []

    base = Decimal(employee.base_salary or 0)

    # Prorata des absences non payées : un mois de travail = les jours ouvrables
    # théoriques du régime, pas les jours calendaires.
    jours_theoriques = temps['paid_days'] + temps['absence_days']
    retenue_absence = Decimal('0')
    if temps['absence_days'] > 0 and jours_theoriques > 0:
        retenue_absence = _m(base * temps['absence_days'] / jours_theoriques)

    salaire_base = _m(base - retenue_absence)
    lignes.append(('earning', 'BASE', 'Salaire de base', base, None,
                   temps['paid_days'], salaire_base))
    if retenue_absence > 0:
        lignes.append(('deduction', 'ABS', 'Retenue pour absence', base, None,
                       temps['absence_days'], retenue_absence))

    # Prime d'ancienneté, si la convention de la société en prévoit une.
    anciennete = Decimal('0')
    if settings.seniority_bonus_enabled:
        annees = Decimal(employee.seniority_months(period.end_date) // 12)
        taux = min(annees * settings.seniority_rate_per_year, settings.seniority_max_rate)
        if taux > 0:
            anciennete = _m(salaire_base * taux / CENT)
            lignes.append(('earning', 'ANC', "Prime d'ancienneté",
                           salaire_base, taux, annees, anciennete))

    # Heures supplémentaires : le taux horaire découle de la base mensuelle du
    # régime, majoré selon la nature des heures.
    montant_sup = Decimal('0')
    if temps['overtime_hours'] > 0 and schedule and schedule.monthly_hours > 0:
        taux_horaire = base / schedule.monthly_hours
        majoration = (settings.overtime_rate_normal
                      if schedule.weekly_hours >= Decimal('48')
                      else settings.overtime_rate_reduced)
        montant_sup = _m(taux_horaire * temps['overtime_hours'] * (CENT + majoration) / CENT)
        lignes.append(('earning', 'HS', 'Heures supplémentaires',
                       _m(taux_horaire), majoration, temps['overtime_hours'], montant_sup))

    primes = _m(extras.get('bonuses', 0))
    if primes:
        lignes.append(('earning', 'PRIME', extras.get('bonuses_label', 'Primes'),
                       None, None, None, primes))

    nature = _m(extras.get('benefits_in_kind', 0))
    if nature:
        lignes.append(('earning', 'AVN', 'Avantages en nature',
                       None, None, None, nature))

    brut = _m(salaire_base + anciennete + montant_sup + primes + nature)
    return {
        'base_salary': salaire_base,
        'absence_deduction': retenue_absence,
        'seniority_bonus': anciennete,
        'overtime_amount': montant_sup,
        'bonuses': primes,
        'benefits_in_kind': nature,
        'gross_salary': brut,
        'lines': lignes,
    }


# --------------------------------------------------------------------------- #
# 3. Cotisations
# --------------------------------------------------------------------------- #
def compute_contributions(company, brut, jour):
    """Parts salariale et patronale, aux taux en vigueur à cette date."""
    salariales = patronales = Decimal('0')
    lignes = []

    for c in active_contributions(company, jour):
        if c.employee_rate:
            montant = _m(brut * c.employee_rate / CENT)
            salariales += montant
            if c.show_on_payslip:
                lignes.append(('deduction', c.code, c.name, brut, c.employee_rate,
                               None, montant))
        if c.employer_rate:
            montant = _m(brut * c.employer_rate / CENT)
            patronales += montant
            lignes.append(('employer', c.code, f'{c.name} (patronal)', brut,
                           c.employer_rate, None, montant))

    return {
        'employee_contributions': _m(salariales),
        'employer_contributions': _m(patronales),
        'lines': lignes,
    }


# --------------------------------------------------------------------------- #
# 4 & 5. Base imposable et IRPP
# --------------------------------------------------------------------------- #
def compute_taxable_base(employee, brut, cotisations_salariales, settings):
    """Base imposable ANNUELLE — le barème IRPP est annuel.

    Brut annualisé, moins les cotisations sociales, moins l'abattement pour
    frais professionnels (plafonné), moins les déductions pour charges de
    famille.
    """
    brut_annuel = brut * Decimal('12')
    cotis_annuelles = cotisations_salariales * Decimal('12')
    net_social = brut_annuel - cotis_annuelles

    frais = min(
        net_social * settings.professional_expenses_rate / CENT,
        settings.professional_expenses_cap,
    )

    familiales = Decimal('0')
    if employee.is_head_of_family:
        familiales += settings.head_of_family_deduction
    enfants = min(employee.dependent_children, settings.max_deductible_children)
    familiales += settings.child_deduction * Decimal(enfants)
    familiales += settings.parent_deduction * Decimal(employee.dependent_parents)

    return max(_m(net_social - frais - familiales), Decimal('0'))


def compute_income_tax(company, base_annuelle, jour):
    """IRPP mensuel : barème progressif appliqué à l'annuel, puis divisé par 12."""
    tranches = tax_brackets(company, jour)
    if not tranches:
        raise PayrollError(
            "Aucun barème IRPP en vigueur. Lancez « seed_payroll_defaults » "
            "puis faites valider les tranches par votre comptable.")

    impot = Decimal('0')
    for t in tranches:
        if base_annuelle <= t.from_amount:
            break
        plafond = t.to_amount if t.to_amount is not None else base_annuelle
        assiette = min(base_annuelle, plafond) - t.from_amount
        if assiette > 0:
            impot += assiette * t.rate / CENT

    return _m(impot / Decimal('12'))


# --------------------------------------------------------------------------- #
# Bulletin complet
# --------------------------------------------------------------------------- #
@transaction.atomic
def compute_payslip(employee, period, extras=None):
    """Calcule et enregistre le bulletin d'un employé pour une période.

    Un bulletin verrouillé n'est jamais recalculé : il a été remis au salarié et
    déclaré à la CNSS. Une correction passe par un rappel sur le mois suivant,
    comme en comptabilité.
    """
    if period.is_closed:
        raise PayrollError(f'La période {period} est clôturée.')
    if not employee.is_employed_on(period.end_date) and not employee.is_employed_on(period.start_date):
        raise PayrollError(f"{employee.full_name} n'est pas sous contrat sur {period}.")

    existant = Payslip.objects.filter(period=period, employee=employee).first()
    if existant and existant.is_locked:
        raise PayrollError('Ce bulletin est verrouillé.')

    company = employee.company
    settings = get_settings(company)
    jour = period.end_date

    temps = collect_time(employee, period, settings)
    brut = compute_gross(employee, period, temps, settings, extras)
    cotis = compute_contributions(company, brut['gross_salary'], jour)

    base_imposable = compute_taxable_base(
        employee, brut['gross_salary'], cotis['employee_contributions'], settings)
    irpp = compute_income_tax(company, base_imposable, jour)

    extras = extras or {}
    avances = _m(extras.get('advances', 0))
    autres = _m(extras.get('other_deductions', 0))

    net = _m(brut['gross_salary'] - cotis['employee_contributions'] - irpp - avances - autres)
    cout_total = _m(brut['gross_salary'] + cotis['employer_contributions'])

    payslip, _ = Payslip.objects.update_or_create(
        period=period, employee=employee,
        defaults={
            'company': company,
            'worked_days': temps['worked_days'],
            'paid_days': temps['paid_days'],
            'absence_days': temps['absence_days'],
            'overtime_hours': temps['overtime_hours'],
            'base_salary': brut['base_salary'],
            'seniority_bonus': brut['seniority_bonus'],
            'overtime_amount': brut['overtime_amount'],
            'bonuses': brut['bonuses'],
            'benefits_in_kind': brut['benefits_in_kind'],
            'absence_deduction': brut['absence_deduction'],
            'gross_salary': brut['gross_salary'],
            'employee_contributions': cotis['employee_contributions'],
            'employer_contributions': cotis['employer_contributions'],
            'taxable_base': base_imposable,
            'income_tax': irpp,
            'advances': avances,
            'other_deductions': autres,
            'net_salary': net,
            'total_cost': cout_total,
        },
    )

    payslip.lines.all().delete()
    lignes = list(brut['lines']) + list(cotis['lines'])
    lignes.append(('deduction', 'IRPP', 'Impôt sur le revenu (IRPP)',
                   base_imposable, None, None, irpp))
    if avances:
        lignes.append(('deduction', 'AV', 'Avances et acomptes', None, None, None, avances))
    if autres:
        lignes.append(('deduction', 'AUT', 'Autres retenues', None, None, None, autres))

    PayslipLine.objects.bulk_create([
        PayslipLine(payslip=payslip, kind=k, code=code, label=label,
                    base=base, rate=rate, quantity=qte, amount=montant, position=i)
        for i, (k, code, label, base, rate, qte, montant) in enumerate(lignes)
    ])
    return payslip


def compute_period(period, employees=None):
    """Calcule les bulletins de toute une période.

    Un employé en échec n'interrompt pas la série : on rend la liste des erreurs
    pour que le gestionnaire corrige les fiches concernées, plutôt que de perdre
    une paie de cinquante personnes sur un cas.
    """
    from apps.hr.models import Employee

    if employees is None:
        employees = Employee.objects.filter(
            company=period.company, is_active=True,
        ).order_by('last_name')

    bulletins, erreurs = [], []
    for employee in employees:
        try:
            bulletins.append(compute_payslip(employee, period))
        except PayrollError as exc:
            erreurs.append({'employee': employee.full_name, 'error': str(exc)})

    if bulletins and period.status == 'open':
        period.status = 'calculated'
        period.save(update_fields=['status', 'updated_at'])
    return {'payslips': bulletins, 'errors': erreurs}


@transaction.atomic
def close_period(period, user=None):
    """Clôture la période et verrouille ses bulletins."""
    from django.utils import timezone

    if period.is_closed:
        return period
    if not period.payslips.exists():
        raise PayrollError('Aucun bulletin calculé sur cette période.')

    period.payslips.update(is_locked=True)
    period.status = 'closed'
    period.closed_at = timezone.now()
    period.closed_by = user
    period.save(update_fields=['status', 'closed_at', 'closed_by', 'updated_at'])
    return period

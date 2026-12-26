# backend/apps/hr/declarations.py
"""Déclarations sociales : CNSS trimestrielle et déclaration de l'employeur.

Ces états ne sont pas des télédéclarations : ils produisent les montants et le
détail à reporter sur le portail de la caisse. Distinguer les deux importe — un
état qui prétendrait déclarer sans le faire serait plus dangereux qu'utile.

Les chiffres proviennent exclusivement des bulletins de paie **clôturés ou
calculés**, jamais d'un recalcul parallèle : ce qui est déclaré doit être
exactement ce qui a été payé au salarié.
"""
from decimal import Decimal

from django.db.models import Count, Sum

from apps.hr.models import Payslip

# Trimestre → mois couverts.
QUARTER_MONTHS = {1: (1, 2, 3), 2: (4, 5, 6), 3: (7, 8, 9), 4: (10, 11, 12)}


def quarter_of(month):
    return (month - 1) // 3 + 1


def cnss_declaration(company, year, quarter):
    """État CNSS d'un trimestre : assiette, parts salariale et patronale.

    Renvoie le total à verser et le détail par salarié — la caisse demande les
    deux, et le détail permet de vérifier une anomalie sans rouvrir la paie.
    """
    mois = QUARTER_MONTHS.get(quarter)
    if not mois:
        raise ValueError(f'Trimestre invalide : {quarter}')

    bulletins = Payslip.objects.filter(
        company=company, period__year=year, period__month__in=mois,
    ).select_related('employee', 'period')

    agregat = bulletins.aggregate(
        brut=Sum('gross_salary'),
        salariale=Sum('employee_contributions'),
        patronale=Sum('employer_contributions'),
        nb=Count('id'),
    )

    # Un salarié présent sur plusieurs mois ne compte qu'une fois dans
    # l'effectif déclaré.
    effectif = bulletins.values('employee_id').distinct().count()

    par_salarie = {}
    for b in bulletins:
        ligne = par_salarie.setdefault(b.employee_id, {
            'employee': b.employee.full_name,
            'matricule': b.employee.matricule,
            'cnss_number': b.employee.cnss_number,
            'gross': Decimal('0'),
            'employee_share': Decimal('0'),
            'employer_share': Decimal('0'),
            'months': 0,
        })
        ligne['gross'] += b.gross_salary
        ligne['employee_share'] += b.employee_contributions
        ligne['employer_share'] += b.employer_contributions
        ligne['months'] += 1

    # Une fiche sans numéro CNSS bloque la déclaration : autant le dire ici
    # plutôt que de le découvrir sur le portail de la caisse.
    manquants = [l['employee'] for l in par_salarie.values() if not l['cnss_number']]

    salariale = agregat['salariale'] or Decimal('0')
    patronale = agregat['patronale'] or Decimal('0')

    return {
        'company': company.name,
        'year': year,
        'quarter': quarter,
        'months': list(mois),
        'headcount': effectif,
        'payslips': agregat['nb'] or 0,
        'gross_total': agregat['brut'] or Decimal('0'),
        'employee_share': salariale,
        'employer_share': patronale,
        'total_due': salariale + patronale,
        'rows': sorted(par_salarie.values(), key=lambda r: r['employee']),
        'missing_cnss_number': manquants,
    }


def employer_declaration(company, year):
    """Déclaration annuelle de l'employeur : salaires versés et IRPP retenu.

    Récapitule ce qui alimente les annexes déposées sur TEJ. L'app ne produit
    pas encore le fichier XML — voir ``apps.accounting.tej_rs`` pour les
    retenues opérées sur les fournisseurs, qui suivent le même dépôt.
    """
    bulletins = Payslip.objects.filter(
        company=company, period__year=year,
    ).select_related('employee')

    agregat = bulletins.aggregate(
        brut=Sum('gross_salary'), irpp=Sum('income_tax'),
        cotis=Sum('employee_contributions'), net=Sum('net_salary'),
    )

    par_salarie = {}
    for b in bulletins:
        ligne = par_salarie.setdefault(b.employee_id, {
            'employee': b.employee.full_name,
            'matricule': b.employee.matricule,
            'cin': b.employee.cin,
            'gross': Decimal('0'), 'contributions': Decimal('0'),
            'income_tax': Decimal('0'), 'net': Decimal('0'), 'months': 0,
        })
        ligne['gross'] += b.gross_salary
        ligne['contributions'] += b.employee_contributions
        ligne['income_tax'] += b.income_tax
        ligne['net'] += b.net_salary
        ligne['months'] += 1

    return {
        'company': company.name,
        'year': year,
        'headcount': len(par_salarie),
        'gross_total': agregat['brut'] or Decimal('0'),
        'contributions_total': agregat['cotis'] or Decimal('0'),
        'income_tax_total': agregat['irpp'] or Decimal('0'),
        'net_total': agregat['net'] or Decimal('0'),
        'rows': sorted(par_salarie.values(), key=lambda r: r['employee']),
    }


def cnss_amount_for_period(company, period_key):
    """Montant CNSS d'un trimestre, au format attendu par le calendrier fiscal.

    ``period_key`` suit la convention de ``apps.fiscal.deadlines`` : « 2026-T2 ».
    Renvoie ``None`` quand aucun bulletin n'existe — le calendrier affichera
    « non calculé » plutôt qu'un zéro trompeur.
    """
    annee, _, trimestre = period_key.partition('-T')
    if not trimestre:
        return None

    etat = cnss_declaration(company, int(annee), int(trimestre))
    if not etat['payslips']:
        return None
    return etat['total_due']

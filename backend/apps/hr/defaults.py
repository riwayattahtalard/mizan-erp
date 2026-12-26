# backend/apps/hr/defaults.py
"""Paramétrage social et fiscal initial d'une société tunisienne.

⚠️ CES VALEURS SONT UN POINT DE DÉPART, PAS UNE RÉFÉRENCE LÉGALE.

Elles doivent être validées par le comptable de la société avant la première
paie réelle. Trois raisons :

* **Les taux changent** à chaque loi de finances. Le barème IRPP a notamment été
  refondu en profondeur récemment, avec des tranches beaucoup plus progressives
  qu'auparavant.
* **Le taux d'accident du travail dépend de l'activité** : il varie selon le
  risque du secteur. Celui semé ici est un minimum indicatif.
* **La TFP vaut 2 %, sauf pour les industries manufacturières** où elle est
  réduite. Le régime dépend du code d'activité de la société.

Tout est enregistré en base avec une date d'effet : corriger une valeur ne
demande aucune modification de code, et les bulletins déjà émis restent
calculables avec les règles de leur époque.
"""
from datetime import date
from decimal import Decimal

from apps.hr.models import IncomeTaxBracket, PayrollSettings, SocialContribution

# Date d'effet des valeurs semées.
EFFECTIVE_FROM = date(2025, 1, 1)

# code, libellé, taux salarial %, taux patronal %, base, visible sur bulletin
CONTRIBUTIONS = [
    ('CNSS', 'CNSS — régime général', Decimal('9.1800'), Decimal('16.5700'), 'gross', True),
    ('AT', 'Accident du travail', Decimal('0'), Decimal('0.5000'), 'gross', False),
    ('TFP', 'Taxe de formation professionnelle', Decimal('0'), Decimal('2.0000'), 'gross', False),
    ('FOPROLOS', 'Fonds de promotion du logement', Decimal('0'), Decimal('1.0000'), 'gross', False),
    ('CSS', 'Contribution sociale de solidarité', Decimal('1.0000'), Decimal('0'), 'gross', True),
]

# Barème IRPP annuel : (plancher, plafond ou None, taux %)
TAX_BRACKETS = [
    (Decimal('0'), Decimal('5000'), Decimal('0')),
    (Decimal('5000'), Decimal('10000'), Decimal('15')),
    (Decimal('10000'), Decimal('20000'), Decimal('25')),
    (Decimal('20000'), Decimal('30000'), Decimal('30')),
    (Decimal('30000'), Decimal('40000'), Decimal('33')),
    (Decimal('40000'), Decimal('50000'), Decimal('36')),
    (Decimal('50000'), Decimal('70000'), Decimal('38')),
    (Decimal('70000'), None, Decimal('40')),
]


def seed_payroll_defaults(company, effective_from=None, force=False):
    """Sème cotisations, barème IRPP et paramètres de paie d'une société.

    Idempotent : ne recrée rien qui existe déjà pour la même date d'effet, sauf
    ``force``. Renvoie le compte de ce qui a été créé.
    """
    jour = effective_from or EFFECTIVE_FROM
    cree = {'contributions': 0, 'brackets': 0, 'settings': False}

    for code, nom, salarial, patronal, base, visible in CONTRIBUTIONS:
        _, nouveau = SocialContribution.objects.get_or_create(
            company=company, code=code, effective_from=jour,
            defaults={
                'name': nom, 'employee_rate': salarial, 'employer_rate': patronal,
                'base': base, 'show_on_payslip': visible,
                'notes': 'Valeur par défaut — à faire valider par le comptable.',
            },
        )
        cree['contributions'] += int(nouveau)

    if force:
        IncomeTaxBracket.objects.filter(company=company, effective_from=jour).delete()
    if not IncomeTaxBracket.objects.filter(company=company, effective_from=jour).exists():
        IncomeTaxBracket.objects.bulk_create([
            IncomeTaxBracket(company=company, from_amount=plancher, to_amount=plafond,
                             rate=taux, effective_from=jour)
            for plancher, plafond, taux in TAX_BRACKETS
        ])
        cree['brackets'] = len(TAX_BRACKETS)

    _, nouveau = PayrollSettings.objects.get_or_create(company=company)
    cree['settings'] = nouveau
    return cree

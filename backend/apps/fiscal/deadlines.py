# backend/apps/fiscal/deadlines.py
"""Calendrier des échéances fiscales et sociales de la société (Tunisie).

Le calendrier n'est pas stocké : il est CALCULÉ à partir de la date du jour et
du profil fiscal de la société (``taxpayer_type``, ``is_vat_registered``,
``has_employees``). Seuls les dépôts effectués sont persistés, via
``apps.fiscal.models.ObligationFiling``.

Le montant n'est rempli que lorsqu'on sait le calculer depuis les données de
l'app : la déclaration mensuelle (TVA, timbre, RS opérée, TCL) depuis la
comptabilité, et la CNSS depuis les bulletins de paie. Les obligations assises
sur l'exercice précédent (acomptes provisionnels, IS) restent sans montant —
l'app ne calcule pas l'impôt sur les sociétés. Mieux vaut une échéance affichée
sans montant qu'une échéance oubliée.

⚠️ Aide au suivi, pas une télédéclaration. Les dates sont celles du droit commun
et peuvent différer selon le régime (forfaitaire, export total, exercice
décalé). Le tableau ``OBLIGATIONS`` est volontairement lisible pour être ajusté
sans toucher au reste du code.
"""
from calendar import monthrange
from datetime import date, timedelta

# Fenêtre de calcul : on remonte assez loin pour qu'une déclaration oubliée
# reste visible en rouge, mais pas au point de noyer le tableau de bord sous des
# mois d'historique jamais pointé (2 à 3 occurrences mensuelles en retard max).
DEFAULT_LOOKBACK_DAYS = 75
DEFAULT_HORIZON_DAYS = 45

# En dessous de ce délai, l'échéance passe en « urgent ».
URGENT_DAYS = 7

# Le calcul du montant de la déclaration mensuelle coûte quelques agrégats ;
# on ne le fait que pour les occurrences non déposées les plus proches.
MAX_COMPUTED_AMOUNTS = 4


def _clamp_day(year, month, day):
    """Renvoie la date (year, month, day) en bornant au dernier jour du mois."""
    return date(year, month, min(day, monthrange(year, month)[1]))


def _add_months(year, month, delta):
    index = (year * 12 + (month - 1)) + delta
    return index // 12, index % 12 + 1


def _ordinal(n):
    return '1ᵉʳ' if n == 1 else f'{n}ᵉ'


def _month_label(year, month):
    names = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin',
             'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']
    return f"{names[month - 1]} {year}"


# --------------------------------------------------------------------------- #
# Générateurs d'occurrences
#
# Chaque générateur reçoit (company, start, end) et renvoie des dicts bruts
# {period_key, period_label, due_date}. Le statut, le montant et le tri sont
# ajoutés ensuite par ``upcoming_obligations``.
# --------------------------------------------------------------------------- #
def _monthly_tax_occurrences(company, start, end):
    """Déclaration mensuelle : période = mois M, dépôt le mois suivant.

    Personnes physiques : le 15 du mois suivant. Personnes morales : le 28.
    """
    limit_day = 15 if company.taxpayer_type == 'physique' else 28
    year, month = _add_months(start.year, start.month, -1)
    while True:
        due_year, due_month = _add_months(year, month, 1)
        due = _clamp_day(due_year, due_month, limit_day)
        if due > end:
            break
        if due >= start:
            yield {
                'period_key': f'{year}-{month:02d}',
                'period_label': _month_label(year, month),
                'due_date': due,
            }
        year, month = _add_months(year, month, 1)


def _cnss_occurrences(company, start, end):
    """Déclaration CNSS trimestrielle : dans les 15 jours suivant le trimestre."""
    year = start.year - 1
    while year <= end.year + 1:
        for quarter in (1, 2, 3, 4):
            due = _clamp_day(*_add_months(year, quarter * 3, 1), 15)
            if start <= due <= end:
                yield {
                    'period_key': f'{year}-T{quarter}',
                    'period_label': f'{_ordinal(quarter)} trimestre {year}',
                    'due_date': due,
                }
        year += 1


def _advance_payment_occurrences(company, start, end):
    """Acomptes provisionnels : 3 × 30 % de l'impôt de l'année précédente.

    Échéances de droit commun pour un exercice clos au 31 décembre : 25 juin,
    25 septembre, 25 décembre.
    """
    year = start.year - 1
    while year <= end.year + 1:
        for index, month in enumerate((6, 9, 12), start=1):
            due = date(year, month, 25)
            if start <= due <= end:
                yield {
                    'period_key': f'{year}-A{index}',
                    'period_label': f'{_ordinal(index)} acompte {year}',
                    'due_date': due,
                }
        year += 1


def _annual_tax_occurrences(company, start, end):
    """Déclaration annuelle des revenus / de l'impôt sur les sociétés.

    Personnes morales (exercice clos au 31/12) : 25 mars. Personnes physiques
    exerçant une activité commerciale : 25 avril. Un exercice décalé décale
    d'autant l'échéance — à ajuster si la société est dans ce cas.
    """
    month = 3 if company.taxpayer_type == 'morale' else 4
    for year in range(start.year - 1, end.year + 2):
        due = date(year, month, 25)
        if start <= due <= end:
            # La déclaration déposée en année N porte sur l'exercice N-1.
            yield {
                'period_key': f'{year - 1}',
                'period_label': f'exercice {year - 1}',
                'due_date': due,
            }


def _tej_rs_occurrences(company, start, end):
    """Dépôt TEJ des certificats de retenue à la source opérée sur les fournisseurs.

    Obligatoire pour toutes les entreprises depuis le 1ᵉʳ janvier 2026, avant la
    fin du mois qui suit celui du paiement (sanction : 30 % du montant retenu).
    Le fichier XML se génère depuis la déclaration mensuelle (bouton « Export
    TEJ »), voir ``apps.accounting.tej_rs``.
    """
    year, month = _add_months(start.year, start.month, -1)
    while True:
        due_year, due_month = _add_months(year, month, 1)
        due = _clamp_day(due_year, due_month, 31)  # dernier jour du mois suivant
        if due > end:
            break
        if due >= start and (year, month) >= (2026, 1):
            yield {
                'period_key': f'{year}-{month:02d}',
                'period_label': _month_label(year, month),
                'due_date': due,
            }
        year, month = _add_months(year, month, 1)


def _employer_declaration_occurrences(company, start, end):
    """Déclaration de l'employeur (annexes des retenues à la source) : 30 avril.

    Se dépose désormais par voie électronique sur la plateforme TEJ. L'app sait
    produire le fichier XML des certificats de retenue : voir
    ``apps.accounting.tej_rs`` et l'export « TEJ RS » du module comptabilité.
    """
    for year in range(start.year - 1, end.year + 2):
        due = date(year, 4, 30)
        if start <= due <= end:
            yield {
                'period_key': f'{year - 1}',
                'period_label': f'exercice {year - 1}',
                'due_date': due,
            }


# --------------------------------------------------------------------------- #
# Table des obligations
# --------------------------------------------------------------------------- #
OBLIGATIONS = [
    {
        'code': 'monthly_tax',
        'label': 'Déclaration mensuelle des impôts',
        'short_label': 'TVA & taxes',
        'detail': 'TVA, droit de timbre, retenues à la source, TCL, TFP, FOPROLOS',
        'occurrences': _monthly_tax_occurrences,
        'applies': lambda company: True,
        'link': '/accounting?tab=monthly',
    },
    {
        'code': 'tej_rs',
        'label': 'Dépôt TEJ des certificats de retenue à la source',
        'short_label': 'TEJ / RS',
        'detail': 'Fichier XML des retenues opérées sur les fournisseurs — sanction : 30 % du montant retenu',
        'occurrences': _tej_rs_occurrences,
        'applies': lambda company: True,
        'link': '/accounting?tab=monthly',
    },
    {
        'code': 'cnss',
        'label': 'Déclaration CNSS',
        'short_label': 'CNSS',
        'detail': 'Déclaration trimestrielle des salaires — montant non calculé (pas de module paie)',
        'occurrences': _cnss_occurrences,
        'applies': lambda company: company.has_employees,
        'link': None,
    },
    {
        'code': 'advance_payment',
        'label': 'Acompte provisionnel',
        'short_label': 'Acompte',
        'detail': "30 % de l'impôt de l'année précédente",
        'occurrences': _advance_payment_occurrences,
        'applies': lambda company: True,
        'link': None,
    },
    {
        'code': 'annual_tax',
        'label': "Déclaration annuelle d'impôt",
        'short_label': 'IS / IR',
        'detail': "Déclaration de l'impôt sur les sociétés ou des revenus",
        'occurrences': _annual_tax_occurrences,
        'applies': lambda company: True,
        'link': '/accounting?tab=income',
    },
    {
        'code': 'employer_declaration',
        'label': "Déclaration de l'employeur",
        'short_label': 'Employeur',
        'detail': 'Récapitulatif annuel des sommes versées et des retenues opérées',
        'occurrences': _employer_declaration_occurrences,
        'applies': lambda company: company.has_employees,
        'link': '/accounting?tab=monthly',
    },
]

OBLIGATIONS_BY_CODE = {rule['code']: rule for rule in OBLIGATIONS}


# --------------------------------------------------------------------------- #
# API du module
# --------------------------------------------------------------------------- #
def _status(due_date, today, filed):
    if filed:
        return 'filed'
    if due_date < today:
        return 'overdue'
    if (due_date - today).days <= URGENT_DAYS:
        return 'urgent'
    return 'upcoming'


_STATUS_ORDER = {'overdue': 0, 'urgent': 1, 'upcoming': 2, 'filed': 3}


def _monthly_tax_amount(company, period_key):
    """Montant à payer de la déclaration mensuelle, calculé depuis les données."""
    from apps.accounting.services import reports as report_services

    year, month = period_key.split('-')
    report = report_services.monthly_tax_declaration(company, int(year), int(month))
    return report['total_a_payer']


def _cnss_amount(company, period_key):
    """Montant CNSS d'un trimestre, depuis les bulletins de paie.

    Renvoie ``None`` tant qu'aucune paie n'a été calculée : le calendrier
    affiche alors « non calculé », ce qui est honnête, plutôt qu'un zéro qui
    ferait croire qu'il n'y a rien à verser.
    """
    from apps.hr.declarations import cnss_amount_for_period

    return cnss_amount_for_period(company, period_key)


# Outil de calcul du montant, par code d'obligation. Une obligation absente de
# cette table reste sans montant — c'est le cas des acomptes provisionnels, qui
# dépendent de l'impôt de l'exercice précédent.
_AMOUNT_RESOLVERS = {
    'monthly_tax': _monthly_tax_amount,
    'cnss': _cnss_amount,
}


def upcoming_obligations(
    company,
    as_of=None,
    lookback_days=DEFAULT_LOOKBACK_DAYS,
    horizon_days=DEFAULT_HORIZON_DAYS,
    with_amounts=True,
):
    """Liste les échéances légales de la société autour de la date du jour.

    Renvoie les occurrences dont la date limite tombe dans la fenêtre
    [as_of - lookback_days, as_of + horizon_days], les non déposées en retard
    d'abord. Une occurrence déjà déposée n'est conservée que si elle est encore
    récente (elle sert d'accusé « fait », pas d'historique).
    """
    from apps.fiscal.models import ObligationFiling

    today = as_of or date.today()
    start = today - timedelta(days=lookback_days)
    end = today + timedelta(days=horizon_days)

    # Ne jamais réclamer une déclaration antérieure à l'ouverture du dossier
    # dans l'app : elle a été traitée ailleurs, et l'afficher en rouge ne ferait
    # que discréditer le widget.
    if company.created_at:
        start = max(start, company.created_at.date())

    filings = {
        (f.code, f.period_key): f
        for f in ObligationFiling.objects.filter(
            company=company, due_date__gte=start, due_date__lte=end,
        )
    }

    items = []
    for rule in OBLIGATIONS:
        if not rule['applies'](company):
            continue
        for occurrence in rule['occurrences'](company, start, end):
            filing = filings.get((rule['code'], occurrence['period_key']))
            items.append({
                'code': rule['code'],
                'label': rule['label'],
                'short_label': rule['short_label'],
                'detail': rule['detail'],
                'link': rule['link'],
                'period_key': occurrence['period_key'],
                'period_label': occurrence['period_label'],
                'due_date': occurrence['due_date'].isoformat(),
                'days_left': (occurrence['due_date'] - today).days,
                'status': _status(occurrence['due_date'], today, filing),
                'filed_at': filing.filed_at.isoformat() if filing else None,
                'reference': filing.reference if filing else '',
                'amount': float(filing.amount_paid) if filing and filing.amount_paid is not None else None,
                'amount_source': 'filed' if filing and filing.amount_paid is not None else None,
            })

    items.sort(key=lambda item: (_STATUS_ORDER[item['status']], item['due_date']))

    # Montants calculés, pour les obligations que l'app sait chiffrer, et
    # seulement sur les occurrences encore à faire (les plus proches d'abord).
    if with_amounts:
        computed = 0
        for item in items:
            if computed >= MAX_COMPUTED_AMOUNTS:
                break
            resolver = _AMOUNT_RESOLVERS.get(item['code'])
            if resolver is None or item['status'] == 'filed':
                continue
            try:
                montant = resolver(company, item['period_key'])
                if montant is not None:
                    item['amount'] = float(montant)
                    item['amount_source'] = 'computed'
            except Exception:
                # Une période sans données exploitables ne doit jamais faire
                # disparaître l'échéance du tableau de bord.
                item['amount'] = None
            computed += 1

    summary = {
        'overdue': sum(1 for i in items if i['status'] == 'overdue'),
        'urgent': sum(1 for i in items if i['status'] == 'urgent'),
        'upcoming': sum(1 for i in items if i['status'] == 'upcoming'),
        'filed': sum(1 for i in items if i['status'] == 'filed'),
        'amount_due': sum(
            i['amount'] for i in items
            if i['status'] != 'filed' and i['amount'] is not None
        ),
    }
    summary['is_compliant'] = summary['overdue'] == 0

    return {
        'as_of': today.isoformat(),
        'taxpayer_type': company.taxpayer_type,
        'obligations': items,
        'summary': summary,
    }

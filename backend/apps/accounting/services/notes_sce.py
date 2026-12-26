# backend/apps/accounting/services/notes_sce.py
"""
Notes aux états financiers (NC 01).

Le bilan et l'état de résultat donnent des totaux ; les notes disent d'où ils
viennent. La norme tunisienne les rend obligatoires au dépôt, et c'est ce que
lit d'abord un banquier ou un contrôleur : le détail des immobilisations, l'âge
des créances, la composition des capitaux propres.

Toutes les notes produites ici sont **calculées depuis le grand livre et les
registres** — aucune saisie, donc aucune divergence possible avec les états
financiers. Deux notes échappent par nature au calcul et restent à la plume de
celui qui arrête les comptes :

- les **engagements hors bilan** (cautions, nantissements, litiges) ;
- les **événements postérieurs à la clôture**.

Elles sont donc présentées comme des rubriques à compléter, jamais inventées.
"""
from decimal import Decimal

from django.db.models import Sum

from apps.core.money import to_millime
from apps.accounting.services.bilan_sce import fiscal_year_bounds

import logging

logger = logging.getLogger(__name__)

ZERO = Decimal('0.000')


def _sum(rows, field):
    return to_millime(sum((row[field] for row in rows), ZERO))


def note_methodes(company, start, end):
    """Note 1 — règles de présentation et méthodes comptables retenues."""
    return {
        'key': 'methodes',
        'title': 'Note 1 — Règles de présentation et méthodes comptables',
        'kind': 'text',
        'paragraphs': [
            "Les états financiers sont établis conformément au Système Comptable "
            "des Entreprises tunisien (loi n° 96-112) et à la norme comptable "
            "générale NC 01.",
            "Les montants sont exprimés en dinars tunisiens et arrondis au "
            "millime. La comptabilité est tenue en partie double, chaque "
            "écriture étant équilibrée à l'enregistrement.",
            "Les immobilisations sont comptabilisées à leur coût d'acquisition "
            "et amorties selon le mode linéaire, avec prorata temporis à compter "
            "de la date de mise en service.",
            "Les créances et les dettes sont inscrites pour leur valeur "
            "nominale. Les soldes de tiers sont présentés au bilan selon leur "
            "sens réel : un client créditeur figure au passif, un fournisseur "
            "débiteur à l'actif.",
            "Le droit de timbre n'étant pas restituable, il ne figure pas sur "
            "les avoirs émis.",
        ],
    }


def note_immobilisations(company, start, end):
    """Note 2 — mouvements des immobilisations et des amortissements."""
    from apps.accounting.models import FixedAsset

    assets = (FixedAsset.objects.filter(company=company)
              .exclude(status='draft')
              .prefetch_related('depreciation_lines'))

    rows = []
    for asset in assets:
        acquired_in_period = start <= asset.in_service_date <= end
        disposed_in_period = bool(asset.disposal_date and start <= asset.disposal_date <= end)
        if asset.disposal_date and asset.disposal_date < start:
            continue          # déjà sorti avant la période

        gross = to_millime(asset.acquisition_cost)
        lines = list(asset.depreciation_lines.all())
        opening_depreciation = to_millime(sum(
            (line.amount for line in lines
             if line.journal_entry_id and line.period_end < start), ZERO))
        period_depreciation = to_millime(sum(
            (line.amount for line in lines
             if line.journal_entry_id and start <= line.period_end <= end), ZERO))

        rows.append({
            'reference': asset.reference,
            'name': asset.name,
            'account': asset.asset_account.code,
            'in_service_date': asset.in_service_date,
            'duration_years': asset.duration_years,
            'gross_opening': ZERO if acquired_in_period else gross,
            'acquisitions': gross if acquired_in_period else ZERO,
            'disposals': gross if disposed_in_period else ZERO,
            'gross_closing': ZERO if disposed_in_period else gross,
            'depreciation_opening': opening_depreciation,
            'depreciation_charge': period_depreciation,
            'depreciation_closing': to_millime(opening_depreciation + period_depreciation),
            'net_closing': ZERO if disposed_in_period else to_millime(
                gross - opening_depreciation - period_depreciation),
        })

    return {
        'key': 'immobilisations',
        'title': 'Note 2 — Immobilisations et amortissements',
        'kind': 'table',
        'columns': [
            ('name', 'Immobilisation'), ('account', 'Compte'),
            ('in_service_date', 'Mise en service'), ('duration_years', 'Durée'),
            ('gross_opening', 'Brut à l\'ouverture'), ('acquisitions', 'Acquisitions'),
            ('disposals', 'Cessions'), ('gross_closing', 'Brut à la clôture'),
            ('depreciation_closing', 'Amortissements cumulés'), ('net_closing', 'Valeur nette'),
        ],
        'money_columns': ['gross_opening', 'acquisitions', 'disposals', 'gross_closing',
                          'depreciation_opening', 'depreciation_charge',
                          'depreciation_closing', 'net_closing'],
        'rows': rows,
        'totals': {field: _sum(rows, field) for field in (
            'gross_opening', 'acquisitions', 'disposals', 'gross_closing',
            'depreciation_opening', 'depreciation_charge', 'depreciation_closing',
            'net_closing')},
        'empty_message': "Aucune immobilisation enregistrée sur la période.",
    }


def note_stocks(company, start, end):
    """Note 3 — stocks valorisés au coût unitaire moyen pondéré."""
    from apps.accounting.services import stock_valuation

    valuation = stock_valuation.stock_value(company, end)
    return {
        'key': 'stocks',
        'title': 'Note 3 — Stocks',
        'kind': 'table',
        'columns': [('article', 'Article'), ('quantity', 'Quantité'),
                    ('unit_cost', 'CUMP'), ('value', 'Valeur')],
        'money_columns': ['unit_cost', 'value'],
        'rows': valuation['rows'],
        'totals': {'value': valuation['total']},
        'empty_message': "Aucun stock valorisé à la clôture.",
    }


def note_creances(company, start, end):
    """Note 4 — créances clients par antériorité."""
    from apps.accounting.services import reports

    aged = reports.aged_balance(company, end)
    buckets = aged.get('buckets', [])
    labels = {'not_due': 'Non échu', 'd0_30': '0-30 j', 'd31_60': '31-60 j',
              'd61_90': '61-90 j', 'd90_plus': 'Plus de 90 j'}
    rows = [{'partner': row['partner'],
             **{b: to_millime(row.get(b)) for b in buckets},
             'total': to_millime(row.get('total'))}
            for row in aged.get('rows', [])]

    return {
        'key': 'creances',
        'title': 'Note 4 — Clients et comptes rattachés (par antériorité)',
        'kind': 'table',
        'columns': [('partner', 'Client')] + [(b, labels.get(b, b)) for b in buckets]
                   + [('total', 'Total')],
        'money_columns': list(buckets) + ['total'],
        'rows': rows,
        'totals': {**{b: _sum(rows, b) for b in buckets}, 'total': _sum(rows, 'total')},
        'empty_message': "Aucune créance client à la clôture.",
        'comment': "L'antériorité se calcule sur la date d'échéance : c'est elle "
                   "qui dit si une créance est douteuse, pas son ancienneté.",
    }


def note_dettes_fournisseurs(company, start, end):
    """Note 5 — dettes fournisseurs à la clôture."""
    from apps.purchasing.models import PurchaseInvoice

    invoices = (PurchaseInvoice.objects
                .filter(company=company, invoice_date__lte=end, remaining_amount__gt=0)
                .exclude(status='cancelled')
                .select_related('supplier')
                .order_by('supplier__name', 'invoice_date'))

    by_supplier = {}
    for invoice in invoices:
        name = invoice.supplier.get_display_name()
        bucket = by_supplier.setdefault(name, {'partner': name, 'count': 0,
                                               'total': ZERO, 'remaining': ZERO})
        bucket['count'] += 1
        bucket['total'] += to_millime(invoice.total_amount)
        bucket['remaining'] += to_millime(invoice.remaining_amount)

    rows = [{**row, 'total': to_millime(row['total']),
             'remaining': to_millime(row['remaining'])}
            for row in by_supplier.values()]
    return {
        'key': 'dettes_fournisseurs',
        'title': 'Note 5 — Fournisseurs et comptes rattachés',
        'kind': 'table',
        'columns': [('partner', 'Fournisseur'), ('count', 'Factures'),
                    ('total', 'Total facturé'), ('remaining', 'Reste dû')],
        'money_columns': ['total', 'remaining'],
        'rows': rows,
        'totals': {'total': _sum(rows, 'total'), 'remaining': _sum(rows, 'remaining')},
        'empty_message': "Aucune dette fournisseur à la clôture.",
    }


def note_capitaux_propres(company, start, end):
    """Note 6 — composition et mouvements des capitaux propres."""
    from apps.accounting.models import JournalEntryLine
    from apps.accounting.services import reports

    def balance(date_to):
        rows = (JournalEntryLine.objects
                .filter(entry__company=company, entry__is_posted=True,
                        entry__date__lte=date_to, account__account_class=1)
                .values('account__code', 'account__name')
                .annotate(debit=Sum('debit'), credit=Sum('credit')))
        return {r['account__code']: (r['account__name'],
                                     to_millime(r['credit']) - to_millime(r['debit']))
                for r in rows}

    opening = balance(start)
    closing = balance(end)

    rows = []
    for code in sorted(set(opening) | set(closing)):
        name = closing.get(code, opening.get(code, ('', ZERO)))[0]
        before = opening.get(code, ('', ZERO))[1]
        after = closing.get(code, ('', ZERO))[1]
        if before == ZERO and after == ZERO:
            continue
        rows.append({'code': code, 'name': name, 'opening': before,
                     'movement': to_millime(after - before), 'closing': after})

    resultat = reports.balance_sheet(company, end).get('resultat_exercice', ZERO)
    return {
        'key': 'capitaux_propres',
        'title': 'Note 6 — Capitaux propres',
        'kind': 'table',
        'columns': [('code', 'Compte'), ('name', 'Intitulé'), ('opening', 'À l\'ouverture'),
                    ('movement', 'Mouvements'), ('closing', 'À la clôture')],
        'money_columns': ['opening', 'movement', 'closing'],
        'rows': rows,
        'totals': {'opening': _sum(rows, 'opening'), 'movement': _sum(rows, 'movement'),
                   'closing': _sum(rows, 'closing')},
        'empty_message': "Aucun mouvement sur les capitaux propres.",
        'comment': f"Le résultat de l'exercice ({resultat} DT) s'ajoute à ces soldes "
                   f"tant qu'il n'a pas été affecté par l'assemblée.",
    }


def note_etat_personnel(company, start, end):
    """Note 7 — dettes envers l'État et le personnel."""
    from apps.accounting.models import JournalEntryLine

    rows = (JournalEntryLine.objects
            .filter(entry__company=company, entry__is_posted=True, entry__date__lte=end,
                    account__code__regex=r'^4[23]')
            .values('account__code', 'account__name')
            .annotate(debit=Sum('debit'), credit=Sum('credit'))
            .order_by('account__code'))

    detail = []
    for row in rows:
        balance = to_millime(row['credit']) - to_millime(row['debit'])
        if balance == ZERO:
            continue
        detail.append({'code': row['account__code'], 'name': row['account__name'],
                       'amount': balance})

    return {
        'key': 'etat_personnel',
        'title': "Note 7 — État, organismes sociaux et personnel",
        'kind': 'table',
        'columns': [('code', 'Compte'), ('name', 'Intitulé'), ('amount', 'Solde créditeur')],
        'money_columns': ['amount'],
        'rows': detail,
        'totals': {'amount': _sum(detail, 'amount')},
        'empty_message': "Aucune dette fiscale ou sociale à la clôture.",
        'comment': "Un solde débiteur (TVA déductible, retenue subie) apparaît en "
                   "négatif : c'est une créance sur l'État, présentée à l'actif du bilan.",
    }


def note_revenus(company, start, end):
    """Note 8 — revenus par nature."""
    from apps.accounting.models import JournalEntryLine

    rows = (JournalEntryLine.objects
            .filter(entry__company=company, entry__is_posted=True,
                    entry__date__gte=start, entry__date__lte=end,
                    account__account_class=7)
            .exclude(entry__is_closing=True)
            .values('account__code', 'account__name')
            .annotate(debit=Sum('debit'), credit=Sum('credit'))
            .order_by('account__code'))

    detail = []
    for row in rows:
        amount = to_millime(row['credit']) - to_millime(row['debit'])
        if amount == ZERO:
            continue
        detail.append({'code': row['account__code'], 'name': row['account__name'],
                       'amount': amount})

    return {
        'key': 'revenus',
        'title': 'Note 8 — Revenus par nature',
        'kind': 'table',
        'columns': [('code', 'Compte'), ('name', 'Nature'), ('amount', 'Montant')],
        'money_columns': ['amount'],
        'rows': detail,
        'totals': {'amount': _sum(detail, 'amount')},
        'empty_message': "Aucun produit sur la période.",
    }


def note_personnel(company, start, end):
    """Note 9 — charges de personnel et effectif."""
    from apps.accounting.models import JournalEntryLine

    charges = (JournalEntryLine.objects
               .filter(entry__company=company, entry__is_posted=True,
                       entry__date__gte=start, entry__date__lte=end,
                       account__code__startswith='64')
               .exclude(entry__is_closing=True)
               .aggregate(debit=Sum('debit'), credit=Sum('credit')))
    total = to_millime(charges['debit']) - to_millime(charges['credit'])

    headcount = payslips = ZERO
    try:
        from apps.hr.models import Employee, Payslip

        headcount = Employee.objects.filter(
            company=company, hire_date__lte=end).exclude(
            end_date__lt=start).count() if hasattr(Employee, 'end_date') else \
            Employee.objects.filter(company=company, hire_date__lte=end).count()
        payslips = Payslip.objects.filter(
            company=company, period__year__gte=start.year, period__year__lte=end.year).count()
    except Exception:                       # module RH absent ou modèle différent
        # La note sortira sans l'effectif plutôt que pas du tout — mais une
        # annexe comptable incomplète en silence est un mauvais service rendu
        # au comptable qui la signe.
        logger.exception(
            "Note 9 (charges de personnel) : effectif et bulletins indisponibles")

    return {
        'key': 'personnel',
        'title': 'Note 9 — Charges de personnel',
        'kind': 'table',
        'columns': [('label', 'Libellé'), ('amount', 'Montant')],
        'money_columns': ['amount'],
        'rows': [
            {'label': 'Charges de personnel comptabilisées (compte 64)', 'amount': total},
            {'label': 'Effectif inscrit à la clôture', 'amount': Decimal(headcount)},
            {'label': 'Bulletins de paie établis sur la période', 'amount': Decimal(payslips)},
        ],
        'totals': {},
        'empty_message': "Aucune charge de personnel sur la période.",
        'comment': "Les charges de personnel comprennent les rémunérations brutes "
                   "et les cotisations patronales.",
    }


def note_a_completer(key, title, guidance):
    """Rubrique que seul celui qui arrête les comptes peut renseigner."""
    return {'key': key, 'title': title, 'kind': 'manual', 'paragraphs': [guidance]}


NOTE_BUILDERS = [
    note_methodes,
    note_immobilisations,
    note_stocks,
    note_creances,
    note_dettes_fournisseurs,
    note_capitaux_propres,
    note_etat_personnel,
    note_revenus,
    note_personnel,
]


def build(company, date_from=None, date_to=None):
    """
    Notes aux états financiers sur l'exercice (ou la période demandée).

    Chaque note porte son type d'affichage (``text``, ``table``, ``manual``),
    ses colonnes et ses totaux : l'écran et l'export lisent la même structure.
    """
    from django.utils import timezone

    reference = date_to or timezone.now().date()
    fy_start, fy_end, fy_label = fiscal_year_bounds(company, reference)
    start = date_from or fy_start
    end = date_to or min(fy_end, timezone.now().date())

    notes = [builder(company, start, end) for builder in NOTE_BUILDERS]
    notes.append(note_a_completer(
        'engagements', 'Note 10 — Engagements hors bilan',
        "Cautions données ou reçues, nantissements, effets escomptés non échus, "
        "litiges en cours. Ces engagements n'apparaissent pas dans les comptes : "
        "ils sont à renseigner par celui qui arrête les états financiers."))
    notes.append(note_a_completer(
        'evenements_posterieurs', 'Note 11 — Événements postérieurs à la clôture',
        "Événements survenus entre la date de clôture et la date d'arrêté des "
        "comptes, susceptibles d'influencer la lecture des états financiers."))

    return {
        'company': company.name,
        'period': {'start': start, 'end': end},
        'fiscal_year': {'start': fy_start, 'end': fy_end, 'label': fy_label},
        'notes': notes,
    }

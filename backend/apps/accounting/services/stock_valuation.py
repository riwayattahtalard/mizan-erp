# backend/apps/accounting/services/stock_valuation.py
"""
Valorisation des stocks et écriture de variation de stock.

Le stock est valorisé au **coût unitaire moyen pondéré** (CUMP), recalculé à
chaque entrée : c'est la méthode retenue par le module Stock et la plus
répandue en Tunisie pour du négoce courant.

    CUMP = (valeur en stock + valeur entrée) / (quantité en stock + quantité entrée)

Les sorties sont valorisées au CUMP du moment ; elles ne le modifient pas. Un
transfert entre dépôts ne change ni la quantité totale ni la valeur : il est
donc ignoré ici, alors qu'il compte pour le module Stock qui raisonne par dépôt.

**Écriture de variation de stock**, à passer à la clôture ::

    Stock final > stock initial (stockage)
        Débit  37   Stocks de marchandises
        Crédit 603  Variation des stocks

    Stock final < stock initial (déstockage) : sens inverse.

C'est cette écriture qui fait apparaître le stock au bilan et corrige le
résultat : sans elle, tout ce qui a été acheté est passé en charge, y compris
ce qui dort encore en magasin.
"""
from decimal import Decimal

from django.db import transaction

from apps.core.money import to_millime
from apps.accounting import chart_of_accounts as coa
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services import posting

ZERO = Decimal('0.000')
VARIATION_REFERENCE = 'VAR-STOCK'


class StockValuationError(Exception):
    """Refus métier sur la valorisation ou son écriture."""


def stock_value(company, as_of):
    """
    Quantité et valeur en stock à une date, article par article.

    Retourne ``{'rows': [...], 'total': Decimal}``. Les articles sortis du
    stock (quantité nulle) ne sont pas listés.
    """
    from apps.inventory.models import StockMove

    moves = (StockMove.objects
             .filter(company=company, date__lte=as_of)
             .exclude(move_type='transfer')     # sans effet sur le stock global
             .select_related('article')
             .order_by('date', 'id'))

    state = {}
    for move in moves:
        article_id = move.article_id
        entry = state.setdefault(article_id, {
            'article': move.article.name, 'quantity': ZERO, 'value': ZERO,
        })
        quantity = to_millime(move.quantity)

        if move.move_type == 'in':
            cost = to_millime(move.unit_cost) if move.unit_cost is not None else ZERO
            entry['quantity'] += quantity
            entry['value'] += to_millime(quantity * cost)
        elif move.move_type == 'out':
            unit = _unit_cost(entry)
            taken = min(abs(quantity), entry['quantity'])
            entry['quantity'] -= taken
            entry['value'] -= to_millime(taken * unit)
        else:                                   # ajustement : delta signé
            unit = _unit_cost(entry)
            entry['quantity'] += quantity
            entry['value'] += to_millime(quantity * unit)

        # Un stock ne peut pas être négatif en valeur : on plafonne à zéro
        # plutôt que de propager une incohérence de saisie dans le bilan.
        if entry['quantity'] <= ZERO:
            entry['quantity'] = max(entry['quantity'], ZERO)
            entry['value'] = ZERO

    rows = []
    total = ZERO
    for data in state.values():
        if data['quantity'] <= ZERO:
            continue
        value = to_millime(data['value'])
        rows.append({
            'article': data['article'],
            'quantity': to_millime(data['quantity']),
            'unit_cost': _unit_cost(data),
            'value': value,
        })
        total += value

    rows.sort(key=lambda r: r['article'])
    return {'rows': rows, 'total': to_millime(total), 'as_of': as_of}


def _unit_cost(entry):
    if entry['quantity'] <= ZERO:
        return ZERO
    return to_millime(entry['value'] / entry['quantity'])


def variation_preview(company, year):
    """Ce que donnerait l'écriture de variation, sans rien écrire."""
    from apps.accounting.services.closing import bounds_for

    start, end = bounds_for(company, year)
    opening = stock_value(company, start - _one_day())['total']
    closing = stock_value(company, end)['total']
    return {
        'year': year, 'start': start, 'end': end,
        'opening': opening, 'closing': closing,
        'variation': to_millime(closing - opening),
        'direction': 'stockage' if closing >= opening else 'déstockage',
        'already_posted': _existing_entry(company, year) is not None,
    }


def _one_day():
    from datetime import timedelta
    return timedelta(days=1)


def _existing_entry(company, year):
    return JournalEntry.objects.filter(
        company=company, reference=f'{VARIATION_REFERENCE}-{year}').first()


@transaction.atomic
def post_stock_variation(company, year, user=None):
    """
    Comptabilise la variation de stock de l'exercice.

    Sans elle, le bilan ignore le stock et le résultat est faussé de tout ce
    qui a été acheté sans être consommé.
    """
    if company.external_ledger:
        raise StockValuationError(
            "Le grand livre de cette société vient d'un système externe : "
            "la variation de stock s'y comptabilise, pas ici.")
    if _existing_entry(company, year):
        raise StockValuationError(f"La variation de stock {year} est déjà comptabilisée.")

    preview = variation_preview(company, year)
    variation = preview['variation']
    if variation == ZERO:
        raise StockValuationError(
            f"Aucune variation de stock sur {year} : rien à comptabiliser.")

    end = preview['end']
    lock = company.accounting_lock_date
    if lock and end <= lock:
        raise StockValuationError(
            f"Période verrouillée jusqu'au {lock.strftime('%d/%m/%Y')} : "
            f"la variation de stock {year} ne peut pas être comptabilisée.")

    stock_account = _account(company, coa.ACC_STOCK_GOODS)
    variation_account = _account(company, coa.ACC_STOCK_VARIATION)

    entry = posting.create_entry(
        company, 'OD', end,
        reference=f'{VARIATION_REFERENCE}-{year}',
        label=(f"Variation des stocks {year} — {preview['direction']} "
               f"({preview['opening']} → {preview['closing']})"),
        created_by=user,
    )
    amount = abs(variation)
    if variation > ZERO:        # stockage : le stock augmente, la charge diminue
        lines = [(stock_account, amount, ZERO), (variation_account, ZERO, amount)]
    else:                       # déstockage : le stock diminue, la charge augmente
        lines = [(variation_account, amount, ZERO), (stock_account, ZERO, amount)]

    for account, debit, credit in lines:
        JournalEntryLine.objects.create(
            entry=entry, account=account, label=entry.label, debit=debit, credit=credit)

    if not entry.is_balanced:
        raise StockValuationError(f"Écriture de variation déséquilibrée : {entry.entry_number}.")
    return entry, variation


def _account(company, code):
    account = LedgerAccount.objects.filter(company=company, code=code).first()
    if not account:
        raise StockValuationError(
            f"Compte {code} absent du plan comptable. Lancez 'seed_tunisian_accounts'.")
    return account

# backend/apps/accounting/services/lettering.py
"""
Lettrage automatique des comptes clients, facture par facture.

Une facture soldée — son écriture, celles de ses règlements et de ses avoirs
s'annulent sur le compte client — voit ces lignes lettrées ensemble (même
``reconcile_ref``). La balance âgée ne lit que les lignes non lettrées : sans
lettrage, elle additionnait tout l'historique, factures réglées depuis des
années comprises, et rangeait presque tout dans « plus de 90 jours ».

Une facture partiellement réglée reste non lettrée : sa ligne et ses
règlements partiels se compensent dans le solde du client, chacun dans sa
tranche d'âge — c'est la lecture d'Odoo. Un règlement annulé ou une facture
rouverte délettre le groupe.
"""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q

from apps.accounting import chart_of_accounts as coa
from apps.accounting.models import JournalEntryLine

ZERO = Decimal('0.000')


def _ref(invoice_id):
    return f"F{invoice_id}"


def _client_lines(company):
    return JournalEntryLine.objects.filter(
        entry__company=company, account__reconcile=True,
        account__code__startswith=coa.ACC_CLIENTS)


def letter_invoice(invoice):
    """(Dé)lettre les lignes clients de cette facture selon qu'elle est soldée."""
    if not invoice or not invoice.pk:
        return
    lines = _client_lines(invoice.company).filter(
        Q(entry__source_invoice=invoice)
        | Q(entry__source_invoice__reversed_invoice=invoice)
        | Q(entry__source_payment__invoice=invoice, entry__source_payment__status='completed'))
    rows = list(lines.values_list('id', 'debit', 'credit'))
    balance = sum((d - c for _, d, c in rows), ZERO)
    settled = bool(rows) and balance == ZERO and (invoice.remaining_amount or ZERO) <= ZERO
    ids = [i for i, _, _ in rows]
    JournalEntryLine.objects.filter(id__in=ids).update(
        reconciled=settled, reconcile_ref=_ref(invoice.pk) if settled else '')
    # Un règlement annulé sort du groupe : il ne doit pas rester lettré seul.
    JournalEntryLine.objects.filter(reconcile_ref=_ref(invoice.pk), entry__company=invoice.company) \
        .exclude(id__in=ids).update(reconciled=False, reconcile_ref='')


def letter_company(company, lock_date=None):
    """Lettrage de rattrapage de toute une société (une passe, en mémoire).

    Renvoie le nombre de lignes lettrées.
    """
    from apps.billing.models import Invoice

    qs = _client_lines(company).filter(reconciled=False)
    if lock_date:
        qs = qs.exclude(entry__date__lte=lock_date)
    groups = defaultdict(list)
    for line_id, d, c, inv_id, reversed_id, pay_inv_id, pay_status in qs.values_list(
            'id', 'debit', 'credit', 'entry__source_invoice_id',
            'entry__source_invoice__reversed_invoice_id', 'entry__source_payment__invoice_id',
            'entry__source_payment__status'):
        key = reversed_id or inv_id or (pay_inv_id if pay_status == 'completed' else None)
        if key:
            groups[key].append((line_id, d - c))
    remaining = dict(Invoice.objects.filter(id__in=list(groups))
                     .values_list('id', 'remaining_amount'))
    lettered = 0
    for inv_id, rows in groups.items():
        if (remaining.get(inv_id) or ZERO) > ZERO:
            continue
        if sum((v for _, v in rows), ZERO) != ZERO:
            continue
        lettered += JournalEntryLine.objects.filter(id__in=[i for i, _ in rows]).update(
            reconciled=True, reconcile_ref=_ref(inv_id))
    return lettered

# backend/apps/accounting/services/reports.py
"""
Tunisian accounting reports, computed from posted journal entries and invoices.

All amounts are quantized to the millime (3 decimals). Reports return plain
dicts/lists ready to be serialized to JSON.

Reports:
- ``vat_declaration``   : Déclaration TVA mensuelle (TVA collectée/déductible, FODEC, timbre)
- ``sales_journal``     : Journal des ventes
- ``trial_balance``     : Balance générale
- ``general_ledger``    : Grand livre (par compte)
- ``income_statement``  : État de résultat (classes 6 & 7)
- ``balance_sheet``     : Bilan SCE par rubriques (voir ``bilan_sce``)
"""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth

from apps.core.money import to_millime
from apps.billing.models import (
    Invoice, InvoiceItem, accounted_invoices, signed_amount as _signed,
)
from apps.accounting import chart_of_accounts as coa
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services import bilan_sce, resultat_sce

ZERO = Decimal('0.000')


def _month_bounds(year, month):
    start = date(year, month, 1)
    end = date(year, month, monthrange(year, month)[1])
    return start, end


def _posted_lines(company, date_from, date_to):
    qs = JournalEntryLine.objects.filter(
        entry__company=company,
        entry__is_posted=True,
    )
    if date_from:
        qs = qs.filter(entry__date__gte=date_from)
    if date_to:
        qs = qs.filter(entry__date__lte=date_to)
    return qs


# --------------------------------------------------------------------------- #
# 1. Déclaration TVA mensuelle
# --------------------------------------------------------------------------- #
def _account_balance(lines, code, sens):
    """Solde d'un compte de taxe sur la période, dans son sens naturel."""
    agg = lines.filter(account__code=code).aggregate(d=Sum('debit'), c=Sum('credit'))
    debit, credit = to_millime(agg['d']), to_millime(agg['c'])
    return to_millime(credit - debit) if sens == 'credit' else to_millime(debit - credit)


def _pos_taxable_lines(company, start, end):
    """
    Lignes de ticket de caisse à déclarer sur la période.

    Les tickets transformés en facture sont exclus : leur facture les porte
    déjà. On se cale sur la date de clôture de session, celle qui date
    l'écriture de recette — sinon la déclaration et le journal ne diraient pas
    la même chose pour une session ouverte à cheval sur deux mois.
    """
    try:
        from apps.pos.models import OrderLine
    except ImportError:                       # pragma: no cover - module absent
        return None
    return OrderLine.objects.filter(
        order__company=company,
        order__status='paid',
        order__invoice__isnull=True,
        order__session__status='closed',
        order__session__closed_at__date__gte=start,
        order__session__closed_at__date__lte=end,
    )


def vat_declaration(company, year, month):
    """
    Déclaration de TVA du mois.

    **Les montants de taxe viennent du grand livre, pas des factures.** C'est
    le seul agrégat qui voit tout ce qui est taxable : les ventes sur facture,
    les avoirs — en diminution —, la recette du comptoir dont les tickets ne
    sont pas des factures, et la TVA déductible des achats comme des notes de
    frais. C'est aussi la source que lit un contrôleur. Auparavant la
    déclaration se calculait sur les seules factures : elle ajoutait la TVA des
    avoirs au lieu de la retrancher et ignorait entièrement la caisse.

    Les documents servent au **détail de l'assiette par taux**, qu'un solde de
    compte ne sait pas donner, et au bloc ``controle`` : l'écart entre les deux
    sources est le signal qu'une pièce n'est pas comptabilisée.
    """
    start, end = _month_bounds(year, month)
    lines = _posted_lines(company, start, end)

    vat_collected = _account_balance(lines, coa.ACC_VAT_COLLECTED, 'credit')
    vat_deductible = _account_balance(lines, coa.ACC_VAT_DEDUCTIBLE, 'debit')
    fodec_collected = _account_balance(lines, coa.ACC_FODEC_COLLECTED, 'credit')
    stamp_duty = _account_balance(lines, coa.ACC_STAMP_DUTY, 'credit')
    vat_due = to_millime(vat_collected - vat_deductible)

    invoices = accounted_invoices(Invoice.objects.filter(
        company=company,
        invoice_date__gte=start,
        invoice_date__lte=end,
        is_archived=False,
    ))

    # Assiette par taux : lignes de facture (avoirs en négatif) puis tickets.
    by_rate = {}
    items = InvoiceItem.objects.filter(invoice__in=invoices)
    for row in items.values('tax_rate').annotate(
        base=_signed('line_total', 'invoice__'), tax=_signed('tax_amount', 'invoice__')
    ):
        _add_rate(by_rate, row['tax_rate'], row['base'], row['tax'])

    pos_lines = _pos_taxable_lines(company, start, end)
    if pos_lines is not None:
        for row in pos_lines.values('tax_rate').annotate(
            base=Sum('line_ht'), tax=Sum('tax_amount')
        ):
            _add_rate(by_rate, row['tax_rate'], row['base'], row['tax'])

    documents = invoices.aggregate(
        total_ht=_signed('subtotal_ht'),
        total_vat=_signed('total_tax'),
        total_fodec=_signed('fodec_amount'),
        total_stamp=_signed('stamp_duty'),
        total_ttc=_signed('total_amount'),
    )
    pos_ht = pos_tva = ZERO
    if pos_lines is not None:
        pos = pos_lines.aggregate(ht=Sum('line_ht'), tva=Sum('tax_amount'))
        pos_ht, pos_tva = to_millime(pos['ht']), to_millime(pos['tva'])

    total_ht = to_millime(to_millime(documents['total_ht']) + pos_ht)
    total_ttc = to_millime(
        to_millime(documents['total_ttc']) + pos_ht + pos_tva)

    # Contrôle documents / grand livre. Un écart n'est pas une erreur de
    # calcul : c'est une pièce qui n'est pas passée au journal. On l'affiche
    # au lieu de choisir silencieusement l'une des deux sources.
    vat_documents = to_millime(to_millime(documents['total_vat']) + pos_tva)
    ecart = to_millime(vat_collected - vat_documents)

    return {
        'company': company.name,
        'period': {'year': year, 'month': month, 'start': start, 'end': end},
        'invoice_count': invoices.filter(document_type='invoice').count(),
        'credit_note_count': invoices.filter(document_type='credit_note').count(),
        'taxable_base_by_rate': sorted(by_rate.values(), key=lambda r: -r['rate']),
        'total_ht': total_ht,
        'vat_collected': vat_collected,
        'vat_deductible': vat_deductible,
        'vat_due': vat_due,
        'fodec_collected': fodec_collected,
        'stamp_duty': stamp_duty,
        'total_ttc': total_ttc,
        'source': 'grand livre',
        'controle': {
            'tva_grand_livre': vat_collected,
            'tva_documents': vat_documents,
            'ecart': ecart,
            'is_coherent': ecart == ZERO,
            'message': ('' if ecart == ZERO else
                        "La TVA du grand livre diffère de celle des documents : "
                        "une pièce du mois n'est pas comptabilisée. "
                        "Lancez /accounting/sync/ puis rééditez."),
        },
    }


def _add_rate(by_rate, tax_rate, base, tax):
    """Cumule une assiette et sa taxe dans le détail par taux."""
    rate = Decimal(str(tax_rate or 0))
    row = by_rate.setdefault(rate, {
        'rate': float(rate),
        'rate_label': f"{(rate * 100).quantize(Decimal('0.01'))}%",
        'base': ZERO,
        'vat': ZERO,
    })
    row['base'] = to_millime(row['base'] + to_millime(base))
    row['vat'] = to_millime(row['vat'] + to_millime(tax))


# --------------------------------------------------------------------------- #
# 1 bis. Déclaration mensuelle des impôts (aide au remplissage)
# --------------------------------------------------------------------------- #
def monthly_tax_declaration(company, year, month):
    """Aide au remplissage de la déclaration mensuelle des impôts (Tunisie).

    Agrège pour le mois, à partir de vos données : TVA (collectée / déductible /
    due ou crédit), droit de timbre, retenue à la source OPÉRÉE sur les
    fournisseurs (à reverser, compte 4362), RS SUBIE sur vos encaissements
    (crédit 4364, informatif), TCL (0,2 % du CA local TTC) et le total à payer.

    NB : c'est une AIDE au calcul, pas une télédéclaration officielle.

    La retenue à la source reversée au Trésor couvre **deux volets** : celle
    opérée sur les fournisseurs et l'IRPP retenu sur les salaires. Les deux
    créditent le même compte 4362 et se déclarent ensemble ; n'en compter qu'un
    revenait à sous-déclarer la retenue de tout un mois de paie.

    Les cotisations CNSS figurent à titre indicatif : elles ne se déclarent pas
    ici mais sur le bordereau trimestriel de la CNSS, et n'entrent donc pas dans
    le total à payer.
    """
    from apps.billing.models import Payment
    from apps.purchasing.models import SupplierPayment

    vat = vat_declaration(company, year, month)
    start, end = _month_bounds(year, month)

    # Retenue à la source OPÉRÉE sur les fournisseurs (à reverser au Trésor).
    rs_fournisseurs = to_millime(SupplierPayment.objects.filter(
        company=company, payment_date__gte=start, payment_date__lte=end,
    ).aggregate(s=Sum('withholding_amount'))['s'])

    # IRPP retenu sur les salaires du mois, et CNSS pour information.
    rs_salaires, cnss_salariale, cnss_patronale = _payroll_withholdings(company, year, month)
    rs_operee = to_millime(rs_fournisseurs + rs_salaires)

    # Retenue à la source SUBIE (le client a retenu sur nos règlements) — crédit.
    rs_subie = to_millime(Payment.objects.filter(
        company=company, status='completed',
        payment_date__gte=start, payment_date__lte=end,
    ).aggregate(s=Sum('withholding_amount'))['s'])

    # TCL : 0,2 % du chiffre d'affaires local TTC (taux de droit commun).
    tcl_rate = Decimal('0.002')
    tcl = to_millime(to_millime(vat['total_ttc']) * tcl_rate)

    vat_due = to_millime(vat['vat_due'])
    vat_payable = vat_due if vat_due > 0 else ZERO
    vat_credit = -vat_due if vat_due < 0 else ZERO
    stamp = to_millime(vat['stamp_duty'])

    total_a_payer = to_millime(vat_payable + stamp + rs_operee + tcl)

    return {
        'company': company.name,
        'period': vat['period'],
        'invoice_count': vat['invoice_count'],
        'tva': {
            'taxable_base_by_rate': vat['taxable_base_by_rate'],
            'collected': vat['vat_collected'],
            'deductible': vat['vat_deductible'],
            'due': vat['vat_due'],
            'payable': vat_payable,
            'credit': vat_credit,
        },
        'stamp_duty': stamp,
        'fodec_collected': vat['fodec_collected'],
        'withholding_operee': rs_operee,
        'withholding_detail': {
            'fournisseurs': rs_fournisseurs,
            'salaires': rs_salaires,
        },
        'cnss': {
            'salariale': cnss_salariale,
            'patronale': cnss_patronale,
            'total': to_millime(cnss_salariale + cnss_patronale),
            'note': "Pour information : la CNSS se déclare sur le bordereau "
                    "trimestriel, pas sur la déclaration mensuelle.",
        },
        'withholding_subie': rs_subie,
        'tcl': {'base_ttc': vat['total_ttc'], 'rate': float(tcl_rate), 'amount': tcl},
        'total_ht': vat['total_ht'],
        'total_ttc': vat['total_ttc'],
        'total_a_payer': total_a_payer,
        'controle': vat['controle'],
    }


def _payroll_withholdings(company, year, month):
    """IRPP retenu et cotisations CNSS des bulletins du mois."""
    try:
        from apps.hr.models import Payslip
    except ImportError:                       # pragma: no cover - module absent
        return ZERO, ZERO, ZERO

    agg = Payslip.objects.filter(
        company=company, period__year=year, period__month=month,
    ).aggregate(
        irpp=Sum('income_tax'),
        salariale=Sum('employee_contributions'),
        patronale=Sum('employer_contributions'),
    )
    return (to_millime(agg['irpp']), to_millime(agg['salariale']),
            to_millime(agg['patronale']))


# --------------------------------------------------------------------------- #
# 2. Journal des ventes
# --------------------------------------------------------------------------- #
def sales_journal(company, date_from, date_to):
    """Chronological register of sales invoices for the period."""
    invoices = accounted_invoices(Invoice.objects.filter(
        company=company,
        invoice_date__gte=date_from,
        invoice_date__lte=date_to,
        is_archived=False,
    )).select_related('contact').order_by('invoice_date', 'invoice_number')

    rows = []
    totals = {'ht': ZERO, 'vat': ZERO, 'fodec': ZERO, 'stamp': ZERO, 'ttc': ZERO}
    for inv in invoices:
        # Un avoir s'inscrit au journal des ventes en négatif : il annule une
        # vente, il n'en ajoute pas une seconde. Et tout est ramené en dinars,
        # sans quoi la colonne des totaux additionnerait des devises.
        sign = Decimal(-1 if inv.document_type == 'credit_note' else 1)
        rate = Decimal(str(inv.exchange_rate or 1)) * sign
        amounts = {
            'ht': to_millime(inv.subtotal_ht * rate),
            'vat': to_millime(inv.total_tax * rate),
            'fodec': to_millime(inv.fodec_amount * rate),
            'stamp': to_millime(inv.stamp_duty * rate),
            'ttc': to_millime(inv.total_amount * rate),
        }
        rows.append({
            'date': inv.invoice_date,
            'invoice_number': inv.invoice_number,
            'client': inv.contact.get_display_name(),
            'document_type': inv.document_type,
            'status': inv.status,
            **amounts,
        })
        for key, value in amounts.items():
            totals[key] += value

    return {
        'company': company.name,
        'period': {'start': date_from, 'end': date_to},
        'rows': rows,
        'totals': {k: to_millime(v) for k, v in totals.items()},
    }


# --------------------------------------------------------------------------- #
# 3. Balance générale
# --------------------------------------------------------------------------- #
def trial_balance(company, date_from, date_to):
    """
    Trial balance: per account, total debit / credit and the resulting balance.
    """
    lines = _posted_lines(company, date_from, date_to)
    agg = lines.values(
        'account__code', 'account__name', 'account__account_class'
    ).annotate(debit=Sum('debit'), credit=Sum('credit')).order_by('account__code')

    rows = []
    total_debit = total_credit = ZERO
    for a in agg:
        debit = to_millime(a['debit'])
        credit = to_millime(a['credit'])
        balance = to_millime(debit - credit)
        rows.append({
            'code': a['account__code'],
            'name': a['account__name'],
            'account_class': a['account__account_class'],
            'debit': debit,
            'credit': credit,
            'balance_debit': balance if balance > ZERO else ZERO,
            'balance_credit': -balance if balance < ZERO else ZERO,
        })
        total_debit += debit
        total_credit += credit

    return {
        'company': company.name,
        'period': {'start': date_from, 'end': date_to},
        'rows': rows,
        'totals': {
            'debit': to_millime(total_debit),
            'credit': to_millime(total_credit),
            'is_balanced': to_millime(total_debit) == to_millime(total_credit),
        },
    }


# --------------------------------------------------------------------------- #
# 4. Grand livre
# --------------------------------------------------------------------------- #
def general_ledger(company, date_from, date_to, account_code=None, partner_ids=None):
    """
    General ledger: for each account, the chronological movements with a running
    balance. Optionally filtered to a single account code, and/or to one or more
    tiers (``partner_ids``) — utile pour un grand livre par client.
    """
    lines = _posted_lines(company, date_from, date_to).select_related(
        'account', 'entry', 'partner'
    ).order_by('account__code', 'entry__date', 'entry__id')

    if account_code:
        lines = lines.filter(account__code=account_code)
    if partner_ids:
        lines = lines.filter(partner_id__in=partner_ids)

    accounts = {}
    for line in lines:
        acc = accounts.setdefault(line.account.code, {
            'code': line.account.code,
            'name': line.account.name,
            'movements': [],
            'total_debit': ZERO,
            'total_credit': ZERO,
            'balance': ZERO,
        })
        acc['balance'] = to_millime(acc['balance'] + line.debit - line.credit)
        acc['total_debit'] += to_millime(line.debit)
        acc['total_credit'] += to_millime(line.credit)
        acc['movements'].append({
            'date': line.entry.date,
            'journal': line.entry.journal,
            'entry_number': line.entry.entry_number,
            'reference': line.entry.reference,
            'label': line.label or line.entry.label,
            'partner_id': line.partner_id,
            'partner': line.partner.name if line.partner_id else None,
            'debit': to_millime(line.debit),
            'credit': to_millime(line.credit),
            'running_balance': acc['balance'],
        })

    for acc in accounts.values():
        acc['total_debit'] = to_millime(acc['total_debit'])
        acc['total_credit'] = to_millime(acc['total_credit'])

    return {
        'company': company.name,
        'period': {'start': date_from, 'end': date_to},
        'accounts': list(accounts.values()),
    }


# --------------------------------------------------------------------------- #
# 5. État de résultat
# --------------------------------------------------------------------------- #
def income_statement(company, date_from, date_to):
    """
    Income statement from classes 6 (charges/produits) and 7 (produits).

    Produits = credit balance of class 7; Charges = debit balance of class 6.
    Résultat net = Produits - Charges.

    Les écritures de clôture sont exclues : elles soldent les comptes de gestion
    vers le compte de résultat, et les laisser ferait afficher un exercice
    clôturé à zéro alors qu'il a bien eu une activité.
    """
    lines = _posted_lines(company, date_from, date_to).exclude(entry__is_closing=True)

    def _section(account_class):
        agg = lines.filter(account__account_class=account_class).values(
            'account__code', 'account__name'
        ).annotate(debit=Sum('debit'), credit=Sum('credit')).order_by('account__code')
        rows = []
        total = ZERO
        for a in agg:
            # Class 7 (produits) naturally credit; class 6 (charges) naturally debit.
            amount = to_millime((a['credit'] or ZERO) - (a['debit'] or ZERO)) \
                if account_class == 7 else to_millime((a['debit'] or ZERO) - (a['credit'] or ZERO))
            rows.append({'code': a['account__code'], 'name': a['account__name'], 'amount': amount})
            total += amount
        return rows, to_millime(total)

    produits, total_produits = _section(7)
    charges, total_charges = _section(6)
    net = to_millime(total_produits - total_charges)

    return {
        'company': company.name,
        'period': {'start': date_from, 'end': date_to},
        'produits': produits,
        'total_produits': total_produits,
        'charges': charges,
        'total_charges': total_charges,
        'resultat_net': net,
        'resultat_type': 'Bénéfice' if net >= ZERO else 'Perte',
    }


# --------------------------------------------------------------------------- #
# 6. Bilan
# --------------------------------------------------------------------------- #
def balance_sheet(company, as_of):
    """
    Bilan au format SCE (NC 01) : actifs non courants / courants d'un côté,
    capitaux propres et passifs de l'autre, en colonnes Brut / Amortissements /
    Net avec comparatif de l'exercice précédent.

    Toute la mécanique (rubriques normalisées, bornage du résultat à
    l'exercice, reclassement des tiers) vit dans :mod:`bilan_sce`.
    """
    return bilan_sce.build(company, as_of)


# --------------------------------------------------------------------------- #
# 7. Livre des tiers (partner ledger)
# --------------------------------------------------------------------------- #
def income_statement_sce(company, date_from=None, date_to=None):
    """
    État de résultat au format NC 01 : rubriques normalisées, soldes en cascade
    et comparatif N-1. Voir :mod:`resultat_sce`.
    """
    return resultat_sce.build(company, date_from, date_to)


def journal_export(company, date_from, date_to):
    """
    Export normalisé : une ligne par mouvement comptable.

    C'est le format d'échange attendu par un cabinet — chaque ligne se suffit à
    elle-même (journal, pièce, date, compte, tiers, sens, lettrage), ce qui
    permet de la réimporter ailleurs sans avoir à reconstituer les écritures.
    Toutes les écritures y figurent, générées comme saisies à la main.
    """
    lines = (_posted_lines(company, date_from, date_to)
             .select_related('entry', 'account', 'partner')
             .order_by('entry__date', 'entry__id', 'id'))

    rows = []
    total_debit = total_credit = ZERO
    for line in lines:
        debit = to_millime(line.debit)
        credit = to_millime(line.credit)
        total_debit += debit
        total_credit += credit
        rows.append({
            'journal': line.entry.journal,
            'entry_number': line.entry.entry_number,
            'date': line.entry.date,
            'reference': line.entry.reference,
            'entry_label': line.entry.label,
            'account_code': line.account.code,
            'account_name': line.account.name,
            'partner': line.partner.get_display_name() if line.partner_id else '',
            'label': line.label,
            'debit': debit,
            'credit': credit,
            'due_date': line.due_date,
            'reconcile_ref': line.reconcile_ref,
            'is_closing': line.entry.is_closing,
        })

    return {
        'company': company.name,
        'period': {'start': date_from, 'end': date_to},
        'rows': rows,
        'totals': {
            'debit': to_millime(total_debit),
            'credit': to_millime(total_credit),
            'count': len(rows),
            'is_balanced': to_millime(total_debit) == to_millime(total_credit),
        },
    }


def partner_ledger(company, date_from, date_to, partner_id=None, partner_ids=None):
    """
    Auxiliary ledger on third-party accounts (clients/fournisseurs).

    Without ``partner_id`` returns a per-partner summary (debit/credit/balance).
    With ``partner_id`` returns the full chronological movements for that partner.
    ``partner_ids`` (list) restricts the summary to the selected partners.
    """
    lines = _posted_lines(company, date_from, date_to).filter(
        account__reconcile=True, partner__isnull=False,
    ).select_related('partner', 'entry', 'account')

    if partner_ids:
        lines = lines.filter(partner_id__in=partner_ids)

    if partner_id:
        lines = lines.filter(partner_id=partner_id).order_by('entry__date', 'entry__id')
        movements, debit, credit, balance = [], ZERO, ZERO, ZERO
        name = ''
        for ln in lines:
            name = ln.partner.name
            balance = to_millime(balance + ln.debit - ln.credit)
            debit += to_millime(ln.debit)
            credit += to_millime(ln.credit)
            movements.append({
                'date': ln.entry.date, 'journal': ln.entry.journal,
                'entry_number': ln.entry.entry_number, 'account': ln.account.code,
                'label': ln.label or ln.entry.label,
                'due_date': ln.due_date, 'reconciled': ln.reconciled,
                'debit': to_millime(ln.debit), 'credit': to_millime(ln.credit),
                'running_balance': balance,
            })
        return {
            'company': company.name, 'partner_id': partner_id, 'partner': name,
            'period': {'start': date_from, 'end': date_to},
            'movements': movements,
            'total_debit': to_millime(debit), 'total_credit': to_millime(credit),
            'balance': balance,
        }

    # Summary per partner.
    agg = lines.values('partner_id', 'partner__name').annotate(
        debit=Sum('debit'), credit=Sum('credit')).order_by('partner__name')
    rows = []
    for a in agg:
        debit = to_millime(a['debit'])
        credit = to_millime(a['credit'])
        rows.append({
            'partner_id': a['partner_id'], 'partner': a['partner__name'],
            'debit': debit, 'credit': credit, 'balance': to_millime(debit - credit),
        })
    return {
        'company': company.name, 'period': {'start': date_from, 'end': date_to},
        'rows': rows,
    }


# --------------------------------------------------------------------------- #
# 8. Balance âgée des tiers (aged receivables/payables)
# --------------------------------------------------------------------------- #
def aged_balance(company, as_of, partner_ids=None):
    """
    Open (unreconciled) third-party balances bucketed by age of the due date.
    ``partner_ids`` (list) restricts the result to the selected partners.
    """
    lines = JournalEntryLine.objects.filter(
        entry__company=company, entry__is_posted=True,
        account__reconcile=True, reconciled=False, partner__isnull=False,
        entry__date__lte=as_of,
    ).select_related('partner', 'entry')

    if partner_ids:
        lines = lines.filter(partner_id__in=partner_ids)

    buckets = ['not_due', 'd0_30', 'd31_60', 'd61_90', 'd90_plus']
    by_partner = {}
    totals = {b: ZERO for b in buckets}
    totals['total'] = ZERO

    for ln in lines:
        residual = to_millime(ln.debit - ln.credit)
        if residual == ZERO:
            continue
        ref = ln.due_date or ln.entry.date
        age = (as_of - ref).days
        if age <= 0:
            b = 'not_due'
        elif age <= 30:
            b = 'd0_30'
        elif age <= 60:
            b = 'd31_60'
        elif age <= 90:
            b = 'd61_90'
        else:
            b = 'd90_plus'
        p = by_partner.setdefault(ln.partner_id, {
            'partner_id': ln.partner_id,
            'partner': ln.partner.name,
            **{x: ZERO for x in buckets}, 'total': ZERO,
        })
        p[b] = to_millime(p[b] + residual)
        p['total'] = to_millime(p['total'] + residual)
        totals[b] = to_millime(totals[b] + residual)
        totals['total'] = to_millime(totals['total'] + residual)

    rows = sorted(by_partner.values(), key=lambda r: -r['total'])
    return {
        'company': company.name, 'as_of': as_of,
        'buckets': buckets, 'rows': rows, 'totals': totals,
    }


# --------------------------------------------------------------------------- #
# 9. Rapport de taxes (TVA + retenue à la source + autres taxes État)
# --------------------------------------------------------------------------- #
def tax_report(company, date_from, date_to):
    """
    Movements on State tax accounts (class 43/44): VAT collected/deductible,
    FODEC, withholding tax (retenue à la source), stamp duty, etc.
    """
    lines = _posted_lines(company, date_from, date_to).filter(
        account__code__regex=r'^(43|44)',
    )
    agg = lines.values('account__code', 'account__name').annotate(
        debit=Sum('debit'), credit=Sum('credit')).order_by('account__code')

    rows = []
    total_debit = total_credit = ZERO
    for a in agg:
        debit = to_millime(a['debit'])
        credit = to_millime(a['credit'])
        rows.append({
            'code': a['account__code'], 'name': a['account__name'],
            'debit': debit, 'credit': credit, 'balance': to_millime(credit - debit),
        })
        total_debit += debit
        total_credit += credit

    return {
        'company': company.name, 'period': {'start': date_from, 'end': date_to},
        'rows': rows,
        'totals': {'debit': to_millime(total_debit), 'credit': to_millime(total_credit),
                   'net': to_millime(total_credit - total_debit)},
    }


# --------------------------------------------------------------------------- #
# 10. État par client / par mois (revenue analysis from invoices)
# --------------------------------------------------------------------------- #
def revenue_by_partner(company, date_from, date_to, partner_ids=None):
    inv = accounted_invoices(Invoice.objects.filter(
        company=company, is_archived=False,
        invoice_date__gte=date_from, invoice_date__lte=date_to,
    ))
    if partner_ids:
        inv = inv.filter(contact_id__in=partner_ids)
    agg = inv.values('contact_id', 'contact__name').annotate(
        count=Count('id'), ht=_signed('subtotal_ht'), ttc=_signed('total_amount'),
    ).order_by('-ht')
    rows = [{
        'partner_id': a['contact_id'], 'partner': a['contact__name'],
        'count': a['count'], 'ht': to_millime(a['ht']), 'ttc': to_millime(a['ttc']),
    } for a in agg]
    return {
        'company': company.name, 'period': {'start': date_from, 'end': date_to},
        'rows': rows,
        'totals': {
            'count': sum(r['count'] for r in rows),
            'ht': to_millime(sum((r['ht'] for r in rows), ZERO)),
            'ttc': to_millime(sum((r['ttc'] for r in rows), ZERO)),
        },
    }


def _invoice_detail_row(i):
    """Une facture du rapport mensuel, colonnes du « Rapport mensuel » d'Odoo.

    ``subtotal_ht`` est DÉJÀ remisé (somme des ``line_total``) : le HT brut se
    reconstitue en rajoutant la remise. Le timbre se déduit du TTC plutôt que
    de ``stamp_duty`` pour retomber exactement sur le total facturé (timbre
    exonéré, FODEC). Un avoir sort en négatif et une facture en devise est
    ramenée en dinars au cours de la facture — comme dans ``signed_amount``,
    pour que le détail retombe sur la synthèse mensuelle.
    """
    sign = (-1 if i.document_type == 'credit_note' else 1) * (i.exchange_rate or 1)
    discount = i.total_discount or ZERO
    fodec = i.fodec_amount or ZERO
    vat = i.total_tax or ZERO
    stamp = (i.total_amount or ZERO) - (i.subtotal_ht or ZERO) - vat - fodec
    return {
        'id': i.id,
        'number': i.invoice_number or '',
        'account': i.contact.customer_code if i.contact_id else '',
        'partner': i.contact.name if i.contact_id else '',
        'date': i.invoice_date,
        'ht_gross': to_millime(sign * ((i.subtotal_ht or ZERO) + discount)),
        'discount': to_millime(sign * discount),
        'ht': to_millime(sign * (i.subtotal_ht or ZERO)),
        'tva': to_millime(sign * vat),
        'fodec': to_millime(sign * fodec),
        'stamp': to_millime(sign * stamp),
        'ttc': to_millime(sign * (i.total_amount or ZERO)),
    }


_DETAIL_SUMS = ('ht_gross', 'discount', 'ht', 'tva', 'fodec', 'stamp', 'ttc')


def revenue_by_month(company, year, month=None):
    """CA mois par mois de l'année + détail facture par facture.

    Le détail porte sur ``month`` s'il est donné, sinon sur toute l'année —
    c'est l'état que le comptable recoupe ligne à ligne avec son export Odoo.
    """
    inv = accounted_invoices(Invoice.objects.filter(
        company=company, is_archived=False, invoice_date__year=year,
    ))
    agg = {a['m'].month: a for a in inv.annotate(m=TruncMonth('invoice_date')).values('m').annotate(
        count=Count('id'), ht=_signed('subtotal_ht'), ttc=_signed('total_amount')).order_by('m') if a['m']}
    months = []
    for mo in range(1, 13):
        a = agg.get(mo)
        months.append({
            'month': mo,
            'count': a['count'] if a else 0,
            'ht': to_millime(a['ht']) if a else ZERO,
            'ttc': to_millime(a['ttc']) if a else ZERO,
        })
    detail_qs = inv.filter(invoice_date__month=month) if month else inv
    invoices = [_invoice_detail_row(i) for i in
                detail_qs.select_related('contact').order_by('invoice_date', 'invoice_number', 'id')]
    return {
        'company': company.name, 'year': year, 'month': month, 'months': months,
        'totals': {
            'count': sum(m['count'] for m in months),
            'ht': to_millime(sum((m['ht'] for m in months), ZERO)),
            'ttc': to_millime(sum((m['ttc'] for m in months), ZERO)),
        },
        'invoices': invoices,
        'invoice_totals': {
            'count': len(invoices),
            **{k: to_millime(sum((r[k] for r in invoices), ZERO)) for k in _DETAIL_SUMS},
        },
        'has_fodec': any(r['fodec'] for r in invoices),
    }


# --------------------------------------------------------------------------- #
# 12. Factures impayées (encours clients) — détail par client
# --------------------------------------------------------------------------- #
def unpaid_invoices(company, date_from=None, date_to=None, partner_id=None, partner_ids=None):
    """
    Open (unpaid / partially paid) customer invoices, grouped by client.

    Returns one group per client with the list of their unpaid invoices and the
    remaining amount due, plus the total still owed per client and overall.
    Optionally filtered by invoice date range and/or a single client.
    """
    from django.utils import timezone

    # Les avoirs sont exclus : un avoir n'est pas une créance à recouvrer. Il a
    # déjà réduit le reste dû de la facture qu'il corrige (``credited_amount``),
    # et son propre ``remaining_amount`` — jamais réglé par définition —
    # gonflait l'encours du montant qu'il était censé en retirer.
    inv = Invoice.objects.filter(
        company=company, is_archived=False, remaining_amount__gt=0,
        document_type='invoice',
    ).exclude(status__in=['draft', 'cancelled']).select_related('contact')

    if date_from:
        inv = inv.filter(invoice_date__gte=date_from)
    if date_to:
        inv = inv.filter(invoice_date__lte=date_to)
    if partner_id:
        inv = inv.filter(contact_id=partner_id)
    if partner_ids:
        inv = inv.filter(contact_id__in=partner_ids)
    inv = inv.order_by('contact__name', 'invoice_date', 'invoice_number')

    today = timezone.now().date()
    groups = {}
    grand_total = ZERO
    grand_count = 0
    for i in inv:
        # Encours en dinars : une créance en devise se compare aux autres une
        # fois convertie, pas avant.
        remaining = to_millime(i.remaining_amount * Decimal(str(i.exchange_rate or 1)))
        overdue_days = (today - i.due_date).days if i.due_date else 0
        grp = groups.setdefault(i.contact_id, {
            'partner_id': i.contact_id,
            'partner': i.contact.name if i.contact else '—',
            'invoices': [],
            'total': ZERO,
            'count': 0,
        })
        grp['invoices'].append({
            'invoice_number': i.invoice_number,
            'invoice_date': i.invoice_date,
            'due_date': i.due_date,
            'total': to_millime(i.total_amount),
            'paid': to_millime(i.paid_amount),
            'remaining': remaining,
            'status': i.status,
            'overdue_days': overdue_days if overdue_days > 0 else 0,
        })
        grp['total'] = to_millime(grp['total'] + remaining)
        grp['count'] += 1
        grand_total = to_millime(grand_total + remaining)
        grand_count += 1

    rows = sorted(groups.values(), key=lambda r: -r['total'])
    return {
        'company': company.name,
        'period': {'start': date_from, 'end': date_to},
        'as_of': today,
        'rows': rows,
        'totals': {'count': grand_count, 'remaining': grand_total},
    }


def unpaid_by_team(company, date_from=None, date_to=None, partner_ids=None):
    """Factures non payées par équipe de vente (« État par PV » d'Odoo).

    Même périmètre que ``unpaid_invoices`` (factures émises, avoirs exclus),
    rangé par équipe de la FACTURE (par agence…) puis par client,
    avec les colonnes d'Odoo : code client, montant réglé, HT, TVA, TTC, solde.
    """
    from django.utils import timezone

    inv = Invoice.objects.filter(
        company=company, is_archived=False, remaining_amount__gt=0, document_type='invoice',
    ).exclude(status__in=['draft', 'cancelled']).select_related('contact')
    if date_from:
        inv = inv.filter(invoice_date__gte=date_from)
    if date_to:
        inv = inv.filter(invoice_date__lte=date_to)
    if partner_ids:
        inv = inv.filter(contact_id__in=partner_ids)
    inv = inv.order_by('sales_team', 'contact__name', 'invoice_date', 'invoice_number')

    sums = ('paid', 'ht', 'tva', 'stamp', 'ttc', 'remaining')
    teams = {}
    for i in inv:
        rate = Decimal(str(i.exchange_rate or 1))
        row = {
            'invoice_number': i.invoice_number, 'invoice_date': i.invoice_date,
            'paid': to_millime((i.paid_amount or ZERO) * rate),
            'ht': to_millime((i.subtotal_ht or ZERO) * rate),
            'tva': to_millime((i.total_tax or ZERO) * rate),
            'stamp': to_millime(((i.total_amount or ZERO) - (i.subtotal_ht or ZERO)
                                 - (i.total_tax or ZERO) - (i.fodec_amount or ZERO)) * rate),
            'ttc': to_millime((i.total_amount or ZERO) * rate),
            'remaining': to_millime((i.remaining_amount or ZERO) * rate),
        }
        team = teams.setdefault(i.sales_team or '', {
            'team': i.sales_team or '', 'clients': {}, **{k: ZERO for k in sums}, 'count': 0})
        client = team['clients'].setdefault(i.contact_id, {
            'partner_id': i.contact_id, 'partner': i.contact.name if i.contact else '—',
            'code': i.contact.customer_code if i.contact else '', 'invoices': [],
            **{k: ZERO for k in sums}})
        client['invoices'].append(row)
        for k in sums:
            client[k] = to_millime(client[k] + row[k])
            team[k] = to_millime(team[k] + row[k])
        team['count'] += 1

    rows = []
    for key in sorted(teams, key=lambda t: (t == '', t)):  # « sans équipe » en dernier
        team = teams[key]
        team['clients'] = list(team['clients'].values())
        rows.append(team)
    return {
        'company': company.name, 'period': {'start': date_from, 'end': date_to},
        'as_of': timezone.now().date(), 'rows': rows,
        'totals': {'count': sum(t['count'] for t in rows),
                   **{k: to_millime(sum((t[k] for t in rows), ZERO)) for k in sums}},
    }


def cashflow_forecast(company, weeks=12):
    """Prévision de trésorerie : encaissements attendus (créances clients) vs
    décaissements attendus (dettes fournisseurs), par semaine sur ``weeks``.

    Les factures échues et non payées sont regroupées dans le premier bucket
    (« en retard / à ce jour »). Le solde cumulé part de 0 (variation de
    trésorerie prévisionnelle, pas le solde bancaire réel).
    """
    from datetime import timedelta
    try:
        from apps.purchasing.models import PurchaseInvoice
    except Exception:
        PurchaseInvoice = None

    today = date.today()
    weeks = max(1, min(int(weeks or 12), 52))

    # Bornes de semaines (lundi). Bucket 0 = tout ce qui est en retard + semaine 0.
    def week_start(d):
        return d - timedelta(days=d.weekday())

    starts = [week_start(today) + timedelta(weeks=i) for i in range(weeks)]
    buckets = {s: {'inflow': Decimal('0'), 'outflow': Decimal('0')} for s in starts}
    last_start = starts[-1]

    def bucket_for(due):
        if due is None or due <= today:
            return starts[0]
        ws = week_start(due)
        if ws < starts[0]:
            return starts[0]
        if ws > last_start:
            return None  # au-delà de l'horizon
        return ws

    overdue_in = overdue_out = Decimal('0')

    # Encaissements attendus : reste dû des factures clients ouvertes.
    receivables = (Invoice.objects
                   .filter(company=company, document_type='invoice',
                           status__in=('open', 'partially_paid', 'overdue'),
                           remaining_amount__gt=0)
                   .values_list('due_date', 'remaining_amount', 'exchange_rate'))
    for due, amount, rate in receivables:
        b = bucket_for(due)
        # En dinars : la trésorerie prévisionnelle se lit dans une seule monnaie.
        montant = to_millime((amount or ZERO) * Decimal(str(rate or 1)))
        if due and due <= today:
            overdue_in += montant
        if b is not None:
            buckets[b]['inflow'] += montant

    # Décaissements attendus : reste dû des factures fournisseurs.
    if PurchaseInvoice is not None:
        payables = (PurchaseInvoice.objects
                    .filter(company=company, status__in=('open', 'partially_paid'),
                            remaining_amount__gt=0)
                    .values_list('due_date', 'remaining_amount'))
        for due, amount in payables:
            b = bucket_for(due)
            if due and due <= today:
                overdue_out += amount or Decimal('0')
            if b is not None:
                buckets[b]['outflow'] += amount or Decimal('0')

    # Mouvements attendus hors factures : salaires, TVA, échéance de crédit,
    # loyer. Ce sont les plus gros décaissements du mois et aucun ne figure
    # dans les créances ni les dettes fournisseurs — une prévision qui les
    # ignore est une fiction rassurante.
    from apps.accounting.cashflow import CashAccount, CashFlowEntry

    horizon = last_start + timedelta(days=6)
    for entree in CashFlowEntry.objects.filter(company=company, is_active=True):
        for echeance in entree.occurrences(horizon, depuis=today):
            b = bucket_for(echeance)
            if b is None:
                continue
            sens = 'inflow' if entree.direction == 'in' else 'outflow'
            buckets[b][sens] += entree.amount or Decimal('0')

    # Solde de départ : sans lui, la courbe dit la variation, pas la position —
    # et une variation ne dit jamais si l'on va dans le mur.
    comptes = list(CashAccount.objects.filter(company=company, is_active=True))
    solde_initial = sum((c.balance or Decimal('0') for c in comptes), Decimal('0'))
    decouvert = sum((c.overdraft_limit or Decimal('0') for c in comptes), Decimal('0'))
    solde_perime = any(c.is_stale for c in comptes)

    series = []
    running = solde_initial
    for s in starts:
        inflow = buckets[s]['inflow']
        outflow = buckets[s]['outflow']
        net = inflow - outflow
        running += net
        series.append({
            'week_start': s.isoformat(),
            'label': s.strftime('%d/%m'),
            'inflow': str(inflow),
            'outflow': str(outflow),
            'net': str(net),
            'cumulative': str(running),
        })

    total_in = sum((Decimal(w['inflow']) for w in series), Decimal('0'))
    total_out = sum((Decimal(w['outflow']) for w in series), Decimal('0'))

    # Première semaine où la position passe sous le découvert autorisé. C'est
    # la seule ligne du rapport qu'un dirigeant lit vraiment : un tableau de
    # chiffres ne se lit pas, une date de rupture si.
    rupture = None
    plancher = -decouvert
    for semaine in series:
        if Decimal(semaine['cumulative']) < plancher:
            rupture = semaine['week_start']
            break

    return {
        'company': company.name,
        'weeks': weeks,
        'as_of': today.isoformat(),
        'opening_balance': str(solde_initial),
        'overdraft_limit': str(decouvert),
        # Vrai quand un solde n'a pas été rafraîchi depuis plus de quinze jours :
        # la prévision reste affichée, mais son point de départ est douteux.
        'balance_stale': solde_perime,
        'accounts': [{
            'id': c.id, 'name': c.name, 'kind': c.kind,
            'balance': str(c.balance), 'balance_date': c.balance_date.isoformat(),
            'stale': c.is_stale,
        } for c in comptes],
        'total_inflow': str(total_in),
        'total_outflow': str(total_out),
        'net_forecast': str(total_in - total_out),
        'closing_balance': str(solde_initial + total_in - total_out),
        'shortfall_week': rupture,
        'overdue_inflow': str(overdue_in),
        'overdue_outflow': str(overdue_out),
        'series': series,
    }

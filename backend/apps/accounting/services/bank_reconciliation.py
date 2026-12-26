# backend/apps/accounting/services/bank_reconciliation.py
"""
Rapprochement bancaire : import d'un relevé (CSV / Excel) et lettrage des
lignes avec les paiements clients (billing.Payment).

Le parseur tolère les formats bancaires courants : en-têtes FR variés, montants
« 1 234,567 », colonnes débit/crédit séparées ou montant signé unique.
"""
import csv
import io
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

# En-têtes reconnus (minuscule, sans accents) -> champ normalisé
_HEADER_MAP = {
    'date': 'date', 'date operation': 'date', "date d'operation": 'date',
    'date valeur': 'date', 'date de valeur': 'date', 'date comptable': 'date',
    'libelle': 'label', 'libelles': 'label', 'description': 'label',
    'designation': 'label', 'motif': 'label', 'operation': 'label', 'label': 'label',
    'reference': 'reference', 'ref': 'reference', 'n piece': 'reference',
    'numero piece': 'reference', 'piece': 'reference',
    'montant': 'amount', 'amount': 'amount', 'valeur': 'amount',
    'debit': 'debit', 'débit': 'debit',
    'credit': 'credit', 'crédit': 'credit',
}

_DATE_FORMATS = ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d/%m/%y', '%Y/%m/%d', '%d.%m.%Y')


def _norm_header(value):
    v = str(value or '').strip().lower()
    v = (v.replace('é', 'e').replace('è', 'e').replace('ê', 'e')
          .replace('à', 'a').replace('°', ' ').replace('_', ' '))
    return re.sub(r'\s+', ' ', v).strip()


def _parse_date(value):
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value.date()
    if hasattr(value, 'year') and not isinstance(value, str):  # date
        return value
    s = str(value).strip().split(' ')[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(value):
    """« 1 234,567 » / « 1.234,56 » / « (250,000) » / -250.5 -> Decimal."""
    if value is None or value == '':
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    s = str(value).strip().replace(' ', '').replace(' ', '')
    negative = s.startswith('(') and s.endswith(')')
    s = s.strip('()').replace('DT', '').replace('TND', '').strip()
    if ',' in s and '.' in s:
        # le dernier séparateur est la décimale
        if s.rfind(',') > s.rfind('.'):
            s = s.replace('.', '').replace(',', '.')
        else:
            s = s.replace(',', '')
    else:
        s = s.replace(',', '.')
    try:
        amount = Decimal(s)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def _rows_from_csv(content):
    text = None
    for enc in ('utf-8-sig', 'utf-8', 'latin-1'):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError('Encodage du fichier non reconnu.')
    delimiter = ';' if text.count(';') >= text.count(',') else ','
    return list(csv.reader(io.StringIO(text), delimiter=delimiter))


def _rows_from_xlsx(content):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    return [[c for c in row] for row in ws.iter_rows(values_only=True)]


def parse_statement_file(content, filename):
    """Fichier -> liste de dicts {date, label, reference, amount}.

    Lève ValueError avec un message clair si le format n'est pas exploitable.
    """
    if filename.lower().endswith(('.xlsx', '.xlsm')):
        rows = _rows_from_xlsx(content)
    else:
        rows = _rows_from_csv(content)

    # Cherche la ligne d'en-tête dans les 10 premières lignes.
    header_idx, mapping = None, {}
    for i, row in enumerate(rows[:10]):
        m = {}
        for col, cell in enumerate(row or []):
            key = _HEADER_MAP.get(_norm_header(cell))
            if key and key not in m:
                m[key] = col
        if 'date' in m and ('amount' in m or ('debit' in m and 'credit' in m)):
            header_idx, mapping = i, m
            break
    if header_idx is None:
        raise ValueError(
            "Impossible de trouver les colonnes du relevé. Le fichier doit contenir "
            "au minimum une colonne Date et une colonne Montant (ou Débit/Crédit).")

    parsed = []
    for row in rows[header_idx + 1:]:
        if not row or all(c in (None, '') for c in row):
            continue

        def cell(key):
            col = mapping.get(key)
            return row[col] if col is not None and col < len(row) else None

        date = _parse_date(cell('date'))
        if 'amount' in mapping:
            amount = _parse_amount(cell('amount'))
        else:
            debit = _parse_amount(cell('debit')) or Decimal('0')
            credit = _parse_amount(cell('credit')) or Decimal('0')
            amount = credit - debit
        if amount is None or (date is None and not str(cell('label') or '').strip()):
            continue
        parsed.append({
            'date': date,
            'label': str(cell('label') or '').strip()[:500],
            'reference': str(cell('reference') or '').strip()[:200],
            'amount': amount.quantize(Decimal('0.001')),
        })
    if not parsed:
        raise ValueError('Aucune opération exploitable trouvée dans le fichier.')
    return parsed


# ----------------------------------------------------------------- lettrage
MATCH_WINDOW_DAYS = 15


def _matched_payment_ids(company):
    from apps.accounting.models import BankStatementLine
    return set(BankStatementLine.objects.filter(
        statement__company=company, status='matched',
        matched_payment__isnull=False).values_list('matched_payment_id', flat=True))


def _matched_supplier_payment_ids(company):
    from apps.accounting.models import BankStatementLine
    return set(BankStatementLine.objects.filter(
        statement__company=company, status='matched',
        matched_supplier_payment__isnull=False,
    ).values_list('matched_supplier_payment_id', flat=True))


def _window(qs, line, field):
    """Restreint aux règlements datés à ±15 jours de l'opération bancaire."""
    if not line.date:
        return qs
    return qs.filter(**{
        f'{field}__gte': line.date - timedelta(days=MATCH_WINDOW_DAYS),
        f'{field}__lte': line.date + timedelta(days=MATCH_WINDOW_DAYS),
    })


def candidate_payments(line, exclude_payment_ids=None):
    """Encaissements clients de même montant, à ±15 jours, pas déjà rapprochés."""
    from apps.billing.models import Payment
    if line.amount is None or line.amount <= 0:
        return Payment.objects.none()
    qs = Payment.objects.filter(
        company=line.statement.company, status='completed', amount=abs(line.amount),
    ).select_related('invoice', 'contact')
    qs = _window(qs, line, 'payment_date')
    exclude = exclude_payment_ids if exclude_payment_ids is not None else _matched_payment_ids(line.statement.company)
    return qs.exclude(id__in=exclude).order_by('payment_date')[:8]


def candidate_supplier_payments(line, exclude_payment_ids=None):
    """
    Décaissements fournisseurs candidats pour une ligne au débit.

    Le rapprochement se fait sur le **net versé** et non sur le montant imputé :
    quand une retenue à la source est opérée, la banque ne voit sortir que le
    net, et chercher le montant brut ne trouvait jamais rien.
    """
    from apps.purchasing.models import SupplierPayment
    if line.amount is None or line.amount >= 0:
        return SupplierPayment.objects.none()

    montant = abs(line.amount)
    qs = SupplierPayment.objects.filter(
        company=line.statement.company,
    ).select_related('purchase_invoice', 'supplier')
    qs = _window(qs, line, 'payment_date')
    exclude = (exclude_payment_ids if exclude_payment_ids is not None
               else _matched_supplier_payment_ids(line.statement.company))
    candidats = [p for p in qs.exclude(id__in=exclude).order_by('payment_date')
                 if _net(p) == montant]
    return candidats[:8]


def _net(supplier_payment):
    """Montant réellement sorti de banque : brut moins la retenue opérée."""
    brut = Decimal(str(supplier_payment.amount or 0))
    retenue = Decimal(str(supplier_payment.withholding_amount or 0))
    return (brut - retenue).quantize(Decimal('0.001'))


def auto_match(statement, user=None):
    """
    Rapproche automatiquement les lignes n'ayant qu'UN seul candidat exact.

    Le sens de la ligne choisit le gisement : un crédit se cherche parmi les
    encaissements clients, un débit parmi les règlements fournisseurs.
    """
    matched = 0
    pris_clients = _matched_payment_ids(statement.company)
    pris_fournisseurs = _matched_supplier_payment_ids(statement.company)
    with transaction.atomic():
        for line in statement.lines.filter(status='unmatched'):
            if (line.amount or 0) > 0:
                candidats = list(candidate_payments(line, exclude_payment_ids=pris_clients))
                champ, pris = 'matched_payment', pris_clients
            else:
                candidats = list(candidate_supplier_payments(
                    line, exclude_payment_ids=pris_fournisseurs))
                champ, pris = 'matched_supplier_payment', pris_fournisseurs
            if len(candidats) != 1:
                continue
            setattr(line, champ, candidats[0])
            line.status = 'matched'
            line.matched_at = timezone.now()
            line.matched_by = user
            line.save(update_fields=[champ, 'status', 'matched_at', 'matched_by'])
            pris.add(candidats[0].id)
            matched += 1
    return matched

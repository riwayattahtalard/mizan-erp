# backend/apps/accounting/management/commands/post_company_journal.py
"""
Bulk-generate journal entries for a whole company.

Optimized for large datasets: in-memory voucher counters and bulk_create, so it
scales to tens of thousands of invoices (unlike post_invoice, which counts the
DB once per entry). Reposts from scratch: existing entries for the company are
removed first.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.companies.models import Company
from apps.billing.models import Invoice, Payment
from apps.core.money import to_millime
from apps.accounting.models import LedgerAccount, JournalEntry, JournalEntryLine
from apps.accounting import chart_of_accounts as coa

ZERO = Decimal('0.000')
BATCH = 1000


def _normalize(account_id, debit, credit):
    """Return a (account_id, debit, credit) line with non-negative amounts."""
    net = to_millime(debit) - to_millime(credit)
    if net >= ZERO:
        return account_id, net, ZERO
    return account_id, ZERO, -net


class Command(BaseCommand):
    help = "Bulk-generate balanced journal entries from a company's invoices and payments."

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, required=True)

    def handle(self, *args, **opts):
        try:
            company = Company.objects.get(id=opts['company'])
        except Company.DoesNotExist:
            raise CommandError(f"Société id={opts['company']} introuvable.")

        accounts = {a.code: a.id for a in LedgerAccount.objects.filter(company=company)}
        required = [coa.ACC_CLIENTS, coa.ACC_SALES_GOODS, coa.ACC_VAT_COLLECTED,
                    coa.ACC_FODEC_COLLECTED, coa.ACC_STAMP_DUTY, coa.ACC_BANK, coa.ACC_CASH,
                    coa.ACC_WHT_SUFFERED]
        missing = [c for c in required if c not in accounts]
        if missing:
            raise CommandError(f"Comptes manquants {missing}. Lancez 'seed_tunisian_accounts --company {company.id}'.")

        self.stdout.write(f"Suppression des écritures existantes de {company.name}…")
        JournalEntry.objects.filter(company=company).delete()

        counters = {}

        def next_number(journal, year):
            key = (journal, year)
            counters[key] = counters.get(key, 0) + 1
            return f"{journal}-{year}-{counters[key]:04d}"

        # ---- Invoices -> Journal des ventes (VT) ----
        n_inv = self._post_invoices(company, accounts, next_number)
        # ---- Payments -> Banque/Caisse (BQ/CA) ----
        n_pay = self._post_payments(company, accounts, next_number)

        self.stdout.write(self.style.SUCCESS(
            f"Terminé : {n_inv} factures et {n_pay} paiements comptabilisés pour {company.name}."
        ))

    def _post_invoices(self, company, accounts, next_number):
        qs = (Invoice.objects.filter(company=company, is_archived=False)
              .exclude(status__in=['draft', 'cancelled'])
              .select_related('contact').order_by('invoice_date', 'id'))
        entries, pending = [], []  # pending: list of (index_in_entries, [(code,debit,credit)])
        total = 0

        def flush():
            nonlocal entries, pending
            if not entries:
                return
            with transaction.atomic():
                JournalEntry.objects.bulk_create(entries, batch_size=BATCH)
                lines = []
                for entry, (raw, partner_id) in zip(entries, pending):
                    for code, debit, credit in raw:
                        acc_id, d, c = _normalize(accounts[code], debit, credit)
                        if d == ZERO and c == ZERO:
                            continue
                        # Le tiers sur le compte collectif clients : sans lui,
                        # livre des tiers et balance âgée restent vides.
                        lines.append(JournalEntryLine(
                            entry=entry, account_id=acc_id, label=entry.label, debit=d, credit=c,
                            partner_id=partner_id if code == coa.ACC_CLIENTS else None))
                JournalEntryLine.objects.bulk_create(lines, batch_size=BATCH)
            entries, pending = [], []

        for inv in qs.iterator(chunk_size=BATCH):
            if not inv.invoice_date:
                continue
            ttc, ht = to_millime(inv.total_amount), to_millime(inv.subtotal_ht)
            tva, fodec, timbre = to_millime(inv.total_tax), to_millime(inv.fodec_amount), to_millime(inv.stamp_duty)
            if ttc == ZERO and ht == ZERO:
                continue
            is_credit_note = getattr(inv, 'document_type', 'invoice') == 'credit_note'
            doc_label = 'Avoir' if is_credit_note else 'Facture'
            entry = JournalEntry(
                company=company, journal='VT',
                entry_number=next_number('VT', inv.invoice_date.year),
                date=inv.invoice_date, reference=inv.invoice_number,
                label=f"{doc_label} {inv.invoice_number} - {inv.contact.get_display_name()}",
                source_invoice_id=inv.id,
            )
            raw = [(coa.ACC_CLIENTS, ttc, ZERO), (coa.ACC_SALES_GOODS, ZERO, ht)]
            if tva != ZERO:
                raw.append((coa.ACC_VAT_COLLECTED, ZERO, tva))
            if fodec != ZERO:
                raw.append((coa.ACC_FODEC_COLLECTED, ZERO, fodec))
            if timbre != ZERO:
                raw.append((coa.ACC_STAMP_DUTY, ZERO, timbre))
            if is_credit_note:
                # Un avoir contrepasse la facture : mêmes comptes, sens inversé.
                raw = [(code, credit, debit) for code, debit, credit in raw]
            entries.append(entry)
            pending.append((raw, inv.contact_id))
            total += 1
            if len(entries) >= BATCH:
                flush()
                self.stdout.write(f"  Ventes comptabilisées : {total}…")
        flush()
        self.stdout.write(self.style.SUCCESS(f"  Factures comptabilisées : {total}"))
        return total

    def _post_payments(self, company, accounts, next_number):
        qs = (Payment.objects.filter(company=company, status='completed')
              .select_related('invoice', 'contact').order_by('payment_date', 'id'))
        entries, pending = [], []
        total = 0

        def flush():
            nonlocal entries, pending
            if not entries:
                return
            with transaction.atomic():
                JournalEntry.objects.bulk_create(entries, batch_size=BATCH)
                lines = []
                for entry, (raw, partner_id) in zip(entries, pending):
                    for code, debit, credit in raw:
                        acc_id, d, c = _normalize(accounts[code], debit, credit)
                        if d == ZERO and c == ZERO:
                            continue
                        # Le tiers sur le compte collectif clients : sans lui,
                        # livre des tiers et balance âgée restent vides.
                        lines.append(JournalEntryLine(
                            entry=entry, account_id=acc_id, label=entry.label, debit=d, credit=c,
                            partner_id=partner_id if code == coa.ACC_CLIENTS else None))
                JournalEntryLine.objects.bulk_create(lines, batch_size=BATCH)
            entries, pending = [], []

        for pay in qs.iterator(chunk_size=BATCH):
            if not pay.payment_date:
                continue
            amount = to_millime(pay.amount)
            if amount == ZERO:
                continue
            journal = 'CA' if pay.payment_method == 'cash' else 'BQ'
            treasury = coa.ACC_CASH if pay.payment_method == 'cash' else coa.ACC_BANK
            inv_no = pay.invoice.invoice_number if pay.invoice_id else ''
            entry = JournalEntry(
                company=company, journal=journal,
                entry_number=next_number(journal, pay.payment_date.year),
                date=pay.payment_date, reference=pay.payment_number,
                label=f"Règlement {inv_no} - {pay.contact.get_display_name()}",
                source_payment_id=pay.id,
            )
            # RS subie : le net en trésorerie, la retenue en avance d'impôt (4364).
            withholding = to_millime(getattr(pay, 'withholding_amount', 0) or 0)
            raw = [(treasury, amount - withholding, ZERO)]
            if withholding != ZERO:
                raw.append((coa.ACC_WHT_SUFFERED, withholding, ZERO))
            raw.append((coa.ACC_CLIENTS, ZERO, amount))
            entries.append(entry)
            pending.append((raw, pay.contact_id))
            total += 1
            if len(entries) >= BATCH:
                flush()
                self.stdout.write(f"  Règlements comptabilisés : {total}…")
        flush()
        self.stdout.write(self.style.SUCCESS(f"  Paiements comptabilisés : {total}"))
        return total

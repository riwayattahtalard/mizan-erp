# backend/apps/odoo_import/management/commands/import_odoo_accounting.py
"""
Import the REAL Odoo general ledger into the local accounting models.

Brings over the authoritative bookkeeping (sales, purchases, bank, cash,
withholding tax, bills of exchange…) instead of the simplified entries generated
from invoices. After this, the local reports match Odoo to the dinar.

Imports:
    account.journal     -> in-memory journal map (code/name)
    account.account     -> accounting.LedgerAccount  (real chart with sub-accounts)
    account.move        -> accounting.JournalEntry
    account.move.line   -> accounting.JournalEntryLine (with partner, due date, lettrage)

Idempotent via OdooRef. The previously *generated* entries (linked to invoices /
payments) are removed first so figures aren't double-counted.

    python manage.py import_odoo_accounting --url ... --db ... --user ... --password ... --company 39
"""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils.dateparse import parse_date

from apps.companies.models import Company
from apps.accounting.models import LedgerAccount, JournalEntry, JournalEntryLine
from apps.odoo_import.client import OdooClient
from apps.odoo_import.models import OdooRef

ZERO = Decimal('0.000')


def _m2o_id(value):
    return value[0] if isinstance(value, (list, tuple)) and value else None


def _m2o_name(value):
    return value[1] if isinstance(value, (list, tuple)) and len(value) > 1 else ''


def _dec(value):
    return Decimal(str(value or 0))


def statement_for(code):
    """Map an SCE account code to a financial-statement section."""
    c = code[0] if code else '0'
    if c == '6':
        return 'expense'
    if c == '7':
        return 'income'
    if c in ('2', '3', '5'):
        return 'asset'
    if c == '1':
        return 'equity'
    if c == '4':
        if code.startswith(('41', '409', '425', '455', '46', '47')):
            return 'asset'
        return 'liability'
    return 'asset'


class Command(BaseCommand):
    help = "Import the real Odoo general ledger (accounts, moves, move lines)."

    def add_arguments(self, parser):
        parser.add_argument('--url', required=True)
        parser.add_argument('--db', required=True)
        parser.add_argument('--user', required=True)
        parser.add_argument('--password', required=True)
        parser.add_argument('--company', type=int, required=True)
        parser.add_argument('--batch-size', type=int, default=2000)
        parser.add_argument('--verify-ssl', action='store_true', default=False)
        parser.add_argument('--keep-generated', action='store_true', default=False,
                            help="Do not delete the previously generated invoice/payment entries")

    def handle(self, *args, **opts):
        # L'import écrit lui-même les écritures comptables : la comptabilisation
        # automatique n'a rien à faire ici, elle produirait une seconde
        # comptabilité concurrente sur les mêmes pièces.
        from apps.accounting.services import posting

        with posting.auto_post_disabled():
            return self._run(*args, **opts)

    def _run(self, *args, **opts):
        try:
            self.company = Company.objects.get(id=opts['company'])
        except Company.DoesNotExist:
            raise CommandError(f"Société id={opts['company']} introuvable.")

        self.batch = opts['batch_size']
        self.client = OdooClient(opts['url'], opts['db'], opts['user'], opts['password'],
                                 verify_ssl=opts['verify_ssl'])
        self.client.authenticate()
        self.stdout.write(self.style.SUCCESS(f"Connecté à Odoo {self.client.version().get('server_version')}."))

        self._load_maps()

        if not opts['keep_generated']:
            generated = JournalEntry.objects.filter(company=self.company).filter(
                Q(source_invoice__isnull=False) | Q(source_payment__isnull=False)
                | Q(source_purchase_invoice__isnull=False)
                | Q(source_supplier_payment__isnull=False)
                | Q(source_payroll_period__isnull=False)
                | Q(source_expense__isnull=False))
            n = generated.count()
            generated.delete()
            self.stdout.write(self.style.WARNING(f"Écritures générées supprimées : {n}"))

        self._import_journals()
        self._import_accounts()
        self._import_moves()
        self._import_move_lines()

        # Le grand livre de cette société vient désormais d'Odoo : on coupe la
        # comptabilisation automatique, sinon la première facture enregistrée
        # dans l'application recréerait l'écriture qu'on vient d'écraser.
        if not self.company.external_ledger:
            self.company.external_ledger = True
            self.company.save(update_fields=['external_ledger'])
            self.stdout.write(self.style.WARNING(
                "Société marquée « grand livre externe » : la comptabilisation "
                "automatique est désactivée. Décochez-la si vous repassez à une "
                "comptabilité tenue dans l'application."))

        self.stdout.write(self.style.SUCCESS("\nImport du grand livre Odoo terminé."))

    # ------------------------------------------------------------------ maps
    def _load_maps(self):
        self.partner_map = dict(OdooRef.objects.filter(
            company=self.company, odoo_model='res.partner').values_list('odoo_id', 'target_id'))
        self.account_map = dict(OdooRef.objects.filter(
            company=self.company, odoo_model='account.account').values_list('odoo_id', 'target_id'))
        self.move_map = dict(OdooRef.objects.filter(
            company=self.company, odoo_model='account.move').values_list('odoo_id', 'target_id'))
        self.line_done = set(OdooRef.objects.filter(
            company=self.company, odoo_model='account.move.line').values_list('odoo_id', flat=True))
        self.journal_map = {}  # odoo_journal_id -> {'code','name'}

    def _refs(self, model, pairs):
        return [OdooRef(company=self.company, odoo_model=model, odoo_id=oid,
                        target_model=tmodel, target_id=tid) for oid, tid, tmodel in pairs]

    def _iter(self, model, domain, fields, order='id'):
        offset = 0
        while True:
            rows = self.client.search_read(model, domain, fields, limit=self.batch, offset=offset, order=order)
            if not rows:
                return
            yield rows
            offset += len(rows)

    # -------------------------------------------------------------- journals
    def _import_journals(self):
        rows = self.client.search_read('account.journal', [], ['code', 'name', 'type'])
        for r in rows:
            self.journal_map[r['id']] = {'code': (r.get('code') or 'OD')[:12], 'name': (r.get('name') or '')[:120]}
        self.stdout.write(self.style.SUCCESS(f"  Journaux : {len(rows)}"))

    # -------------------------------------------------------------- accounts
    def _import_accounts(self):
        fields = ['code', 'name', 'reconcile']
        count = 0
        for rows in self._iter('account.account', [], fields, order='code'):
            new = [r for r in rows if r['id'] not in self.account_map]
            objs = [LedgerAccount(
                company=self.company, code=(r.get('code') or str(r['id']))[:20],
                name=(r.get('name') or '')[:255],
                account_class=(int(r['code'][0]) if r.get('code') and r['code'][0].isdigit() else 0),
                statement=statement_for(r.get('code') or ''),
                reconcile=bool(r.get('reconcile')),
            ) for r in new]
            if objs:
                with transaction.atomic():
                    # Some codes may already exist (seeded). Create only the new codes.
                    existing_codes = set(LedgerAccount.objects.filter(
                        company=self.company, code__in=[o.code for o in objs]).values_list('code', flat=True))
                    to_create = [o for o in objs if o.code not in existing_codes]
                    LedgerAccount.objects.bulk_create(to_create, batch_size=self.batch)
                    # Map every new odoo account to its local LedgerAccount (created or pre-existing).
                    code_to_id = dict(LedgerAccount.objects.filter(
                        company=self.company,
                        code__in=[o.code for o in objs]).values_list('code', 'id'))
                    pairs = [(r['id'], code_to_id[o.code], 'accounting.LedgerAccount')
                             for r, o in zip(new, objs) if o.code in code_to_id]
                    OdooRef.objects.bulk_create(self._refs('account.account', pairs), ignore_conflicts=True)
                    for r, o in zip(new, objs):
                        if o.code in code_to_id:
                            self.account_map[r['id']] = code_to_id[o.code]
            count += len(rows)
        self.stdout.write(self.style.SUCCESS(f"  Comptes du plan : {count}"))

    # ----------------------------------------------------------------- moves
    def _import_moves(self):
        fields = ['name', 'date', 'journal_id', 'ref', 'state']
        count = 0
        for rows in self._iter('account.move', [], fields):
            new = [r for r in rows if r['id'] not in self.move_map]
            objs = []
            for r in new:
                j = self.journal_map.get(_m2o_id(r.get('journal_id')), {})
                d = parse_date(r.get('date') or '')
                if d is None:
                    continue
                objs.append(JournalEntry(
                    company=self.company,
                    journal=j.get('code', 'OD'), journal_name=j.get('name', ''),
                    entry_number=(r.get('name') or '')[:40], date=d,
                    reference=(r.get('ref') or '')[:100],
                    label=(r.get('name') or r.get('ref') or '')[:255],
                    is_posted=(r.get('state') == 'posted'),
                ))
            valid = [r for r in new if parse_date(r.get('date') or '')]
            if objs:
                with transaction.atomic():
                    JournalEntry.objects.bulk_create(objs, batch_size=self.batch)
                    pairs = [(r['id'], o.pk, 'accounting.JournalEntry') for r, o in zip(valid, objs)]
                    OdooRef.objects.bulk_create(self._refs('account.move', pairs), ignore_conflicts=True)
                    for r, o in zip(valid, objs):
                        self.move_map[r['id']] = o.pk
            count += len(rows)
            self.stdout.write(f"  Écritures (pièces) : {count}…")
        self.stdout.write(self.style.SUCCESS(f"  Écritures (pièces) importées : {count}"))

    # ------------------------------------------------------------ move lines
    def _import_move_lines(self):
        fields = ['name', 'account_id', 'move_id', 'debit', 'credit',
                  'partner_id', 'date_maturity', 'full_reconcile_id']
        count = skipped = 0
        for rows in self._iter('account.move.line', [], fields):
            objs, pairs = [], []
            for r in rows:
                if r['id'] in self.line_done:
                    continue
                entry_id = self.move_map.get(_m2o_id(r.get('move_id')))
                account_id = self.account_map.get(_m2o_id(r.get('account_id')))
                if not entry_id or not account_id:
                    skipped += 1
                    continue
                rec = r.get('full_reconcile_id')
                objs.append(JournalEntryLine(
                    entry_id=entry_id, account_id=account_id,
                    label=(r.get('name') or '')[:255],
                    debit=_dec(r.get('debit')), credit=_dec(r.get('credit')),
                    partner_id=self.partner_map.get(_m2o_id(r.get('partner_id'))),
                    due_date=parse_date(r.get('date_maturity') or '') or None,
                    reconciled=bool(rec), reconcile_ref=(_m2o_name(rec) or '')[:40],
                ))
                pairs.append(r['id'])
            if objs:
                with transaction.atomic():
                    JournalEntryLine.objects.bulk_create(objs, batch_size=self.batch)
                    self.line_done.update(pairs)
                    # Persist line refs in bulk (target_id not needed individually for lines).
                    OdooRef.objects.bulk_create(
                        [OdooRef(company=self.company, odoo_model='account.move.line', odoo_id=oid,
                                 target_model='accounting.JournalEntryLine', target_id=o.pk)
                         for oid, o in zip(pairs, objs)], ignore_conflicts=True)
            count += len(objs)
            self.stdout.write(f"  Lignes d'écriture : {count}…")
        msg = f"  Lignes d'écriture importées : {count}"
        if skipped:
            msg += f" ({skipped} ignorées : compte/pièce non mappé)"
        self.stdout.write(self.style.SUCCESS(msg))

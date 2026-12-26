# backend/apps/odoo_import/management/commands/repair_odoo_import.py
"""
Répare, EN PLACE, les données déjà importées d'Odoo et leurs écritures, sans
réimporter ni recomptabiliser (la société saisit désormais du réel dans Mizan : on ne
repart pas de zéro). Idempotent — une seconde passe ne change rien.

1. Timbre sorti de la TVA. Odoo range le droit de timbre parmi les taxes :
   l'import mettait TVA + timbre dans ``total_tax`` et 0 dans ``stamp_duty``.
   La TVA collectée était gonflée du timbre, le droit de timbre restait à zéro.
   -> facture : TVA = somme des lignes, timbre = l'écart ; écriture : la ligne
   4367 ramenée à la TVA, une ligne 4369 pour le timbre.
2. Tiers sur les lignes clients. La comptabilisation en masse ne rattachait
   pas le client aux lignes 411 : livre des tiers et balance âgée vides.
3. Règlements (relit Odoo) : mode de paiement d'après le journal (espèces en
   caisse 54 et journal CA, chèque, traite), journal « Retenue à la source »
   en avance d'impôt 4364, paiements encore en brouillon dans Odoo annulés.
4. Équipe de vente (relit Odoo) des factures et des clients : c'est elle qui
   range les impayés par PV (par agence).
5. Échéance sur les lignes clients et lettrage des factures soldées : sans
   lui, la balance âgée additionnait tout l'historique.

Une écriture d'une période verrouillée (``accounting_lock_date``) n'est jamais
touchée : elle est comptée et signalée.

    python manage.py repair_odoo_import --company 58 [--dry-run] [--skip-odoo] \\
        [--url ... --db ... --user ... --password ... --odoo-company 1]
"""
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum

from apps.accounting import chart_of_accounts as coa
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services.posting import _next_entry_number
from apps.billing.models import Invoice, Payment
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import to_millime
from apps.odoo_import.mapping import (
    is_withholding_journal, payment_method_for_journal, withholding_rate_from_journal,
)
from apps.odoo_import.models import OdooRef

ZERO = Decimal('0.000')
# Écart TVA/timbre admis : le timbre tunisien (1,000 ; 0,600 avant 2021). Un
# écart plus grand n'est pas un timbre — on n'y touche pas, on le signale.
MAX_STAMP = Decimal('2.000')
PAYMENT_STATES = ('posted', 'sent', 'reconciled')
BATCH = 1000
# Note posée par l'import sur la facture fictive d'un paiement sans facture.
PLACEHOLDER_NOTE = 'paiement sans facture'


def _normalized(net):
    """Solde signé (crédit - débit) -> (débit, crédit) positifs."""
    net = to_millime(net)
    return (ZERO, net) if net >= ZERO else (-net, ZERO)


def _m2o_name(value):
    return str(value[1]) if isinstance(value, (list, tuple)) and len(value) > 1 else ''


class Command(BaseCommand):
    help = "Répare en place les factures, règlements et écritures importés d'Odoo."

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, required=True)
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--skip-odoo', action='store_true',
                            help="Seulement les étapes sans Odoo (timbre, tiers)")
        parser.add_argument('--url'); parser.add_argument('--db')
        parser.add_argument('--user'); parser.add_argument('--password')
        parser.add_argument('--odoo-company', type=int, default=None)

    # ------------------------------------------------------------------ main
    def handle(self, *args, **opts):
        try:
            self.company = Company.objects.get(id=opts['company'])
        except Company.DoesNotExist:
            raise CommandError(f"Société id={opts['company']} introuvable.")
        self.lock = getattr(self.company, 'accounting_lock_date', None)
        self.stats = Counter()
        self.accounts = {a.code: a for a in LedgerAccount.objects.filter(company=self.company)}
        for code in (coa.ACC_VAT_COLLECTED, coa.ACC_STAMP_DUTY, coa.ACC_CASH, coa.ACC_WHT_SUFFERED):
            if code not in self.accounts:
                raise CommandError(f"Compte {code} absent du plan de la société (seed_tunisian_accounts).")

        odoo = None if opts['skip_odoo'] else self._odoo_data(opts)
        with transaction.atomic():
            self._split_stamp()
            if odoo:
                self._fix_payments(odoo['payments'])
                self._fix_teams(odoo['invoice_teams'], odoo['partner_teams'])
                self._fix_prices(odoo['products'], odoo['sites'])
            self._cancel_orphan_placeholders()
            self._backfill_partners()
            self._due_dates_and_lettering()
            if opts['dry_run']:
                transaction.set_rollback(True)

        verb = 'SIMULATION — rien n’a été écrit' if opts['dry_run'] else 'Réparation appliquée'
        self.stdout.write(self.style.SUCCESS(verb))
        for k in sorted(self.stats):
            self.stdout.write(f"  {k:55} {self.stats[k]}")

    def _locked(self, d):
        if self.lock and d and d <= self.lock:
            self.stats['écritures en période verrouillée (non touchées)'] += 1
            return True
        return False

    def _refs(self, odoo_model, target_model):
        return dict(OdooRef.objects.filter(
            company=self.company, odoo_model=odoo_model, target_model=target_model,
        ).values_list('target_id', 'odoo_id'))

    # ------------------------------------------------------- 1. timbre / TVA
    def _split_stamp(self):
        imported = self._refs('account.invoice', 'billing.Invoice')
        qs = (Invoice.objects.filter(company=self.company, id__in=list(imported), stamp_duty=ZERO)
              .annotate(line_vat=Sum('line_items__tax_amount')))
        for inv in qs.iterator(chunk_size=BATCH):
            sign = -1 if (inv.subtotal_ht or ZERO) < ZERO else 1
            vat = to_millime((inv.line_vat or ZERO) * sign)
            stamp = to_millime((inv.total_tax or ZERO) - vat)
            if stamp == ZERO:
                continue
            if abs(stamp) > MAX_STAMP:
                self.stats['factures : écart TVA hors timbre (signalées, non touchées)'] += 1
                continue
            entry = JournalEntry.objects.filter(source_invoice=inv).first()
            if entry and self._locked(entry.date):
                continue
            Invoice.objects.filter(pk=inv.pk).update(total_tax=vat, stamp_duty=stamp)
            self.stats['factures : timbre sorti de la TVA'] += 1
            if entry:
                self._split_entry(entry, vat, stamp)

    def _split_entry(self, entry, vat, stamp):
        """Écriture de vente : 4367 ramenée à la TVA, timbre en 4369.

        Les avoirs importés d'Odoo sont des factures à montants NÉGATIFS (pas
        des ``credit_note``) : le signe de la TVA et du timbre suffit à placer
        la ligne au débit ou au crédit, comme l'avait fait la comptabilisation.
        """
        vat_acc, stamp_acc = self.accounts[coa.ACC_VAT_COLLECTED], self.accounts[coa.ACC_STAMP_DUTY]
        lines = list(entry.lines.all())
        if any(l.account_id == stamp_acc.id for l in lines):
            return  # déjà réparée
        vat_line = next((l for l in lines if l.account_id == vat_acc.id), None)
        if vat_line is None:
            return
        d, c = _normalized(vat)
        if d == ZERO and c == ZERO:
            vat_line.delete()
        else:
            JournalEntryLine.objects.filter(pk=vat_line.pk).update(debit=d, credit=c)
        d, c = _normalized(stamp)
        JournalEntryLine.objects.create(entry=entry, account=stamp_acc, label=vat_line.label,
                                        debit=d, credit=c)
        self.stats['écritures de vente : ligne timbre 4369 créée'] += 1

    # ---------------------------------------------------- 2. tiers sur 411
    def _backfill_partners(self):
        """Le client de la pièce (facture ou règlement) sur ses lignes 411."""
        base = JournalEntryLine.objects.filter(
            entry__company=self.company, partner__isnull=True, account__reconcile=True)
        if self.lock:
            base = base.exclude(entry__date__lte=self.lock)
        entries = JournalEntry.objects.filter(company=self.company)
        for label, field in (('factures', 'source_invoice__contact_id'),
                             ('règlements', 'source_payment__contact_id')):
            by_contact = {}
            for entry_id, contact_id in entries.filter(**{f'{field}__isnull': False}).values_list('id', field):
                by_contact.setdefault(contact_id, []).append(entry_id)
            n = 0
            for contact_id, ids in by_contact.items():
                for i in range(0, len(ids), BATCH):
                    n += base.filter(entry_id__in=ids[i:i + BATCH]).update(partner_id=contact_id)
            self.stats[f'lignes clients rattachées à leur client ({label})'] += n

    # -------------------------------------------------------- 3. règlements
    def _fix_payments(self, odoo_payments):
        refs = self._refs('account.payment', 'billing.Payment')
        bank, cash = self.accounts[coa.ACC_BANK], self.accounts[coa.ACC_CASH]
        wht = self.accounts[coa.ACC_WHT_SUFFERED]
        qs = Payment.objects.filter(company=self.company, id__in=list(refs)).order_by('payment_date', 'id')
        for pay in qs.iterator(chunk_size=BATCH):
            od = odoo_payments.get(refs[pay.id])
            if od is None:
                continue
            entry = JournalEntry.objects.filter(source_payment=pay).first()
            if entry and self._locked(entry.date):
                continue

            if od['state'] not in PAYMENT_STATES:
                if pay.status == 'completed':
                    Payment.objects.filter(pk=pay.pk).update(status='cancelled')
                    if entry:
                        entry.delete()
                    self.stats['règlements en brouillon dans Odoo : annulés'] += 1
                continue

            journal = od['journal']
            method = payment_method_for_journal(journal)
            changes = {}
            if pay.payment_method != method:
                changes['payment_method'] = method
            if is_withholding_journal(journal) and (pay.withholding_amount or ZERO) != pay.amount:
                changes['withholding_amount'] = pay.amount
                changes['withholding_rate'] = withholding_rate_from_journal(journal)
            if not changes:
                continue
            Payment.objects.filter(pk=pay.pk).update(**changes)
            self.stats[f"règlements : mode -> {changes.get('payment_method', pay.payment_method)}"] += 1
            if not entry:
                continue
            tre = entry.lines.filter(account=bank).first()
            if 'withholding_amount' in changes and tre:
                JournalEntryLine.objects.filter(pk=tre.pk).update(account=wht)
                self.stats['écritures : retenue à la source -> 4364'] += 1
            elif method == 'cash' and tre:
                JournalEntryLine.objects.filter(pk=tre.pk).update(account=cash)
                if entry.journal != 'CA':
                    JournalEntry.objects.filter(pk=entry.pk).update(
                        journal='CA', entry_number=_next_entry_number(self.company, 'CA', entry.date))
                self.stats['écritures : espèces -> caisse 54 (journal CA)'] += 1

    def _cancel_orphan_placeholders(self):
        """Factures fictives créées par l'import pour porter les paiements
        Odoo sans facture : ce ne sont pas des ventes. Leur écriture créditait
        un faux chiffre d'affaires (707) et soldait l'avance du client sur le
        411. Annulées, sans écriture : le paiement redevient ce qu'il est dans
        Odoo, une avance au crédit du client (non lettrée)."""
        qs = (Invoice.objects.filter(company=self.company, notes__icontains=PLACEHOLDER_NOTE)
              .exclude(status='cancelled'))
        for inv in qs:
            entry = JournalEntry.objects.filter(source_invoice=inv).first()
            if entry and self._locked(entry.date):
                continue
            Invoice.objects.filter(pk=inv.pk).update(status='cancelled', remaining_amount=ZERO)
            if entry:
                entry.delete()
            JournalEntryLine.objects.filter(entry__company=self.company,
                                            reconcile_ref=f"F{inv.pk}").update(
                reconciled=False, reconcile_ref='')
            self.stats["factures fictives (paiements sans facture) : annulées"] += 1

    # ------------------------------------------------ 5. échéances, lettrage
    def _due_dates_and_lettering(self):
        from apps.accounting.services.lettering import letter_company
        lines = JournalEntryLine.objects.filter(
            entry__company=self.company, account__code=coa.ACC_CLIENTS,
            entry__source_invoice__isnull=False, due_date__isnull=True)
        if self.lock:
            lines = lines.exclude(entry__date__lte=self.lock)
        by_due = {}
        for line_id, due in lines.values_list('id', 'entry__source_invoice__due_date'):
            if due:
                by_due.setdefault(due, []).append(line_id)
        n = 0
        for due, ids in by_due.items():
            n += JournalEntryLine.objects.filter(id__in=ids).update(due_date=due)
        self.stats['lignes clients : échéance de la facture'] += n
        self.stats['lignes clients lettrées (factures soldées)'] += letter_company(self.company, self.lock)

    # ------------------------------------------------------- 6. millimes
    def _fix_prices(self, products, sites):
        """Prix tronqués à 2 décimales par l'ancien schéma (8,122 -> 8,12) :
        on reprend la valeur exacte d'Odoo, seulement si Mizan porte encore
        l'arrondi de cette valeur — un prix modifié depuis n'est pas écrasé."""
        from apps.articles.models import Article
        from apps.sites.models import Site
        q2 = Decimal('0.01')

        def exact(odoo_value, mizan_value):
            v = to_millime(Decimal(str(odoo_value or 0)))
            if mizan_value is None or v == mizan_value:
                return None
            # La base a arrondi « au plus proche, moitié vers le haut » (1,125 -> 1,13).
            return v if v.quantize(q2, ROUND_HALF_UP) == Decimal(mizan_value).quantize(q2) else None

        refs = self._refs('product.product', 'articles.Article')
        for art in Article.objects.filter(company=self.company, id__in=list(refs)):
            od = products.get(refs[art.id])
            if not od:
                continue
            changes = {k: v for k, v in (('sale_price', exact(od['list_price'], art.sale_price)),
                                         ('cost', exact(od['standard_price'], art.cost))) if v is not None}
            if changes:
                Article.objects.filter(pk=art.pk).update(**changes)
                self.stats['articles : prix au millime repris'] += 1
        refs = self._refs('partner.site', 'sites.Site')
        for site in Site.objects.filter(company=self.company, id__in=list(refs)):
            v = exact(sites.get(refs[site.id]), site.unit_price_per_passage_per_month)
            if v is not None:
                Site.objects.filter(pk=site.pk).update(unit_price_per_passage_per_month=v)
                self.stats['sites : prix par passage au millime repris'] += 1

    # ------------------------------------------------------------ 4. équipes
    def _fix_teams(self, invoice_teams, partner_teams):
        refs = self._refs('account.invoice', 'billing.Invoice')
        by_team = {}
        for local_id, odoo_id in refs.items():
            team = invoice_teams.get(odoo_id)
            if team:
                by_team.setdefault(team, []).append(local_id)
        for team, ids in by_team.items():
            for i in range(0, len(ids), BATCH):
                n = Invoice.objects.filter(company=self.company, id__in=ids[i:i + BATCH],
                                           sales_team='').update(sales_team=team[:100])
                self.stats['factures : équipe de vente reprise'] += n
        prefs = self._refs('res.partner', 'contacts.Contact')
        for local_id, odoo_id in prefs.items():
            team = partner_teams.get(odoo_id)
            if team:
                n = Contact.objects.filter(pk=local_id, company=self.company,
                                           sales_team='').update(sales_team=team[:100])
                self.stats['clients : équipe de vente reprise'] += n

    # -------------------------------------------------------------- Odoo
    def _odoo_data(self, opts):
        from apps.odoo_import.client import OdooClient
        missing = [k for k in ('url', 'db', 'user', 'password') if not opts.get(k)]
        if missing:
            raise CommandError(f"Paramètres Odoo manquants : {', '.join(missing)} (ou --skip-odoo).")
        client = OdooClient(opts['url'], opts['db'], opts['user'], opts['password'])
        client.authenticate()
        prev = None
        if opts['odoo_company'] is not None:
            rows = client.execute('res.users', 'read', [client.uid], fields=['company_id'])
            prev = rows[0]['company_id'][0] if rows and rows[0].get('company_id') else None
            client.execute('res.users', 'write', [client.uid], {'company_id': opts['odoo_company']})
        try:
            def read_all(model, domain, fields):
                out, offset = [], 0
                while True:
                    rows = client.search_read(model, domain, fields, limit=2000, offset=offset, order='id')
                    if not rows:
                        return out
                    out.extend(rows)
                    offset += len(rows)
            pays = read_all('account.payment', [('payment_type', '=', 'inbound')], ['state', 'journal_id'])
            invs = read_all('account.invoice', [('type', 'in', ['out_invoice', 'out_refund'])], ['team_id'])
            parts = read_all('res.partner', [('customer', '=', True)], ['team_id'])
            prods = read_all('product.product', [], ['list_price', 'standard_price'])
            sites = read_all('partner.site', [], ['prix_unitaire_par_passsage_par_mois'])
        finally:
            if prev is not None:
                client.execute('res.users', 'write', [client.uid], {'company_id': prev})
        return {
            'payments': {p['id']: {'state': p.get('state'), 'journal': _m2o_name(p.get('journal_id'))}
                         for p in pays},
            'invoice_teams': {i['id']: _m2o_name(i.get('team_id')) for i in invs},
            'partner_teams': {p['id']: _m2o_name(p.get('team_id')) for p in parts},
            'products': {p['id']: p for p in prods},
            'sites': {x['id']: x.get('prix_unitaire_par_passsage_par_mois') for x in sites},
        }

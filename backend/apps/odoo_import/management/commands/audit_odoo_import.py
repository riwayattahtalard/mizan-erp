# backend/apps/odoo_import/management/commands/audit_odoo_import.py
"""
Audit LECTURE SEULE : Odoo contient-il quelque chose que Mizan n'a pas, ou
avec une autre valeur ? À lancer avant l'arrêt d'Odoo, et après tout import.

Pour chaque objet importé (contacts, articles, sites, conventions, factures
clients et leurs lignes, encaissements) : enregistrements absents de Mizan,
puis comparaison champ par champ des valeurs. Aucune écriture, ni dans Odoo
(hors bascule temporaire de société avec --odoo-company, comme l'import),
ni dans Mizan.

    python manage.py audit_odoo_import --company 58 --url ... --db ... \\
        --user ... --password ... [--odoo-company 3] [--details 20]
"""
from collections import Counter, defaultdict
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Sum

from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.companies.models import Company
from apps.contacts.models import Contact, Convention
from apps.odoo_import.client import OdooClient
from apps.odoo_import.management.commands.import_from_odoo import Command as Imp, MONTH_MAP
from apps.odoo_import.mapping import payment_method_for_journal
from apps.odoo_import.models import OdooRef

Q3 = Decimal('0.001')
STATE_OK = ('posted', 'sent', 'reconciled')


def d3(v):
    return Decimal(str(v or 0)).quantize(Q3)


def s(v):
    return ' '.join(str(v or '').split())


def m2o(v):
    return v[0] if isinstance(v, (list, tuple)) and v else None


class Command(BaseCommand):
    help = "Compare Odoo et Mizan enregistrement par enregistrement (lecture seule)."

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, required=True)
        for k in ('url', 'db', 'user', 'password'):
            parser.add_argument(f'--{k}', required=True)
        parser.add_argument('--odoo-company', type=int, default=None)
        parser.add_argument('--details', type=int, default=15, help="Exemples affichés par écart")

    def handle(self, *args, **o):
        try:
            self.company = Company.objects.get(id=o['company'])
        except Company.DoesNotExist:
            raise CommandError('Société introuvable')
        self.n = o['details']
        self.c = OdooClient(o['url'], o['db'], o['user'], o['password'])
        self.c.authenticate()
        prev = None
        if o['odoo_company'] is not None:
            rows = self.c.execute('res.users', 'read', [self.c.uid], fields=['company_id'])
            prev = m2o(rows[0]['company_id'])
            self.c.execute('res.users', 'write', [self.c.uid], {'company_id': o['odoo_company']})
        try:
            self.issues = 0
            self.partners()
            self.products()
            self.sites_conventions()
            self.invoices()
            self.payments()
            self.not_imported()
        finally:
            if prev is not None:
                self.c.execute('res.users', 'write', [self.c.uid], {'company_id': prev})
        style = self.style.SUCCESS if not self.issues else self.style.WARNING
        self.stdout.write(style(f"\nÉCARTS TOTAUX : {self.issues}"))

    # --------------------------------------------------------------- outils
    def read(self, model, fields, domain=None):
        out, off = [], 0
        while True:
            rows = self.c.search_read(model, domain or [], fields, limit=2000, offset=off, order='id')
            if not rows:
                return out
            out.extend(rows)
            off += len(rows)

    def refs(self, model, target):
        return dict(OdooRef.objects.filter(company=self.company, odoo_model=model, target_model=target)
                    .values_list('odoo_id', 'target_id'))

    def section(self, title, odoo_n, mizan_n, missing, diffs):
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n== {title} : Odoo {odoo_n} | Mizan {mizan_n}"))
        if missing:
            self.issues += len(missing)
            self.stdout.write(self.style.WARNING(f"   ABSENTS de Mizan : {len(missing)}"))
            for m in missing[:self.n]:
                self.stdout.write(f"      - {m}")
        by_field = defaultdict(list)
        for f, ex in diffs:
            by_field[f].append(ex)
        for f, exs in sorted(by_field.items()):
            self.issues += len(exs)
            self.stdout.write(self.style.WARNING(f"   Écart « {f} » : {len(exs)}"))
            for e in exs[:self.n]:
                self.stdout.write(f"      - {e}")
        if not missing and not diffs:
            self.stdout.write(self.style.SUCCESS("   ✓ complet et identique"))

    # ------------------------------------------------------------- contacts
    def partners(self):
        rows = self.read('res.partner', Imp.PARTNER_FIELDS + ['property_account_receivable_id'],
                         [('active', 'in', [True, False])])
        ref = self.refs('res.partner', 'contacts.Contact')
        local = {c.id: c for c in Contact.objects.filter(company=self.company)}
        missing, diffs = [], []
        for r in rows:
            cid = ref.get(r['id'])
            if not cid or cid not in local:
                kind = 'client' if r.get('customer') else 'fournisseur' if r.get('supplier') else 'autre'
                missing.append(f"#{r['id']} {r['name']} ({kind})")
                continue
            c = local[cid]
            for f, ov, mv in (('nom', s(r['name']), s(c.name)), ('email', s(r.get('email')), s(c.email)),
                              ('téléphone', s(r.get('phone')), s(c.phone)), ('mobile', s(r.get('mobile')), s(c.mobile)),
                              ('rue', s(r.get('street')), s(c.street)), ('ville', s(r.get('city')), s(c.city)),
                              ('client', bool(r.get('customer')), c.is_customer),
                              ('fournisseur', bool(r.get('supplier')), c.is_supplier),
                              ('actif', bool(r.get('active')), c.active)):
                if ov != mv and not (f in ('email',) and not mv and ov):  # email dédoublonné à l'import
                    diffs.append((f, f"{r['name']} : Odoo « {ov} » / Mizan « {mv} »"))
                elif f == 'email' and ov and not mv:
                    diffs.append(('email (vidé : doublon)', f"{r['name']} : {ov}"))
        self.section('CONTACTS', len(rows), len(local), missing, diffs)

    # ------------------------------------------------------------- articles
    def products(self):
        from apps.articles.models import Article
        rows = self.read('product.product', Imp.PRODUCT_FIELDS, [('active', 'in', [True, False])])
        ref = self.refs('product.product', 'articles.Article')
        local = {a.id: a for a in Article.objects.filter(company=self.company)}
        missing, diffs = [], []
        for r in rows:
            a = local.get(ref.get(r['id']))
            if not a:
                missing.append(f"#{r['id']} {r['name']}")
                continue
            if s(r['name']) != s(a.name):
                diffs.append(('nom', f"Odoo « {r['name']} » / Mizan « {a.name} »"))
            price = a.sale_price
            if price is not None and d3(r.get('list_price')) != d3(price):
                diffs.append(('prix de vente', f"{r['name']} : Odoo {d3(r.get('list_price'))} / Mizan {d3(price)}"))
        self.section('ARTICLES', len(rows), len(local), missing, diffs)

    # ---------------------------------------------------- sites, conventions
    def sites_conventions(self):
        from apps.sites.models import Site
        # Sites et conventions n'ont pas de société dans Odoo : on ne garde que
        # ceux des clients de la société auditée (ou sans client).
        mine = set(self.refs('res.partner', 'contacts.Contact'))
        own = lambda r: not r.get('partner_id') or m2o(r['partner_id']) in mine  # noqa: E731
        rows = [r for r in self.read('partner.site', Imp.SITE_FIELDS) if own(r)]
        ref = self.refs('partner.site', 'sites.Site')
        local = {x.id: x for x in Site.objects.filter(company=self.company)}
        missing = [f"#{r['id']} {r.get('designation') or r.get('code')} (client {r.get('partner_id')})"
                   for r in rows if ref.get(r['id']) not in local]
        diffs = []
        for r in rows:
            x = local.get(ref.get(r['id']))
            if x and r.get('prix_unitaire_par_passsage_par_mois') and \
                    d3(r['prix_unitaire_par_passsage_par_mois']) != d3(x.unit_price_per_passage_per_month):
                diffs.append(('prix par passage', f"{r.get('designation')} : Odoo {d3(r['prix_unitaire_par_passsage_par_mois'])}"
                                                  f" / Mizan {d3(x.unit_price_per_passage_per_month)}"))
        self.section('SITES', len(rows), len(local), missing, diffs)

        rows = [r for r in self.read('passage.mois', Imp.CONVENTION_FIELDS) if own(r)]
        ref = self.refs('passage.mois', 'contacts.Convention')
        local = {x.id: x for x in Convention.objects.filter(company=self.company)}
        missing = [f"#{r['id']} client {r.get('partner_id')}" for r in rows if ref.get(r['id']) not in local]
        self.section('CONVENTIONS', len(rows), len(local), missing, [])

    # ------------------------------------------------------------- factures
    def invoices(self):
        fields = ['number', 'type', 'state', 'date_invoice', 'partner_id', 'amount_untaxed', 'amount_tax',
                  'amount_total', 'residual', 'team_id']
        rows = self.read('account.invoice', fields, [('type', 'in', ['out_invoice', 'out_refund'])])
        ref = self.refs('account.invoice', 'billing.Invoice')
        pref = self.refs('res.partner', 'contacts.Contact')
        local = {i.id: i for i in Invoice.objects.filter(company=self.company)}
        lines = dict(InvoiceItem.objects.filter(invoice__company=self.company).values('invoice_id')
                     .annotate(n=Count('id')).values_list('invoice_id', 'n'))
        olines = Counter(m2o(l['invoice_id']) for l in self.read('account.invoice.line', ['invoice_id']))
        state_map = {'draft': 'draft', 'open': None, 'paid': 'paid', 'cancel': 'cancelled'}
        missing, diffs = [], []
        for r in rows:
            i = local.get(ref.get(r['id']))
            label = r.get('number') or f"#{r['id']}"
            if not i:
                missing.append(f"{label} {r.get('date_invoice')} {r.get('state')} {r.get('amount_total')}")
                continue
            sign = -1 if r['type'] == 'out_refund' else 1
            checks = [
                ('date', str(r.get('date_invoice') or ''), str(i.invoice_date or '')),
                ('client', pref.get(m2o(r.get('partner_id'))), i.contact_id),
                ('HT', d3(r['amount_untaxed']) * sign, d3(i.subtotal_ht)),
                ('TVA + timbre', d3(r['amount_tax']) * sign, d3(i.total_tax) + d3(i.stamp_duty)),
                ('TTC', d3(r['amount_total']) * sign, d3(i.total_amount)),
                ('reste dû', d3(r['residual']) * sign, d3(i.remaining_amount)),
                ('nb lignes', olines.get(r['id'], 0), lines.get(i.id, 0)),
            ]
            if r.get('team_id'):
                checks.append(('équipe', s(r['team_id'][1]), s(i.sales_team)))
            exp = state_map.get(r['state'])
            if exp and i.status != exp and not (exp == 'paid' and i.status == 'paid'):
                checks.append(('statut', r['state'], i.status))
            for f, ov, mv in checks:
                if ov != mv:
                    diffs.append((f, f"{label} : Odoo {ov} / Mizan {mv}"))
        self.section('FACTURES CLIENTS ET AVOIRS', len(rows), len([x for x in local if x in set(ref.values())]),
                     missing, diffs)

    # -------------------------------------------------------- encaissements
    def payments(self):
        rows = self.read('account.payment', ['name', 'amount', 'payment_date', 'partner_id', 'state',
                                             'journal_id', 'num_cheque', 'bank_name'],
                         [('payment_type', '=', 'inbound')])
        ref = self.refs('account.payment', 'billing.Payment')
        local = {p.id: p for p in Payment.objects.filter(company=self.company)}
        missing, diffs = [], []
        for r in rows:
            p = local.get(ref.get(r['id']))
            if not p:
                if r['state'] in STATE_OK:
                    missing.append(f"{r['name']} {r['payment_date']} {r['amount']}")
                continue
            want_status = 'completed' if r['state'] in STATE_OK else 'cancelled'
            jname = r['journal_id'][1] if r.get('journal_id') else ''
            checks = [('montant', d3(r['amount']), d3(p.amount)),
                      ('date', str(r['payment_date']), str(p.payment_date)),
                      ('statut', want_status, p.status)]
            if want_status == 'completed':  # le mode d'un paiement annulé n'a pas d'effet
                checks.append(('mode', payment_method_for_journal(jname), p.payment_method))
            for f, ov, mv in checks:
                if ov != mv:
                    diffs.append((f, f"{r['name']} : Odoo {ov} / Mizan {mv}"))
        self.section('ENCAISSEMENTS', len(rows), len(local), missing, diffs)

    # ------------------------------------------------------ non importés
    def not_imported(self):
        """Données reprises par ``import_odoo_complements`` : Odoo vs Mizan."""
        from apps.core.models import Document
        from apps.purchasing.models import PurchaseInvoice, SupplierPayment
        c = self.c
        self.stdout.write(self.style.MIGRATE_HEADING("\n== COMPLÉMENTS (Odoo | Mizan)"))
        ids = set(c.execute('ir.attachment', 'search', [('res_model', '=', 'account.invoice')]))
        inv_refs = set(self.refs('account.invoice', 'billing.Invoice'))
        att_odoo = len([a for a in c.execute('ir.attachment', 'read', sorted(ids), fields=['res_id'])
                        if a['res_id'] in inv_refs]) if ids else 0
        rows = [
            ('Factures fournisseurs', c.count('account.invoice', [('type', 'in', ['in_invoice', 'in_refund'])]),
             PurchaseInvoice.objects.filter(company=self.company, notes__startswith='Odoo').count()),
            ('Paiements fournisseurs', c.count('account.payment', [
                ('payment_type', '=', 'outbound'), ('partner_type', '=', 'supplier'),
                ('state', 'in', list(STATE_OK))]),
             SupplierPayment.objects.filter(company=self.company, notes__startswith='Odoo').count()),
            ('Devis / commandes', c.count('sale.order', []),
             len(self.refs('sale.order', 'billing.SalesOrder'))),
            ('PDF des factures', att_odoo,
             Document.objects.filter(company=self.company, document_type='facture_odoo').count()),
            ('N° de chèque (encaissements)', c.count('account.payment', [('payment_type', '=', 'inbound'),
                                                                        ('num_cheque', '!=', False)]),
             Payment.objects.filter(company=self.company).exclude(check_number='').count()),
            ('N° de bon de commande client', c.count('account.invoice', [('type', 'in', ['out_invoice', 'out_refund']),
                                                                        ('num_command', '!=', False)]),
             Invoice.objects.filter(company=self.company).exclude(client_order_ref='').count()),
        ]
        for label, o, m in rows:
            flag = '✓' if o == m else '≠'
            if o != m:
                self.issues += abs(o - m)
            self.stdout.write(f"   {flag} {label:34} Odoo {o:>7} | Mizan {m:>7}")
        self.stdout.write("   (non repris : 2 remboursements à des clients — dans l'archive brute)")

# backend/apps/odoo_import/management/commands/import_from_odoo.py
"""
Import data from an external Odoo 11 instance (ACME Services) via XML-RPC.

Designed for large datasets: reads are paged/batched (one RPC per batch), writes
use bulk_create, each batch commits in its own transaction. Idempotent via OdooRef.

Imports, in order:
  product.product     -> articles.Article
  res.partner         -> contacts.Contact (+ fiscal.FiscalData from cnss_* fields)
  passage.mois        -> contacts.Convention (monthly passage values + article)
  partner.site        -> sites.Site (linked to the client)
  account.invoice     -> billing.Invoice + billing.InvoiceItem
  account.payment     -> billing.Payment

Amounts are imported exactly as held in Odoo (no stamp duty re-applied), so
untaxed + tax == total and journal entries balance.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.dateparse import parse_date

from apps.companies.models import Company
from apps.contacts.models import Contact, Convention
from apps.fiscal.models import FiscalData
from apps.sites.models import Site
from apps.articles.models import Article
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.core.money import to_millime, get_tnd_currency
from apps.odoo_import.client import OdooClient
from apps.odoo_import.models import OdooRef
from apps.odoo_import.management.commands.sync_customer_accounts import account_code
from apps.odoo_import.mapping import (
    is_withholding_journal, payment_method_for_journal, withholding_rate_from_journal,
)

ZERO = Decimal('0.000')

STATE_MAP = {'draft': 'draft', 'open': 'open', 'paid': 'paid',
             'in_payment': 'partially_paid', 'cancel': 'cancelled'}

PRODUCT_TYPE_MAP = {'service': 'service', 'consu': 'consumable', 'product': 'stockable_product'}

# passage.mois (Odoo) -> Convention (local). Note Odoo mixes FR/EN month names.
MONTH_MAP = {
    'janvier': 'january', 'fevrier': 'february', 'mars': 'march', 'avril': 'april',
    'mai': 'may', 'juin': 'june', 'juillet': 'july', 'aout': 'august',
    'september': 'september', 'october': 'october', 'november': 'november', 'decembre': 'december',
}


def _m2o_id(value):
    return value[0] if isinstance(value, (list, tuple)) and value else None


def _m2o_name(value):
    """Libellé d'un many2one Odoo ([id, 'nom']) ; '' si vide."""
    return str(value[1]) if isinstance(value, (list, tuple)) and len(value) > 1 else ''


def _dec(value):
    return Decimal(str(value or 0))


class Command(BaseCommand):
    help = "Import the full ACME Services dataset from Odoo 11 (bulk/batched, idempotent)."

    def add_arguments(self, parser):
        parser.add_argument('--url', required=True)
        parser.add_argument('--db', required=True)
        parser.add_argument('--user', required=True)
        parser.add_argument('--password', required=True)
        parser.add_argument('--company', type=int, required=True, help="Local company id to import into")
        parser.add_argument('--odoo-company', type=int, default=None,
                            help="Switch the Odoo integration user to this res.company id before importing, "
                                 "so Odoo's multi-company record rules scope the export to that company. "
                                 "The user's previous company is restored afterwards.")
        parser.add_argument('--batch-size', type=int, default=500)
        parser.add_argument('--limit', type=int, default=None, help="Max records per model (testing)")
        parser.add_argument('--verify-ssl', action='store_true', default=False)
        parser.add_argument('--only', default='', help="Comma list: products,partners,conventions,sites,invoices,payments")
        parser.add_argument('--undated-date', default='', help="Date (YYYY-MM-DD) for invoices without one (else skipped)")
        parser.add_argument('--orphan-payments', action='store_true', default=False,
                            help="Create a 'ACME' placeholder invoice for payments not linked to any invoice")
        parser.add_argument('--post', action='store_true', default=False)
        parser.add_argument('--dry-run', action='store_true', default=False)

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
            raise CommandError(f"Société locale id={opts['company']} introuvable.")

        from datetime import date as _date
        self.dry_run = opts['dry_run']
        self.batch = opts['batch_size']
        self.limit = opts['limit']
        self.currency = get_tnd_currency()
        self.undated_date = parse_date(opts['undated_date']) if opts.get('undated_date') else None
        self.orphan_payments = opts['orphan_payments']
        self.orphan_date = self.undated_date or _date(1999, 1, 1)
        self.odoo_company = opts['odoo_company']
        self._orphan_contact_id = None
        self._contact_fields = {f.name for f in Contact._meta.get_fields()}
        only = {s.strip() for s in opts['only'].split(',') if s.strip()}

        self.client = OdooClient(opts['url'], opts['db'], opts['user'], opts['password'],
                                 verify_ssl=opts['verify_ssl'])
        self.stdout.write(f"Connexion à {opts['url']} (db={opts['db']})…")
        version = self.client.version().get('server_version')
        self.client.authenticate()
        self.stdout.write(self.style.SUCCESS(f"Connecté à Odoo {version}."))

        # Scope the export to a single Odoo company by switching the user's current
        # company (Odoo 11 multi-company record rules key off user.company_id).
        prev_company = None
        if self.odoo_company is not None:
            prev_company = self._set_odoo_user_company(self.odoo_company)

        try:
            # Custom fiscal fields vary by Odoo install; only request those that exist.
            self.partner_fields = self._existing_fields('res.partner', self.PARTNER_FIELDS)

            self._load_maps()

            def want(step):
                return not only or step in only

            if want('products'):
                self._import_products()
            if want('partners'):
                self._import_partners()
            if want('conventions'):
                self._import_conventions()
            if want('sites'):
                self._import_sites()
            if want('invoices'):
                self._import_invoices()
            if want('payments'):
                self._import_payments()
        finally:
            # Always restore the Odoo user's original company, even on error.
            if prev_company is not None and self.odoo_company is not None:
                self.client.execute('res.users', 'write', [self.client.uid], {'company_id': prev_company})
                self.stdout.write(self.style.WARNING(f"  Société Odoo restaurée sur id={prev_company}."))

        self.stdout.write(self.style.SUCCESS("\nImport terminé."))
        if opts['post'] and not self.dry_run:
            from django.core.management import call_command
            call_command('post_company_journal', company=self.company.id)

    # ------------------------------------------------------------------ maps
    def _load_maps(self):
        def refmap(model):
            return dict(OdooRef.objects.filter(company=self.company, odoo_model=model)
                        .values_list('odoo_id', 'target_id'))

        def refset(model):
            return set(OdooRef.objects.filter(company=self.company, odoo_model=model)
                       .values_list('odoo_id', flat=True))

        self.product_map = refmap('product.product')
        self.partner_map = refmap('res.partner')
        self.invoice_map = refmap('account.invoice')
        self.convention_done = refset('passage.mois')
        self.site_done = refset('partner.site')
        self.payment_done = refset('account.payment')
        self.fiscal_contacts = set(FiscalData.objects.filter(company=self.company).values_list('contact_id', flat=True))
        self.partner_product = {}  # odoo_partner_id -> odoo_product_id (for convention article)
        self.used_invoice_numbers = set(Invoice.objects.values_list('invoice_number', flat=True))
        self.used_payment_numbers = set(Payment.objects.values_list('payment_number', flat=True))
        self.used_matricules = set(FiscalData.objects.filter(company=self.company).values_list('unique_identifier', flat=True))
        self.used_site_codes = set(Site.objects.filter(company=self.company).values_list('code', flat=True))
        # Contact has conditional unique (company, email) and (company, customer_code) for non-empty values.
        self.used_emails = set(Contact.objects.filter(company=self.company).exclude(email='').values_list('email', flat=True))
        self.used_customer_codes = (
            set(Contact.objects.filter(company=self.company).exclude(customer_code='').values_list('customer_code', flat=True))
            if 'customer_code' in self._contact_fields else set()
        )

    def _existing_fields(self, model, wanted):
        """Return only the wanted field names that actually exist on the Odoo model."""
        try:
            available = set(self.client.execute(model, 'fields_get', [], {'attributes': []}).keys())
        except Exception:
            return list(wanted)
        keep = [f for f in wanted if f in available]
        dropped = [f for f in wanted if f not in available]
        if dropped:
            self.stdout.write(self.style.WARNING(f"  Champs absents sur {model} (ignorés) : {dropped}"))
        return keep

    def _set_odoo_user_company(self, company_id):
        """Switch the Odoo user's current company and return the previous id.

        Odoo 11 scopes records via a record rule on ``user.company_id`` (the
        *current* company), so multi-company data is separated by switching the
        integration user's company rather than by adding a domain term. Returns
        the previous company id so the caller can restore it.
        """
        rows = self.client.execute('res.users', 'read', [self.client.uid], fields=['company_id'])
        prev = _m2o_id(rows[0].get('company_id')) if rows else None
        self.client.execute('res.users', 'write', [self.client.uid], {'company_id': company_id})
        self.stdout.write(self.style.WARNING(
            f"  Société Odoo courante basculée sur id={company_id} (précédente: {prev})."))
        return prev

    def _refs(self, model, pairs):
        return [OdooRef(company=self.company, odoo_model=model, odoo_id=oid,
                        target_model=tmodel, target_id=tid) for oid, tid, tmodel in pairs]

    def _iter_batches(self, model, domain, fields, order='id'):
        offset = fetched = 0
        while True:
            size = self.batch
            if self.limit is not None:
                size = min(size, self.limit - fetched)
                if size <= 0:
                    return
            rows = self.client.search_read(model, domain, fields, limit=size, offset=offset, order=order)
            if not rows:
                return
            yield rows
            fetched += len(rows)
            offset += len(rows)
            if self.dry_run:
                return

    # -------------------------------------------------------------- products
    PRODUCT_FIELDS = ['name', 'default_code', 'list_price', 'standard_price', 'type', 'sale_ok', 'purchase_ok']

    def _import_products(self):
        count = 0
        for rows in self._iter_batches('product.product', [], self.PRODUCT_FIELDS):
            new = [r for r in rows if r['id'] not in self.product_map]
            objs = [Article(
                company=self.company, name=(r.get('name') or f"Article {r['id']}")[:200],
                barcode=(r.get('default_code') or '')[:100],
                article_type=PRODUCT_TYPE_MAP.get(r.get('type'), 'service'),
                sale_price=_dec(r.get('list_price')), cost=_dec(r.get('standard_price')),
                can_be_sold=bool(r.get('sale_ok', True)), can_be_purchased=bool(r.get('purchase_ok', True)),
            ) for r in new]
            if objs and not self.dry_run:
                with transaction.atomic():
                    Article.objects.bulk_create(objs, batch_size=self.batch)
                    OdooRef.objects.bulk_create(
                        self._refs('product.product', [(r['id'], o.pk, 'articles.Article') for r, o in zip(new, objs)]),
                        ignore_conflicts=True)
                    for r, o in zip(new, objs):
                        self.product_map[r['id']] = o.pk
            count += len(rows)
            self.stdout.write(f"  Articles : {count}…")
        self.stdout.write(self.style.SUCCESS(f"  Articles importés : {count}"))
        return count

    # -------------------------------------------------------------- partners
    PARTNER_FIELDS = ['name', 'is_company', 'customer', 'supplier', 'email', 'phone',
                      'mobile', 'street', 'street2', 'city', 'zip', 'vat', 'ref', 'product_id',
                      'cnss_matricule', 'cnss_cle', 'cnss_tva', 'cnss_categorie', 'cnss_num_etab',
                      'cnss_number', 'registre_commerce', 'active',
                      'property_account_receivable_id', 'team_id']

    def _build_contact(self, p):
        # Drop duplicate non-empty emails (conditional unique constraint per company).
        email = (p.get('email') or '')[:254].strip()
        if email:
            if email in self.used_emails:
                email = ''
            else:
                self.used_emails.add(email)
        kwargs = dict(
            company=self.company, name=(p.get('name') or f"Partenaire {p['id']}")[:255],
            is_company=bool(p.get('is_company')), email=email,
            phone=(p.get('phone') or '')[:50], mobile=(p.get('mobile') or '')[:50],
            street=(p.get('street') or '')[:255], street2=(p.get('street2') or '')[:255],
            city=(p.get('city') or '')[:100], zip_code=(p.get('zip') or '')[:50],
        )
        if 'is_customer' in self._contact_fields:
            kwargs['is_customer'] = bool(p.get('customer'))
        if 'is_supplier' in self._contact_fields:
            kwargs['is_supplier'] = bool(p.get('supplier'))
        if 'active' in self._contact_fields:
            kwargs['active'] = bool(p.get('active', True))
        if 'sales_team' in self._contact_fields:
            kwargs['sales_team'] = _m2o_name(p.get('team_id'))[:100]
        if 'customer_code' in self._contact_fields:
            # Référence Odoo, sinon compte client auxiliaire (411101096…) : c'est
            # la colonne « Compte Client » des états que le comptable recoupe.
            code = (p.get('ref') or '')[:50].strip()
            if not code and p.get('customer'):
                code = account_code(p.get('property_account_receivable_id'))[:50]
                if len(code) <= 6:  # compte racine (411100) partagé : pas un code client
                    code = ''
            if code:
                if code in self.used_customer_codes:
                    code = ''
                else:
                    self.used_customer_codes.add(code)
            kwargs['customer_code'] = code
        return Contact(**kwargs)

    def _build_fiscal(self, p, contact_pk):
        matricule = str(p.get('cnss_matricule') or '').strip()
        if not matricule or matricule in self.used_matricules:
            return None
        cle = str(p.get('cnss_cle') or '').strip().upper()
        tva = str(p.get('cnss_tva') or '').strip().upper()
        cat = str(p.get('cnss_categorie') or '').strip().upper()
        etab = str(p.get('cnss_num_etab') or '').strip()
        reg = f"{matricule}{cle}{tva}{cat}"
        self.used_matricules.add(matricule)
        return FiscalData(
            contact_id=contact_pk, company=self.company,
            unique_identifier=matricule[:20], control_key=cle[:20], tva_code=tva[:20],
            category_code=cat[:20], establishment_number=etab[:10],
            fiscal_registration=reg[:50], vat_number=f"{reg}{etab}"[:50],
            commerce_register=str(p.get('registre_commerce') or '')[:50],
            cnss_number=str(p.get('cnss_number') or '')[:50],
            is_vat_registered=bool(matricule),
        )

    def _import_partners(self):
        domain = ['|', ('customer', '=', True), ('supplier', '=', True)]
        count = n_fiscal = 0
        for rows in self._iter_batches('res.partner', domain, self.partner_fields):
            for r in rows:  # remember each partner's convention article
                pid = _m2o_id(r.get('product_id'))
                if pid:
                    self.partner_product[r['id']] = pid
            new = [r for r in rows if r['id'] not in self.partner_map]
            if new:
                objs = [self._build_contact(r) for r in new]
                if not self.dry_run:
                    with transaction.atomic():
                        Contact.objects.bulk_create(objs, batch_size=self.batch)
                        OdooRef.objects.bulk_create(
                            self._refs('res.partner', [(r['id'], o.pk, 'contacts.Contact') for r, o in zip(new, objs)]),
                            ignore_conflicts=True)
                        fiscals = []
                        for r, o in zip(new, objs):
                            self.partner_map[r['id']] = o.pk
                            fd = self._build_fiscal(r, o.pk)
                            if fd:
                                fiscals.append(fd)
                        if fiscals:
                            FiscalData.objects.bulk_create(fiscals, batch_size=self.batch, ignore_conflicts=True)
                            n_fiscal += len(fiscals)
            count += len(rows)
            self.stdout.write(f"  Clients : {count}…")
        self.stdout.write(self.style.SUCCESS(f"  Clients importés : {count} (dont {n_fiscal} avec données fiscales)"))
        return count

    # ------------------------------------------------------------ conventions
    CONVENTION_FIELDS = ['partner_id'] + list(MONTH_MAP.keys())

    def _import_conventions(self):
        count = 0
        for rows in self._iter_batches('passage.mois', [], self.CONVENTION_FIELDS):
            objs, pairs = [], []
            for r in rows:
                if r['id'] in self.convention_done:
                    continue
                contact_pk = self.partner_map.get(_m2o_id(r.get('partner_id')))
                if not contact_pk:
                    continue
                article_pk = self.product_map.get(self.partner_product.get(_m2o_id(r.get('partner_id'))))
                conv = Convention(contact_id=contact_pk, company=self.company, article_id=article_pk)
                for odoo_m, local_m in MONTH_MAP.items():
                    setattr(conv, local_m, int(r.get(odoo_m) or 0))
                objs.append(conv)
                pairs.append(r['id'])
            if objs and not self.dry_run:
                with transaction.atomic():
                    Convention.objects.bulk_create(objs, batch_size=self.batch)
                    OdooRef.objects.bulk_create(
                        self._refs('passage.mois', [(oid, o.pk, 'contacts.Convention') for oid, o in zip(pairs, objs)]),
                        ignore_conflicts=True)
                    self.convention_done.update(pairs)
            count += len(objs)
            self.stdout.write(f"  Conventions : {count}…")
        self.stdout.write(self.style.SUCCESS(f"  Conventions importées : {count}"))
        return count

    # ------------------------------------------------------------------ sites
    SITE_FIELDS = ['code', 'designation', 'adresse', 'prix_unitaire_par_passsage_par_mois', 'partner_id']

    def _unique_site_code(self, r):
        # Odoo site codes repeat across clients; use the Odoo id to stay unique.
        code = str(r['id'])[:10]
        if code in self.used_site_codes:
            code = f"S{r['id']}"[:10]
        self.used_site_codes.add(code)
        return code

    def _import_sites(self):
        count = 0
        Through = Site.contacts.through
        for rows in self._iter_batches('partner.site', [], self.SITE_FIELDS):
            objs, pairs, contact_pks = [], [], []
            for r in rows:
                if r['id'] in self.site_done:
                    continue
                contact_pk = self.partner_map.get(_m2o_id(r.get('partner_id')))
                if not contact_pk:
                    continue
                orig_code = str(r.get('code') or '').strip()
                price = r.get('prix_unitaire_par_passsage_par_mois')
                objs.append(Site(
                    company=self.company, code=self._unique_site_code(r),
                    designation=(r.get('designation') or orig_code or f"Site {r['id']}")[:255],
                    address=(r.get('adresse') or '') or '',
                    description=f"Code client Odoo: {orig_code}" if orig_code else '',
                    unit_price_per_passage_per_month=(Decimal(str(price)) if price else None),
                ))
                pairs.append(r['id'])
                contact_pks.append(contact_pk)
            if objs and not self.dry_run:
                with transaction.atomic():
                    Site.objects.bulk_create(objs, batch_size=self.batch)
                    OdooRef.objects.bulk_create(
                        self._refs('partner.site', [(oid, o.pk, 'sites.Site') for oid, o in zip(pairs, objs)]),
                        ignore_conflicts=True)
                    Through.objects.bulk_create(
                        [Through(site_id=o.pk, contact_id=c) for o, c in zip(objs, contact_pks)],
                        ignore_conflicts=True, batch_size=self.batch)
                    self.site_done.update(pairs)
            count += len(objs)
            self.stdout.write(f"  Sites : {count}…")
        self.stdout.write(self.style.SUCCESS(f"  Sites importés : {count}"))
        return count

    # -------------------------------------------------------------- invoices
    INVOICE_FIELDS = ['number', 'date_invoice', 'date_due', 'partner_id', 'type', 'state', 'active',
                      'amount_untaxed', 'amount_tax', 'amount_total', 'residual', 'reference', 'origin',
                      'team_id']
    LINE_FIELDS = ['invoice_id', 'name', 'quantity', 'price_unit', 'discount',
                   'price_subtotal', 'price_total', 'product_id']

    def _unique_invoice_number(self, inv):
        base = (inv.get('number') or inv.get('origin') or f"ODOO-{inv['id']}")[:50]
        if base in self.used_invoice_numbers:
            base = f"{base}-OD{inv['id']}"[:50]
        self.used_invoice_numbers.add(base)
        return base

    def _ensure_partners(self, odoo_ids):
        missing = sorted({pid for pid in odoo_ids if pid and pid not in self.partner_map})
        if not missing:
            return
        rows = self.client.search_read('res.partner', [('id', 'in', missing)], self.partner_fields)
        objs = [self._build_contact(r) for r in rows]
        if not self.dry_run:
            Contact.objects.bulk_create(objs, batch_size=self.batch)
            OdooRef.objects.bulk_create(
                self._refs('res.partner', [(r['id'], o.pk, 'contacts.Contact') for r, o in zip(rows, objs)]),
                ignore_conflicts=True)
        for r, o in zip(rows, objs):
            self.partner_map[r['id']] = o.pk

    def _import_invoices(self):
        domain = [('type', 'in', ['out_invoice', 'out_refund'])]
        n_inv = n_lines = 0
        for rows in self._iter_batches('account.invoice', domain, self.INVOICE_FIELDS):
            new = [r for r in rows if r['id'] not in self.invoice_map]
            if new:
                self._ensure_partners([_m2o_id(r.get('partner_id')) for r in new])
                created, lines = self._import_invoice_batch(new)
                n_inv += created
                n_lines += lines
            self.stdout.write(f"  Factures : {n_inv}…")
        self.stdout.write(self.style.SUCCESS(f"  Factures importées : {n_inv} ({n_lines} lignes)"))
        return n_inv, n_lines

    def _import_invoice_batch(self, rows):
        odoo_ids = [r['id'] for r in rows]
        lines = self.client.search_read('account.invoice.line',
                                        [('invoice_id', 'in', odoo_ids)], self.LINE_FIELDS, order='id')
        lines_by_inv = {}
        for ln in lines:
            lines_by_inv.setdefault(_m2o_id(ln.get('invoice_id')), []).append(ln)

        invoices, meta = [], []
        for r in rows:
            partner_local = self.partner_map.get(_m2o_id(r.get('partner_id')))
            if not partner_local:
                self.stdout.write(self.style.WARNING(
                    f"  Facture {r.get('number') or r['id']} ignorée (client {r.get('partner_id')} introuvable)."))
                continue
            sign = Decimal('-1') if r.get('type') == 'out_refund' else Decimal('1')
            inv_date = parse_date(r.get('date_invoice') or '') or parse_date(r.get('date_due') or '')
            if inv_date is None:
                if self.undated_date is None:
                    self.stdout.write(self.style.WARNING(f"  Facture {r.get('number') or r['id']} ignorée (sans date)."))
                    continue
                inv_date = self.undated_date  # tag undated invoices with a known date
            total = to_millime(_dec(r.get('amount_total')) * sign)
            residual = to_millime(_dec(r.get('residual')) * sign)
            # Odoo range le droit de timbre parmi les taxes : ``amount_tax`` vaut
            # TVA + timbre. La TVA est celle des lignes ; le reste est le timbre.
            # Sans ce partage, le timbre gonflait la TVA collectée (déclaration,
            # rapport de taxes) et le droit de timbre restait à zéro.
            line_vat = sum((_dec(ln.get('price_total')) - _dec(ln.get('price_subtotal'))
                            for ln in lines_by_inv.get(r['id'], [])
                            if ln.get('price_total') not in (None, False)), Decimal('0'))
            tax_all = _dec(r.get('amount_tax'))
            vat = to_millime(line_vat * sign)
            stamp = to_millime(tax_all * sign) - vat
            invoices.append(Invoice(
                company=self.company, contact_id=partner_local, currency=self.currency,
                invoice_number=self._unique_invoice_number(r), invoice_date=inv_date,
                due_date=parse_date(r.get('date_due') or '') or inv_date,
                status=STATE_MAP.get(r.get('state'), 'open'),
                subtotal_ht=to_millime(_dec(r.get('amount_untaxed')) * sign),
                total_tax=vat, fodec_amount=ZERO, stamp_duty=stamp, total_amount=total,
                sales_team=_m2o_name(r.get('team_id'))[:100],
                paid_amount=to_millime(total - residual), remaining_amount=residual,
                is_archived=not bool(r.get('active', True)),
                notes=(r.get('reference') or r.get('origin') or '') or '',
            ))
            meta.append(r)

        if self.dry_run or not invoices:
            return len(invoices), sum(len(lines_by_inv.get(r['id'], [])) for r in meta)

        n_lines = 0
        with transaction.atomic():
            Invoice.objects.bulk_create(invoices, batch_size=self.batch)
            ref_pairs, items = [], []
            for inv_obj, r in zip(invoices, meta):
                self.invoice_map[r['id']] = inv_obj.pk
                ref_pairs.append((r['id'], inv_obj.pk, 'billing.Invoice'))
                seq = 0
                for ln in lines_by_inv.get(r['id'], []):
                    seq += 1
                    subtotal = _dec(ln.get('price_subtotal'))
                    ltotal = _dec(ln.get('price_total')) or subtotal
                    rate = ((ltotal / subtotal) - 1).quantize(Decimal('0.0001')) if subtotal and ltotal != subtotal else Decimal('0')
                    items.append(InvoiceItem(
                        invoice=inv_obj, description=(ln.get('name') or 'Article')[:5000],
                        article_id=self.product_map.get(_m2o_id(ln.get('product_id'))),
                        quantity=_dec(ln.get('quantity')) or Decimal('1'),
                        unit_price=to_millime(ln.get('price_unit')),
                        discount_percent=_dec(ln.get('discount')),
                        tax_rate=rate, tax_amount=to_millime(ltotal - subtotal),
                        line_subtotal=to_millime(subtotal), line_total=to_millime(subtotal), sequence=seq,
                    ))
                n_lines += seq
            InvoiceItem.objects.bulk_create(items, batch_size=self.batch)
            OdooRef.objects.bulk_create(self._refs('account.invoice', ref_pairs), ignore_conflicts=True)
        return len(invoices), n_lines

    # -------------------------------------------------------------- payments
    PAYMENT_FIELDS = ['name', 'amount', 'payment_date', 'partner_id', 'payment_type',
                      'state', 'communication', 'journal_id', 'invoice_ids']
    # Un paiement Odoo encore en brouillon (ou annulé) n'est pas un encaissement.
    PAYMENT_STATES = ('posted', 'sent', 'reconciled')

    def _unique_payment_number(self, pay):
        base = (pay.get('name') or f"PAY-OD{pay['id']}")[:50]
        if base in self.used_payment_numbers:
            base = f"{base}-OD{pay['id']}"[:50]
        self.used_payment_numbers.add(base)
        return base

    def _orphan_contact(self):
        """Generic contact used when an orphan payment has no resolvable partner."""
        if self._orphan_contact_id is None:
            c, _ = Contact.objects.get_or_create(
                company=self.company, name='ACME - Paiements sans facture',
                defaults={'is_company': True})
            self._orphan_contact_id = c.id
        return self._orphan_contact_id

    def _placeholder_invoice_number(self, pay):
        base = f"ACME-{pay.get('name') or pay['id']}"[:50]
        if base in self.used_invoice_numbers:
            base = f"ACME-{pay['id']}"[:50]
        self.used_invoice_numbers.add(base)
        return base

    @staticmethod
    def _payment_method(pay):
        return payment_method_for_journal(_m2o_name(pay.get('journal_id')))

    @staticmethod
    def _withholding(pay):
        """Règlement du journal « Retenue à la source » : tout le montant est
        une retenue (avance d'impôt 4364), rien n'entre en trésorerie."""
        if not is_withholding_journal(_m2o_name(pay.get('journal_id'))):
            return {}
        return {'withholding_amount': to_millime(pay.get('amount')),
                'withholding_rate': withholding_rate_from_journal(_m2o_name(pay.get('journal_id')))}

    def _import_payments(self):
        domain = [('payment_type', '=', 'inbound')]
        count = skipped = orphans = 0
        for rows in self._iter_batches('account.payment', domain, self.PAYMENT_FIELDS):
            payments, pay_ids, inv_cache, orphan_pays = [], [], {}, []
            for pay in rows:
                if pay['id'] in self.payment_done:
                    continue
                if pay.get('state') not in self.PAYMENT_STATES:
                    skipped += 1
                    continue
                invoice_local = next((self.invoice_map[o] for o in (pay.get('invoice_ids') or [])
                                      if o in self.invoice_map), None)
                if invoice_local:
                    inv = inv_cache.get(invoice_local)
                    if inv is None:
                        inv = Invoice.objects.filter(id=invoice_local).only('id', 'contact_id', 'invoice_date').first()
                        inv_cache[invoice_local] = inv
                    if not inv:
                        skipped += 1
                        continue
                    payments.append(Payment(
                        company=self.company, invoice_id=inv.id, contact_id=inv.contact_id,
                        currency=self.currency, payment_number=self._unique_payment_number(pay),
                        amount=to_millime(pay.get('amount')),
                        payment_date=parse_date(pay.get('payment_date') or '') or inv.invoice_date,
                        payment_method=self._payment_method(pay), status='completed',
                        reference=(pay.get('communication') or pay.get('name') or '')[:100],
                        **self._withholding(pay),
                    ))
                    pay_ids.append(pay['id'])
                elif self.orphan_payments:
                    orphan_pays.append(pay)
                else:
                    skipped += 1

            if orphan_pays:
                self._ensure_partners([_m2o_id(p.get('partner_id')) for p in orphan_pays])

            if (payments or orphan_pays) and not self.dry_run:
                with transaction.atomic():
                    if orphan_pays:
                        # One 'ACME' placeholder invoice per orphan payment (dated self.orphan_date).
                        ph_invoices = []
                        for pay in orphan_pays:
                            contact_pk = self.partner_map.get(_m2o_id(pay.get('partner_id'))) or self._orphan_contact()
                            amount = to_millime(pay.get('amount'))
                            ph_invoices.append(Invoice(
                                company=self.company, contact_id=contact_pk, currency=self.currency,
                                invoice_number=self._placeholder_invoice_number(pay),
                                # Annulée : ce n'est pas une vente, juste le support du
                                # paiement — qui reste une avance au crédit du client.
                                invoice_date=self.orphan_date, due_date=self.orphan_date, status='cancelled',
                                subtotal_ht=amount, total_tax=ZERO, fodec_amount=ZERO, stamp_duty=ZERO,
                                total_amount=amount, paid_amount=amount, remaining_amount=ZERO,
                                notes='ACME - paiement sans facture (import Odoo)',
                            ))
                        Invoice.objects.bulk_create(ph_invoices, batch_size=self.batch)
                        for pay, ph in zip(orphan_pays, ph_invoices):
                            payments.append(Payment(
                                company=self.company, invoice_id=ph.pk, contact_id=ph.contact_id,
                                currency=self.currency, payment_number=self._unique_payment_number(pay),
                                amount=to_millime(pay.get('amount')),
                                payment_date=parse_date(pay.get('payment_date') or '') or self.orphan_date,
                                payment_method=self._payment_method(pay), status='completed',
                                reference=(pay.get('communication') or pay.get('name') or '')[:100],
                                **self._withholding(pay),
                            ))
                            pay_ids.append(pay['id'])
                            orphans += 1
                    if payments:
                        Payment.objects.bulk_create(payments, batch_size=self.batch)
                        OdooRef.objects.bulk_create(
                            self._refs('account.payment', [(oid, p.pk, 'billing.Payment') for oid, p in zip(pay_ids, payments)]),
                            ignore_conflicts=True)
                        self.payment_done.update(pay_ids)
            count += len(payments)
            self.stdout.write(f"  Paiements : {count}…")
        msg = f"  Paiements importés : {count}"
        if orphans:
            msg += f" (dont {orphans} avec facture placeholder ACME)"
        if skipped:
            msg += f" ({skipped} ignorés sans facture)"
        self.stdout.write(self.style.SUCCESS(msg))
        return count

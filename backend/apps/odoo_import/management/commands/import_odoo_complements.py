# backend/apps/odoo_import/management/commands/import_odoo_complements.py
"""
Reprend d'Odoo ce que le premier import avait laissé de côté, avant l'arrêt
d'Odoo. Idempotent (OdooRef) : relancer ne crée rien en double, et un champ
déjà renseigné dans Mizan n'est jamais écrasé.

  --parts partners      : recrée les clients/fournisseurs supprimés dans Mizan (fiche complète)
  --parts contacts      : société de rattachement, fonction, notes, site web, pays
  --parts invoices      : n° et date du bon de commande client (« BC N° »), commentaire
  --parts payments      : n° de chèque / effet, banque du tireur
  --parts purchases     : factures fournisseurs, leurs lignes et leurs paiements (+ écritures)
  --parts quotes        : devis / commandes (sale.order) et leurs lignes
  --parts attachments   : PDF des factures émises par Odoo, rangés dans la GED de la facture
                          (conservation légale 10 ans)
  --parts history       : historique Odoo (messages, suivi des modifications) dans le fil
                          de discussion de la fiche (facture, client, devis, facture fournisseur)

    python manage.py import_odoo_complements --company 58 --url ... --db ... --user ... \\
        --password ... [--odoo-company 3] [--parts contacts,invoices] [--dry-run] [--limit N]
"""
import base64
from datetime import date, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.billing.models import Invoice, Payment, SalesOrder, SalesOrderItem
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency, to_millime
from apps.odoo_import.client import OdooClient
from apps.odoo_import.mapping import (
    is_withholding_journal, payment_method_for_journal, withholding_rate_from_journal,
)
from apps.odoo_import.models import OdooRef

ZERO = Decimal('0.000')
ALL_PARTS = ('partners', 'contacts', 'invoices', 'payments', 'purchases', 'quotes', 'attachments', 'history')
QUOTE_STATES = {'draft': 'draft', 'sent': 'sent', 'sale': 'confirmed', 'done': 'confirmed', 'cancel': 'cancelled'}


def m2o(v):
    return v[0] if isinstance(v, (list, tuple)) and v else None


def dec(v):
    return Decimal(str(v or 0))


class Command(BaseCommand):
    help = "Reprend d'Odoo les données complémentaires non importées."

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, required=True)
        for k in ('url', 'db', 'user', 'password'):
            parser.add_argument(f'--{k}', required=True)
        parser.add_argument('--odoo-company', type=int, default=None)
        parser.add_argument('--parts', default=','.join(ALL_PARTS))
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--limit', type=int, default=None, help="Pièces jointes : nombre max (essai)")

    def handle(self, *args, **o):
        try:
            self.company = Company.objects.get(id=o['company'])
        except Company.DoesNotExist:
            raise CommandError('Société introuvable')
        parts = [p.strip() for p in o['parts'].split(',') if p.strip()]
        unknown = set(parts) - set(ALL_PARTS)
        if unknown:
            raise CommandError(f"Parties inconnues : {', '.join(unknown)}")
        self.dry, self.limit = o['dry_run'], o['limit']
        self.c = OdooClient(o['url'], o['db'], o['user'], o['password'])
        self.c.authenticate()
        prev = None
        if o['odoo_company'] is not None:
            rows = self.c.execute('res.users', 'read', [self.c.uid], fields=['company_id'])
            prev = m2o(rows[0]['company_id'])
            self.c.execute('res.users', 'write', [self.c.uid], {'company_id': o['odoo_company']})
        from apps.accounting.services import posting
        posting.AUTO_POST_ENABLED = False  # on comptabilise nous-mêmes, une fois les montants posés
        try:
            for part in parts:
                if part in ('attachments', 'history'):   # gros volumes : un lot = une transaction
                    n = getattr(self, f'_{part}')()
                else:
                    with transaction.atomic():
                        n = getattr(self, f'_{part}')()
                        if self.dry:
                            transaction.set_rollback(True)
                self.stdout.write(self.style.SUCCESS(
                    f"  {part:12} {n}{'  (simulation)' if self.dry else ''}"))
        finally:
            posting.AUTO_POST_ENABLED = True
            if prev is not None:
                self.c.execute('res.users', 'write', [self.c.uid], {'company_id': prev})

    # ----------------------------------------------------------------- outils
    def read(self, model, domain, fields, batch=2000):
        out, off = [], 0
        while True:
            rows = self.c.search_read(model, domain, fields, limit=batch, offset=off, order='id')
            if not rows:
                return out
            out.extend(rows)
            off += len(rows)

    def refs(self, model, target):
        return dict(OdooRef.objects.filter(company=self.company, odoo_model=model, target_model=target)
                    .values_list('odoo_id', 'target_id'))

    def add_ref(self, model, odoo_id, target, target_id):
        OdooRef.objects.get_or_create(company=self.company, odoo_model=model, odoo_id=odoo_id,
                                      defaults={'target_model': target, 'target_id': target_id})

    def contact_for(self, partner_m2o):
        return self.partners.get(m2o(partner_m2o))

    @property
    def partners(self):
        """Correspondance Odoo -> contact Mizan, limitée aux contacts qui
        existent encore (un contact importé a pu être supprimé depuis)."""
        if not hasattr(self, '_partner_map'):
            refs = self.refs('res.partner', 'contacts.Contact')
            alive = set(Contact.objects.filter(company=self.company, id__in=list(refs.values()))
                        .values_list('id', flat=True))
            self._partner_map = {k: v for k, v in refs.items() if v in alive}
        return self._partner_map

    # --------------------------------------------------------------- contacts
    def _contacts(self):
        from apps.core.models import Country
        rows = self.read('res.partner', [('active', 'in', [True, False])],
                         ['parent_id', 'function', 'comment', 'website', 'country_id'])
        countries = {c['id']: c['code'] for c in self.c.search_read('res.country', [], ['code'])}
        by_code = dict(Country.objects.values_list('code', 'id'))
        n = 0
        for r in rows:
            cid = self.partners.get(r['id'])
            if not cid:
                continue
            c = Contact.objects.filter(pk=cid, company=self.company).first()
            if not c:
                continue
            changes = {}
            parent = self.contact_for(r.get('parent_id'))
            if parent and not c.parent_id and parent != c.id:
                changes['parent_id'] = parent
            if r.get('function') and not c.contact_person_title:
                changes['contact_person_title'] = r['function'][:100]
            if r.get('comment') and not c.internal_notes:
                changes['internal_notes'] = r['comment']
            if r.get('website') and not c.website:
                site = r['website'].strip()
                changes['website'] = site if site.startswith('http') else f'http://{site}'
            country = by_code.get((countries.get(m2o(r.get('country_id'))) or '').upper())
            if country and not c.country_id:
                changes['country_id'] = country
            if changes:
                Contact.objects.filter(pk=c.pk).update(**changes)
                n += 1
        return f"{n} contacts complétés"

    # --------------------------------------------------------------- factures
    def _invoices(self):
        rows = self.read('account.invoice', [('type', 'in', ['out_invoice', 'out_refund'])],
                         ['num_command', 'date_command', 'comment'])
        refs = self.refs('account.invoice', 'billing.Invoice')
        n = 0
        for r in rows:
            iid = refs.get(r['id'])
            if not iid or not (r.get('num_command') or r.get('comment')):
                continue
            inv = Invoice.objects.filter(pk=iid).values('client_order_ref', 'internal_notes').first()
            if not inv:
                continue
            changes = {}
            if r.get('num_command') and not inv['client_order_ref']:
                changes['client_order_ref'] = str(r['num_command'])[:100]
                if r.get('date_command'):
                    changes['client_order_date'] = parse_date(str(r['date_command']))
            if r.get('comment') and not inv['internal_notes']:
                changes['internal_notes'] = r['comment']
            if changes:
                Invoice.objects.filter(pk=iid).update(**changes)  # données de fond inchangées
                n += 1
        return f"{n} factures complétées (bon de commande client, commentaire)"

    # -------------------------------------------------------------- règlements
    def _payments(self):
        rows = self.read('account.payment', [('payment_type', '=', 'inbound')],
                         ['num_cheque', 'bank_name', 'name_cheque'])
        refs = self.refs('account.payment', 'billing.Payment')
        n = 0
        for r in rows:
            pid = refs.get(r['id'])
            if not pid or not (r.get('num_cheque') or r.get('bank_name') or r.get('name_cheque')):
                continue
            p = Payment.objects.filter(pk=pid).values('check_number', 'bank_name', 'notes').first()
            if not p:
                continue
            changes = {}
            if r.get('num_cheque') and not p['check_number']:
                changes['check_number'] = str(r['num_cheque'])[:50]
            if r.get('bank_name') and not p['bank_name']:
                changes['bank_name'] = str(r['bank_name'])[:100]
            if r.get('name_cheque') and 'Au nom de' not in (p['notes'] or ''):
                changes['notes'] = ((p['notes'] or '') + f"\nAu nom de : {r['name_cheque']}").strip()
            if changes:
                Payment.objects.filter(pk=pid).update(**changes)
                n += 1
        return f"{n} règlements complétés (chèque, banque)"

    # ------------------------------------------------------- achats fournisseurs
    def _purchases(self):
        from apps.accounting.services import posting
        from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem, SupplierPayment
        invs = self.read('account.invoice', [('type', 'in', ['in_invoice', 'in_refund'])],
                         ['number', 'reference', 'date_invoice', 'date_due', 'partner_id', 'state', 'type',
                          'amount_untaxed', 'amount_tax', 'amount_total', 'residual', 'comment'])
        lines = {}
        for ln in self.read('account.invoice.line', [('invoice_id', 'in', [i['id'] for i in invs])],
                            ['invoice_id', 'name', 'quantity', 'price_unit', 'price_subtotal', 'price_total']):
            lines.setdefault(m2o(ln['invoice_id']), []).append(ln)
        done = self.refs('account.invoice', 'purchasing.PurchaseInvoice')
        articles = self.refs('product.product', 'articles.Article')  # noqa: F841 (lignes sans article)
        created, skipped = [], 0
        for r in invs:
            if r['id'] in done or r['state'] == 'draft':
                continue
            supplier = self.contact_for(r.get('partner_id'))
            if not supplier:
                skipped += 1
                continue
            sign = Decimal('-1') if r['type'] == 'in_refund' else Decimal('1')
            vat = to_millime(sum((dec(l.get('price_total')) - dec(l.get('price_subtotal'))
                                  for l in lines.get(r['id'], [])), ZERO) * sign)
            total = to_millime(dec(r['amount_total']) * sign)
            residual = to_millime(dec(r['residual']) * sign)
            status = ('cancelled' if r['state'] == 'cancel' else 'paid' if residual == ZERO
                      else 'partially_paid' if residual != total else 'open')
            d = parse_date(str(r.get('date_invoice') or '')) or date(1999, 1, 1)
            pi = PurchaseInvoice.objects.create(
                company=self.company, supplier_id=supplier,
                invoice_number=(r.get('reference') or r.get('number') or f"ODOO-{r['id']}")[:100],
                invoice_date=d, due_date=parse_date(str(r.get('date_due') or '')) or d,
                subtotal_ht=to_millime(dec(r['amount_untaxed']) * sign), total_tax=vat,
                stamp_duty=to_millime(dec(r['amount_tax']) * sign) - vat, total_amount=total,
                paid_amount=total - residual, remaining_amount=residual, status=status,
                notes='\n'.join(x for x in (f"Odoo {r.get('number') or ''}".strip(), r.get('comment') or '') if x))
            PurchaseInvoiceItem.objects.bulk_create([PurchaseInvoiceItem(
                purchase_invoice=pi, description=(l.get('name') or 'Ligne')[:5000],
                quantity=dec(l.get('quantity')) or Decimal('1'), unit_cost=to_millime(l.get('price_unit')),
                tax_rate=((dec(l['price_total']) / dec(l['price_subtotal'])) - 1).quantize(Decimal('0.0001'))
                if dec(l.get('price_subtotal')) else Decimal('0'),
                tax_amount=to_millime(dec(l.get('price_total')) - dec(l.get('price_subtotal'))),
                line_total=to_millime(l.get('price_subtotal')),
            ) for l in lines.get(r['id'], [])])
            self.add_ref('account.invoice', r['id'], 'purchasing.PurchaseInvoice', pi.pk)
            created.append(pi)
        for pi in created:
            if pi.status != 'cancelled':
                posting.post_purchase_invoice(pi, repost=True)

        inv_map = self.refs('account.invoice', 'purchasing.PurchaseInvoice')
        pays = self.read('account.payment', [('payment_type', '=', 'outbound')],
                         ['name', 'amount', 'payment_date', 'state', 'journal_id', 'invoice_ids',
                          'communication', 'num_cheque', 'partner_id', 'partner_type'])
        pdone = self.refs('account.payment', 'purchasing.SupplierPayment')
        n_pay = 0
        for p in pays:
            if p['id'] in pdone or p['state'] not in ('posted', 'sent', 'reconciled'):
                continue
            if p.get('partner_type') != 'supplier':
                skipped += 1   # remboursement client : pas un paiement fournisseur
                continue
            inv_id = next((inv_map[i] for i in (p.get('invoice_ids') or []) if i in inv_map), None)
            pi = PurchaseInvoice.objects.get(pk=inv_id) if inv_id else None
            supplier = pi.supplier_id if pi else self.contact_for(p.get('partner_id'))
            if not supplier:
                skipped += 1
                continue
            journal = p['journal_id'][1] if p.get('journal_id') else ''
            method = payment_method_for_journal(journal)
            # Sans facture rattachée dans Odoo : avance / règlement non lettré.
            sp = SupplierPayment(
                company=self.company, supplier_id=supplier, purchase_invoice=pi,
                amount=to_millime(p['amount']), payment_date=parse_date(str(p['payment_date'])),
                payment_method=method if method in dict(SupplierPayment.PAYMENT_METHODS) else 'other',
                reference=(p.get('num_cheque') or p.get('communication') or p.get('name') or '')[:100],
                notes='\n'.join(x for x in (f"Odoo {p.get('name') or ''}".strip(),
                                            '' if pi else f"Sans facture dans Odoo — libellé : {p.get('communication') or ''}")
                                 if x))
            if is_withholding_journal(journal):
                sp.withholding_amount = sp.amount
                sp.withholding_rate = withholding_rate_from_journal(journal)
            SupplierPayment.objects.bulk_create([sp])
            self.add_ref('account.payment', p['id'], 'purchasing.SupplierPayment', sp.pk)
            posting.post_supplier_payment(sp, repost=True)
            n_pay += 1
        return f"{len(created)} factures fournisseurs, {n_pay} paiements fournisseurs (ignorés : {skipped})"

    # ------------------------------------------------------------------ devis
    def _quotes(self):
        orders = self.read('sale.order', [], ['name', 'date_order', 'validity_date', 'partner_id', 'state',
                                              'amount_untaxed', 'amount_tax', 'amount_total',
                                              'client_order_ref', 'note', 'team_id', 'invoice_ids'])
        lines = {}
        for ln in self.read('sale.order.line', [('order_id', 'in', [o['id'] for o in orders])],
                            ['order_id', 'name', 'product_id', 'product_uom_qty', 'price_unit', 'discount',
                             'price_subtotal', 'price_total', 'sequence']):
            lines.setdefault(m2o(ln['order_id']), []).append(ln)
        done = self.refs('sale.order', 'billing.SalesOrder')
        articles = self.refs('product.product', 'articles.Article')
        invoices = self.refs('account.invoice', 'billing.Invoice')
        used = set(SalesOrder.objects.filter(company=self.company).values_list('order_number', flat=True))
        n = skipped = 0
        for r in orders:
            if r['id'] in done:
                continue
            contact = self.contact_for(r.get('partner_id'))
            if not contact:
                skipped += 1
                continue
            when = parse_datetime(str(r.get('date_order') or '').replace(' ', 'T')) or None
            if when and timezone.is_naive(when):
                when = timezone.make_aware(when, dt_timezone.utc)  # Odoo stocke en UTC
            vat = to_millime(sum((dec(l['price_total']) - dec(l['price_subtotal'])
                                  for l in lines.get(r['id'], [])), ZERO))
            amounts = {'subtotal_ht': to_millime(r['amount_untaxed']), 'total_tax': vat,
                       'stamp_duty': to_millime(dec(r['amount_tax']) - vat),
                       'total_amount': to_millime(r['amount_total'])}
            number = r['name'] if r['name'] not in used else f"{r['name']}-OD{r['id']}"
            used.add(number)
            so = SalesOrder.objects.create(
                company=self.company, contact_id=contact, order_number=number[:50],
                order_date=when or date(1999, 1, 1),
                validity_date=parse_date(str(r.get('validity_date') or ''))
                or ((when.date() if when else date(1999, 1, 1)) + timedelta(days=30)),
                status=QUOTE_STATES.get(r['state'], 'draft'), currency=get_tnd_currency(),
                sales_team=(r['team_id'][1] if r.get('team_id') else '')[:100],
                client_reference=(r.get('client_order_ref') or '')[:100], notes=r.get('note') or '',
                converted_invoice_id=next((invoices[i] for i in (r.get('invoice_ids') or []) if i in invoices), None),
            )
            SalesOrderItem.objects.bulk_create([SalesOrderItem(
                sales_order=so, article_id=articles.get(m2o(l.get('product_id'))),
                description=(l.get('name') or 'Ligne')[:5000], quantity=dec(l.get('product_uom_qty')) or Decimal('1'),
                unit_price=to_millime(l.get('price_unit')), discount_percent=dec(l.get('discount')),
                tax_rate=((dec(l['price_total']) / dec(l['price_subtotal'])) - 1).quantize(Decimal('0.0001'))
                if dec(l.get('price_subtotal')) else Decimal('0'),
                tax_amount=to_millime(dec(l.get('price_total')) - dec(l.get('price_subtotal'))),
                line_subtotal=to_millime(l.get('price_subtotal')), line_total=to_millime(l.get('price_subtotal')),
                sequence=l.get('sequence') or i + 1,
            ) for i, l in enumerate(lines.get(r['id'], []))])
            # save() a recalculé les totaux AVANT les lignes : on repose ceux d'Odoo.
            SalesOrder.objects.filter(pk=so.pk).update(**amounts)
            self.add_ref('sale.order', r['id'], 'billing.SalesOrder', so.pk)
            n += 1
        return f"{n} devis (ignorés : {skipped})"

    # ------------------------------------------------------ PDF des factures
    def _attachments(self):
        from apps.core.models import Document
        invoices = self.refs('account.invoice', 'billing.Invoice')
        done = set(self.refs('ir.attachment', 'core.Document'))
        # Odoo 11 filtre les droits d'accès des pièces jointes APRÈS la
        # pagination : un parcours limit/offset renvoie les mêmes pièces page
        # après page (vécu : 18 302 copies de 270 PDF). On prend donc la liste
        # complète des ids en une recherche, puis on lit par lots, sans doublon.
        ids = sorted(set(self.c.execute('ir.attachment', 'search', [('res_model', '=', 'account.invoice')])))
        metas, seen = [], set()
        for i in range(0, len(ids), 500):
            for a in self.c.execute('ir.attachment', 'read', ids[i:i + 500],
                                    fields=['name', 'res_id', 'mimetype', 'file_size']):
                if a['id'] in seen or a['id'] in done or a['res_id'] not in invoices:
                    continue
                seen.add(a['id'])
                metas.append(a)
        if self.limit:
            metas = metas[:self.limit]
        if self.dry:
            size = sum(a.get('file_size') or 0 for a in metas) / 1e6
            return f"{len(metas)} PDF à reprendre ({size:.0f} Mo) — rien téléchargé en simulation"
        ct = ContentType.objects.get_for_model(Invoice)
        from apps.core.models import DocumentFolder
        folder = None if self.dry else DocumentFolder.objects.get_or_create(
            company=self.company, name='Archive Odoo — factures', parent=None,
            defaults={'description': "PDF des factures émises par Odoo (conservation 10 ans)"})[0]
        dates = dict(Invoice.objects.filter(id__in=[invoices[a['res_id']] for a in metas])
                     .values_list('id', 'invoice_date'))
        n = 0
        for i in range(0, len(metas), 25):
            chunk = metas[i:i + 25]
            datas = {a['id']: a.get('datas') for a in
                     self.c.search_read('ir.attachment', [('id', 'in', [a['id'] for a in chunk])], ['datas'])}
            with transaction.atomic():
                for a in chunk:
                    raw = datas.get(a['id'])
                    if not raw:
                        continue
                    inv_id = invoices[a['res_id']]
                    issued = dates.get(inv_id)
                    doc = Document(
                        company=self.company, content_type=ct, object_id=inv_id, document_type='facture_odoo',
                        folder=folder,
                        title=a['name'][:255], description="Facture émise par Odoo (archive)",
                        mime_type=a.get('mimetype') or 'application/pdf', issue_date=issued,
                        retention_until=(issued + timedelta(days=3653) if issued else None),
                    )
                    doc.file.save(a['name'].replace('/', '_').replace('\\', '_')[:150], ContentFile(base64.b64decode(raw)), save=False)
                    doc.save()
                    self.add_ref('ir.attachment', a['id'], 'core.Document', doc.pk)
                    n += 1
            if not self.dry:
                self.stdout.write(f"    PDF repris : {n}/{len(metas)}")
        return f"{n} PDF de factures rangés dans la GED"

    # ------------------------------------------------- contacts supprimés
    def _partners(self):
        """Recrée, fiche complète (dont données fiscales), les clients et
        fournisseurs d'Odoo supprimés dans Mizan depuis l'import : leurs
        factures et règlements Odoo ne pourraient sinon pas être repris."""
        from types import SimpleNamespace
        from apps.fiscal.models import FiscalData
        from apps.odoo_import.management.commands.import_from_odoo import Command as Imp

        refs = self.refs('res.partner', 'contacts.Contact')
        alive = set(self.partners.values())
        rows = [r for r in self.read('res.partner', ['|', ('customer', '=', True), ('supplier', '=', True)],
                                     Imp.PARTNER_FIELDS + ['property_account_receivable_id', 'team_id'])
                if refs.get(r['id']) not in alive]
        if not rows:
            return "aucun contact à recréer"
        fake = SimpleNamespace(
            company=self.company, used_emails=set(Contact.objects.filter(company=self.company)
                                                  .exclude(email='').values_list('email', flat=True)),
            used_customer_codes=set(Contact.objects.filter(company=self.company)
                                    .exclude(customer_code='').values_list('customer_code', flat=True)),
            used_matricules=set(FiscalData.objects.filter(company=self.company)
                                .values_list('unique_identifier', flat=True)),
            _contact_fields={f.name for f in Contact._meta.get_fields()})
        names = []
        for r in rows:
            contact = Imp._build_contact(fake, r)
            contact.save()
            fiscal = Imp._build_fiscal(fake, r, contact.pk)
            if fiscal:
                fiscal.save()
            OdooRef.objects.update_or_create(
                company=self.company, odoo_model='res.partner', odoo_id=r['id'],
                defaults={'target_model': 'contacts.Contact', 'target_id': contact.pk})
            names.append(contact.name)
        del self._partner_map   # la correspondance a changé
        return f"{len(names)} contacts recréés : {', '.join(names)}"

    # ------------------------------------------------------------ historique
    def _history(self):
        """Messages et suivi des modifications d'Odoo -> fil de discussion de
        la fiche Mizan (interne, daté et signé d'origine). Lu via
        ``message_format`` : un ``read`` direct est refusé par les règles
        d'accès d'Odoo 11 sur mail.message."""
        from apps.comments.models import Comment
        from apps.purchasing.models import SupplierPayment
        from django.utils.html import strip_tags
        import html as html_lib

        targets = {   # modèle Odoo -> (OdooRef cible, clé du fil, modèle Mizan)
            'account.invoice': [('billing.Invoice', 'billing.invoice', Invoice),
                                ('purchasing.PurchaseInvoice', 'purchasing.purchase_invoice', None)],
            'res.partner': [('contacts.Contact', 'contacts.contact', Contact)],
            'sale.order': [('billing.SalesOrder', 'billing.sales_order', SalesOrder)],
            'account.payment': [('billing.Payment', 'billing.invoice', Payment),
                                ('purchasing.SupplierPayment', 'purchasing.purchase_invoice', SupplierPayment)],
        }
        from apps.purchasing.models import PurchaseInvoice
        done = set(self.refs('mail.message', 'comments.Comment'))
        cts = {}
        total = 0
        for odoo_model, mappings in targets.items():
            for target_label, key, model in mappings:
                model = model or PurchaseInvoice
                refs = self.refs(odoo_model, target_label)
                if model is Payment:           # l'historique d'un règlement va sur sa facture
                    owner = dict(Payment.objects.filter(id__in=refs.values()).values_list('id', 'invoice_id'))
                    owner_model = Invoice
                elif model is SupplierPayment:
                    owner = dict(SupplierPayment.objects.filter(id__in=refs.values())
                                 .values_list('id', 'purchase_invoice_id'))
                    owner_model = PurchaseInvoice
                else:
                    owner, owner_model = None, model
                ct = cts.setdefault(owner_model, ContentType.objects.get_for_model(owner_model))
                odoo_ids = sorted(refs)
                for i in range(0, len(odoo_ids), 500):
                    mids = [m for m in self.c.execute('mail.message', 'search', [
                        ('model', '=', odoo_model), ('res_id', 'in', odoo_ids[i:i + 500])]) if m not in done]
                    for j in range(0, len(mids), 200):
                        msgs = self.c.execute('mail.message', 'message_format', mids[j:j + 200])
                        comments, ids = [], []
                        for m in msgs:
                            target = refs.get(m['res_id'])
                            obj_id = owner.get(target) if owner is not None else target
                            if not obj_id:
                                continue
                            text = html_lib.unescape(strip_tags((m.get('body') or '').replace('<br>', '\n')
                                                                .replace('</p>', '\n'))).strip()
                            changes = [f"• {t['changed_field']} : {t['old_value'] if t['old_value'] not in (False, None, '') else '—'}"
                                       f" → {t['new_value'] if t['new_value'] not in (False, None, '') else '—'}"
                                       for t in (m.get('tracking_value_ids') or [])
                                       if t.get('old_value') != t.get('new_value')]
                            author = (m.get('author_id') or [None, ''])[1] or m.get('email_from') or 'Odoo'
                            subtype = (m.get('subtype_id') or [None, ''])[1] or ''
                            head = f"[Historique Odoo · {m['date'][:16]} · {author.strip()}" \
                                   f"{' · ' + subtype if subtype else ''}" \
                                   f"{' · ' + (m.get('record_name') or '').strip() if model in (Payment, SupplierPayment) else ''}]"
                            body = '\n'.join(x for x in (head, m.get('subject') or '', text, '\n'.join(changes)) if x)
                            comments.append(Comment(company=self.company, content_type=ct, object_id=obj_id,
                                                    target_key=key, body=body, is_internal=True))
                            ids.append((m['id'], m['date']))
                        if self.dry:
                            total += len(comments)
                            continue
                        with transaction.atomic():
                            Comment.objects.bulk_create(comments, batch_size=500)
                            for c, (mid, when) in zip(comments, ids):
                                Comment.objects.filter(pk=c.pk).update(
                                    created_at=timezone.make_aware(parse_datetime(when.replace(' ', 'T')),
                                                                   dt_timezone.utc))
                            OdooRef.objects.bulk_create([OdooRef(
                                company=self.company, odoo_model='mail.message', odoo_id=mid,
                                target_model='comments.Comment', target_id=c.pk)
                                for c, (mid, _) in zip(comments, ids)], ignore_conflicts=True)
                            done.update(mid for mid, _ in ids)
                        total += len(comments)
                self.stdout.write(f"    historique {odoo_model} -> {target_label} : {total}")
        return f"{total} messages d'historique{' à reprendre' if self.dry else ' repris'}"

from collections import OrderedDict
from decimal import Decimal

from django.conf import settings
from django.utils import timezone
from apps.core.utils.pdf import PDFGenerator
from apps.core.money import amount_to_french_words
from apps.billing.pdf_config import get_pdf_settings, sanitize_pdf_settings
import os
import re
import base64
import mimetypes


def company_logo_data_uri(company):
    """Return the company logo as a base64 data URI, or '' if none.

    Embedded inline in the PDF because media files are served behind JWT auth,
    so WeasyPrint cannot fetch the logo by URL.
    """
    logo = getattr(company, 'logo', None)
    if not logo:
        return ''
    try:
        with logo.open('rb') as fh:
            raw = fh.read()
    except Exception:
        return ''
    mime = mimetypes.guess_type(logo.name)[0] or 'image/png'
    return f'data:{mime};base64,{base64.b64encode(raw).decode("ascii")}'


def payment_qr_payload(invoice):
    """Contenu du QR de paiement (fonction pure, testable sans lib d'image).

    URL du portail client si ``PUBLIC_FRONTEND_URL`` est configurée et que le
    contact a un lien portail ; sinon texte de virement (référence en première
    ligne pour limiter la détection « téléphone » des scanners mobiles).
    Retourne '' si la société n'a pas de RIB.
    """
    from django.conf import settings

    company = invoice.company
    rib = (company.bank_rib or '').strip()
    if not rib:
        return ''
    frontend = (getattr(settings, 'PUBLIC_FRONTEND_URL', '') or '').rstrip('/')
    portal_token = getattr(invoice.contact, 'portal_token', None)
    if frontend and portal_token:
        return f'{frontend}/portal/{portal_token}'
    lines = [f"Virement — Facture {invoice.invoice_number or invoice.id}",
             f"Bénéficiaire: {company.legal_name or company.name}"]
    if company.bank_name:
        lines.append(f"Banque: {company.bank_name}")
    lines.append(f"RIB: {rib}")
    lines.append(f"Montant: {invoice.total_amount} TND")
    return "\n".join(lines)


def payment_qr_data_uri(invoice):
    """QR code (data URI) d'aide au paiement.

    De préférence une **URL vers le portail client** (le téléphone ouvre le
    navigateur : factures + coordonnées de virement + paiement en ligne le cas
    échéant) — les QR en texte brut sont mal interprétés par les téléphones
    (iOS prend le début du RIB pour un numéro et ouvre les SMS…).

    Repli en texte lisible si le portail n'est pas disponible (pas de
    ``PUBLIC_FRONTEND_URL`` ou contact sans lien portail). Retourne '' si pas
    de RIB, et ne casse jamais la génération du PDF.
    """
    payload = payment_qr_payload(invoice)
    if not payload:
        return ''
    try:
        import io
        import qrcode
        from qrcode.image.pil import PilImage

        img = qrcode.make(payload, box_size=6, border=2, image_factory=PilImage)
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    except Exception:
        return ''


def ttn_qr_data_uri(invoice):
    """QR code légal TTN d'une facture électronique validée.

    TTN renvoie le QR (``ReferenceCEV``) déjà encodé en image base64 dans le
    XML contre-signé ; s'il s'agit d'un texte, on en fabrique le QR. Distinct
    du QR de paiement, qui reste affiché à côté.
    """
    raw = (invoice.ttn_qr_code or '').strip()
    if invoice.ttn_status != 'validated' or not raw:
        return ''
    try:
        data = base64.b64decode(raw, validate=True)
    except ValueError:
        data = b''
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return f"data:image/png;base64,{raw}"
    if data[:3] == b'\xff\xd8\xff':
        return f"data:image/jpeg;base64,{raw}"
    try:
        import io
        import qrcode
        from qrcode.image.pil import PilImage

        img = qrcode.make(raw, box_size=6, border=2, image_factory=PilImage)
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    except Exception:
        return ''


class InvoiceService:
    """Service for handling invoice business logic"""

    @staticmethod
    def _build_tax_rows(invoice):
        """Group line items by VAT rate (base HT + tax amount) for the taxes table.

        The stamp duty is not listed here: it has its own ``Timbre`` column in
        the totals strip, as on the paper invoice.
        """
        groups = OrderedDict()
        for item in invoice.line_items.all():
            rate = item.tax_rate or Decimal('0')
            g = groups.setdefault(rate, {'base': Decimal('0'), 'amount': Decimal('0')})
            g['base'] += item.line_total or Decimal('0')
            g['amount'] += item.tax_amount or Decimal('0')

        rows = []
        for rate, g in sorted(groups.items()):
            pct = (rate * Decimal('100')).normalize()
            pct_text = f'{pct:f}'.rstrip('0').rstrip('.') if '.' in f'{pct:f}' else f'{pct:f}'
            rows.append({
                'code': 'TVA',
                'label': f'{rate * 100:.1f}',
                'rate': f'{pct_text}%',
                'base': g['base'],
                'amount': g['amount'],
            })
        return rows

    @staticmethod
    def _client_exoneration(invoice):
        """Mention « Exonération » du cartouche client (régime TVA du client)."""
        try:
            fiscal = invoice.contact.fiscal_data
        except Exception:
            return ''
        if fiscal and fiscal.vat_regime in ('exempt', 'suspended'):
            return fiscal.get_vat_regime_display()
        return ''

    @staticmethod
    def _purchase_order_number(invoice):
        """« BC N° » : numéro du devis/commande client à l'origine de la facture."""
        order = invoice.source_order.first()
        return order.order_number if order else (invoice.client_order_ref or '')

    @staticmethod
    def build_pdf_context(invoice, pdf_override=None):
        """Contexte du gabarit de facture (isolé pour être testable sans WeasyPrint)."""
        tax_rows = InvoiceService._build_tax_rows(invoice)
        return {
            'invoice': invoice,
            'company': invoice.company,
            'company_logo': company_logo_data_uri(invoice.company),
            'pdf': sanitize_pdf_settings(pdf_override) if pdf_override is not None else get_pdf_settings(invoice.company),
            'tax_rows': tax_rows,
            'tax_base_total': sum((r['base'] for r in tax_rows), Decimal('0')),
            'tax_amount_total': sum((r['amount'] for r in tax_rows), Decimal('0')),
            'exoneration': InvoiceService._client_exoneration(invoice),
            'bc_number': InvoiceService._purchase_order_number(invoice),
            'amount_in_words': amount_to_french_words(invoice.total_amount),
            'payment_qr': payment_qr_data_uri(invoice),
            'ttn_qr': ttn_qr_data_uri(invoice),
        }

    @staticmethod
    def generate_pdf(invoice, pdf_override=None):
        """
        Generate PDF for an invoice

        Args:
            invoice (Invoice): The invoice instance

        Returns:
            bytes: PDF content
            str: Filename
        """
        pdf_content = PDFGenerator.generate(
            'billing/invoice_pdf.html',
            InvoiceService.build_pdf_context(invoice, pdf_override)
        )
        
        # Build a client-friendly filename: "<client name>_<invoice date>_<invoice number>.pdf"
        client_name = invoice.contact.name if invoice.contact else 'Client'
        safe_client = re.sub(r'[^\w\-]+', '_', client_name).strip('_') or 'Client'
        number = invoice.invoice_number.replace('/', '-') if invoice.invoice_number else ''
        date_str = invoice.invoice_date.strftime('%Y-%m-%d') if invoice.invoice_date else ''
        parts = [p for p in (safe_client, date_str, number) if p]
        filename = f"{'_'.join(parts)}.pdf"

        return pdf_content, filename


class ClientStatementService:
    """Relevé de compte client : factures + avoirs + règlements, solde courant."""

    @staticmethod
    def build_context(company, contact, date_from=None, date_to=None):
        from apps.billing.models import Invoice, Payment

        inv_qs = (Invoice.objects
                  .filter(company=company, contact=contact)
                  .exclude(status__in=['draft', 'cancelled']))
        pay_qs = Payment.objects.filter(company=company, contact=contact, status='completed')
        if date_from:
            inv_qs = inv_qs.filter(invoice_date__gte=date_from)
            pay_qs = pay_qs.filter(payment_date__gte=date_from)
        if date_to:
            inv_qs = inv_qs.filter(invoice_date__lte=date_to)
            pay_qs = pay_qs.filter(payment_date__lte=date_to)

        entries = []
        for inv in inv_qs:
            is_credit = inv.document_type == 'credit_note'
            amount = inv.total_amount or Decimal('0')
            entries.append({
                'date': inv.invoice_date,
                'label': ('Avoir ' if is_credit else 'Facture ') + (inv.invoice_number or ''),
                'debit': Decimal('0') if is_credit else amount,
                'credit': amount if is_credit else Decimal('0'),
                'sort': (inv.invoice_date, 0),
            })
        for p in pay_qs:
            label = 'Règlement' + (f' {p.reference}' if p.reference else '')
            # Le règlement solde la facture à hauteur du versement + retenue à la source.
            entries.append({
                'date': p.payment_date,
                'label': label,
                'debit': Decimal('0'),
                'credit': (p.amount or Decimal('0')) + (p.withholding_amount or Decimal('0')),
                'sort': (p.payment_date, 1),
            })
        entries.sort(key=lambda e: (e['sort'][0], e['sort'][1]))

        balance = Decimal('0')
        for e in entries:
            balance += e['debit'] - e['credit']
            e['balance'] = balance

        return {
            'company': company,
            'company_logo': company_logo_data_uri(company),
            'contact': contact,
            'date_from': date_from,
            'date_to': date_to,
            'entries': entries,
            'total_debit': sum((e['debit'] for e in entries), Decimal('0')),
            'total_credit': sum((e['credit'] for e in entries), Decimal('0')),
            'balance': balance,
            'generated_at': timezone.now(),
        }

    @staticmethod
    def generate_pdf(company, contact, date_from=None, date_to=None):
        context = ClientStatementService.build_context(company, contact, date_from, date_to)
        pdf_content = PDFGenerator.generate('billing/statement_pdf.html', context)
        safe = re.sub(r'[^\w\-]+', '_', contact.name).strip('_') or 'client'
        return pdf_content, f"releve_{safe}.pdf"


class SalesOrderService:
    """Service for handling sales order (devis) business logic"""

    @staticmethod
    def _build_tax_rows(order):
        """Group line items by VAT rate (base HT + tax amount) for the taxes table."""
        rows = []
        if order.stamp_duty and order.stamp_duty > 0:
            rows.append({'label': 'Droit de timbre', 'base': Decimal('0'), 'amount': order.stamp_duty})

        groups = OrderedDict()
        for item in order.line_items.all():
            rate = item.tax_rate or Decimal('0')
            g = groups.setdefault(rate, {'base': Decimal('0'), 'amount': Decimal('0')})
            g['base'] += item.line_total or Decimal('0')
            g['amount'] += item.tax_amount or Decimal('0')

        for rate, g in sorted(groups.items()):
            rows.append({
                'label': f'{rate * 100:.1f}',
                'base': g['base'],
                'amount': g['amount'],
            })
        return rows

    @staticmethod
    def generate_pdf(order, pdf_override=None):
        """Generate the PDF (devis) for a sales order. Returns (bytes, filename)."""
        context = {
            'order': order,
            'company': order.company,
            'company_logo': company_logo_data_uri(order.company),
            'pdf': sanitize_pdf_settings(pdf_override) if pdf_override is not None else get_pdf_settings(order.company),
            'tax_rows': SalesOrderService._build_tax_rows(order),
            'amount_in_words': amount_to_french_words(order.total_amount),
        }

        pdf_content = PDFGenerator.generate('billing/sales_order_pdf.html', context)

        client_name = order.contact.name if order.contact else 'Client'
        safe_client = re.sub(r'[^\w\-]+', '_', client_name).strip('_') or 'Client'
        number = order.order_number.replace('/', '-') if order.order_number else ''
        # order_date est un DateTimeField (UTC) -> localiser avant de formater le jour.
        date_str = timezone.localtime(order.order_date).strftime('%Y-%m-%d') if order.order_date else ''
        parts = [p for p in (safe_client, date_str, number) if p]
        filename = f"Devis_{'_'.join(parts)}.pdf"

        return pdf_content, filename

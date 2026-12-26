from decimal import Decimal

from apps.core.utils.pdf import PDFGenerator


def _party_from_company(company):
    return {
        'name': company.legal_name or company.name,
        'address': f"{company.street or ''} {company.city or ''}".strip(),
        'tax_id': company.tax_id or '',
    }


def _party_from_contact(contact):
    fiscal = getattr(contact, 'fiscal_data', None)
    tax_id = ''
    if fiscal and fiscal.unique_identifier:
        tax_id = fiscal.vat_number or fiscal.fiscal_registration or fiscal.unique_identifier
    return {
        'name': contact.company_name or contact.name,
        'address': f"{contact.street or ''} {contact.city or ''}".strip(),
        'tax_id': tax_id,
    }


class FiscalService:
    """Service for handling fiscal business logic"""

    @staticmethod
    def _build_certificate(payer, beneficiary, *, company, amount, rate,
                           withholding, invoice_number, payment_date, number):
        """Render the withholding-tax certificate PDF (shared by both flows)."""
        amount = Decimal(str(amount or 0))
        withholding = Decimal(str(withholding or 0))
        context = {
            'payer': payer,
            'beneficiary': beneficiary,
            'city': company.city or '',
            'invoice_number': invoice_number,
            'payment_date': payment_date,
            'gross_amount': amount.quantize(Decimal('0.001')),
            'rate': Decimal(str(rate or 0)).quantize(Decimal('0.01')),
            'withholding_amount': withholding.quantize(Decimal('0.001')),
            'net_amount': (amount - withholding).quantize(Decimal('0.001')),
        }
        pdf_content = PDFGenerator.generate('fiscal/certificate_pdf.html', context)
        filename = f"Certificat_RS_{number}.pdf"
        return pdf_content, filename

    @staticmethod
    def generate_certificate_pdf(payment):
        """
        Certificat de retenue pour un encaissement client (RS subie).

        Légalement le certificat est établi par le payeur : ici on le
        pré-remplit pour le client (payeur), la société étant le bénéficiaire,
        afin qu'il le cachète et le signe.
        """
        if not payment.withholding_amount or payment.withholding_amount <= 0:
            raise ValueError("Aucune retenue à la source enregistrée sur ce paiement.")
        return FiscalService._build_certificate(
            payer=_party_from_contact(payment.contact),
            beneficiary=_party_from_company(payment.company),
            company=payment.company,
            amount=payment.amount,
            rate=payment.withholding_rate,
            withholding=payment.withholding_amount,
            invoice_number=payment.invoice.invoice_number if payment.invoice_id else '',
            payment_date=payment.payment_date,
            number=payment.payment_number or payment.pk,
        )

    @staticmethod
    def generate_supplier_certificate_pdf(supplier_payment):
        """
        Certificat de retenue pour un règlement fournisseur (RS opérée).

        La société est le payeur : c'est elle qui doit remettre ce certificat
        au fournisseur et reverser la retenue au Trésor.
        """
        if not supplier_payment.withholding_amount or supplier_payment.withholding_amount <= 0:
            raise ValueError("Aucune retenue à la source enregistrée sur ce règlement.")
        invoice = supplier_payment.purchase_invoice
        return FiscalService._build_certificate(
            payer=_party_from_company(supplier_payment.company),
            beneficiary=_party_from_contact(supplier_payment.supplier),
            company=supplier_payment.company,
            amount=supplier_payment.amount,
            rate=supplier_payment.withholding_rate,
            withholding=supplier_payment.withholding_amount,
            invoice_number=invoice.invoice_number if invoice else '',
            payment_date=supplier_payment.payment_date,
            number=f"F{supplier_payment.pk}",
        )

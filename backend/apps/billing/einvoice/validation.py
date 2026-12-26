"""
Contrôle d'un XML TEIF avant signature et avant dépôt.

Trois niveaux, du plus strict au plus indicatif :

1. **Schéma** TTN 1.8.8 (``xsd/``) : ce que la plateforme rejette d'office.
2. **Règles** que le schéma TTN exprime en XSD 1.1 (non supporté par libxml) :
   le format du matricule fiscal du fournisseur.
3. **Cohérence des montants** (avertissements) : TTC = HT + taxes, taxe = base
   × taux, HT = somme des lignes. Le guide TTN ne l'impose pas en toutes
   lettres, mais un écart signale presque toujours un défaut du générateur.

``summarize`` relit le XML pour produire le résumé montré à l'utilisateur
avant signature (WYSIWYS) : ce résumé est tiré *du document qui sera signé*,
pas de la base, et ``compare_with_invoice`` prouve qu'il concorde avec la
facture — donc avec le PDF, qui est rendu depuis la même facture.
"""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from lxml import etree

XSD_DIR = Path(__file__).resolve().parent / 'xsd'
DS_NS = 'http://www.w3.org/2000/09/xmldsig#'
TOLERANCE = Decimal('0.001')


@dataclass
class Report:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors

    def as_dict(self):
        return {'ok': self.ok, 'errors': self.errors, 'warnings': self.warnings}


@lru_cache(maxsize=2)
def _schema(signed):
    name = 'teif-1.8.8-withSig.xsd' if signed else 'teif-1.8.8-withoutSig.xsd'
    return etree.XMLSchema(etree.parse(str(XSD_DIR / name)))


def _parse(xml):
    if isinstance(xml, str):
        xml = xml.encode('utf-8')
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    return etree.fromstring(xml, parser)


def _dec(text):
    try:
        return Decimal((text or '').strip().replace(',', '.'))
    except (InvalidOperation, AttributeError):
        return None


def validate_schema(xml, signed=None):
    root = _parse(xml)
    if signed is None:
        signed = root.find(f'{{{DS_NS}}}Signature') is not None
    schema = _schema(bool(signed))
    if schema.validate(root):
        return []
    return [f'ligne {e.line} : {e.message}' for e in schema.error_log]


def _amount(node, code):
    for moa in node.iterfind(f'.//Moa[@amountTypeCode="{code}"]'):
        return _dec(moa.findtext('Amount'))
    return None


def validate_rules(xml):
    from apps.billing.teif import SUPPLIER_MF_RE

    root = _parse(xml)
    report = Report()
    for path in ('InvoiceHeader/MessageSenderIdentifier',
                 'InvoiceBody/PartnerSection/PartnerDetails[@functionCode="I-62"]/Nad/PartnerIdentifier'):
        node = root.find(path)
        if node is not None and node.get('type') == 'I-01' and not SUPPLIER_MF_RE.match(node.text or ''):
            report.errors.append(f'Matricule fiscal du fournisseur invalide : « {node.text} ».')
            break

    body = root.find('InvoiceBody')
    if body is None:
        report.errors.append('InvoiceBody absent.')
        return report

    for details in body.iterfind('InvoiceTax/InvoiceTaxDetails'):
        rate = _dec(details.findtext('Tax/TaxDetails/TaxRate'))
        base, tax = _amount(details, 'I-177'), _amount(details, 'I-178')
        if rate and base is not None and tax is not None:
            expected = (base * rate / 100).quantize(TOLERANCE)
            # Les taxes sont arrondies ligne à ligne : tolérance d'un millime par ligne.
            slack = TOLERANCE * max(1, len(body.findall('LinSection/Lin')))
            if abs(expected - tax) > slack:
                name = details.findtext('Tax/TaxTypeName')
                report.warnings.append(f'{name} {rate} % : {tax} déclaré, {expected} attendu (base {base}).')

    moa = body.find('InvoiceMoa')
    ht, ttc = (_amount(moa, 'I-176'), _amount(moa, 'I-180')) if moa is not None else (None, None)
    if ht is not None and ttc is not None:
        taxes = sum((_amount(d, 'I-178') or Decimal('0'))
                    for d in body.iterfind('InvoiceTax/InvoiceTaxDetails'))
        if abs(ht + taxes - ttc) > TOLERANCE:
            report.warnings.append(f'Total TTC {ttc} ≠ HT {ht} + taxes {taxes}.')
    if ht is not None:
        lines = sum((_amount(lin, 'I-171') or Decimal('0'))
                    for lin in body.iterfind('LinSection/Lin'))
        if abs(lines - ht) > TOLERANCE:
            report.warnings.append(f'Total HT {ht} ≠ somme des lignes {lines}.')
    return report


def validate_teif(xml, signed=None):
    """Schéma + règles. ``report.ok`` faux = TTN rejettera le document."""
    try:
        schema_errors = validate_schema(xml, signed)
    except etree.XMLSyntaxError as exc:
        return Report(errors=[f'XML mal formé : {exc}'])
    report = validate_rules(xml)
    report.errors = schema_errors + report.errors
    return report


def summarize(xml):
    """Résumé lisible du document tel qu'il sera signé."""
    root = _parse(xml)
    body = root.find('InvoiceBody')

    def date(code):
        text = body.findtext(f'Dtm/DateText[@functionCode="{code}"]') or ''
        return f'{text[0:2]}/{text[2:4]}/20{text[4:6]}' if len(text) == 6 else text

    def partner(code):
        nad = body.find(f'PartnerSection/PartnerDetails[@functionCode="{code}"]/Nad')
        if nad is None:
            return {}
        return {'identifier': nad.findtext('PartnerIdentifier'),
                'identifier_type': nad.find('PartnerIdentifier').get('type'),
                'name': nad.findtext('PartnerName')}

    moa = body.find('InvoiceMoa')
    amount_node = moa.find('.//Amount') if moa is not None else None
    taxes = []
    for details in body.iterfind('InvoiceTax/InvoiceTaxDetails'):
        taxes.append({
            'code': details.find('Tax/TaxTypeName').get('code'),
            'name': details.findtext('Tax/TaxTypeName'),
            'rate': details.findtext('Tax/TaxDetails/TaxRate'),
            'base': str(_amount(details, 'I-177')) if _amount(details, 'I-177') is not None else None,
            'amount': str(_amount(details, 'I-178')),
        })
    references = [{'type': ref.get('refID'), 'value': ref.text}
                  for ref in body.iterfind('Bgm/DocumentReferences/DocumentReference/Reference')]
    return {
        'number': body.findtext('Bgm/DocumentIdentifier'),
        'document_type': body.find('Bgm/DocumentType').get('code'),
        'document_label': body.findtext('Bgm/DocumentType'),
        'references': references,
        'issue_date': date('I-31'),
        'due_date': date('I-32'),
        'supplier': partner('I-62'),
        'buyer': partner('I-64'),
        'currency': amount_node.get('currencyIdentifier') if amount_node is not None else None,
        'lines': [{
            'code': lin.findtext('LinImd/ItemCode'),
            'description': lin.findtext('LinImd/ItemDescription'),
            'quantity': lin.findtext('LinQty/Quantity'),
            'unit_price': str(_amount(lin, 'I-183')),
            'discount_percent': lin.findtext('LinAlc/Pcd/Percentage') or '0',
            'tax_rate': lin.findtext('LinTax/TaxDetails/TaxRate'),
            'total_ht': str(_amount(lin, 'I-171')),
        } for lin in body.iterfind('LinSection/Lin')],
        'taxes': taxes,
        'total_ht': str(_amount(moa, 'I-176')),
        'total_taxes': str(_amount(moa, 'I-181')),
        'total_ttc': str(_amount(moa, 'I-180')),
        'total_ttc_words': moa.findtext('.//Moa[@amountTypeCode="I-180"]/AmountDescription'),
    }


def compare_with_invoice(summary, invoice):
    """Écarts entre le résumé du XML et la facture (donc son PDF). Vide = conforme."""
    from apps.billing.teif import _amt

    diffs = []

    def same(label, xml_value, db_value):
        if str(xml_value) != str(db_value):
            diffs.append(f'{label} : XML « {xml_value} », facture « {db_value} »')

    same('Numéro', summary['number'], invoice.invoice_number)
    same('Date', summary['issue_date'], invoice.invoice_date.strftime('%d/%m/%Y'))
    same('Total HT', summary['total_ht'], _amt(invoice.subtotal_ht))
    same('Total TTC', summary['total_ttc'], _amt(invoice.total_amount))
    items = list(invoice.line_items.order_by('sequence', 'id'))
    same('Nombre de lignes', len(summary['lines']), len(items))
    for idx, (line, item) in enumerate(zip(summary['lines'], items), 1):
        same(f'Ligne {idx} — quantité', line['quantity'], _amt(item.quantity))
        same(f'Ligne {idx} — prix unitaire', line['unit_price'], _amt(item.unit_price))
        same(f'Ligne {idx} — total HT', line['total_ht'], _amt(item.line_total))
    return diffs

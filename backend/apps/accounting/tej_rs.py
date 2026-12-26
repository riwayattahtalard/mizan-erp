# backend/apps/accounting/tej_rs.py
"""
Export TEJ — fichier XML mensuel des certificats de retenue à la source.

Conforme au « Cahier des charges technique relatif au dépôt de fichier des
certificats de retenues à la source » (tej.finances.gov.tn, juin 2024,
schéma TEJDeclarationRS v1.0). Obligatoire pour toutes les entreprises depuis
le 1er janvier 2026 ; échéance : fin du mois suivant le paiement ; sanction :
30 % du montant retenu (min. 50 DT).

Périmètre : les retenues que la société OPÈRE en réglant ses fournisseurs
(``SupplierPayment.withholding_amount``, compte 4362) — un certificat par
règlement. Les retenues subies sur les ventes (4364) sont déclarées par les
clients, pas ici.

Les noms de balises suivent l'exemple officiel du cahier des charges
(``NometprenonOuRaisonsociale``, ``InfosContact``…) — ne pas « corriger ».
"""
import re
from decimal import Decimal
from xml.etree import ElementTree as ET

# Nature d'opération par défaut : acquisitions de marchandises/services ≥ 1000 DT
# TTC auprès de personnes soumises à l'IS au taux de 15 % (cas général depuis
# la loi de finances 2021). Ajustable par appel si besoin.
DEFAULT_OPERATION_CODE = 'RS7_000002'

_EMAIL_RE = re.compile(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$')


class TejValidationError(Exception):
    """Données manquantes/invalides pour produire un fichier TEJ valide."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__(' ; '.join(errors))


def _short_matricule(raw):
    """Matricule au format TEJ ``\\d{7}[A-Z]`` (7 chiffres + clé), depuis les
    saisies usuelles : « 1234567/A/M/000 », « 1234567AAM000 », « 934567B »…
    Retourne None si inextractible."""
    if not raw:
        return None
    compact = re.sub(r'[^0-9A-Za-z]', '', str(raw)).upper()
    m = re.match(r'^(\d{1,7})([A-Z])', compact)
    if not m:
        return None
    return m.group(1).zfill(7) + m.group(2)


def _millimes(amount):
    """Décimal TND -> millimes entiers (le TEJ exige des entiers en millimes)."""
    return int((Decimal(str(amount or 0)) * 1000).quantize(Decimal('1')))


def _supplier_fiscal(contact):
    """Matricule TEJ du fournisseur depuis sa fiche fiscale (FiscalData)."""
    fd = getattr(contact, 'fiscal_data', None)
    for candidate in ((fd.fiscal_registration, fd.vat_number, fd.unique_identifier)
                      if fd else ()):
        mat = _short_matricule(candidate)
        if mat:
            return mat
    return None


def collect_certificates(company, year, month):
    """Règlements fournisseurs avec RS du mois. Retourne (payments, erreurs)."""
    from apps.purchasing.models import SupplierPayment

    payments = list(
        SupplierPayment.objects.filter(
            company=company, withholding_amount__gt=0,
            payment_date__year=year, payment_date__month=month,
        ).select_related('supplier__fiscal_data', 'purchase_invoice').order_by('payment_date', 'id')
    )
    errors = []
    for p in payments:
        s = p.supplier
        who = f'{s.name} (règlement du {p.payment_date:%d/%m/%Y})'
        if not _supplier_fiscal(s):
            errors.append(f'{who} : matricule fiscal manquant ou invalide '
                          f'(7 chiffres + clé requis, fiche contact → Données fiscales).')
        if not _EMAIL_RE.match((s.email or '').strip()):
            errors.append(f'{who} : email manquant ou invalide (obligatoire pour TEJ).')
        if not (s.phone or s.mobile or '').strip():
            errors.append(f'{who} : numéro de téléphone manquant (obligatoire pour TEJ).')
    return payments, errors


def build_tej_rs_xml(company, year, month, acte=0, operation_code=DEFAULT_OPERATION_CODE):
    """
    Construit le fichier TEJ du mois. Retourne (filename, xml_bytes).
    Lève TejValidationError avec la liste complète des problèmes à corriger.
    """
    declarant_mat = _short_matricule(company.tax_id)
    errors = [] if declarant_mat else [
        f"Matricule fiscal de la société invalide pour TEJ : « {company.tax_id} » "
        f"(attendu : 7 chiffres + clé, ex. 1234567X)."]

    payments, payment_errors = collect_certificates(company, year, month)
    errors += payment_errors
    if not payments and not errors:
        errors.append(f"Aucun règlement fournisseur avec retenue à la source en {month:02d}/{year}.")
    if errors:
        raise TejValidationError(errors)

    root = ET.Element('DeclarationsRS', VersionSchema='1.0')

    declarant = ET.SubElement(root, 'Declarant')
    ET.SubElement(declarant, 'TypeIdentifiant').text = '1'
    ET.SubElement(declarant, 'Identifiant').text = declarant_mat
    ET.SubElement(declarant, 'CategorieContribuable').text = 'PM'

    ref = ET.SubElement(root, 'ReferenceDeclaration')
    ET.SubElement(ref, 'ActeDepot').text = str(acte)
    ET.SubElement(ref, 'AnneeDepot').text = f'{year:04d}'
    ET.SubElement(ref, 'MoisDepot').text = f'{month:02d}'

    ajouter = ET.SubElement(root, 'AjouterCertificats')
    for p in payments:
        supplier = p.supplier
        invoice = p.purchase_invoice

        # Ventilation HT/TVA du règlement au prorata de la facture d'achat
        # (le certificat porte sur le paiement, pas sur la facture entière).
        ttc = Decimal(str(p.amount or 0))
        if invoice and invoice.total_amount and invoice.subtotal_ht:
            ratio_ht = Decimal(str(invoice.subtotal_ht)) / Decimal(str(invoice.total_amount))
            ht = (ttc * ratio_ht).quantize(Decimal('0.001'))
        else:
            ht = ttc
        tva = ttc - ht
        rs = Decimal(str(p.withholding_amount or 0))

        cert = ET.SubElement(ajouter, 'Certificat')
        benef = ET.SubElement(cert, 'Beneficiaire')
        taxpayer = ET.SubElement(benef, 'IdTaxpayer')
        mf = ET.SubElement(taxpayer, 'MatriculeFiscal')
        ET.SubElement(mf, 'TypeIdentifiant').text = '1'
        ET.SubElement(mf, 'Identifiant').text = _supplier_fiscal(supplier)
        ET.SubElement(mf, 'CategorieContribuable').text = 'PM' if supplier.is_company else 'PP'
        ET.SubElement(benef, 'Resident').text = '1'
        ET.SubElement(benef, 'NometprenonOuRaisonsociale').text = supplier.name
        address = ', '.join(x for x in (supplier.street, supplier.city) if x) or 'Tunisie'
        ET.SubElement(benef, 'Adresse').text = address
        if supplier.industry:
            ET.SubElement(benef, 'Activite').text = supplier.industry
        contact_info = ET.SubElement(benef, 'InfosContact')
        ET.SubElement(contact_info, 'AdresseMail').text = supplier.email.strip()
        ET.SubElement(contact_info, 'NumTel').text = (supplier.phone or supplier.mobile).strip()

        ET.SubElement(cert, 'DatePayement').text = p.payment_date.strftime('%d/%m/%Y')
        ET.SubElement(cert, 'Ref_certif_chez_declarant').text = p.reference or f'RGL-{p.id}'

        ops = ET.SubElement(cert, 'ListeOperations')
        op = ET.SubElement(ops, 'Operation', IdTypeOperation=operation_code)
        facture_year = invoice.invoice_date.year if invoice else p.payment_date.year
        ET.SubElement(op, 'AnneeFacturation').text = f'{facture_year:04d}'
        ET.SubElement(op, 'CNPC').text = '0'       # pas de convention de non double imposition
        ET.SubElement(op, 'P_Charge').text = '0'   # RS non prise en charge par le déclarant
        ET.SubElement(op, 'MontantHT').text = str(_millimes(ht))
        ET.SubElement(op, 'TauxRS').text = f'{Decimal(str(p.withholding_rate or 0)):.2f}'
        if tva > 0:
            ET.SubElement(op, 'MontantTVA').text = str(_millimes(tva))
        ET.SubElement(op, 'MontantTTC').text = str(_millimes(ttc))
        ET.SubElement(op, 'MontantRS').text = str(_millimes(rs))
        ET.SubElement(op, 'MontantNetServi').text = str(_millimes(ttc - rs))

        total = ET.SubElement(cert, 'TotalPayement')
        ET.SubElement(total, 'TotalMontantHT').text = str(_millimes(ht))
        if tva > 0:
            ET.SubElement(total, 'TotalMontantTVA').text = str(_millimes(tva))
        ET.SubElement(total, 'TotalMontantTTC').text = str(_millimes(ttc))
        ET.SubElement(total, 'TotalMontantRS').text = str(_millimes(rs))
        ET.SubElement(total, 'TotalMontantNetServi').text = str(_millimes(ttc - rs))

    ET.indent(root)
    xml_bytes = ET.tostring(root, encoding='UTF-8', xml_declaration=True)
    filename = f'{declarant_mat}-{year:04d}-{month:02d}-{acte}.xml'
    return filename, xml_bytes

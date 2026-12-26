# backend/apps/billing/teif.py
"""
Générateur TEIF 1.8.8 — XML de la facture électronique tunisienne (El Fatoora).

Sources, par ordre d'autorité :

1. le schéma TTN 1.8.8 (``einvoice/xsd/``) : noms, ordre et longueur des
   éléments. Chaque facture produite ici est validée contre lui dans les tests ;
2. l'Annexe A du *Guide d'Implémentation du message TEIF V2.0* (TTN, 2021) pour
   les référentiels de codes, recopiés dans ``CODES`` ;
3. l'exemple signé publié par TTN pour tout ce que ni l'un ni l'autre ne
   tranche (quels montants porter dans ``InvoiceMoa``, timbre à taux 0…).

La facture produite n'est pas signée : ``einvoice.xades`` ajoute la signature
``SigFrs`` après ``InvoiceBody``, et TTN insère ensuite ``RefTtnVal`` avant sa
propre contre-signature. Le XML est déterministe (aucun horodatage) : deux
générations d'une même facture donnent les mêmes octets, ce qui permet de
lier l'aperçu montré à l'utilisateur au document effectivement signé.
"""
import re
from decimal import Decimal, ROUND_HALF_UP

from lxml import etree

CODES = {
    'version': '1.8.8',
    'controlling_agency': 'TTN',
    # I-0 — type d'identifiant du partenaire
    'id_mf': 'I-01',              # matricule fiscal tunisien
    'id_cin': 'I-02',             # carte d'identité nationale
    'id_residence': 'I-03',       # carte de séjour
    'id_foreign_mf': 'I-04',      # matricule fiscal non tunisien
    # I-1 — type de document
    'doc_invoice': 'I-11',
    'doc_credit_note': 'I-12',
    # I-3 — fonction de la date
    'date_issue': 'I-31',
    'date_due': 'I-32',
    # I-4 — sujet du texte libre
    'ftx_price_conditions': 'I-43',
    'ftx_observation': 'I-48',
    # I-6 — fonction du partenaire
    'partner_supplier': 'I-62',
    'partner_buyer': 'I-64',
    # I-8 — qualifiant de référence
    'ref_trade_register': 'I-815',
    'ref_ttn_reference': 'I-88',
    'ref_referenced_invoice': 'I-89',
    # I-11 — conditions de paiement, I-14 — institution financière
    'pay_fixed_date': 'I-112',
    'pay_bank_transfer': 'I-114',
    'fii_bank': 'I-142',
    # I-15 — type de remise
    'allowance_reduction': 'I-151',
    # I-16 — type de taxe
    'tax_fodec': 'I-162',
    'tax_stamp': 'I-1601',
    'tax_vat': 'I-1602',
    # I-17 — type de montant
    'moa_line_total_ht': 'I-171',   # montant total HT de l'article
    'moa_invoice_ht': 'I-176',      # montant total HT facture
    'moa_tax_base': 'I-177',        # montant base taxe
    'moa_tax': 'I-178',             # montant taxe
    'moa_invoice_ttc': 'I-180',     # montant total TTC facture
    'moa_total_tax': 'I-181',       # montant total taxe
    'moa_total_tax_base': 'I-182',  # montant total base taxe
    'moa_unit_price': 'I-183',      # montant HT article unitaire
    'date_format': 'ddMMyy',
    'default_currency': 'TND',
}

# Assertion XSD 1.1 du schéma TTN sur l'identifiant du fournisseur (I-62) :
# clé de contrôle sans I/O/U, code TVA, catégorie, établissement principal.
SUPPLIER_MF_RE = re.compile(r'^[0-9]{7}[ABCDEFGHJKLMNPQRSTVWXYZ][ABDNP][CMNP]000$')
# PatternOf_TNMF du schéma : plus large, accepte l'établissement secondaire.
MATRICULE_RE = re.compile(r'^[0-9]{7}[ABCDEFGHJKLMNPQRSTVWXYZ][ABDNP][CMNPE][0-9]{3}$')
CIN_RE = re.compile(r'^[0-9]{8}$')
RESIDENCE_RE = re.compile(r'^[0-9]{9}$')

MILLIME = Decimal('0.001')


class TeifError(ValueError):
    """Facture non convertible en TEIF (donnée obligatoire manquante/invalide)."""


def _clean_matricule(value):
    """Normalise un matricule fiscal au format TEIF (13 caractères).

    Les matricules sont souvent saisis avec séparateurs (1234567/A/M/000) ou
    sans le zéro initial (935714BAM000) : on retire les séparateurs et on
    complète la partie numérique à 7 chiffres.
    """
    v = re.sub(r'[^0-9A-Za-z]', '', str(value or '')).upper()
    m = re.match(r'^([0-9]{1,7})([A-Z]{3}[0-9]{3})$', v)
    if m:
        v = m.group(1).zfill(7) + m.group(2)
    return v


def _amt(value):
    """Montant TEIF : 3 décimales, point décimal."""
    return str(Decimal(value or 0).quantize(MILLIME, rounding=ROUND_HALF_UP))


def _rate(fraction):
    """Taux stocké en fraction (0.19) -> pourcentage TEIF ('19', '12.5').

    ``TaxRate`` est limité à 5 caractères par le schéma.
    """
    pct = (Decimal(fraction or 0) * 100).quantize(Decimal('0.01'))
    text = format(pct.normalize(), 'f')
    return text if len(text) <= 5 else str(pct.quantize(Decimal('0.1')))


def _pct(value):
    text = format(Decimal(value or 0).quantize(Decimal('0.01')).normalize(), 'f')
    return text[:5]


def _ddmmyy(d):
    return d.strftime('%d%m%y')


def _sub(parent, tag, text=None, **attrs):
    el = etree.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})
    if text is not None:
        el.text = str(text)
    return el


def _cut(value, size):
    return (value or '').strip()[:size]


def currency_code(invoice):
    code = getattr(invoice.currency, 'code', None) if invoice.currency_id else None
    return (code or CODES['default_currency']).upper()


def effective_stamp(invoice):
    """Timbre réellement porté au total (0 sur une facture à montant nul)."""
    stamp = (Decimal(invoice.total_amount or 0) - Decimal(invoice.subtotal_ht or 0)
             - Decimal(invoice.total_tax or 0) - Decimal(invoice.fodec_amount or 0))
    stamp = stamp.quantize(MILLIME, rounding=ROUND_HALF_UP)
    return stamp if stamp > 0 else Decimal('0')


def supplier_identifier(company):
    return _clean_matricule(company.tax_id)


def buyer_identifier(contact):
    """Identifiant du client et son type TEIF (I-01 … I-04).

    Priorité au matricule fiscal ; à défaut, CIN (8 chiffres) ou carte de
    séjour (9 chiffres) — cas du particulier. Un client étranger garde son
    identifiant tel quel (I-04).
    """
    try:
        fiscal = contact.fiscal_data
    except Exception:
        fiscal = None

    candidates = []
    if fiscal is not None:
        candidates += [fiscal.fiscal_registration, fiscal.vat_number]
        parts = [fiscal.unique_identifier, fiscal.control_key, fiscal.tva_code,
                 fiscal.category_code, fiscal.establishment_number]
        if all(parts):
            candidates.append(''.join(parts))
        candidates.append(fiscal.unique_identifier)

    for raw in candidates:
        value = _clean_matricule(raw)
        if MATRICULE_RE.match(value):
            return value, CODES['id_mf']
    for raw in candidates:
        digits = re.sub(r'\D', '', str(raw or ''))
        if CIN_RE.match(digits):
            return digits, CODES['id_cin']
        if RESIDENCE_RE.match(digits):
            return digits, CODES['id_residence']

    country = getattr(getattr(contact, 'country', None), 'code', '') or 'TN'
    if country.upper() != 'TN':
        for raw in candidates:
            value = _clean_matricule(raw)
            if value:
                return value[:35], CODES['id_foreign_mf']
    return '', ''


def _country_code(obj):
    code = getattr(getattr(obj, 'country', None), 'code', '') or 'TN'
    return code.upper()[:2]


def _address(nad, obj):
    street = ' '.join(p for p in (getattr(obj, 'street', ''), getattr(obj, 'street2', '')) if p)
    city = getattr(obj, 'city', '')
    postcode = getattr(obj, 'zip_code', '')
    adr = _sub(nad, 'PartnerAdresses', lang='fr')
    _sub(adr, 'AdressDescription', _cut(street, 500))
    if street:
        _sub(adr, 'Street', _cut(street, 35))
    if city:
        _sub(adr, 'CityName', _cut(city, 35))
    if postcode:
        _sub(adr, 'PostalCode', _cut(postcode, 17))
    _sub(adr, 'Country', _country_code(obj), codeList='ISO_3166-1')


def _moa(parent, code, amount, currency, description=None):
    moa = _sub(parent, 'Moa', amountTypeCode=code, currencyCodeList='ISO_4217')
    _sub(moa, 'Amount', _amt(amount), currencyIdentifier=currency)
    if description:
        _sub(moa, 'AmountDescription', _cut(description, 500), lang='fr')
    return moa


def _tax_detail(invoice_tax, code, label, rate_text, amounts, currency):
    detail = _sub(invoice_tax, 'InvoiceTaxDetails')
    tax = _sub(detail, 'Tax')
    _sub(tax, 'TaxTypeName', label, code=code)
    _sub(_sub(tax, 'TaxDetails'), 'TaxRate', rate_text)
    for amount_code, amount in amounts:
        _moa(_sub(detail, 'AmountDetails'), amount_code, amount, currency)


def check_invoice(invoice, validate_ids=True):
    """Contrôles préalables communs à la génération et à l'aperçu."""
    if not invoice.invoice_number:
        raise TeifError('La facture doit être validée (numéro légal) avant conversion TEIF.')
    if invoice.status == 'draft':
        raise TeifError('Une facture brouillon ne peut pas être transmise à TTN.')
    if not invoice.line_items.exists():
        raise TeifError('La facture ne contient aucune ligne.')
    if len(invoice.invoice_number) > 70:
        raise TeifError('Numéro de facture trop long pour TEIF (70 caractères maximum).')
    if invoice.document_type == 'credit_note' and not invoice.reversed_invoice_id:
        raise TeifError("Un avoir doit référencer la facture d'origine pour être transmis à TTN.")

    supplier_mf = supplier_identifier(invoice.company)
    buyer_id, buyer_type = buyer_identifier(invoice.contact)
    if validate_ids:
        if not SUPPLIER_MF_RE.match(supplier_mf):
            raise TeifError(
                f"Matricule fiscal de la société invalide pour TEIF 1.8.8 : « {invoice.company.tax_id} ». "
                "Format attendu : 7 chiffres, clé de contrôle, code TVA, catégorie, 000 "
                "(ex. 1234567AAM000). Corrigez-le dans Mes sociétés.")
        if not buyer_id:
            raise TeifError(
                f"Identifiant fiscal du client « {invoice.contact.name} » manquant ou invalide : "
                "renseignez son matricule fiscal (ou sa CIN pour un particulier) dans ses données fiscales.")
    return supplier_mf, buyer_id or '0000000AAM000', buyer_type or CODES['id_mf']


def build_teif_tree(invoice, validate_ids=True):
    """Construit l'arbre TEIF (non signé) d'une facture validée."""
    supplier_mf, buyer_id, buyer_type = check_invoice(invoice, validate_ids)
    company = invoice.company
    contact = invoice.contact
    currency = currency_code(invoice)
    items = list(invoice.line_items.select_related('article').order_by('sequence', 'id'))

    root = etree.Element('TEIF', {
        'controlingAgency': CODES['controlling_agency'],
        'version': CODES['version'],
    })

    header = _sub(root, 'InvoiceHeader')
    _sub(header, 'MessageSenderIdentifier', supplier_mf, type=CODES['id_mf'])
    _sub(header, 'MessageRecieverIdentifier', buyer_id, type=buyer_type)

    body = _sub(root, 'InvoiceBody')

    # --- Bgm : identité du document (+ facture d'origine pour un avoir)
    bgm = _sub(body, 'Bgm')
    _sub(bgm, 'DocumentIdentifier', invoice.invoice_number)
    if invoice.document_type == 'credit_note':
        _sub(bgm, 'DocumentType', "Facture d'avoir", code=CODES['doc_credit_note'])
        original = invoice.reversed_invoice
        refs = _sub(bgm, 'DocumentReferences')
        ref = _sub(refs, 'DocumentReference')
        _sub(ref, 'Reference', original.invoice_number or '', refID=CODES['ref_referenced_invoice'])
        dtm = _sub(ref, 'ReferenceDate')
        _sub(dtm, 'DateText', _ddmmyy(original.invoice_date),
             format=CODES['date_format'], functionCode=CODES['date_issue'])
        if original.ttn_reference:
            ttn_ref = _sub(refs, 'DocumentReference')
            _sub(ttn_ref, 'Reference', _cut(original.ttn_reference, 200), refID=CODES['ref_ttn_reference'])
    else:
        _sub(bgm, 'DocumentType', 'Facture', code=CODES['doc_invoice'])

    # --- Dtm : dates
    dtm = _sub(body, 'Dtm')
    _sub(dtm, 'DateText', _ddmmyy(invoice.invoice_date),
         format=CODES['date_format'], functionCode=CODES['date_issue'])
    if invoice.due_date:
        _sub(dtm, 'DateText', _ddmmyy(invoice.due_date),
             format=CODES['date_format'], functionCode=CODES['date_due'])

    # --- Partenaires
    partners = _sub(body, 'PartnerSection')

    supplier = _sub(partners, 'PartnerDetails', functionCode=CODES['partner_supplier'])
    nad = _sub(supplier, 'Nad')
    _sub(nad, 'PartnerIdentifier', supplier_mf, type=CODES['id_mf'])
    _sub(nad, 'PartnerName', _cut(company.legal_name or company.name, 200), nameType='Qualification')
    _address(nad, company)
    if company.registration_number:
        rff = _sub(supplier, 'RffSection')
        _sub(rff, 'Reference', _cut(company.registration_number, 200), refID=CODES['ref_trade_register'])

    buyer = _sub(partners, 'PartnerDetails', functionCode=CODES['partner_buyer'])
    nad = _sub(buyer, 'Nad')
    _sub(nad, 'PartnerIdentifier', buyer_id, type=buyer_type)
    is_person = buyer_type in (CODES['id_cin'], CODES['id_residence']) or not contact.is_company
    _sub(nad, 'PartnerName', _cut(contact.company_name or contact.name, 200),
         nameType='Physical' if is_person and buyer_type != CODES['id_mf'] else 'Qualification')
    _address(nad, contact)

    # --- Conditions de paiement : échéance, et RIB si la société en a un
    pyt = _sub(body, 'PytSection')
    details = _sub(pyt, 'PytSectionDetails')
    terms = _sub(details, 'Pyt')
    _sub(terms, 'PaymentTearmsTypeCode', CODES['pay_fixed_date'])
    _sub(terms, 'PaymentTearmsDescription',
         f"Paiement au plus tard le {invoice.due_date.strftime('%d/%m/%Y')}")
    rib = re.sub(r'\D', '', company.bank_rib or '')
    if rib:
        details = _sub(pyt, 'PytSectionDetails')
        terms = _sub(details, 'Pyt')
        _sub(terms, 'PaymentTearmsTypeCode', CODES['pay_bank_transfer'])
        _sub(terms, 'PaymentTearmsDescription', _cut(f'Virement bancaire au RIB {rib}', 500))
        fii = _sub(details, 'PytFii', functionCode=CODES['fii_bank'])
        holder = _sub(fii, 'AccountHolder')
        _sub(holder, 'AccountNumber', rib[:20])
        _sub(holder, 'OwnerIdentifier', _cut(company.legal_name or company.name, 70))
        inst = _sub(fii, 'InstitutionIdentification', nameCode=rib[:2])
        if company.bank_agency:
            _sub(inst, 'BranchIdentifier', _cut(company.bank_agency, 17))
        if company.bank_name:
            _sub(inst, 'InstitutionName', _cut(company.bank_name, 70))

    # --- Textes libres : cours de change (devise) et observations
    free_texts = []
    if currency != CODES['default_currency']:
        free_texts.append((CODES['ftx_price_conditions'],
                           f'Facture libellée en {currency}. Cours appliqué : '
                           f'1 {currency} = {Decimal(invoice.exchange_rate or 1):.6f} TND'))
    if (invoice.notes or '').strip():
        free_texts.append((CODES['ftx_observation'], _cut(invoice.notes, 500)))
    if free_texts:
        ftx = _sub(body, 'Ftx')
        for subject, text in free_texts:
            _sub(_sub(ftx, 'FreeTextDetail', subjectCode=subject), 'FreeTexts', text)

    # --- Lignes
    lin_section = _sub(body, 'LinSection')
    for idx, item in enumerate(items, 1):
        lin = _sub(lin_section, 'Lin')
        _sub(lin, 'ItemIdentifier', idx)
        imd = _sub(lin, 'LinImd', lang='fr')
        code = getattr(item.article, 'code', '') if item.article_id else ''
        _sub(imd, 'ItemCode', _cut(code, 35) or f'L{idx}')
        _sub(imd, 'ItemDescription', _cut(item.description, 500) or 'Article')
        _sub(_sub(lin, 'LinQty'), 'Quantity', _amt(item.quantity), measurementUnit='UNIT')
        tax = _sub(lin, 'LinTax')
        _sub(tax, 'TaxTypeName', 'TVA', code=CODES['tax_vat'])
        _sub(_sub(tax, 'TaxDetails'), 'TaxRate', _rate(item.tax_rate))
        if Decimal(item.discount_percent or 0) > 0:
            alc = _sub(lin, 'LinAlc')
            allowance = _sub(alc, 'Alc', allowanceCode=CODES['allowance_reduction'])
            _sub(allowance, 'AllowanceIdentifier', f'REM{_pct(item.discount_percent)}')
            _sub(allowance, 'SpecialServices', 'Remise', lang='fr')
            pcd = _sub(alc, 'Pcd')
            _sub(pcd, 'Percentage', _pct(item.discount_percent))
            _sub(pcd, 'PercentageBasis', '100')
        moa = _sub(lin, 'LinMoa')
        _moa(_sub(moa, 'MoaDetails'), CODES['moa_unit_price'], item.unit_price, currency)
        _moa(_sub(moa, 'MoaDetails'), CODES['moa_line_total_ht'], item.line_total, currency)

    # --- Montants de la facture
    from apps.core.money import amount_to_french_words

    stamp = effective_stamp(invoice)
    total_ht = Decimal(invoice.subtotal_ht or 0)
    fodec = Decimal(invoice.fodec_amount or 0)
    vat = Decimal(invoice.total_tax or 0)
    invoice_moa = _sub(body, 'InvoiceMoa')
    words = amount_to_french_words(invoice.total_amount) if currency == 'TND' else None
    for code, amount, description in (
        (CODES['moa_invoice_ht'], total_ht, None),
        (CODES['moa_total_tax_base'], total_ht + fodec, None),
        (CODES['moa_total_tax'], vat + fodec, None),
        (CODES['moa_invoice_ttc'], invoice.total_amount, words),
    ):
        _moa(_sub(invoice_moa, 'AmountDetails'), code, amount, currency, description)

    # --- Récapitulatif des taxes : TVA par taux, FODEC, droit de timbre
    invoice_tax = _sub(body, 'InvoiceTax')
    by_rate = {}
    fodec_base = Decimal('0')
    for item in items:
        acc = by_rate.setdefault(Decimal(item.tax_rate or 0), {'base': Decimal('0'), 'tax': Decimal('0')})
        # La TVA tunisienne se calcule sur le HT majoré du FODEC.
        acc['base'] += Decimal(item.line_total or 0) + Decimal(item.fodec_amount or 0)
        acc['tax'] += Decimal(item.tax_amount or 0)
        if item.apply_fodec:
            fodec_base += Decimal(item.line_total or 0)
    for rate, acc in sorted(by_rate.items()):
        _tax_detail(invoice_tax, CODES['tax_vat'], 'TVA', _rate(rate),
                    [(CODES['moa_tax_base'], acc['base']), (CODES['moa_tax'], acc['tax'])], currency)
    if fodec > 0:
        fodec_rate = next((i.fodec_rate for i in items if i.apply_fodec), Decimal('0.01'))
        _tax_detail(invoice_tax, CODES['tax_fodec'], 'FODEC', _rate(fodec_rate),
                    [(CODES['moa_tax_base'], fodec_base), (CODES['moa_tax'], fodec)], currency)
    if stamp > 0:
        _tax_detail(invoice_tax, CODES['tax_stamp'], 'Droit de timbre', '0',
                    [(CODES['moa_tax'], stamp)], currency)

    return root


def serialize(root):
    etree.indent(root, space='  ')
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8')


def generate_teif_bytes(invoice, validate_ids=True):
    return serialize(build_teif_tree(invoice, validate_ids=validate_ids))


def generate_teif_xml(invoice, validate_ids=True):
    """XML TEIF (non signé), en chaîne. Lève TeifError si une donnée manque."""
    return generate_teif_bytes(invoice, validate_ids).decode('utf-8')


def teif_filename(invoice, suffix=''):
    # Pas de « / » : TTN nomme le fichier déposé d'après DocumentIdentifier.
    safe = re.sub(r'[^\w\-]+', '_', invoice.invoice_number or f'draft_{invoice.pk}')
    return f'TEIF_{safe}{suffix}.xml'

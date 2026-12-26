"""
Extraction de factures fournisseurs (OCR self-hosted, 100 % local).

Deux étages :
  1. **Texte natif** — la plupart des factures reçues sont des PDF numériques :
     on lit la couche texte via PyMuPDF (aucune dépendance système).
  2. **OCR Tesseract** — pour les scans/photos (ou PDF sans texte), si le
     binaire ``tesseract`` est installé (paquets tesseract-ocr + -fra).

Puis des heuristiques adaptées aux factures tunisiennes (regex FR : matricule
fiscal, « Total TTC », « Net à payer », TVA, timbre…) produisent une
``PurchaseInvoice`` pré-remplie que l'utilisateur corrige avant d'enregistrer.
"""
import io
import re
import unicodedata
from datetime import date


# --------------------------------------------------------------------------- #
# Étape 1 : obtenir le texte (couche PDF native, sinon OCR)
# --------------------------------------------------------------------------- #

# Sous ce volume de texte par page, on considère le PDF comme scanné (image).
MIN_TEXT_PER_PAGE = 40


def tesseract_available():
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _ocr_image(pil_image):
    import pytesseract
    # fra+eng : factures tunisiennes majoritairement en français.
    try:
        return pytesseract.image_to_string(pil_image, lang='fra+eng')
    except pytesseract.TesseractError:
        return pytesseract.image_to_string(pil_image)  # repli langue par défaut


def extract_text(file_bytes, filename=''):
    """Retourne (texte, méthode) — méthode ∈ 'pdf-text' | 'ocr' | 'none'."""
    name = (filename or '').lower()
    is_pdf = name.endswith('.pdf') or file_bytes[:5] == b'%PDF-'

    if is_pdf:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=file_bytes, filetype='pdf')
        try:
            pages = [page.get_text() for page in doc]
            text = '\n'.join(pages)
            if len(text.strip()) >= MIN_TEXT_PER_PAGE * len(pages or [1]):
                return text, 'pdf-text'
            # PDF scanné -> rendre chaque page en image et OCR (si dispo).
            if tesseract_available():
                from PIL import Image
                chunks = []
                for page in doc:
                    pix = page.get_pixmap(dpi=200)
                    img = Image.open(io.BytesIO(pix.tobytes('png')))
                    chunks.append(_ocr_image(img))
                return '\n'.join(chunks), 'ocr'
            return text, 'pdf-text' if text.strip() else 'none'
        finally:
            doc.close()

    # Image (photo / scan direct).
    if tesseract_available():
        from PIL import Image
        img = Image.open(io.BytesIO(file_bytes))
        return _ocr_image(img), 'ocr'
    return '', 'none'


# --------------------------------------------------------------------------- #
# Étape 2 : heuristiques factures tunisiennes
# --------------------------------------------------------------------------- #

def _fold(s):
    """Minuscules sans accents, pour des comparaisons robustes à l'OCR."""
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()


def _parse_amount(raw):
    """« 1 234,567 », « 1.234,567 », « 1234.567 » -> float (ou None)."""
    s = raw.strip().replace(' ', ' ').replace('\xa0', ' ')
    s = re.sub(r'\s', '', s)
    # Si virgule ET point : le dernier séparateur est le décimal.
    if ',' in s and '.' in s:
        if s.rfind(',') > s.rfind('.'):
            s = s.replace('.', '').replace(',', '.')
        else:
            s = s.replace(',', '')
    elif ',' in s:
        s = s.replace(',', '.')
    try:
        v = float(s)
    except ValueError:
        return None
    return v if 0 < v < 10 ** 10 else None


# Nombre monétaire : 1 234,567 / 1234.567 / 1.234,56 … (pas suivi de « % »).
_NUM = re.compile(r'(\d{1,3}(?:[ \u202f\xa0.]?\d{3})*(?:[.,]\d{1,3})?)(?!\s*%)(?!\d)')


def _line_amounts(line):
    """Montants d'une ligne (les taux « 19% » sont exclus par la regex)."""
    out = []
    for m in _NUM.finditer(line):
        v = _parse_amount(m.group(1))
        if v is not None:
            out.append(v)
    return out


def _find_amount(folded_lines, keywords):
    """
    Montant associé à un mot-clé, en tenant compte des mises en page en
    colonnes : sur la ligne du mot-clé on prend le DERNIER montant (colonne de
    droite) ; s'il n'y en a pas, on regarde la ligne suivante (OCR qui coupe).
    """
    for kw in keywords:
        for i, line in enumerate(folded_lines):
            pos = line.find(kw)
            if pos < 0:
                continue
            amounts = _line_amounts(line[pos + len(kw):])
            if not amounts and i + 1 < len(folded_lines):
                amounts = _line_amounts(folded_lines[i + 1])
            if amounts:
                return amounts[-1]
    return None


def _find_date(text):
    """Dates jj/mm/aaaa (ou jj-mm-aa…) ; privilégie celle proche de « date »."""
    pat = re.compile(r'\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b')
    candidates = []
    for m in pat.finditer(text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        try:
            dt = date(y, mo, d)
        except ValueError:
            continue
        if 2000 <= y <= date.today().year + 1:
            near = _fold(text[max(0, m.start() - 30):m.start()])
            candidates.append((0 if 'date' in near else 1, m.start(), dt))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][2]


# Matricule fiscal tunisien : 7 chiffres + clé lettre, puis catégories
# (ex. « 1234567/A/M/000 », « 1234567 A M 000 », « 1234567AAM000 »).
_MF = re.compile(r'\b(\d{6,8})\s*[/\- ]?\s*([A-Z])\s*[/\- ]?\s*([A-Z])?\s*[/\- ]?\s*([A-Z])?\s*[/\- ]?\s*(\d{3})?\b')


def _find_tax_id(text):
    up = text.upper()
    # Prend d'abord un MF annoncé par son libellé, sinon le premier motif complet.
    labeled = re.search(r'(?:MATRICULE\s+FISCAL|M\.?F\.?|IDENTIFIANT\s+FISCAL)\s*:?\s*([A-Z0-9/\- ]{7,25})', up)
    zones = [labeled.group(1)] if labeled else []
    zones.append(up)
    for zone in zones:
        m = _MF.search(zone)
        if m and m.group(2):
            parts = [m.group(1), m.group(2)]
            if m.group(3):
                parts.append(m.group(3))
            if m.group(4):
                parts.append(m.group(4))
            if m.group(5):
                parts.append(m.group(5))
            return '/'.join(parts)
    return None


def _find_invoice_number(text):
    # « Facture N° FA-2026/0158 », « FACTURE : 2026-158 », « Invoice #158 »…
    pat = re.compile(
        r'(?:facture|fact\.?|invoice)\s*(?:d\'achat\s*)?(?:n[°ºo.]?\s*)?[:#]?\s*'
        r'([A-Z0-9][A-Z0-9/\-_.]{1,24})', re.IGNORECASE)
    for m in pat.finditer(text):
        cand = m.group(1).rstrip('.').strip()
        # Écarte les faux positifs : dates et mots (« DU », « DE »…).
        if re.fullmatch(r'\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}', cand):
            continue
        if not re.search(r'\d', cand):
            continue
        return cand
    return None


# Taux de TVA tunisiens usuels, pour retrouver le taux depuis HT/TVA.
_TN_VAT_RATES = (0.19, 0.13, 0.07)


def parse_invoice_text(text):
    """
    Extrait les champs d'une facture fournisseur depuis son texte brut.
    Retourne un dict : invoice_number, invoice_date, tax_id, subtotal_ht,
    total_tax, stamp_duty, total_amount, tax_rate (déduit), amounts_source.
    """
    folded_lines = _fold(text).split('\n')

    total_ttc = _find_amount(folded_lines, [
        'net a payer', 'total ttc', 'montant ttc', 'total t.t.c', 'total general',
        'montant total', 'total a payer', 'total facture',
    ])
    total_ht = _find_amount(folded_lines, [
        'total ht', 'montant ht', 'total h.t', 'total hors taxe', 'base ht',
    ])
    tva = _find_amount(folded_lines, ['total tva', 'montant tva', 'tva', 't.v.a'])
    timbre = _find_amount(folded_lines, ['droit de timbre', 'timbre fiscal', 'timbre'])

    # Complète les montants manquants quand deux des trois sont connus.
    if total_ttc is None and total_ht is not None and tva is not None:
        total_ttc = round(total_ht + tva + (timbre or 0), 3)
    if total_ht is None and total_ttc is not None and tva is not None:
        total_ht = round(total_ttc - tva - (timbre or 0), 3)
    if tva is None and total_ttc is not None and total_ht is not None:
        tva = round(total_ttc - total_ht - (timbre or 0), 3)

    # Taux de TVA déduit (rapproché des taux tunisiens usuels).
    tax_rate = None
    if total_ht and tva is not None and total_ht > 0:
        ratio = tva / total_ht
        tax_rate = min(_TN_VAT_RATES, key=lambda r: abs(r - ratio))
        if abs(tax_rate - ratio) > 0.02:
            tax_rate = None

    when = _find_date(text)
    return {
        'invoice_number': _find_invoice_number(text),
        'invoice_date': when.isoformat() if when else None,
        'tax_id': _find_tax_id(text),
        'subtotal_ht': total_ht,
        'total_tax': tva,
        'stamp_duty': timbre,
        'total_amount': total_ttc,
        'tax_rate': tax_rate,
    }


def match_supplier(text, tax_id, company_id):
    """
    Rapproche la facture d'un fournisseur existant : d'abord par matricule
    fiscal, sinon par nom présent dans le texte. Retourne un Contact ou None.
    """
    from apps.contacts.models import Contact

    suppliers = (Contact.objects.filter(company_id=company_id, is_supplier=True)
                 .select_related('fiscal_data'))
    if tax_id:
        digits = re.sub(r'\D', '', tax_id)[:7]
        if digits:
            for s in suppliers:
                fd = getattr(s, 'fiscal_data', None)
                if not fd:
                    continue
                # Matricule complet, n° TVA ou identifiant : on compare les chiffres.
                for candidate in (fd.fiscal_registration, fd.vat_number, fd.unique_identifier):
                    cd = re.sub(r'\D', '', candidate or '')
                    if cd and (cd.startswith(digits) or digits.startswith(cd[:6])):
                        return s
    folded = _fold(text)
    best = None
    for s in suppliers:
        name = _fold(s.name or '')
        if len(name) >= 4 and name in folded:
            if best is None or len(name) > len(_fold(best.name)):
                best = s  # nom le plus long = correspondance la plus précise
    return best

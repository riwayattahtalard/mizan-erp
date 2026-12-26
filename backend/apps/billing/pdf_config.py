# backend/apps/billing/pdf_config.py
"""
Per-company look-and-feel of the invoice / sales-order PDFs.

Settings live in ``Company.pdf_settings`` (a JSON dict). ``get_pdf_settings``
merges the stored values over the defaults and coerces/validates each field, so
the templates always receive a complete, safe dict (``pdf`` in the context).

Four families of settings:

``PDF_DEFAULTS``
    Document-wide knobs: typography, colours, visible blocks, layout, table
    rules, margins.
``ELEMENT_DEFAULTS``
    Per-zone text styles (font, size, colour, bold, italic, uppercase). Each
    zone also receives a ready-to-use ``style`` CSS string.
``LABEL_DEFAULTS``
    Every printed wording of the invoice, overridable (a company may want
    « N°Facture » spelled differently, or an English document).
``FONT_CHOICES``
    CSS stacks resolving to fonts installed in the image (see the Dockerfiles).

Nothing here trusts the stored JSON: each field is validated against its type
and range, so a hand-edited ``pdf_settings`` can never produce broken CSS.
"""

# The label is what the UI shows; the value is the CSS font-family. Every family
# must be installed in the backend image (fonts-liberation, fonts-dejavu-core,
# fonts-freefont-ttf, fonts-crosextra-carlito, fonts-crosextra-caladea,
# fonts-lato, fonts-open-sans) — WeasyPrint silently falls back otherwise.
FONT_CHOICES = [
    {'label': 'Arial / Helvetica', 'value': 'Liberation Sans, Arial, Helvetica, sans-serif'},
    {'label': 'Times New Roman', 'value': 'Liberation Serif, Times New Roman, Times, serif'},
    {'label': 'Courier', 'value': 'Liberation Mono, Courier New, monospace'},
    {'label': 'Calibri (Carlito)', 'value': 'Carlito, Calibri, sans-serif'},
    {'label': 'Cambria (Caladea)', 'value': 'Caladea, Cambria, serif'},
    {'label': 'Lato', 'value': 'Lato, sans-serif'},
    {'label': 'Open Sans', 'value': 'Open Sans, sans-serif'},
    {'label': 'DejaVu Sans', 'value': 'DejaVu Sans, sans-serif'},
    {'label': 'DejaVu Serif', 'value': 'DejaVu Serif, serif'},
    {'label': 'DejaVu Sans Mono', 'value': 'DejaVu Sans Mono, monospace'},
    {'label': 'FreeSans', 'value': 'FreeSans, sans-serif'},
    {'label': 'FreeSerif', 'value': 'FreeSerif, serif'},
]
_FONT_VALUES = {c['value'] for c in FONT_CHOICES}

LOGO_POSITIONS = ('left', 'center', 'right')
BOX_POSITIONS = ('right', 'left')
# Aspect des tableaux : « blocks » = pavés gris séparés (maquette papier ACME),
# « grid » = filets sur toutes les cellules, « lines » = filets horizontaux,
# « none » = aucun filet ni pavé.
TABLE_STYLES = ('blocks', 'grid', 'lines', 'none')
BORDER_STYLES = ('solid', 'dashed', 'dotted', 'double')

PDF_DEFAULTS = {
    # --- Typographie ---
    'font_family': 'Liberation Sans, Arial, Helvetica, sans-serif',
    'base_font_size': 8.5,        # pt
    'text_color': '#1a1a1a',      # corps de texte
    'accent_color': '#4d4d4d',    # titres, en-têtes de colonnes
    'brand_color': '#8a8a8a',     # nom de la société

    # --- Logo / en-tête ---
    'logo_position': 'left',      # left | center | right
    'logo_max_height': 64,        # px

    # --- Blocs affichés ---
    'show_bank': True,
    'show_client_box': True,
    'show_qr': True,
    'show_tax_table': True,
    'show_amount_words': True,
    'show_signature': True,
    'show_footer': True,
    'show_item_numbers': True,
    'show_discount_column': True,
    'show_due_date': False,       # colonne « Échéance » dans le cartouche

    # --- Disposition ---
    'client_box_position': 'right',   # côté du cartouche client
    'items_min_height': 10,           # cm réservés aux lignes avant les totaux
    'signature_width': 36,            # % de la largeur du pied de page
    'signature_height': 2.2,          # cm

    # --- Tableaux ---
    'table_style': 'blocks',
    'table_border_style': 'solid',
    'table_border_width': 1,          # px
    'table_border_color': '#9a9a9a',
    'table_header_bg': '#d9d9d9',
    'table_header_text': '',          # vide = accent_color
    'table_cell_bg': '#f2f2f2',       # pavés des récapitulatifs
    'table_total_bg': '#d9d9d9',      # lignes « Total » et NET A PAYER
    'table_cell_padding': 5,          # px
    'zebra_rows': False,
    'zebra_color': '#f7f7f7',

    # --- Encadrés du haut (n°/date, banque, client, émargement) ---
    'box_border_style': 'solid',
    'box_border_width': 1,            # px
    'box_border_color': '#1a1a1a',

    # --- Textes libres ---
    'notes_text': '',             # bloc libre sous les lignes (conditions, mentions)
    'show_notes': False,          # imprimer aussi les notes propres à la facture

    # --- Pied de page & marges ---
    'footer_note': '',            # ligne libre supplémentaire
    'margin_top': 1.5,            # cm
    'margin_right': 1.5,
    'margin_bottom': 3.5,
    'margin_left': 1.5,
}

# Zones de texte individuellement stylables. ``font_family``/``color`` vides =
# hériter (police du document / couleur historique de la zone). Chaque zone
# reçoit aussi une chaîne CSS ``style`` prête à poser dans le gabarit.
ELEMENT_DEFAULTS = {
    # zone:           taille pt, gras, italique, majuscules
    'brand':        {'font_family': '', 'font_size': 15,  'color': '', 'bold': True,  'italic': False, 'uppercase': False},
    'doc_title':    {'font_family': '', 'font_size': 14,  'color': '', 'bold': True,  'italic': False, 'uppercase': False},
    'doc_ref':      {'font_family': '', 'font_size': 8,   'color': '', 'bold': True,  'italic': False, 'uppercase': False},
    'boxes':        {'font_family': '', 'font_size': 8.5, 'color': '', 'bold': False, 'italic': False, 'uppercase': False},
    'table_header': {'font_family': '', 'font_size': 8,   'color': '', 'bold': True,  'italic': False, 'uppercase': False},
    'table_body':   {'font_family': '', 'font_size': 8.5, 'color': '', 'bold': False, 'italic': False, 'uppercase': False},
    'totals':       {'font_family': '', 'font_size': 8,   'color': '', 'bold': False, 'italic': False, 'uppercase': False},
    'amount_words': {'font_family': '', 'font_size': 9,   'color': '', 'bold': True,  'italic': False, 'uppercase': False},
    'net_amount':   {'font_family': '', 'font_size': 9.5, 'color': '', 'bold': True,  'italic': False, 'uppercase': False},
    'notes':        {'font_family': '', 'font_size': 8,   'color': '', 'bold': False, 'italic': True,  'uppercase': False},
    'signature':    {'font_family': '', 'font_size': 8,   'color': '', 'bold': True,  'italic': False, 'uppercase': False},
    'footer':       {'font_family': '', 'font_size': 8,   'color': '', 'bold': False, 'italic': False, 'uppercase': False},
}
# Couleur de repli d'une zone dont la couleur propre est vide.
_ELEMENT_FALLBACK_COLOR = {
    'brand': 'brand_color',
    'doc_title': 'accent_color',
    'doc_ref': 'accent_color',
    'boxes': 'text_color',
    'table_header': 'table_header_text',   # lui-même replié sur accent_color
    'table_body': 'text_color',
    'totals': 'text_color',
    'amount_words': 'text_color',
    'net_amount': 'text_color',
    'notes': 'text_color',
    'signature': 'text_color',
    'footer': 'text_color',
}

# Tous les libellés imprimés sur la facture, surchargeables société par société.
LABEL_DEFAULTS = {
    # Cartouche du document
    'invoice_number': 'N°Facture',
    'credit_note_number': 'N°Avoir',
    'date': 'Date',
    'due_date': 'Échéance',
    # Encadré banque (émetteur)
    'bank': 'Banque',
    'agency': 'Agence',
    'bank_account': 'C.C.B',
    'registration': 'R.C',
    'tax_id': 'Mat.Fisc',
    'pay_qr': 'Payer par virement',
    # Encadré client
    'client': 'Client',
    'client_name': 'Raison Sociale',
    'address': 'Adresse',
    'phone': 'Tél',
    'fax': 'Fax',
    'client_tax_id': 'Mat.Fisc',
    'exoneration': 'Exonération',
    'purchase_order': 'BC N°',
    # Colonnes des lignes
    'col_item': 'Item',
    'col_description': 'Désignation',
    'col_quantity': 'Qté',
    'col_unit_price': 'P.U HT',
    'col_tax': 'Taxe',
    'col_discount': 'Remise',
    'col_net': 'MT NET',
    # Récapitulatif des taxes
    'tax_code': 'Code',
    'tax_base': 'Base',
    'tax_rate': 'Taux',
    'tax_amount': 'Taxe',
    'tax_label': 'TVA',
    'total': 'Total',
    # Bandeau des totaux
    'total_ht': 'Total HT',
    'total_discount': 'Montant Remise',
    'fodec': 'FODEC',
    'stamp_duty': 'Timbre',
    'total_ttc': 'Total TTC',
    'net_to_pay': 'NET A PAYER',
    'amount_words': 'Arrêté la présente facture à la somme de :',
    'amount_words_credit': "Arrêté la présente note d'avoir à la somme de :",
    # Pied de page
    'footer_address': 'Adresse',
    'footer_phone': 'Tél',
    'footer_web': 'Web',
    'footer_email': 'Email',
    'signature': 'Emargement Client',
}
_LABEL_MAX_LENGTH = 60


def _clamp(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _color(v, default):
    if isinstance(v, str) and v.startswith('#') and len(v) in (4, 7):
        try:
            int(v[1:], 16)
            return v
        except ValueError:
            return default
    return default


def _choice(v, allowed, default):
    return v if v in allowed else default


def _num(v):
    """Format a validated number for CSS (dot decimals, no trailing zeros).

    Django localizes floats in templates (fr-fr renders 2.0 as « 2,0 »), which
    produces invalid CSS — every template-bound number goes through here.
    """
    return f'{v:g}'


def get_pdf_settings(company):
    """Return a complete, validated PDF-settings dict for ``company``."""
    stored = {}
    if company is not None and isinstance(getattr(company, 'pdf_settings', None), dict):
        stored = company.pdf_settings
    return sanitize_pdf_settings(stored)


def sanitize_pdf_settings(stored):
    """Merge ``stored`` over the defaults with per-field validation."""
    stored = stored if isinstance(stored, dict) else {}
    s = dict(PDF_DEFAULTS)

    # --- Typographie ---
    font = stored.get('font_family')
    s['font_family'] = font if font in _FONT_VALUES else PDF_DEFAULTS['font_family']
    s['base_font_size'] = _clamp(stored.get('base_font_size'), 6, 14, PDF_DEFAULTS['base_font_size'])
    for key in ('text_color', 'accent_color', 'brand_color'):
        s[key] = _color(stored.get(key), PDF_DEFAULTS[key])

    # --- Logo ---
    s['logo_position'] = _choice(stored.get('logo_position'), LOGO_POSITIONS, PDF_DEFAULTS['logo_position'])
    s['logo_max_height'] = int(_clamp(stored.get('logo_max_height'), 24, 160, PDF_DEFAULTS['logo_max_height']))

    # --- Blocs affichés ---
    for key in ('show_bank', 'show_client_box', 'show_qr', 'show_tax_table',
                'show_amount_words', 'show_signature', 'show_footer',
                'show_item_numbers', 'show_discount_column', 'show_due_date',
                'show_notes'):
        s[key] = bool(stored.get(key, PDF_DEFAULTS[key]))

    # --- Disposition ---
    s['client_box_position'] = _choice(stored.get('client_box_position'), BOX_POSITIONS,
                                       PDF_DEFAULTS['client_box_position'])
    s['items_min_height'] = _clamp(stored.get('items_min_height'), 0, 18, PDF_DEFAULTS['items_min_height'])
    s['signature_width'] = _clamp(stored.get('signature_width'), 15, 60, PDF_DEFAULTS['signature_width'])
    s['signature_height'] = _clamp(stored.get('signature_height'), 0.8, 5, PDF_DEFAULTS['signature_height'])

    # --- Tableaux ---
    s['table_style'] = _choice(stored.get('table_style'), TABLE_STYLES, PDF_DEFAULTS['table_style'])
    s['table_border_style'] = _choice(stored.get('table_border_style'), BORDER_STYLES,
                                      PDF_DEFAULTS['table_border_style'])
    s['table_border_width'] = _clamp(stored.get('table_border_width'), 0.5, 3, PDF_DEFAULTS['table_border_width'])
    for key in ('table_border_color', 'table_header_bg', 'table_cell_bg',
                'table_total_bg', 'zebra_color'):
        s[key] = _color(stored.get(key), PDF_DEFAULTS[key])
    s['table_header_text'] = _color(stored.get('table_header_text'), '') if stored.get('table_header_text') else ''
    s['table_cell_padding'] = _clamp(stored.get('table_cell_padding'), 1, 14, PDF_DEFAULTS['table_cell_padding'])
    s['zebra_rows'] = bool(stored.get('zebra_rows', PDF_DEFAULTS['zebra_rows']))

    # --- Encadrés ---
    s['box_border_style'] = _choice(stored.get('box_border_style'), BORDER_STYLES,
                                    PDF_DEFAULTS['box_border_style'])
    s['box_border_width'] = _clamp(stored.get('box_border_width'), 0.5, 3, PDF_DEFAULTS['box_border_width'])
    s['box_border_color'] = _color(stored.get('box_border_color'), PDF_DEFAULTS['box_border_color'])

    # --- Textes libres ---
    free = stored.get('notes_text', '')
    s['notes_text'] = str(free)[:1000] if free else ''

    # --- Pied de page & marges ---
    note = stored.get('footer_note', '')
    s['footer_note'] = str(note)[:500] if note else ''
    for k, lo, hi in (('margin_top', 0.3, 5), ('margin_right', 0.3, 5),
                      ('margin_bottom', 0.3, 6), ('margin_left', 0.3, 5)):
        s[k] = _clamp(stored.get(k), lo, hi, PDF_DEFAULTS[k])
    # Ancrage du bloc fixe dans la marge basse : ~57 % de la marge garde le bloc
    # entièrement sur la page, qu'il grandisse vers le haut ou vers le bas.
    s['footer_offset'] = round(s['margin_bottom'] * 0.57, 2)

    # --- Libellés ---
    stored_labels = stored.get('labels') if isinstance(stored.get('labels'), dict) else {}
    s['labels'] = {}
    for key, default in LABEL_DEFAULTS.items():
        raw = stored_labels.get(key)
        text = str(raw).strip()[:_LABEL_MAX_LENGTH] if isinstance(raw, (str, int, float)) else ''
        s['labels'][key] = text or default

    # --- Styles par zone (+ chaîne CSS calculée, utilisée telle quelle) ---
    stored_elems = stored.get('elements') if isinstance(stored.get('elements'), dict) else {}
    s['elements'] = {}
    for key, defaults in ELEMENT_DEFAULTS.items():
        raw = stored_elems.get(key) if isinstance(stored_elems.get(key), dict) else {}
        font = raw.get('font_family')
        el = {
            'font_family': font if font in _FONT_VALUES else '',
            'font_size': _clamp(raw.get('font_size'), 5, 36, defaults['font_size']),
            'color': _color(raw.get('color'), '') if raw.get('color') else '',
            'bold': bool(raw.get('bold', defaults['bold'])),
            'italic': bool(raw.get('italic', defaults['italic'])),
            'uppercase': bool(raw.get('uppercase', defaults['uppercase'])),
        }
        fallback_key = _ELEMENT_FALLBACK_COLOR.get(key)
        fallback = s.get(fallback_key) if fallback_key else ''
        if fallback_key == 'table_header_text' and not fallback:
            fallback = s['accent_color']
        color = el['color'] or fallback or s['text_color']
        css = f"font-size: {_num(el['font_size'])}pt; color: {color};"
        if el['font_family']:
            css += f" font-family: {el['font_family']};"
        css += f" font-weight: {'bold' if el['bold'] else 'normal'};"
        css += f" font-style: {'italic' if el['italic'] else 'normal'};"
        css += f" text-transform: {'uppercase' if el['uppercase'] else 'none'};"
        el['style'] = css
        s['elements'][key] = el

    # --- Raccourcis CSS prêts à poser (les gabarits restent bêtes) ---
    s['table_border_css'] = (
        'none' if s['table_style'] == 'none'
        else f"{_num(s['table_border_width'])}px {s['table_border_style']} {s['table_border_color']}"
    )
    s['box_border_css'] = f"{_num(s['box_border_width'])}px {s['box_border_style']} {s['box_border_color']}"
    s['zebra_css'] = s['zebra_color'] if s['zebra_rows'] else 'transparent'
    # Le bloc de contacts occupe la largeur laissée par la case d'émargement.
    s['footer_contact_width'] = _num(96 - s['signature_width'] if s['show_signature'] else 100)

    # Toute valeur numérique posée dans le CSS doit être une chaîne à point.
    for k in ('base_font_size', 'margin_top', 'margin_right', 'margin_bottom',
              'margin_left', 'footer_offset', 'items_min_height', 'signature_width',
              'signature_height', 'table_border_width', 'table_cell_padding',
              'box_border_width'):
        s[k] = _num(s[k])
    s['logo_max_height'] = str(s['logo_max_height'])
    return s

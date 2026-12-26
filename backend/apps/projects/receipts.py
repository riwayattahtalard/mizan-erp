# backend/apps/projects/receipts.py
"""
Lecture automatique d'un justificatif de note de frais.

Trois étages, du plus fiable au plus incertain, et **aucun n'écrit jamais
directement en base** : le résultat est une proposition que l'utilisateur
accepte ou corrige. Un montant deviné qui part en comptabilité sans relecture
coûte plus cher que la saisie manuelle qu'il prétendait éviter.

1. **Texte** — couche PDF native, sinon OCR Tesseract. Mutualisé avec l'OCR
   des factures fournisseurs (``apps.purchasing.ocr``) : mêmes dépendances,
   mêmes heuristiques de montants et de dates tunisiennes.
2. **Mots-clés** — un ticket de station-service dit « station », « gasoil »,
   « sans plomb ». C'est rapide, gratuit, hors ligne, et ça suffit dans la
   grande majorité des cas.
3. **Modèle de langue** — seulement quand les mots-clés ne tranchent pas, et
   seulement si la société a souscrit ``ai.categorization``. Le modèle choisit
   parmi les catégories existantes de la société, jamais en invente une.
"""
import json
import logging
import re
import unicodedata

logger = logging.getLogger(__name__)

# Indices lexicaux par code de catégorie. Volontairement en clair et éditables :
# c'est la partie qu'on ajuste quand un client remonte un cas particulier.
CATEGORY_HINTS = {
    'fuel': ['station', 'carburant', 'gasoil', 'gazole', 'sans plomb', 'essence',
             'agil', 'shell', 'total energies', 'ola energy', 'litre'],
    'toll': ['peage', 'autoroute', 'tunisie autoroutes', 'sortie'],
    'parking': ['parking', 'stationnement', 'horodateur'],
    'transport': ['taxi', 'louage', 'transport', 'bolt', 'billet', 'sncft'],
    'meal': ['restaurant', 'repas', 'cafe', 'snack', 'couvert', 'menu', 'patisserie'],
    'lodging': ['hotel', 'nuitee', 'chambre', 'hebergement', 'pension'],
    'supplies': ['quincaillerie', 'fourniture', 'papeterie', 'visserie', 'librairie'],
}

# En dessous, on considère que le lexique n'a rien tranché.
MIN_KEYWORD_SCORE = 2


def _fold(text):
    """Minuscules sans accents : l'OCR rend « péage » aussi bien que « peage »."""
    lowered = (text or '').lower()
    return ''.join(
        char for char in unicodedata.normalize('NFD', lowered)
        if unicodedata.category(char) != 'Mn'
    )


def read_receipt(file_bytes, filename=''):
    """Extrait texte et montants d'un justificatif.

    Retourne ``{text, method, parsed}``. Ne lève pas : un justificatif
    illisible reste un justificatif valable, joint à une saisie manuelle.
    """
    from apps.purchasing.ocr import extract_text, parse_invoice_text

    try:
        text, method = extract_text(file_bytes, filename)
    except Exception:
        logger.exception("Lecture du justificatif impossible (%s)", filename)
        return {'text': '', 'method': 'none', 'parsed': {}}

    if not text.strip():
        return {'text': '', 'method': method, 'parsed': {}}

    parsed = parse_invoice_text(text)
    return {
        'text': text[:5000],  # borne : un justificatif n'est pas un roman
        'method': method,
        'parsed': {
            'date': parsed.get('invoice_date'),
            'amount_ttc': parsed.get('total_amount'),
            'amount_ht': parsed.get('subtotal_ht'),
            'tax_amount': parsed.get('total_tax'),
            'merchant': guess_merchant(text),
        },
    }


def guess_merchant(text):
    """Nom du commerçant : la première ligne significative du ticket.

    Heuristique assumée — les tickets tunisiens impriment presque toujours
    l'enseigne en tête. En cas d'erreur, le champ est modifiable.
    """
    for line in (text or '').split('\n'):
        cleaned = line.strip()
        if len(cleaned) < 3 or len(cleaned) > 60:
            continue
        if re.fullmatch(r'[\d\W_]+', cleaned):
            continue
        return cleaned[:60]
    return ''


def score_categories(text, categories):
    """Score lexical de chaque catégorie. Retourne ``[(catégorie, score)]`` décroissant."""
    folded = _fold(text)
    scored = []
    for category in categories:
        hints = CATEGORY_HINTS.get(category.code, [])
        # Le nom de la catégorie compte aussi : une société qui crée
        # « Lavage véhicule » sera reconnue sur son propre vocabulaire.
        hints = hints + [_fold(category.name)]
        score = sum(2 if hint in folded else 0 for hint in hints)
        if score:
            scored.append((category, score))
    return sorted(scored, key=lambda pair: -pair[1])


def suggest_category(text, categories, use_ai=False):
    """Catégorie la plus probable pour ce justificatif.

    Retourne ``(catégorie | None, confiance 0–1, méthode)``.
    """
    if not text or not categories:
        return None, 0.0, 'none'

    scored = score_categories(text, categories)
    if scored and scored[0][1] >= MIN_KEYWORD_SCORE:
        best, score = scored[0]
        runner_up = scored[1][1] if len(scored) > 1 else 0
        # La confiance tient à l'écart avec la deuxième : deux catégories à
        # égalité, c'est une hésitation, pas une certitude.
        confidence = min(0.95, 0.6 + 0.1 * (score - runner_up))
        return best, round(confidence, 2), 'keywords'

    if not use_ai:
        return None, 0.0, 'none'

    return _suggest_with_model(text, categories)


def _suggest_with_model(text, categories):
    """Dernier recours : demander à un modèle de choisir parmi les catégories.

    Le modèle ne renvoie qu'un code existant. Toute réponse hors liste est
    rejetée — on préfère « je ne sais pas » à une catégorie inventée.
    """
    from apps.ai.providers import AIUnavailable, ChatProvider

    catalogue = ', '.join(f'{c.code} ({c.name})' for c in categories)
    prompt = (
        "Tu classes des justificatifs de frais professionnels tunisiens.\n"
        f"Catégories possibles : {catalogue}.\n"
        "Réponds uniquement par un objet JSON "
        '{"code": "<code>", "confiance": <0 à 1>} sans aucun autre texte. '
        "Si le ticket ne correspond à aucune catégorie, réponds "
        '{"code": null, "confiance": 0}.\n\n'
        f"Ticket :\n{text[:1500]}"
    )

    try:
        message = ChatProvider().chat(
            [{'role': 'user', 'content': prompt}], temperature=0,
        )
    except AIUnavailable as exc:
        logger.info("Classement IA indisponible : %s", exc)
        return None, 0.0, 'none'

    content = (message.get('content') or '').strip()
    match = re.search(r'\{.*\}', content, re.DOTALL)
    if not match:
        return None, 0.0, 'none'

    try:
        payload = json.loads(match.group(0))
    except ValueError:
        return None, 0.0, 'none'

    code = payload.get('code')
    category = next((c for c in categories if c.code == code), None)
    if not category:
        return None, 0.0, 'none'

    try:
        confidence = float(payload.get('confiance') or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    # Une suggestion de modèle reste moins sûre qu'une correspondance lexicale :
    # on la plafonne pour qu'elle n'ait jamais l'air d'une certitude.
    return category, round(min(confidence, 0.85), 2), 'model'


def analyse(file_bytes, filename, categories, use_ai=False):
    """Pipeline complet : lecture puis classement. Ne lève jamais."""
    reading = read_receipt(file_bytes, filename)
    category, confidence, method = suggest_category(
        reading['text'], list(categories), use_ai=use_ai,
    )
    return {
        'ocr': {
            'method': reading['method'],
            'parsed': reading['parsed'],
        },
        'suggestion': {
            'category': category.id if category else None,
            'category_code': category.code if category else None,
            'category_name': category.name if category else None,
            'confidence': confidence,
            'method': method,
        },
    }

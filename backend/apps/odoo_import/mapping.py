# backend/apps/odoo_import/mapping.py
"""
Correspondances Odoo -> Mizan partagées par l'import et la réparation des
données déjà importées (``repair_odoo_import``).

Les journaux de règlement d'Odoo portent le mode de paiement : « Espèces »,
« Chèque », « Traite », « Virement », « Banque », et un journal « Retenue à la
source sur marché 1.5% » dont tout le montant est une retenue (avance d'impôt),
pas un encaissement.
"""
import re
import unicodedata
from decimal import Decimal


def _plain(name):
    text = unicodedata.normalize('NFKD', name or '')
    return ''.join(c for c in text if not unicodedata.combining(c)).lower()


def is_withholding_journal(name):
    n = _plain(name)
    return 'retenue' in n or 'withholding' in n


def withholding_rate_from_journal(name):
    """« Retenue à la source sur marché 1.5% (TND) » -> 1.5 ; inconnu -> 0."""
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*%', name or '')
    return Decimal(m.group(1).replace(',', '.')) if m else Decimal('0')


def payment_method_for_journal(name):
    """Mode de paiement Mizan d'après le nom du journal Odoo."""
    n = _plain(name)
    if 'espece' in n or 'caisse' in n or 'cash' in n:
        return 'cash'
    if 'cheque' in n or 'check' in n:
        return 'check'
    if 'traite' in n or 'effet' in n:
        return 'traite'
    if is_withholding_journal(name):
        return 'other'
    return 'bank_transfer'

# backend/apps/accounting/services/fec.py
"""
Fichier des écritures comptables (FEC).

**Ce que c'est, et ce que ce n'est pas.** Le FEC est le format d'échange à dix-
huit colonnes séparées par des barres verticales, d'origine française, que les
logiciels comptables du marché savent tous importer. En Tunisie, il n'est pas
imposé par un texte que j'aie pu vérifier — mais c'est le format que les
cabinets attendent, parce que c'est celui que lit leur propre outil.

Il est donc produit comme un **format d'interchange**, pas comme une pièce
réglementaire. La pièce réglementaire tunisienne, c'est la liasse XML déposée
sur TEJ (voir :mod:`apps.accounting.liasse`).

Deux règles de fabrication tiennent la validité du fichier :

* **une ligne par ligne d'écriture**, jamais une agrégation — un FEC agrégé est
  refusé à l'import et, pire, rend le contrôle impossible ;
* **seules les écritures comptabilisées** y figurent. Un brouillon n'existe pas
  comptablement, et l'inclure ferait diverger le FEC de la balance.
"""
import csv
import io
from decimal import Decimal

from apps.accounting.models import JournalEntryLine

# Ordre imposé par la norme. Ne pas réordonner : les importeurs lisent par
# position autant que par en-tête.
COLONNES = [
    'JournalCode', 'JournalLib', 'EcritureNum', 'EcritureDate',
    'CompteNum', 'CompteLib', 'CompAuxNum', 'CompAuxLib',
    'PieceRef', 'PieceDate', 'EcritureLib', 'Debit', 'Credit',
    'EcritureLet', 'DateLet', 'ValidDate', 'Montantdevise', 'Idevise',
]


def _d(valeur):
    """Date au format AAAAMMJJ, vide si absente."""
    return valeur.strftime('%Y%m%d') if valeur else ''


def _m(valeur):
    """
    Montant au millime, séparateur virgule.

    **Trois décimales, pas deux.** Le format d'origine est français et compte
    en centimes ; le dinar compte en millimes. Arrondir au centime ne perdait
    pas seulement la précision : des écritures équilibrées au millime
    ressortaient déséquilibrées après arrondi, et le fichier était refusé à
    l'import sans que la cause soit visible.
    """
    return f'{Decimal(valeur or 0):.3f}'.replace('.', ',')


def _txt(valeur):
    """Texte nettoyé des séparateurs et retours à la ligne.

    Une barre verticale ou un saut de ligne dans un libellé décale toutes les
    colonnes suivantes, et le fichier est refusé sans que la cause soit visible.
    """
    return str(valeur or '').replace('|', ' ').replace('\n', ' ').replace('\r', ' ').strip()


def build_rows(company, date_from, date_to):
    """Lignes du FEC, dans l'ordre chronologique puis par pièce."""
    lignes = (JournalEntryLine.objects
              .filter(entry__company=company, entry__is_posted=True,
                      entry__date__gte=date_from, entry__date__lte=date_to)
              .select_related('account', 'entry', 'partner')
              .order_by('entry__date', 'entry_id', 'id'))

    rows = []
    for ligne in lignes:
        ecriture = ligne.entry
        journal = ecriture.journal or 'OD'
        partenaire = ligne.partner

        rows.append({
            'JournalCode': _txt(journal)[:20],
            'JournalLib': _txt(ecriture.journal_name or journal)[:100],
            # Le numéro de pièce fait foi ; l'identifiant technique ne sert que
            # de repli sur des écritures anciennes non numérotées.
            'EcritureNum': _txt(ecriture.entry_number or ecriture.pk),
            'EcritureDate': _d(ecriture.date),
            'CompteNum': _txt(ligne.account.code),
            'CompteLib': _txt(ligne.account.name)[:100],
            'CompAuxNum': _txt(partenaire.pk) if partenaire else '',
            'CompAuxLib': _txt(partenaire.name) if partenaire else '',
            'PieceRef': _txt(ecriture.reference or ecriture.entry_number)[:60],
            'PieceDate': _d(ecriture.date),
            'EcritureLib': _txt(ligne.label or ecriture.label or '')[:200],
            'Debit': _m(ligne.debit),
            'Credit': _m(ligne.credit),
            'EcritureLet': _txt(ligne.reconcile_ref),
            # Le modèle ne date pas le lettrage : la colonne reste vide plutôt
            # que de porter une date inventée, qu'un contrôle prendrait au mot.
            'DateLet': '',
            'ValidDate': _d(ecriture.date),
            'Montantdevise': '',
            'Idevise': '',
        })
    return rows


def build_file(company, date_from, date_to):
    """(nom de fichier, contenu encodé) prêt à télécharger.

    L'encodage est UTF-8 avec BOM : sans lui, les libellés accentués arrivent
    illisibles dans les tableurs et dans une partie des importeurs.
    """
    rows = build_rows(company, date_from, date_to)

    tampon = io.StringIO()
    writer = csv.DictWriter(tampon, fieldnames=COLONNES, delimiter='|',
                            lineterminator='\r\n', quoting=csv.QUOTE_NONE,
                            escapechar='\\')
    writer.writeheader()
    for row in rows:
        writer.writerow(row)

    matricule = _txt(getattr(company, 'tax_id', '') or company.pk).replace('/', '')
    nom = f'{matricule}FEC{date_to.strftime("%Y%m%d")}.txt'
    return nom, tampon.getvalue().encode('utf-8-sig'), len(rows)

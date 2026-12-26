# backend/apps/accounting/liasse.py
"""
Liasse fiscale — fichiers XML F6001 à F6006 pour dépôt sur TEJ.

C'est l'obligation annuelle réellement appliquée en Tunisie : depuis la loi de
finances 2017, toute entreprise dépose ses états financiers par voie
électronique, au format XML, au plus tard trois mois après la clôture. Le retard
coûte 0,5 % par mois de l'impôt dû.

Les six fichiers :

===========  ===========================================================
F6001        Bilan — actifs
F6002        Bilan — capitaux propres et passifs
F6003        État de résultat
F6004        État des flux de trésorerie
F6005        Détermination du résultat fiscal
F6006        Notes aux états financiers
===========  ===========================================================

**Avertissement, et il est important.** Je n'ai pas eu accès au schéma officiel
(XSD) publié par la DGI. La structure ci-dessous reproduit le découpage connu de
la liasse et les rubriques du SCE, mais **les noms de balises et l'ordre exact
restent à confirmer contre le schéma officiel avant tout dépôt réel**.

C'est pourquoi toute la spécification est isolée dans ``SPEC`` : le jour où le
XSD est en main, seule cette table change, et rien du calcul. Un fichier produit
est marqué comme non validé (``schema_validated: False``) tant que la
confrontation n'a pas eu lieu — mieux vaut un fichier annoncé provisoire qu'un
dépôt rejeté dont on ne comprend pas la cause.
"""
from decimal import Decimal
from xml.etree import ElementTree as ET

from apps.accounting.services import (
    bilan_sce, flux_tresorerie, notes_sce, resultat_fiscal, resultat_sce,
)

# Version de notre implémentation, à ne pas confondre avec la version du schéma
# officiel : elle sert à savoir quel code a produit un fichier archivé.
BUILDER_VERSION = '0.1-provisoire'

SPEC = {
    'F6001': {'racine': 'BilanActif', 'libelle': 'Bilan — actifs'},
    'F6002': {'racine': 'BilanPassif', 'libelle': 'Bilan — capitaux propres et passifs'},
    'F6003': {'racine': 'EtatResultat', 'libelle': 'État de résultat'},
    'F6004': {'racine': 'FluxTresorerie', 'libelle': 'État des flux de trésorerie'},
    'F6005': {'racine': 'ResultatFiscal', 'libelle': 'Détermination du résultat fiscal'},
    'F6006': {'racine': 'NotesEtatsFinanciers', 'libelle': 'Notes aux états financiers'},
}


class LiasseValidationError(Exception):
    """Données manquantes pour produire une liasse déposable."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__(' ; '.join(errors))


def _m(valeur):
    """Montant à trois décimales, point décimal — jamais de séparateur de milliers."""
    return f'{Decimal(str(valeur or 0)):.3f}'


def _entete(racine, company, exercice, date_from, date_to):
    """Bloc d'identification commun aux six fichiers."""
    entete = ET.SubElement(racine, 'Identification')
    ET.SubElement(entete, 'MatriculeFiscal').text = str(
        getattr(company, 'tax_id', '') or '')
    ET.SubElement(entete, 'RaisonSociale').text = str(
        getattr(company, 'legal_name', None) or company.name)
    ET.SubElement(entete, 'Exercice').text = str(exercice)
    ET.SubElement(entete, 'DateDebut').text = date_from
    ET.SubElement(entete, 'DateFin').text = date_to
    return entete


def _rubriques(parent, lignes, cle_libelle='label', cle_montant='net'):
    """Écrit une liste de rubriques {code, libellé, montant}."""
    for ligne in lignes or []:
        noeud = ET.SubElement(parent, 'Rubrique')
        code = ligne.get('code') or ligne.get('key') or ''
        ET.SubElement(noeud, 'Code').text = str(code)
        ET.SubElement(noeud, 'Libelle').text = str(ligne.get(cle_libelle, ''))
        ET.SubElement(noeud, 'Montant').text = _m(ligne.get(cle_montant))


def _rubriques_du_cote(cote):
    """Rubriques d'un côté du bilan, sections aplaties.

    Le bilan est rendu en sections -> rubriques ; la liasse attend une liste
    plate de codes. On conserve la clé de rubrique comme code, faute de
    connaître la codification officielle — c'est l'un des points que le schéma
    viendra corriger.
    """
    plat = []
    for section in (cote or {}).get('sections', []):
        plat.extend(section.get('rubriques', []))
    return plat


# --------------------------------------------------------------------------
# Fichiers
# --------------------------------------------------------------------------

def _f6001(company, ctx):
    racine = ET.Element(SPEC['F6001']['racine'], Version=BUILDER_VERSION)
    _entete(racine, company, ctx['exercice'], ctx['date_from'], ctx['date_to'])
    corps = ET.SubElement(racine, 'Actifs')
    _rubriques(corps, _rubriques_du_cote(ctx['bilan'].get('actif')))
    ET.SubElement(racine, 'TotalActifs').text = _m(ctx['bilan'].get('total_actif'))
    return racine


def _f6002(company, ctx):
    racine = ET.Element(SPEC['F6002']['racine'], Version=BUILDER_VERSION)
    _entete(racine, company, ctx['exercice'], ctx['date_from'], ctx['date_to'])
    corps = ET.SubElement(racine, 'CapitauxPropresEtPassifs')
    _rubriques(corps, _rubriques_du_cote(ctx['bilan'].get('passif')))
    ET.SubElement(racine, 'TotalPassifs').text = _m(ctx['bilan'].get('total_passif'))
    return racine


def _f6003(company, ctx):
    racine = ET.Element(SPEC['F6003']['racine'], Version=BUILDER_VERSION)
    _entete(racine, company, ctx['exercice'], ctx['date_from'], ctx['date_to'])
    corps = ET.SubElement(racine, 'Rubriques')
    plates = []
    for section in ctx['resultat'].get('sections', []):
        plates.extend(section.get('rubriques', []))
    _rubriques(corps, plates, cle_montant='amount')
    return racine


def _f6004(company, ctx):
    racine = ET.Element(SPEC['F6004']['racine'], Version=BUILDER_VERSION)
    _entete(racine, company, ctx['exercice'], ctx['date_from'], ctx['date_to'])

    flux = ctx['flux']
    for section in flux['sections']:
        noeud = ET.SubElement(racine, 'Section', Code=section['key'])
        ET.SubElement(noeud, 'Libelle').text = section['label']
        _rubriques(noeud, section['lines'], cle_montant='amount')
        ET.SubElement(noeud, 'SousTotal').text = _m(section['subtotal'])

    ET.SubElement(racine, 'TresorerieOuverture').text = _m(flux['opening_cash'])
    ET.SubElement(racine, 'VariationTresorerie').text = _m(flux['net_change'])
    ET.SubElement(racine, 'TresorerieCloture').text = _m(flux['closing_cash'])
    return racine


def _f6005(company, ctx):
    racine = ET.Element(SPEC['F6005']['racine'], Version=BUILDER_VERSION)
    _entete(racine, company, ctx['exercice'], ctx['date_from'], ctx['date_to'])

    fiscal = ctx['fiscal']
    ET.SubElement(racine, 'ResultatComptable').text = _m(fiscal['accounting_result'])

    reint = ET.SubElement(racine, 'Reintegrations')
    for ligne in fiscal['reintegrations']:
        noeud = ET.SubElement(reint, 'Ligne')
        ET.SubElement(noeud, 'Libelle').text = ligne['label']
        ET.SubElement(noeud, 'Montant').text = _m(ligne['amount'])
    ET.SubElement(reint, 'Total').text = _m(fiscal['total_reintegrations'])

    deduc = ET.SubElement(racine, 'Deductions')
    for ligne in fiscal['deductions']:
        noeud = ET.SubElement(deduc, 'Ligne')
        ET.SubElement(noeud, 'Libelle').text = ligne['label']
        ET.SubElement(noeud, 'Montant').text = _m(ligne['amount'])
    ET.SubElement(deduc, 'Total').text = _m(fiscal['total_deductions'])

    ET.SubElement(racine, 'ResultatFiscal').text = _m(fiscal['tax_result'])
    ET.SubElement(racine, 'TauxImposition').text = str(fiscal['tax_rate'])
    ET.SubElement(racine, 'ImpotDu').text = _m(fiscal['tax_due'])
    return racine


def _f6006(company, ctx):
    racine = ET.Element(SPEC['F6006']['racine'], Version=BUILDER_VERSION)
    _entete(racine, company, ctx['exercice'], ctx['date_from'], ctx['date_to'])
    for note in ctx['notes'].get('notes', []):
        noeud = ET.SubElement(racine, 'Note', Code=str(note.get('key', '')))
        ET.SubElement(noeud, 'Titre').text = str(note.get('title', ''))

        # Les notes rédigées et celles à compléter portent des paragraphes ;
        # les notes chiffrées portent des lignes. Les deux formes coexistent
        # dans la liasse, et écraser l'une par l'autre perdrait la moitié
        # du contenu.
        for paragraphe in note.get('paragraphs', []) or []:
            ET.SubElement(noeud, 'Paragraphe').text = str(paragraphe)

        lignes = note.get('rows', []) or []
        if lignes:
            corps = ET.SubElement(noeud, 'Lignes')
            for ligne in lignes:
                entree = ET.SubElement(corps, 'Ligne')
                for cle, valeur in (ligne.items() if isinstance(ligne, dict)
                                    else enumerate(ligne)):
                    champ = ET.SubElement(entree, 'Champ', Nom=str(cle))
                    champ.text = str(valeur if valeur is not None else '')

        # Une note que seul celui qui arrête les comptes peut renseigner est
        # signalée comme telle : un dépôt qui la laisse vide doit se voir.
        if note.get('kind') == 'manual':
            noeud.set('ACompleter', 'true')
    return racine


BUILDERS = {
    'F6001': _f6001, 'F6002': _f6002, 'F6003': _f6003,
    'F6004': _f6004, 'F6005': _f6005, 'F6006': _f6006,
}


# --------------------------------------------------------------------------
# Assemblage
# --------------------------------------------------------------------------

def _controles(company, ctx):
    """Anomalies qui rendraient un dépôt douteux.

    Ce ne sont pas des erreurs de format mais des incohérences de fond : elles
    passeraient un contrôle de schéma et se feraient rejeter à l'examen. Mieux
    vaut les nommer avant le dépôt que les découvrir après.
    """
    erreurs = []
    if not getattr(company, 'tax_id', None):
        erreurs.append("Matricule fiscal absent de la fiche société.")

    if not ctx['bilan'].get('is_balanced', True):
        ecart_bilan = Decimal(str(ctx['bilan'].get('ecart') or 0))
        erreurs.append(
            f"Bilan déséquilibré de {ecart_bilan:.3f} : actif et passif ne se "
            "rejoignent pas.")

    flux = ctx['flux']
    ecart = (Decimal(flux['closing_cash'])
             - Decimal(flux['ledger_closing_cash']))
    if abs(ecart) > Decimal('0.010'):
        erreurs.append(
            "Flux de trésorerie non bouclés : la clôture calculée par les flux "
            f"s'écarte de {ecart:.3f} du solde des comptes de trésorerie.")

    if not ctx['fiscal']['adjustments_entered']:
        erreurs.append(
            "Aucun retraitement fiscal saisi : le résultat fiscal est identique "
            "au résultat comptable, ce qui est rarement exact.")
    return erreurs


def build(company, date_from=None, date_to=None, strict=False):
    """Produit les six fichiers XML de la liasse.

    ``strict`` refuse de produire si un contrôle de cohérence échoue. Par
    défaut on produit quand même, en remontant les anomalies : un comptable
    veut voir le fichier pour comprendre ce qui cloche, pas se heurter à un mur.
    """
    from django.utils import timezone

    if date_from is None or date_to is None:
        debut, fin, _ = bilan_sce.fiscal_year_bounds(company, timezone.localdate())
        date_from = date_from or debut
        date_to = date_to or fin

    _, _, exercice = bilan_sce.fiscal_year_bounds(company, date_to)

    ctx = {
        'exercice': exercice,
        'date_from': date_from.isoformat(),
        'date_to': date_to.isoformat(),
        'bilan': bilan_sce.build(company, date_to),
        'resultat': resultat_sce.build(company, date_from, date_to),
        'flux': flux_tresorerie.build(company, date_from, date_to),
        'fiscal': resultat_fiscal.build(company, date_from, date_to),
        'notes': notes_sce.build(company, date_from, date_to),
    }

    anomalies = _controles(company, ctx)
    if strict and anomalies:
        raise LiasseValidationError(anomalies)

    matricule = str(getattr(company, 'tax_id', '') or company.pk).replace('/', '')
    fichiers = []
    for code, builder in BUILDERS.items():
        racine = builder(company, ctx)
        xml = ET.tostring(racine, encoding='utf-8', xml_declaration=True)
        fichiers.append({
            'code': code,
            'label': SPEC[code]['libelle'],
            'filename': f'{code}_{matricule}_{date_to.strftime("%Y%m%d")}.xml',
            'content': xml,
        })

    return {
        'company': company.name,
        'fiscal_year': exercice,
        'date_from': ctx['date_from'],
        'date_to': ctx['date_to'],
        'files': fichiers,
        'warnings': anomalies,
        # Faux tant que la structure n'a pas été confrontée au XSD officiel.
        # C'est une information, pas une formalité : personne ne doit déposer
        # un fichier en croyant qu'il a été validé.
        'schema_validated': False,
        'builder_version': BUILDER_VERSION,
    }

# backend/apps/accounting/services/flux_tresorerie.py
"""
État des flux de trésorerie au format SCE tunisien (NC 01), méthode directe.

C'est le troisième état obligatoire de la liasse, après le bilan et l'état de
résultat, et le seul que personne ne sait produire sans le reconstruire à la
main : il ne se lit nulle part dans la balance, parce qu'il ne décrit pas des
soldes mais des **mouvements de caisse**.

La méthode est directe, comme le veut le modèle de référence tunisien : on
présente les encaissements et décaissements réels, pas le résultat retraité.

**Comment il est calculé.** Chaque écriture qui touche un compte de trésorerie
(classe 5) est reprise, et sa contrepartie décide de la rubrique : un
mouvement de banque en face d'un compte client est un encaissement
d'exploitation, en face d'un compte d'immobilisation un décaissement
d'investissement, en face d'un emprunt un flux de financement. C'est la seule
méthode qui parte du grand livre sans rien demander de plus à l'utilisateur.

**Sa limite, et pourquoi elle est assumée.** Une écriture dont la contrepartie
est elle-même un compte de trésorerie (virement de caisse à banque) est un
mouvement interne : elle est écartée, sinon elle gonflerait les deux colonnes
d'un montant qui n'a jamais quitté l'entreprise. Et une écriture complexe dont
la contrepartie porte plusieurs natures est ventilée au prorata des montants,
ce qui est exact tant que l'écriture est bien construite.
"""
from collections import OrderedDict
from decimal import Decimal

from apps.accounting.chart_of_accounts import longest_prefix as _longest_prefix
from apps.accounting.models import JournalEntryLine
from apps.accounting.services.bilan_sce import fiscal_year_bounds

ZERO = Decimal('0.000')

# Classes de comptes qui *sont* la trésorerie. 53 caisse, 532 banque, 54 régies.
# Le 5 en général, à l'exception des concours bancaires (519) qui sont un passif
# de financement et non une liquidité disponible.
TRESORERIE_PREFIXES = ('53', '532', '54', '51')
CONCOURS_PREFIXES = ('519',)

# Contrepartie -> rubrique de flux. L'ordre compte : le préfixe le plus long
# l'emporte, ce qui permet d'extraire 164 (emprunts) de la classe 1.
CLASSIFICATION = OrderedDict([
    # --- Financement ---
    ('10', ('financement', 'capital')),          # capital
    ('101', ('financement', 'capital')),
    ('106', ('financement', 'capital')),
    ('108', ('financement', 'capital')),
    ('11', ('financement', 'capital')),          # report à nouveau
    ('16', ('financement', 'emprunts')),         # emprunts et dettes assimilées
    ('164', ('financement', 'emprunts')),
    ('17', ('financement', 'emprunts')),
    ('457', ('financement', 'dividendes')),      # associés — dividendes à payer

    # --- Investissement ---
    ('20', ('investissement', 'acquisitions')),  # immobilisations incorporelles
    ('21', ('investissement', 'acquisitions')),  # corporelles
    ('22', ('investissement', 'acquisitions')),
    ('23', ('investissement', 'acquisitions')),  # en cours
    ('26', ('investissement', 'financieres')),   # participations
    ('27', ('investissement', 'financieres')),
    ('404', ('investissement', 'acquisitions')),  # fournisseurs d'immobilisations
    ('462', ('investissement', 'cessions')),     # créances sur cessions d'immo

    # --- Exploitation ---
    ('40', ('exploitation', 'fournisseurs')),
    ('401', ('exploitation', 'fournisseurs')),
    ('41', ('exploitation', 'clients')),
    ('411', ('exploitation', 'clients')),
    ('42', ('exploitation', 'personnel')),
    ('43', ('exploitation', 'social')),
    ('44', ('exploitation', 'etat')),
    ('45', ('exploitation', 'autres')),
    ('46', ('exploitation', 'autres')),
    ('47', ('exploitation', 'autres')),
    ('48', ('exploitation', 'autres')),
    ('6', ('exploitation', 'charges')),          # charges payées directement
    ('7', ('exploitation', 'produits')),         # produits encaissés directement
])

# Libellés du modèle NC 01, dans l'ordre de présentation.
RUBRIQUES = OrderedDict([
    ('exploitation', [
        ('clients', "Encaissements reçus des clients"),
        ('produits', "Autres encaissements d'exploitation"),
        ('fournisseurs', "Décaissements versés aux fournisseurs"),
        ('personnel', "Décaissements versés au personnel"),
        ('social', "Décaissements — organismes sociaux"),
        ('etat', "Impôts et taxes versés"),
        ('charges', "Autres décaissements d'exploitation"),
        ('autres', "Autres flux d'exploitation"),
    ]),
    ('investissement', [
        ('acquisitions', "Décaissements — acquisitions d'immobilisations"),
        ('cessions', "Encaissements — cessions d'immobilisations"),
        ('financieres', "Flux sur immobilisations financières"),
    ]),
    ('financement', [
        ('capital', "Encaissements — apports en capital"),
        ('emprunts', "Encaissements et remboursements d'emprunts"),
        ('dividendes', "Dividendes versés"),
    ]),
])

SECTION_LABELS = {
    'exploitation': "Flux de trésorerie liés à l'exploitation",
    'investissement': "Flux de trésorerie liés aux activités d'investissement",
    'financement': "Flux de trésorerie liés aux activités de financement",
}



def _est_tresorerie(code):
    if any(code.startswith(p) for p in CONCOURS_PREFIXES):
        return False
    return any(code.startswith(p) for p in TRESORERIE_PREFIXES)


def _lignes_par_ecriture(company, date_from, date_to):
    """Écritures comptabilisées de la période, groupées par pièce."""
    lignes = (JournalEntryLine.objects
              .filter(entry__company=company, entry__is_posted=True,
                      entry__date__gte=date_from, entry__date__lte=date_to)
              .select_related('account', 'entry')
              .order_by('entry_id'))
    groupes = OrderedDict()
    for ligne in lignes:
        groupes.setdefault(ligne.entry_id, []).append(ligne)
    return groupes


def build(company, date_from=None, date_to=None):
    """État des flux de trésorerie de la période.

    Sans bornes, l'exercice en cours est retenu — c'est la seule période pour
    laquelle l'état a un sens réglementaire.
    """
    if date_from is None or date_to is None:
        from django.utils import timezone

        debut, fin, _ = fiscal_year_bounds(company, timezone.localdate())
        date_from = date_from or debut
        date_to = date_to or fin

    totaux = {section: {cle: ZERO for cle, _ in rubriques}
              for section, rubriques in RUBRIQUES.items()}
    non_classes = ZERO
    mouvements_internes = 0

    for lignes in _lignes_par_ecriture(company, date_from, date_to).values():
        tresorerie = [l for l in lignes if _est_tresorerie(l.account.code)]
        if not tresorerie:
            continue

        contreparties = [l for l in lignes if not _est_tresorerie(l.account.code)]
        if not contreparties:
            # Virement interne (caisse vers banque) : rien n'est entré ni sorti
            # de l'entreprise. Le compter gonflerait les deux colonnes d'un
            # montant qui n'a jamais bougé.
            mouvements_internes += 1
            continue

        # Variation nette de trésorerie portée par cette écriture.
        variation = sum(
            ((l.debit or ZERO) - (l.credit or ZERO) for l in tresorerie), ZERO)
        if not variation:
            continue

        # Ventilation au prorata des contreparties : exact tant que l'écriture
        # est bien construite, et honnête quand elle mêle plusieurs natures.
        poids = [abs((l.debit or ZERO) - (l.credit or ZERO)) for l in contreparties]
        total_poids = sum(poids, ZERO)
        if not total_poids:
            non_classes += variation
            continue

        for ligne, part in zip(contreparties, poids):
            quote_part = variation * part / total_poids
            cible = _longest_prefix(ligne.account.code, CLASSIFICATION)
            if cible is None:
                non_classes += quote_part
                continue
            section, rubrique = cible
            totaux[section][rubrique] += quote_part

    # --- Trésorerie de début et de fin ---
    ouverture = _solde_tresorerie(company, date_from, avant=True)
    variation_totale = sum(
        (montant for section in totaux.values() for montant in section.values()),
        ZERO) + non_classes
    cloture = ouverture + variation_totale

    sections = []
    for section, rubriques in RUBRIQUES.items():
        lignes_section = [
            {'key': cle, 'label': libelle, 'amount': str(_q(totaux[section][cle]))}
            for cle, libelle in rubriques
            if totaux[section][cle]
        ]
        sous_total = sum((totaux[section][cle] for cle, _ in rubriques), ZERO)
        sections.append({
            'key': section,
            'label': SECTION_LABELS[section],
            'lines': lignes_section,
            'subtotal': str(_q(sous_total)),
        })

    return {
        'company': company.name,
        'date_from': date_from.isoformat(),
        'date_to': date_to.isoformat(),
        'sections': sections,
        'unclassified': str(_q(non_classes)),
        'internal_transfers': mouvements_internes,
        'opening_cash': str(_q(ouverture)),
        'net_change': str(_q(variation_totale)),
        'closing_cash': str(_q(cloture)),
        # Contrôle de bouclage : l'état est juste si la trésorerie de clôture
        # calculée par les flux égale le solde réel des comptes de trésorerie.
        # Un écart signale une écriture mal construite, pas une erreur d'arrondi.
        'ledger_closing_cash': str(_q(_solde_tresorerie(company, date_to, avant=False))),
    }


def _solde_tresorerie(company, borne, avant):
    """Solde des comptes de trésorerie à une date.

    ``avant`` exclut la date elle-même : c'est ce qu'il faut pour une ouverture
    d'exercice, dont le premier jour appartient déjà à la période.
    """
    qs = JournalEntryLine.objects.filter(
        entry__company=company, entry__is_posted=True)
    qs = qs.filter(entry__date__lt=borne) if avant else qs.filter(entry__date__lte=borne)

    solde = ZERO
    for ligne in qs.select_related('account'):
        if _est_tresorerie(ligne.account.code):
            solde += (ligne.debit or ZERO) - (ligne.credit or ZERO)
    return solde


def _q(valeur):
    return Decimal(valeur or 0).quantize(Decimal('0.001'))

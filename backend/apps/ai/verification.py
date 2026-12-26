# backend/apps/ai/verification.py
"""Garde-fou : aucun montant inventé ne doit atteindre l'utilisateur.

Le problème, mesuré et reproductible : le dinar s'écrit avec trois décimales
(les millimes), convention rare. Un modèle entraîné majoritairement sur des
devises à deux décimales déplace la virgule d'un cran et multiplie le montant
par dix — « 241 360,108 DT » devient « 2 413 601,10 TND ». Systématique, sur
tous les montants, sans que rien ne signale l'erreur.

Deux approches ont échoué avant celle-ci : envoyer les montants déjà formatés,
puis l'instruire de les recopier. Un modèle de 3 milliards de paramètres ne
tient pas cette contrainte de façon fiable.

D'où ce module : plutôt que d'espérer que le modèle recopie juste, on VÉRIFIE.
Tout montant présent dans la prose est comparé à ceux réellement calculés ; ce
qui ne correspond à rien est remplacé par un renvoi au tableau. La règle est
volontairement asymétrique — mieux vaut une réponse qui renvoie au tableau
qu'une réponse qui affirme un chiffre faux.

Le contrôle ne porte QUE sur les montants (nombre suivi de DT/TND/dinars) :
les effectifs, les jours de retard et les dates ne sont pas concernés.
"""
import logging
import re
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)


def _ajouter(ensemble, valeur):
    if valeur is not None:
        ensemble.add(valeur)

# Un nombre suivi d'une marque monétaire. Accepte les espaces (fine, insécable
# ou normale) comme séparateur de milliers, la virgule ou le point en décimale.
_MONTANT = re.compile(
    r'(?<![\w.,])(\d[\d\s  .,]*\d|\d)\s*(DT|TND|dinars?|د\.ت)\b',
    re.IGNORECASE,
)

REMPLACEMENT = '(montant exact affiché ci-dessous)'


def _valeur(texte):
    """Convertit un montant écrit en nombre : « 241 360,108 » -> Decimal('241360.108').

    On compare des VALEURS, pas des suites de chiffres. C'est la leçon d'un
    faux négatif observé : « 241 360,108 » et « 241 360 108 » ont exactement les
    mêmes chiffres mais valent mille fois l'un l'autre. Le second est ce que le
    modèle écrit quand il prend la virgule des millimes pour un séparateur de
    milliers — précisément l'erreur à attraper.

    Les espaces (fine, insécable, normale) sont des séparateurs de milliers ; la
    virgule, ou le point s'il n'y a pas de virgule, marque les décimales.
    """
    brut = re.sub(r'[\s  ]', '', str(texte))
    if ',' in brut:
        brut = brut.replace('.', '').replace(',', '.')
    else:
        # Un point n'est décimal que s'il ne reste que 1 à 3 chiffres après lui ;
        # sinon c'est un séparateur de milliers à l'anglaise.
        entier, point, frac = brut.rpartition('.')
        brut = f'{entier.replace(".", "")}.{frac}' if point and 1 <= len(frac) <= 3 else brut.replace('.', '')
    try:
        return Decimal(brut)
    except (InvalidOperation, ValueError):
        return None


def montants_connus(donnees):
    """Suites de chiffres de tous les montants réellement calculés.

    Parcourt récursivement les résultats d'outils : les montants y sont des
    chaînes déjà formatées (voir ``apps.ai.tools._dt``), mais on accepte aussi
    les nombres au cas où un outil en renvoie.
    """
    connus = set()

    def parcourir(valeur):
        if isinstance(valeur, dict):
            for v in valeur.values():
                parcourir(v)
        elif isinstance(valeur, (list, tuple)):
            for v in valeur:
                parcourir(v)
        elif isinstance(valeur, str):
            for brut, _ in _MONTANT.findall(valeur):
                _ajouter(connus, _valeur(brut))
        elif isinstance(valeur, (int, float)):
            _ajouter(connus, _valeur(valeur))

    for entree in donnees or []:
        parcourir(entree.get('resultat'))
    return connus


def verifier_montants(reponse, donnees):
    """Neutralise les montants de ``reponse`` absents de ``donnees``.

    Retourne ``(texte_corrige, montants_faux)``. Une liste non vide signifie
    que le modèle a inventé : l'appelant peut le signaler à l'utilisateur.
    """
    if not reponse:
        return reponse, []

    connus = montants_connus(donnees)
    faux = []

    def remplacer(m):
        brut = m.group(0)
        if _valeur(m.group(1)) in connus:
            return brut
        faux.append(brut.strip())
        return REMPLACEMENT

    corrige = _MONTANT.sub(remplacer, reponse)

    if faux:
        logger.warning(
            "Montants inventés par le modèle, neutralisés : %s", ', '.join(faux[:5]),
        )
    return corrige, faux


# --------------------------------------------------------------------------- #
# « C'est fait » — l'affirmation la plus dangereuse que le modèle puisse écrire
# --------------------------------------------------------------------------- #
"""
Un échange de chat n'écrit RIEN. ``run_agent`` prépare des propositions ; seule
la confirmation explicite, sur un autre point d'entrée, exécute quoi que ce
soit. Donc toute annonce d'achèvement dans une réponse de chat est fausse **par
construction** — ce n'est pas une heuristique, c'est une propriété du code.

Observé en production : sollicité pour une tournée que le serveur avait refusée,
le modèle a inventé un tableau de sites, annoncé « la tournée a été planifiée
avec succès », puis confirmé « oui, les passages ont été créés ». Rien n'existait.
L'utilisateur est reparti en croyant son planning posé.

La consigne « n'affirme pas que c'est fait » figure deux fois dans le message
système. Elle n'a pas tenu — exactement comme la consigne de recopier les
montants n'avait pas tenu. D'où ce second contrôle, bâti sur le même principe :
on ne fait pas confiance, on vérifie.
"""

# Tournures à la PREMIÈRE PERSONNE : jamais légitimes, puisque l'assistant n'agit
# jamais lui-même. Contrôlées dans tous les cas.
_ACTION_PREMIERE_PERSONNE = re.compile(
    r"(?:je\s+viens\s+de\s+|j'ai\s+(?:bien\s+|donc\s+)?)"
    r"(?:cr[ée]{2}|planifi|enregistr|ajout|envoy|sais|valid|suppim|supprim)\w*",
    re.IGNORECASE,
)

# Tournures IMPERSONNELLES : « ont été créés » peut décrire des données lues
# (« 5 devis ont été envoyés ce mois-ci »). Contrôlées uniquement quand une
# action d'écriture a réellement été tentée dans l'échange.
_ACTION_IMPERSONNELLE = re.compile(
    r"(?:(?:a|ont|est|sont)\s+(?:bien\s+|d[ée]j[àa]\s+)?(?:été\s+)?"
    r"(?:cr[ée]{2}|planifi|enregistr|ajout|valid)\w*"
    r"(?:\s+avec\s+succ[èe]s)?"
    r"|c'est\s+fait"
    r"|avec\s+succ[èe]s)",
    re.IGNORECASE,
)

REMPLACEMENT_ACTION = '[rien n\'a été créé]'

MENTION_EN_ATTENTE = (
    "\n\n⚠️ Rien n'a encore été créé. La proposition ci-dessous attend votre "
    "confirmation explicite."
)
MENTION_RIEN_FAIT = (
    "\n\n⚠️ Aucune action n'a été effectuée, et rien n'a été enregistré."
)


def verifier_action_annoncee(reponse, action_tentee=False, proposition_en_attente=False):
    """Neutralise toute annonce d'écriture accomplie.

    ``action_tentee`` : un outil d'écriture a été appelé pendant l'échange —
    qu'il ait produit une proposition ou un refus. Élargit le contrôle aux
    tournures impersonnelles, qui seraient ambiguës dans une réponse de lecture.

    ``proposition_en_attente`` : une proposition a bien été préparée, donc le
    message de rattrapage invite à confirmer plutôt qu'à recommencer.

    Retourne ``(texte_corrige, a_menti)``.
    """
    if not reponse:
        return reponse, False

    motifs = [_ACTION_PREMIERE_PERSONNE]
    if action_tentee:
        motifs.append(_ACTION_IMPERSONNELLE)

    menti = False
    corrige = reponse
    for motif in motifs:
        corrige, remplacements = motif.subn(REMPLACEMENT_ACTION, corrige)
        menti = menti or bool(remplacements)

    if menti:
        logger.warning(
            "Le modèle a annoncé une écriture qui n'a pas eu lieu : %r", reponse[:300],
        )
        corrige += MENTION_EN_ATTENTE if proposition_en_attente else MENTION_RIEN_FAIT
    return corrige, menti

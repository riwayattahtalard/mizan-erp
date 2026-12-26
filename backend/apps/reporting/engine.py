# backend/apps/reporting/engine.py
"""
Exécution d'un rapport.

Tout se passe **en base**, jamais en Python : filtrer, regrouper et trier une
liste de dix mille lignes en mémoire fonctionne en démonstration et s'effondre
en production. C'est aussi ce qui impose de traduire les opérateurs en lookups
ORM plutôt que de réutiliser l'évaluateur du moteur d'automatisation, qui
travaille, lui, sur un objet déjà chargé.

Deux refus tiennent la sécurité du module :

* **une colonne inconnue du jeu de données n'est jamais interrogée.** Sans ce
  contrôle, ``password`` ou ``portal_token`` deviendraient des noms de colonne
  valides, et le rapport un canal d'exfiltration ;
* **le filtre de société vient du jeu de données**, pas de l'utilisateur.
"""
from decimal import Decimal

from django.db.models import Avg, Count, Max, Min, Q, Sum

from apps.reporting import registry

# Opérateur -> suffixe de lookup ORM. Les deux opérateurs de vacuité n'ont pas
# de suffixe : ils se construisent autrement (isnull + chaîne vide).
LOOKUPS = {
    'eq': '', 'ne': '', 'gt': '__gt', 'gte': '__gte',
    'lt': '__lt', 'lte': '__lte',
    'contains': '__icontains', 'in': '__in',
}
SANS_VALEUR = ('empty', 'not_empty')

AGREGATS = {'sum': Sum, 'avg': Avg, 'count': Count, 'min': Min, 'max': Max}


class ReportError(Exception):
    """Rapport impossible à exécuter."""


def _filtre(dataset, condition):
    """Traduit une condition en ``Q``, ou lève si le champ est inconnu."""
    cle = condition.get('field')
    colonne = dataset.column(cle)
    if colonne is None:
        raise ReportError(f"« {cle} » n'est pas une colonne de {dataset.label}.")

    op = condition.get('op', 'eq')
    chemin = colonne.orm_path

    if op == 'empty':
        return Q(**{f'{chemin}__isnull': True}) | Q(**{chemin: ''})
    if op == 'not_empty':
        return ~(Q(**{f'{chemin}__isnull': True}) | Q(**{chemin: ''}))

    if op not in LOOKUPS:
        raise ReportError(f'Opérateur inconnu : {op}.')

    valeur = condition.get('value')
    if op == 'in' and not isinstance(valeur, (list, tuple)):
        valeur = [v.strip() for v in str(valeur).split(',') if v.strip()]

    condition_q = Q(**{f'{chemin}{LOOKUPS[op]}': valeur})
    return ~condition_q if op == 'ne' else condition_q


def run(definition, company_id, extra_filters=None, limit=None):
    """Exécute un rapport et renvoie lignes, colonnes et totaux."""
    dataset = registry.get(definition.dataset)
    if dataset is None:
        raise ReportError(
            f"Jeu de données inconnu : {definition.dataset}. "
            "L'application qui le fournissait a peut-être été retirée.")

    qs = dataset.base_queryset(company_id)

    for condition in (definition.filters or []) + list(extra_filters or []):
        if condition.get('field'):
            qs = qs.filter(_filtre(dataset, condition))

    cles = list(definition.columns or dataset.default_columns
                or [c.key for c in dataset.columns[:6]])
    colonnes = []
    for cle in cles:
        colonne = dataset.column(cle)
        if colonne is None:
            raise ReportError(f"« {cle} » n'est pas une colonne de {dataset.label}.")
        colonnes.append(colonne)

    plafond = min(limit or definition.limit or 500, 5000)

    if definition.group_by:
        return _grouper(dataset, definition, qs, plafond)
    return _lister(dataset, definition, qs, colonnes, plafond)


def _lister(dataset, definition, qs, colonnes, plafond):
    """Rapport détaillé : une ligne par enregistrement."""
    chemins = [c.orm_path for c in colonnes]

    tri = definition.sort_by or ''
    if tri:
        colonne_tri = dataset.column(tri)
        if colonne_tri is None:
            raise ReportError(f"Tri sur une colonne inconnue : {tri}.")
        qs = qs.order_by(
            f"{'-' if definition.sort_desc else ''}{colonne_tri.orm_path}")

    total_lignes = qs.count()
    lignes = list(qs.values(*chemins)[:plafond])

    # Les totaux ne portent que sur les colonnes déclarées agrégeables :
    # additionner des taux de TVA produit un nombre qui ne veut rien dire.
    totaux = {}
    for colonne in colonnes:
        if colonne.aggregatable:
            valeur = qs.aggregate(t=Sum(colonne.orm_path))['t']
            totaux[colonne.key] = str(valeur if valeur is not None else Decimal('0'))

    return {
        'dataset': dataset.key,
        'dataset_label': dataset.label,
        'columns': [{'key': c.key, 'label': c.label, 'kind': c.kind,
                     'aggregatable': c.aggregatable} for c in colonnes],
        'rows': [_normaliser(dict(zip([c.key for c in colonnes],
                                      [ligne[c.orm_path] for c in colonnes])))
                 for ligne in lignes],
        'totals': totaux,
        'row_count': len(lignes),
        'total_rows': total_lignes,
        # Vrai quand le plafond a coupé : sans ce signal, un rapport tronqué se
        # lit comme un rapport complet, et les totaux paraissent faux.
        'truncated': total_lignes > len(lignes),
        'grouped': False,
    }


def _grouper(dataset, definition, qs, plafond):
    """Rapport agrégé : une ligne par valeur du champ de regroupement."""
    groupe = dataset.column(definition.group_by)
    if groupe is None:
        raise ReportError(
            f"Regroupement sur une colonne inconnue : {definition.group_by}.")

    annotations = {'_count': Count('id')}
    colonnes_sortie = [
        {'key': groupe.key, 'label': groupe.label, 'kind': groupe.kind,
         'aggregatable': False},
        {'key': '_count', 'label': 'Nombre', 'kind': 'number', 'aggregatable': True},
    ]

    for agregat in (definition.aggregates or []):
        colonne = dataset.column(agregat.get('field'))
        fonction = AGREGATS.get(agregat.get('function', 'sum'))
        if colonne is None or fonction is None:
            continue
        if not colonne.aggregatable:
            raise ReportError(
                f"« {colonne.label} » ne s'agrège pas : additionner cette "
                "colonne produirait un nombre sans signification.")
        alias = f"{agregat['function']}_{colonne.key}"
        annotations[alias] = fonction(colonne.orm_path)
        colonnes_sortie.append({
            'key': alias,
            'label': f"{agregat['function'].upper()} {colonne.label}",
            'kind': 'number', 'aggregatable': True,
        })

    lignes = qs.values(groupe.orm_path).annotate(**annotations)

    tri = definition.sort_by or '_count'
    if tri not in annotations and tri != groupe.key:
        tri = '_count'
    ordre = tri if tri in annotations else groupe.orm_path
    lignes = lignes.order_by(f"{'-' if definition.sort_desc else ''}{ordre}")

    resultat = []
    for ligne in lignes[:plafond]:
        sortie = {groupe.key: ligne[groupe.orm_path]}
        for cle in annotations:
            sortie[cle] = ligne.get(cle)
        resultat.append(_normaliser(sortie))

    totaux = {}
    for colonne in colonnes_sortie[1:]:
        somme = sum((Decimal(str(l[colonne['key']] or 0)) for l in resultat), Decimal('0'))
        totaux[colonne['key']] = str(somme)

    return {
        'dataset': dataset.key,
        'dataset_label': dataset.label,
        'columns': colonnes_sortie,
        'rows': resultat,
        'totals': totaux,
        'row_count': len(resultat),
        'total_rows': len(resultat),
        'truncated': False,
        'grouped': True,
        'group_by': groupe.key,
    }


def _normaliser(ligne):
    """Rend les valeurs sérialisables sans perdre la précision décimale."""
    sortie = {}
    for cle, valeur in ligne.items():
        if isinstance(valeur, Decimal):
            sortie[cle] = str(valeur)
        elif hasattr(valeur, 'isoformat'):
            sortie[cle] = valeur.isoformat()
        else:
            sortie[cle] = valeur
    return sortie

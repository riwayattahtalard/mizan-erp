"""
Validation des valeurs saisies dans les champs personnalisés.

Une colonne JSON sans contrôle devient un dépotoir : on y trouve six mois plus
tard des dates au format américain, des nombres écrits en toutes lettres et des
clés inventées par un client d'API. Tout ce qui entre dans ``custom_data``
passe donc par ``clean``, qui refuse ce qui ne correspond à aucune définition
de la société et convertit le reste dans un type stable.
"""
from decimal import Decimal, InvalidOperation

from django.utils.dateparse import parse_date
from rest_framework import serializers

from apps.customfields.models import CustomFieldDefinition

MAX_TEXT = 2000


def definitions(company_id, target, actives_only=False):
    qs = CustomFieldDefinition.objects.filter(company_id=company_id, target=target)
    if actives_only:
        qs = qs.filter(is_active=True)
    return qs.order_by('position', 'id')


def _coerce(definition, value):
    """Convertit une valeur brute dans le type du champ, ou lève une erreur."""
    kind = definition.field_type

    if kind in ('text', 'textarea'):
        texte = str(value)
        if len(texte) > MAX_TEXT:
            raise ValueError(f'texte trop long (max {MAX_TEXT} caractères)')
        return texte

    if kind == 'number':
        try:
            nombre = Decimal(str(value))
        except (InvalidOperation, ValueError):
            raise ValueError('nombre attendu')
        # Stocké comme nombre JSON : c'est ce qui permet de trier et de filtrer
        # dessus. Les montants en millimes restent l'affaire des vrais champs
        # monétaires, où la précision décimale est garantie.
        return int(nombre) if nombre == nombre.to_integral_value() else float(nombre)

    if kind == 'date':
        jour = parse_date(str(value))
        if jour is None:
            raise ValueError('date attendue au format AAAA-MM-JJ')
        return jour.isoformat()

    if kind == 'boolean':
        if isinstance(value, bool):
            return value
        if str(value).lower() in ('true', '1', 'oui'):
            return True
        if str(value).lower() in ('false', '0', 'non'):
            return False
        raise ValueError('oui ou non attendu')

    if kind == 'choice':
        if str(value) not in [str(c) for c in definition.choices]:
            raise ValueError(f'valeur hors de la liste : {", ".join(map(str, definition.choices))}')
        return str(value)

    if kind == 'multichoice':
        if not isinstance(value, (list, tuple)):
            raise ValueError('liste de valeurs attendue')
        permises = [str(c) for c in definition.choices]
        retenues = []
        for element in value:
            if str(element) not in permises:
                raise ValueError(f'valeur hors de la liste : {element}')
            retenues.append(str(element))
        return retenues

    raise ValueError('type de champ inconnu')


def _is_empty(value):
    return value is None or value == '' or value == []


def clean(company_id, target, raw):
    """Valide un dictionnaire de valeurs contre les définitions de la société.

    Les champs obligatoires ne sont exigés que lorsque ``custom_data`` est
    présent dans la requête : c'est le signal qu'un formulaire complet est
    soumis. Sans cette nuance, toute modification partielle d'une fiche — un
    changement de téléphone par l'API — échouerait sur un champ personnalisé
    qu'elle ne touche pas.
    """
    if raw in (None, ''):
        return {}
    if not isinstance(raw, dict):
        raise serializers.ValidationError("Format attendu : un objet clé/valeur.")

    # Les définitions inactives restent acceptées : une fiche rouverte pour
    # correction ne doit pas perdre une valeur saisie du temps où le champ
    # servait encore.
    par_cle = {d.key: d for d in definitions(company_id, target)}

    inconnues = set(raw) - set(par_cle)
    if inconnues:
        raise serializers.ValidationError({
            cle: "Ce champ personnalisé n'existe pas pour cette fiche."
            for cle in sorted(inconnues)
        })

    erreurs, propre = {}, {}
    for cle, definition in par_cle.items():
        if cle not in raw:
            continue
        valeur = raw[cle]
        if _is_empty(valeur):
            # Vider un champ est une action légitime ; on ne conserve pas la
            # clé, pour que ``custom_data`` ne se remplisse pas de nulls.
            if definition.is_required and definition.is_active:
                erreurs[cle] = f'« {definition.label} » est obligatoire.'
            continue
        try:
            propre[cle] = _coerce(definition, valeur)
        except ValueError as exc:
            erreurs[cle] = f'« {definition.label} » : {exc}.'

    for cle, definition in par_cle.items():
        if definition.is_required and definition.is_active and cle not in raw:
            erreurs.setdefault(cle, f'« {definition.label} » est obligatoire.')

    if erreurs:
        raise serializers.ValidationError(erreurs)
    return propre

"""
Numérotation des pièces : « 25/001551 », « DEV25/000042 », « TK25/0007 »…

Chaque module avait sa copie du même algorithme (dernier numéro du préfixe,
``split('/')[1] + 1``), avec trois défauts selon les copies :

- **pas de verrou** : deux validations simultanées calculaient le même numéro
  et la seconde tombait en erreur d'unicité (500) ;
- **tri alphabétique** : passé ``9999`` sur 4 chiffres, ``BC25/9999`` reste
  « le plus grand » devant ``BC25/10000`` et la série boucle sur un doublon ;
- **repli à 1** : un numéro mal formé (import, saisie) relançait la série à 1.

Ici le verrou porte sur la ligne de la société : il sérialise les
numérotations d'une même société, sans gêner les autres, et fonctionne même
quand le préfixe n'a encore aucune pièce (rien à verrouiller côté pièces).
Il dure jusqu'à la fin de la transaction : l'appelant doit donc enregistrer
la pièce dans la même transaction (``with transaction.atomic(): ... save()``).
"""
from django.db import transaction


def next_number(model, field, prefix, *, company_id, width):
    """Prochain numéro ``{prefix}{n:0{width}d}`` pour cette société.

    ``n`` est le plus grand entier déjà utilisé après ``prefix``, plus un. Les
    numéros dont la suite n'est pas un entier sont ignorés plutôt que de
    relancer la série.
    """
    from apps.companies.models import Company

    with transaction.atomic():
        Company.objects.select_for_update().filter(pk=company_id).first()
        existants = (model.objects
                     .filter(company_id=company_id, **{f'{field}__startswith': prefix})
                     .values_list(field, flat=True))
        dernier = 0
        for numero in existants:
            suite = numero[len(prefix):]
            if suite.isdigit():
                dernier = max(dernier, int(suite))
    return f'{prefix}{dernier + 1:0{width}d}'

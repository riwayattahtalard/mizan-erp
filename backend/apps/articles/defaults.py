"""
Unités de mesure par défaut.

Chaque société est initialisée avec ce jeu d'unités courantes (poids, volume,
longueur, temps...) afin que l'utilisateur puisse simplement les sélectionner à
la création d'un article, tout en gardant la possibilité d'en ajouter d'autres.
"""

# Ordre = ordre d'affichage souhaité dans le sélecteur.
DEFAULT_UNITS = [
    # Unité / conditionnement
    {'name': 'Pièce', 'category': 'Unité', 'type': 'Référence'},
    {'name': 'Unité', 'category': 'Unité', 'type': 'Référence'},
    {'name': 'Forfait', 'category': 'Unité', 'type': 'Service'},
    {'name': 'Lot', 'category': 'Unité', 'type': 'Regroupement'},
    {'name': 'Paquet', 'category': 'Unité', 'type': 'Emballage'},
    {'name': 'Carton', 'category': 'Unité', 'type': 'Emballage'},
    # Poids
    {'name': 'Kilogramme', 'category': 'Poids', 'type': 'Physique'},
    {'name': 'Gramme', 'category': 'Poids', 'type': 'Physique'},
    {'name': 'Tonne', 'category': 'Poids', 'type': 'Physique'},
    # Volume
    {'name': 'Litre', 'category': 'Volume', 'type': 'Physique'},
    {'name': 'Millilitre', 'category': 'Volume', 'type': 'Physique'},
    {'name': 'Mètre cube', 'category': 'Volume', 'type': 'Physique'},
    # Longueur
    {'name': 'Mètre', 'category': 'Longueur', 'type': 'Physique'},
    {'name': 'Centimètre', 'category': 'Longueur', 'type': 'Physique'},
    {'name': 'Millimètre', 'category': 'Longueur', 'type': 'Physique'},
    {'name': 'Kilomètre', 'category': 'Longueur', 'type': 'Physique'},
    # Surface
    {'name': 'Mètre carré', 'category': 'Surface', 'type': 'Physique'},
    # Temps
    {'name': 'Heure', 'category': 'Temps', 'type': 'Service'},
    {'name': 'Jour', 'category': 'Temps', 'type': 'Service'},
    {'name': 'Mois', 'category': 'Temps', 'type': 'Service'},
]


def seed_default_units(company):
    """
    Crée les unités par défaut manquantes pour ``company``. Idempotent
    (s'appuie sur l'unicité ``name``+``company``). Retourne le nombre créé.
    """
    from apps.articles.models import Unit

    created = 0
    for unit in DEFAULT_UNITS:
        _, was_created = Unit.objects.get_or_create(
            name=unit['name'],
            company=company,
            defaults={'category': unit['category'], 'type': unit['type']},
        )
        created += int(was_created)
    return created

"""
Définition des champs qu'une société ajoute à ses fiches.

C'est la brique qui décide si l'éditeur vend une plateforme ou du sur-mesure.
Sans elle, chaque secteur — un cabinet médical qui veut un numéro de dossier,
un garage qui veut une immatriculation, une école qui veut une classe — exige
une migration et un déploiement. Avec elle, c'est une ligne de configuration
que l'intégrateur, ou le client lui-même, pose en trois clics.

La contrepartie assumée : un champ personnalisé ne sait pas tout faire. Il ne
porte ni règle de calcul, ni comptabilisation, ni contrainte d'unicité. Un
besoin qui réclame ces choses est un vrai champ, à écrire en dur — et le
refuser ici évite qu'on fasse passer de la logique métier pour du paramétrage.
"""
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel


class CustomFieldDefinition(TimeStampedModel):
    """Un champ ajouté par la société sur une fiche donnée."""

    FIELD_TYPES = [
        ('text', 'Texte court'),
        ('textarea', 'Texte long'),
        ('number', 'Nombre'),
        ('date', 'Date'),
        ('boolean', 'Oui / Non'),
        ('choice', 'Liste de choix'),
        ('multichoice', 'Choix multiples'),
    ]

    # Types dont la liste d'options fait partie de la définition.
    CHOICE_TYPES = ('choice', 'multichoice')

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='custom_fields')

    # Clé du registre (apps.customfields.registry) : 'contacts.contact'…
    target = models.CharField(max_length=60, db_index=True, verbose_name="Fiche")

    # Identifiant technique du champ dans ``custom_data``. Immuable après
    # création : le renommer orpheliniserait toutes les valeurs déjà saisies.
    key = models.SlugField(max_length=40, verbose_name="Clé")
    label = models.CharField(max_length=80, verbose_name="Libellé")
    field_type = models.CharField(
        max_length=12, choices=FIELD_TYPES, default='text', verbose_name="Type")
    choices = models.JSONField(
        default=list, blank=True, verbose_name="Options",
        help_text="Valeurs proposées pour les types à liste")

    help_text = models.CharField(max_length=200, blank=True, verbose_name="Aide")
    is_required = models.BooleanField(default=False, verbose_name="Obligatoire")
    # Un champ désactivé disparaît des formulaires mais garde ses valeurs :
    # supprimer la définition effacerait un historique que personne n'a demandé
    # à perdre.
    is_active = models.BooleanField(default=True, verbose_name="Actif")
    show_in_list = models.BooleanField(
        default=False, verbose_name="Afficher en liste",
        help_text="Ajoute une colonne dans la liste des fiches")
    position = models.PositiveSmallIntegerField(default=0, verbose_name="Ordre")

    class Meta:
        db_table = 'custom_field_definitions'
        verbose_name = 'champ personnalisé'
        verbose_name_plural = 'champs personnalisés'
        ordering = ['target', 'position', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'target', 'key'],
                name='custom_field_unique_key_per_target'),
        ]
        indexes = [
            models.Index(fields=['company', 'target', 'is_active']),
        ]

    def __str__(self):
        return f'{self.label} ({self.target}.{self.key})'

    def clean(self):
        if self.field_type in self.CHOICE_TYPES and not self.choices:
            raise ValidationError(
                {'choices': "Un champ à liste doit proposer au moins une option."})
        if self.field_type not in self.CHOICE_TYPES and self.choices:
            raise ValidationError(
                {'choices': "Seuls les champs à liste portent des options."})
        # Un champ obligatoire ajouté après coup rendrait invalides toutes les
        # fiches existantes, qu'on ne peut pas corriger en masse. On le tolère,
        # mais seulement s'il est actif — sinon il bloque des formulaires sans
        # jamais s'y afficher.
        if self.is_required and not self.is_active:
            raise ValidationError(
                {'is_required': "Un champ inactif ne peut pas être obligatoire."})

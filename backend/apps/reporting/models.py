"""
Rapports paramétrables : laisser l'utilisateur poser sa propre question.

Quinze rapports figés répondent à quinze questions. La seizième — « mes ventes
par commercial et par mois, sur les clients de Sfax seulement » — arrive
toujours, et chaque fois elle coûte un développement.

Un rapport est donc une **définition sauvegardée** : un jeu de données, des
colonnes, des filtres, un regroupement. Il se partage, il s'exporte, et il ne
demande rien à personne.

Ce qu'il ne fait volontairement pas : joindre deux jeux de données entre eux.
Un constructeur de jointures est un langage de requête, avec sa syntaxe et ses
pièges — et l'utilisateur qui en a besoin veut en réalité un export et un
tableur.
"""
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel


class ReportDefinition(TimeStampedModel):
    """Un rapport enregistré."""

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='report_definitions')
    name = models.CharField(max_length=120, verbose_name="Libellé")
    description = models.CharField(max_length=300, blank=True)

    # Clé du registre (apps.reporting.registry).
    dataset = models.CharField(max_length=60, db_index=True, verbose_name="Données")

    # Colonnes retenues, dans l'ordre d'affichage.
    columns = models.JSONField(default=list, blank=True)
    # [{"field": "status", "op": "eq", "value": "paid"}] — toutes vraies.
    filters = models.JSONField(default=list, blank=True)

    group_by = models.CharField(max_length=60, blank=True, verbose_name="Regrouper par")
    # [{"field": "total_amount", "function": "sum"}]
    aggregates = models.JSONField(default=list, blank=True)

    sort_by = models.CharField(max_length=60, blank=True)
    sort_desc = models.BooleanField(default=False)
    limit = models.PositiveIntegerField(
        default=500, verbose_name="Lignes maximum",
        help_text="Un rapport de dix mille lignes ne se lit pas ; il s'exporte")

    owner = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='report_definitions')
    is_shared = models.BooleanField(
        default=False, verbose_name="Partagé",
        help_text="Visible par tous ceux qui ont accès à la section")

    class Meta:
        db_table = 'report_definitions'
        verbose_name = 'rapport'
        ordering = ['name']
        indexes = [models.Index(fields=['company', 'dataset'])]

    def __str__(self):
        return self.name

    def clean(self):
        if not isinstance(self.columns, list):
            raise ValidationError({'columns': "Format attendu : une liste de colonnes."})
        if not isinstance(self.filters, list):
            raise ValidationError({'filters': "Format attendu : une liste de filtres."})
        if self.limit and self.limit > 5000:
            raise ValidationError(
                {'limit': "Au-delà de 5 000 lignes, exportez plutôt que d'afficher."})

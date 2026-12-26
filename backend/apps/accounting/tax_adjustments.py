"""
Retraitements fiscaux saisis par le comptable (tableau de passage du résultat
comptable au résultat fiscal). Le calcul qui les exploite vit dans
``apps.accounting.services.resultat_fiscal``.
"""
from decimal import Decimal

from django.db import models

from apps.core.models import TimeStampedModel


class TaxAdjustment(TimeStampedModel):
    """Retraitement fiscal saisi par le professionnel.

    Modèle volontairement libre : le libellé et le montant sont la décision du
    comptable, pas une déduction du système. Les rattacher à un compte serait
    laisser croire qu'ils se calculent.
    """

    KINDS = [
        ('reintegration', 'Réintégration'),
        ('deduction', 'Déduction'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='tax_adjustments')
    fiscal_year = models.CharField(
        max_length=20, db_index=True, verbose_name="Exercice",
        help_text="Libellé de l'exercice concerné, ex. « 2026 »")

    kind = models.CharField(max_length=15, choices=KINDS, verbose_name="Nature")
    label = models.CharField(max_length=200, verbose_name="Libellé")
    amount = models.DecimalField(
        max_digits=15, decimal_places=3, verbose_name="Montant")
    note = models.CharField(max_length=300, blank=True, verbose_name="Justification")
    # Compte d'origine, quand le retraitement vient d'une proposition acceptée.
    # Facultatif : beaucoup de retraitements n'ont pas de compte unique.
    account_code = models.CharField(max_length=20, blank=True)

    class Meta:
        db_table = 'accounting_tax_adjustments'
        verbose_name = 'retraitement fiscal'
        verbose_name_plural = 'retraitements fiscaux'
        ordering = ['kind', 'label']
        indexes = [models.Index(fields=['company', 'fiscal_year'])]

    def __str__(self):
        return f'{self.get_kind_display()} — {self.label}'

    @property
    def signed_amount(self):
        """Effet sur le résultat fiscal : positif en réintégration."""
        montant = Decimal(self.amount or 0)
        return montant if self.kind == 'reintegration' else -montant

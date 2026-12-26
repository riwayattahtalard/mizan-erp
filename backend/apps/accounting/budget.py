# backend/apps/accounting/budget.py
"""
Budgets : prévoir la dépense, et la voir arriver.

Un budget qui ne se compare pas au réel est un document Excel de plus. Ce qui
lui donne sa valeur, c'est de répondre à trois questions au moment où elles se
posent :

* **où en suis-je ?** — consommé contre prévu, à la période près ;
* **qu'ai-je déjà engagé sans l'avoir payé ?** — les commandes passées non
  encore facturées, qui sont invisibles en comptabilité mais déjà dues ;
* **puis-je engager cette dépense ?** — au moment de valider un bon de commande,
  pas au moment de lire le compte de résultat.

La deuxième est celle qui manque partout. Une entreprise qui ne suit que le
réalisé découvre son dépassement un mois après l'avoir commis.

**Le contrôle est un avertissement, pas un mur**, sauf demande explicite. Un
blocage qu'on ne peut pas lever produit des contournements — la commande passe
sur un autre compte, et le budget ne mesure plus rien.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel

ZERO = Decimal('0.000')


class Budget(TimeStampedModel):
    """Enveloppe budgétaire d'un exercice."""

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='budgets')
    name = models.CharField(max_length=120, verbose_name="Libellé")
    fiscal_year = models.CharField(
        max_length=20, db_index=True, verbose_name="Exercice",
        help_text="Libellé de l'exercice, ex. « 2026 »")

    start_date = models.DateField(verbose_name="Du")
    end_date = models.DateField(verbose_name="Au")

    is_active = models.BooleanField(default=True, verbose_name="Actif")
    notes = models.TextField(blank=True)

    class Meta:
        db_table = 'accounting_budgets'
        verbose_name = 'budget'
        ordering = ['-start_date', 'name']
        indexes = [models.Index(fields=['company', 'fiscal_year', 'is_active'])]

    def __str__(self):
        return f'{self.name} ({self.fiscal_year})'

    def clean(self):
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': "La fin précède le début."})


class BudgetLine(TimeStampedModel):
    """Enveloppe d'un poste de dépense (ou de recette).

    Le poste se désigne par un **préfixe de compte** plutôt que par un compte
    précis : on budgète « les achats » (60) ou « les déplacements » (625), pas
    le compte 6251 seul. Un budget ligne à compte n'est jamais tenu à jour, et
    ne survit pas à la première création de sous-compte.
    """

    budget = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name='lines')
    account_prefix = models.CharField(
        max_length=10, verbose_name="Poste",
        help_text="Préfixe de compte : « 60 » pour tous les achats, « 625 » pour les déplacements")
    label = models.CharField(max_length=120, verbose_name="Libellé")

    amount = models.DecimalField(
        max_digits=15, decimal_places=3, verbose_name="Montant prévu")

    # Seuil d'alerte, en pourcentage du prévu. Distinct du dépassement : on veut
    # être prévenu avant, pas constater après.
    alert_threshold_pct = models.PositiveSmallIntegerField(
        default=80, verbose_name="Alerte à (%)")
    # Refuser un engagement qui ferait dépasser. Faux par défaut : voir la
    # docstring du module — un mur produit des contournements.
    is_blocking = models.BooleanField(
        default=False, verbose_name="Bloquer au dépassement")

    class Meta:
        db_table = 'accounting_budget_lines'
        verbose_name = 'ligne de budget'
        verbose_name_plural = 'lignes de budget'
        ordering = ['account_prefix']
        constraints = [
            models.UniqueConstraint(
                fields=['budget', 'account_prefix'],
                name='budget_unique_prefix_per_budget'),
        ]

    def __str__(self):
        return f'{self.account_prefix} — {self.label}'

    def clean(self):
        if self.amount is not None and self.amount <= 0:
            raise ValidationError({'amount': "Une enveloppe budgétaire est positive."})
        if not str(self.account_prefix or '').strip().isdigit():
            raise ValidationError(
                {'account_prefix': "Le poste est un préfixe de compte, en chiffres."})

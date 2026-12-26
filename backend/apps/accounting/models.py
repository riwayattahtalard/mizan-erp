# backend/apps/accounting/models.py
"""
Double-entry accounting models aligned with the Tunisian *Système Comptable des
Entreprises* (SCE).

- ``LedgerAccount`` is one line of the Plan Comptable (chart of accounts).
- ``JournalEntry`` is an *écriture* (accounting voucher / pièce) booked into a
  journal (Ventes, Achats, Banque, Caisse, Opérations diverses).
- ``JournalEntryLine`` is a debit/credit movement on one account.

Every posted entry must balance: total debit == total credit.
"""
from decimal import Decimal
from django.db import models
from django.core.exceptions import ValidationError

from apps.core.models import TimeStampedModel


# SCE account classes (first digit of the account code).
ACCOUNT_CLASS_CHOICES = [
    (1, 'Classe 1 - Comptes de capitaux'),
    (2, 'Classe 2 - Comptes d\'immobilisations'),
    (3, 'Classe 3 - Comptes de stocks'),
    (4, 'Classe 4 - Comptes de tiers'),
    (5, 'Classe 5 - Comptes financiers'),
    (6, 'Classe 6 - Comptes de charges'),
    (7, 'Classe 7 - Comptes de produits'),
]

# How each account contributes to financial statements.
STATEMENT_CHOICES = [
    ('asset', 'Actif (Bilan)'),
    ('liability', 'Passif (Bilan)'),
    ('equity', 'Capitaux propres (Bilan)'),
    ('expense', 'Charge (État de résultat)'),
    ('income', 'Produit (État de résultat)'),
]

JOURNAL_CHOICES = [
    ('VT', 'Journal des ventes'),
    ('AC', 'Journal des achats'),
    ('BQ', 'Journal de banque'),
    ('CA', 'Journal de caisse'),
    ('OD', 'Opérations diverses'),
]


class LedgerAccount(TimeStampedModel):
    """One account of the Tunisian chart of accounts, scoped to a company."""

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='ledger_accounts'
    )
    code = models.CharField(max_length=20, help_text="Numéro de compte SCE, ex: 411")
    name = models.CharField(max_length=255, help_text="Intitulé du compte")
    account_class = models.PositiveSmallIntegerField(choices=ACCOUNT_CLASS_CHOICES)
    statement = models.CharField(max_length=20, choices=STATEMENT_CHOICES)
    # True for third-party accounts (clients/fournisseurs) that carry partner balances.
    reconcile = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'ledger_accounts'
        verbose_name = 'Compte du grand livre'
        verbose_name_plural = 'Comptes du grand livre'
        ordering = ['code']
        constraints = [
            models.UniqueConstraint(fields=['company', 'code'], name='unique_account_code_per_company'),
        ]
        indexes = [
            models.Index(fields=['company', 'code']),
            models.Index(fields=['company', 'account_class']),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"

    def save(self, *args, **kwargs):
        # Derive the SCE class from the first digit of the code if not set.
        if self.code and not self.account_class:
            try:
                self.account_class = int(self.code[0])
            except (ValueError, IndexError):
                pass
        super().save(*args, **kwargs)


class JournalEntry(TimeStampedModel):
    """An accounting voucher (écriture) grouping balanced debit/credit lines."""

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='journal_entries'
    )
    # Journal code (our short codes VT/AC/BQ… or the imported Odoo code, e.g. VEN, BNK, RS).
    journal = models.CharField(max_length=12)
    journal_name = models.CharField(max_length=120, blank=True, help_text="Libellé du journal")
    entry_number = models.CharField(max_length=40, blank=True, help_text="N° de pièce")
    date = models.DateField(help_text="Date comptable")
    reference = models.CharField(max_length=100, blank=True, help_text="Pièce justificative (n° facture, etc.)")
    label = models.CharField(max_length=255, help_text="Libellé de l'écriture")

    # Optional links to the source document that generated this entry.
    source_invoice = models.ForeignKey(
        'billing.Invoice', on_delete=models.SET_NULL, null=True, blank=True, related_name='journal_entries'
    )
    source_payment = models.ForeignKey(
        'billing.Payment', on_delete=models.SET_NULL, null=True, blank=True, related_name='journal_entries'
    )
    # Cycle achats, paie et notes de frais. Une écriture qui porte l'une de ces
    # références est *générée* : elle se régénère depuis son document et ne se
    # modifie pas à la main (voir apps.accounting.services.posting).
    source_purchase_invoice = models.ForeignKey(
        'purchasing.PurchaseInvoice', on_delete=models.CASCADE, null=True, blank=True,
        related_name='journal_entries',
    )
    source_supplier_payment = models.ForeignKey(
        'purchasing.SupplierPayment', on_delete=models.CASCADE, null=True, blank=True,
        related_name='journal_entries',
    )
    source_payroll_period = models.ForeignKey(
        'hr.PayrollPeriod', on_delete=models.CASCADE, null=True, blank=True,
        related_name='journal_entries',
    )
    source_expense = models.ForeignKey(
        'projects.Expense', on_delete=models.CASCADE, null=True, blank=True,
        related_name='journal_entries',
    )
    # Recette d'une session de caisse : une écriture par Z, et non par ticket.
    source_pos_session = models.ForeignKey(
        'pos.RegisterSession', on_delete=models.CASCADE, null=True, blank=True,
        related_name='journal_entries',
    )

    @property
    def is_generated(self):
        """Écriture produite depuis un document de gestion (donc non modifiable)."""
        return any((
            self.source_invoice_id, self.source_payment_id,
            self.source_purchase_invoice_id, self.source_supplier_payment_id,
            self.source_payroll_period_id, self.source_expense_id,
            self.source_pos_session_id,
        ))

    is_posted = models.BooleanField(default=True, help_text="Écriture validée (comptabilisée)")
    # Écriture de clôture : elle solde les comptes de gestion vers le compte de
    # résultat. Elle appartient au bilan, pas à l'exploitation — l'état de
    # résultat doit donc l'ignorer, sinon un exercice clôturé s'afficherait à zéro.
    is_closing = models.BooleanField(
        default=False, help_text="Écriture de clôture d'exercice",
    )
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        db_table = 'journal_entries'
        verbose_name = 'Écriture comptable'
        verbose_name_plural = 'Écritures comptables'
        ordering = ['date', 'id']
        indexes = [
            models.Index(fields=['company', 'date']),
            models.Index(fields=['company', 'journal', 'date']),
        ]
        constraints = [
            # Le numéro de pièce est ce par quoi un comptable retrouve une
            # écriture : deux pièces ne peuvent pas porter le même.
            models.UniqueConstraint(
                fields=['company', 'entry_number'],
                condition=~models.Q(entry_number=''),
                name='unique_entry_number_per_company',
            ),
        ]

    def __str__(self):
        return f"{self.journal} {self.entry_number or self.id} - {self.label}"

    def assert_period_open(self, action="l'enregistrement"):
        """
        Refuse toute opération sur une période comptable verrouillée.

        Le verrou porte sur la *date de l'écriture*, pas sur la date du jour :
        on peut saisir aujourd'hui une écriture de décembre tant que décembre
        n'est pas figé, et on ne peut plus y toucher une fois qu'il l'est.
        """
        lock = getattr(self.company, 'accounting_lock_date', None)
        if lock and self.date and self.date <= lock:
            raise ValidationError(
                f"Période comptable verrouillée jusqu'au {lock.strftime('%d/%m/%Y')} : "
                f"{action} d'une écriture datée du {self.date.strftime('%d/%m/%Y')} "
                f"est impossible."
            )

    def save(self, *args, **kwargs):
        self.assert_period_open("l'enregistrement")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self.assert_period_open('la suppression')
        super().delete(*args, **kwargs)

    @property
    def total_debit(self):
        return sum((line.debit for line in self.lines.all()), Decimal('0.000'))

    @property
    def total_credit(self):
        return sum((line.credit for line in self.lines.all()), Decimal('0.000'))

    @property
    def is_balanced(self):
        return self.total_debit == self.total_credit


class JournalEntryLine(TimeStampedModel):
    """A single debit/credit movement on a ledger account."""

    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name='lines')
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name='lines')
    label = models.CharField(max_length=255, blank=True)
    debit = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    credit = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    # Third-party / due-date / reconciliation info (for partner ledger & aged balance).
    partner = models.ForeignKey(
        'contacts.Contact', on_delete=models.SET_NULL, null=True, blank=True, related_name='ledger_lines'
    )
    due_date = models.DateField(null=True, blank=True, help_text="Date d'échéance")
    reconciled = models.BooleanField(default=False, help_text="Ligne lettrée (soldée)")
    reconcile_ref = models.CharField(max_length=40, blank=True, help_text="Référence de lettrage")

    class Meta:
        db_table = 'journal_entry_lines'
        verbose_name = 'Ligne d\'écriture'
        verbose_name_plural = 'Lignes d\'écriture'
        ordering = ['entry', 'id']
        indexes = [
            models.Index(fields=['account']),
            models.Index(fields=['partner']),
            models.Index(fields=['reconciled']),
        ]

    def __str__(self):
        return f"{self.account.code} D:{self.debit} C:{self.credit}"

    def clean(self):
        if self.debit and self.credit:
            raise ValidationError("Une ligne ne peut pas avoir à la fois un débit et un crédit.")
        if self.debit < 0 or self.credit < 0:
            raise ValidationError("Les montants débit/crédit ne peuvent pas être négatifs.")


class BankStatement(TimeStampedModel):
    """Relevé bancaire importé (CSV/Excel) pour le rapprochement.

    Chaque ligne du relevé est rapprochée manuellement ou automatiquement d'un
    paiement client (billing.Payment).
    """
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='bank_statements')
    label = models.CharField(max_length=200, help_text="Ex : Attijari - juillet 2026")
    bank_name = models.CharField(max_length=100, blank=True)
    statement_date = models.DateField(null=True, blank=True)
    source_filename = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        db_table = 'bank_statements'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.label} ({self.company_id})"


class BankStatementLine(TimeStampedModel):
    """Ligne de relevé : une opération bancaire à rapprocher d'un paiement."""

    STATUS_CHOICES = [
        ('unmatched', 'Non rapprochée'),
        ('matched', 'Rapprochée'),
        ('ignored', 'Ignorée'),
    ]

    statement = models.ForeignKey(BankStatement, on_delete=models.CASCADE, related_name='lines')
    date = models.DateField(null=True, blank=True)
    label = models.CharField(max_length=500, blank=True)
    reference = models.CharField(max_length=200, blank=True)
    # Montant signé : crédit (encaissement) positif, débit négatif.
    amount = models.DecimalField(max_digits=15, decimal_places=3)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='unmatched')
    # Une ligne se rapproche d'un encaissement client **ou** d'un décaissement
    # fournisseur. Le relevé ne portait auparavant que les encaissements : tous
    # les débits — règlements fournisseurs, salaires, échéances — restaient
    # orphelins et le rapprochement ne pouvait jamais se solder.
    matched_payment = models.ForeignKey('billing.Payment', on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name='bank_lines')
    matched_supplier_payment = models.ForeignKey(
        'purchasing.SupplierPayment', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='bank_lines')
    matched_at = models.DateTimeField(null=True, blank=True)
    matched_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')

    class Meta:
        db_table = 'bank_statement_lines'
        ordering = ['date', 'id']
        indexes = [
            models.Index(fields=['statement', 'status']),
            models.Index(fields=['matched_payment']),
            models.Index(fields=['matched_supplier_payment']),
        ]

    def __str__(self):
        return f"{self.date} {self.label[:40]} {self.amount}"

    @property
    def matched_document(self):
        """Le règlement rapproché, client ou fournisseur, ou ``None``."""
        return self.matched_payment or self.matched_supplier_payment


class FixedAsset(TimeStampedModel):
    """
    Une immobilisation et son plan d'amortissement.

    Le registre des immobilisations est ce qui manque le plus souvent aux
    petites structures : sans lui, la dotation annuelle se calcule sur un coin
    de table et se reperd d'une année sur l'autre. Ici l'immobilisation porte
    son plan, et chaque dotation comptabilisée garde le lien vers son écriture.

    **Amortissement linéaire uniquement**, avec prorata temporis à partir de la
    date de mise en service. Le dégressif n'est pas couvert : il reste possible
    de le passer en écriture manuelle.
    """

    STATUS_CHOICES = [
        ('draft', 'Brouillon'),
        ('running', 'En cours d\'amortissement'),
        ('fully_depreciated', 'Totalement amortie'),
        ('disposed', 'Cédée / mise au rebut'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='fixed_assets')
    reference = models.CharField(max_length=50, blank=True, help_text="Code interne du bien")
    name = models.CharField(max_length=255, help_text="Désignation du bien")

    acquisition_date = models.DateField(help_text="Date d'acquisition (facture)")
    in_service_date = models.DateField(
        help_text="Date de mise en service : c'est elle qui déclenche l'amortissement")
    acquisition_cost = models.DecimalField(
        max_digits=15, decimal_places=3, help_text="Valeur brute HT")
    salvage_value = models.DecimalField(
        max_digits=15, decimal_places=3, default=0,
        help_text="Valeur résiduelle en fin de plan (rarement renseignée)")
    duration_years = models.PositiveSmallIntegerField(
        help_text="Durée d'utilisation en années (taux = 100 / durée)")

    # Comptes mouvementés. Renseignés par défaut depuis le plan tunisien, mais
    # modifiables : un matériel de transport et un mobilier ne vont pas au même
    # sous-compte chez un comptable qui détaille son plan.
    asset_account = models.ForeignKey(
        LedgerAccount, on_delete=models.PROTECT, related_name='assets_gross',
        help_text="Compte de valeur brute (classe 2)")
    depreciation_account = models.ForeignKey(
        LedgerAccount, on_delete=models.PROTECT, related_name='assets_depreciation',
        help_text="Compte d'amortissements cumulés (28x)")
    expense_account = models.ForeignKey(
        LedgerAccount, on_delete=models.PROTECT, related_name='assets_expense',
        help_text="Compte de dotation (68x)")

    supplier = models.ForeignKey(
        'contacts.Contact', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sold_assets')
    source_purchase_invoice = models.ForeignKey(
        'purchasing.PurchaseInvoice', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='fixed_assets', help_text="Facture d'achat d'origine")

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft', db_index=True)
    disposal_date = models.DateField(null=True, blank=True)
    disposal_amount = models.DecimalField(
        max_digits=15, decimal_places=3, default=0, help_text="Prix de cession HT")
    disposal_entry = models.ForeignKey(
        JournalEntry, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='disposed_assets')

    notes = models.TextField(blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        db_table = 'fixed_assets'
        verbose_name = 'Immobilisation'
        verbose_name_plural = 'Immobilisations'
        ordering = ['-in_service_date', 'name']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['company', 'in_service_date']),
        ]

    def __str__(self):
        return f"{self.reference or self.pk} - {self.name}"

    @property
    def depreciable_base(self):
        """Montant à amortir : valeur brute moins valeur résiduelle."""
        return (self.acquisition_cost or Decimal('0')) - (self.salvage_value or Decimal('0'))

    @property
    def annual_rate(self):
        """Taux linéaire annuel, en fraction (une durée de 5 ans -> 0.20)."""
        if not self.duration_years:
            return Decimal('0')
        return Decimal('1') / Decimal(self.duration_years)

    def accumulated_depreciation(self, as_of=None):
        """Amortissements cumulés comptabilisés (ou planifiés) à une date."""
        lines = self.depreciation_lines.all()
        if as_of:
            lines = lines.filter(period_end__lte=as_of)
        return sum((line.amount for line in lines), Decimal('0.000'))

    def net_book_value(self, as_of=None):
        """Valeur nette comptable = valeur brute - amortissements cumulés."""
        return (self.acquisition_cost or Decimal('0')) - self.accumulated_depreciation(as_of)


class DepreciationLine(TimeStampedModel):
    """
    Une annuité du plan d'amortissement.

    La ligne existe dès que le plan est calculé ; elle porte son écriture le
    jour où la dotation est comptabilisée. C'est ce lien qui évite de passer
    deux fois la même dotation.
    """

    asset = models.ForeignKey(
        FixedAsset, on_delete=models.CASCADE, related_name='depreciation_lines')
    year = models.PositiveSmallIntegerField()
    period_start = models.DateField()
    period_end = models.DateField()

    amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    accumulated = models.DecimalField(
        max_digits=15, decimal_places=3, default=0, help_text="Cumul à la fin de l'annuité")
    net_book_value = models.DecimalField(
        max_digits=15, decimal_places=3, default=0, help_text="VNC à la fin de l'annuité")

    journal_entry = models.ForeignKey(
        JournalEntry, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='depreciation_lines')
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'fixed_asset_depreciation_lines'
        verbose_name = 'Annuité d\'amortissement'
        verbose_name_plural = 'Annuités d\'amortissement'
        ordering = ['asset', 'year']
        constraints = [
            models.UniqueConstraint(fields=['asset', 'year'], name='unique_depreciation_year'),
        ]

    def __str__(self):
        return f"{self.asset_id} - {self.year} : {self.amount}"

    @property
    def is_posted(self):
        return self.journal_entry_id is not None


# Trésorerie prévisionnelle : solde de départ et mouvements attendus hors
# factures. Réexportés ici pour que ``accounting.models`` reste le point
# d'entrée du module.
from apps.accounting.cashflow import CashAccount, CashFlowEntry   # noqa: E402,F401


# Espace expert-comptable : demandes de pièces adressées au client.
from apps.accounting.firm import DocumentRequest   # noqa: E402,F401


# Retraitements fiscaux saisis par le professionnel (passage du résultat
# comptable au résultat fiscal).
from apps.accounting.tax_adjustments import TaxAdjustment   # noqa: E402,F401


# Budgets : enveloppes prévisionnelles et suivi de leur consommation.
from apps.accounting.budget import Budget, BudgetLine   # noqa: E402,F401

from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.numbering import next_number

ZERO = Decimal('0.000')


class ArticleSupplier(TimeStampedModel):
    """
    Lien article ↔ fournisseur : un article achetable chez un fournisseur, à un
    coût donné (le « coût par fourniture »). Plusieurs fournisseurs peuvent
    fournir le même article à des prix différents.
    """
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='article_suppliers')
    article = models.ForeignKey('articles.Article', on_delete=models.CASCADE, related_name='suppliers')
    supplier = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='supplied_articles')

    cost = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Coût d'achat chez ce fournisseur")
    supplier_reference = models.CharField(max_length=100, blank=True, help_text="Référence produit chez le fournisseur")
    is_preferred = models.BooleanField(default=False, help_text="Fournisseur préféré pour cet article")

    class Meta:
        db_table = 'article_suppliers'
        unique_together = ('company', 'article', 'supplier')
        indexes = [
            models.Index(fields=['company', 'article']),
            models.Index(fields=['company', 'supplier']),
        ]
        ordering = ['-is_preferred', 'cost']

    def __str__(self):
        return f"{self.article_id} ← {self.supplier_id} ({self.cost})"


class PurchaseInvoice(TimeStampedModel):
    """Facture d'achat reçue d'un fournisseur (avec suivi des règlements)."""

    STATUS_CHOICES = [
        ('open', 'Ouverte'),
        ('partially_paid', 'Partiellement payée'),
        ('paid', 'Payée'),
        ('cancelled', 'Annulée'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='purchase_invoices')
    supplier = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='purchase_invoices')

    invoice_number = models.CharField(max_length=100, help_text="N° de facture du fournisseur")
    invoice_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)

    subtotal_ht = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    total_tax = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    # Droit de timbre porté par la facture du fournisseur. Il figure sur toute
    # facture tunisienne et se règle avec elle : l'ignorer laissait un TTC
    # inférieur au document papier, donc une dette fournisseur fausse et un
    # règlement qui ne soldait jamais exactement la facture.
    stamp_duty = models.DecimalField(
        max_digits=15, decimal_places=3, default=0,
        help_text="Droit de timbre facturé par le fournisseur")
    total_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    paid_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    remaining_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open', db_index=True)
    notes = models.TextField(blank=True)
    # Justificatif : la facture du fournisseur elle-même (photo ou PDF). C'est
    # la pièce que réclame le contrôle fiscal, et celle que lit le scan OCR.
    attachment = models.FileField(
        upload_to='purchase_invoices/%Y/%m/', null=True, blank=True,
        help_text="Justificatif : facture du fournisseur (photo ou PDF)",
    )
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='created_purchase_invoices')

    class Meta:
        db_table = 'purchase_invoices'
        ordering = ['-invoice_date', '-created_at']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['supplier', 'invoice_date']),
        ]

    def __str__(self):
        return f"Achat {self.invoice_number} - {self.supplier_id}"

    def update_amounts(self):
        lines = self.line_items.all()
        self.subtotal_ht = lines.aggregate(t=Sum('line_total'))['t'] or ZERO
        self.total_tax = lines.aggregate(t=Sum('tax_amount'))['t'] or ZERO
        # Le timbre ne compte que sur une facture qui a un contenu, comme en
        # facturation client.
        timbre = (self.stamp_duty or ZERO) if self.subtotal_ht > 0 else ZERO
        self.total_amount = self.subtotal_ht + self.total_tax + timbre
        self.paid_amount = self.payments.aggregate(t=Sum('amount'))['t'] or ZERO
        self.remaining_amount = self.total_amount - self.paid_amount

        if self.status != 'cancelled':
            if self.total_amount > 0 and self.paid_amount >= self.total_amount:
                self.status = 'paid'
            elif self.paid_amount > 0:
                self.status = 'partially_paid'
            else:
                self.status = 'open'

        PurchaseInvoice.objects.filter(pk=self.pk).update(
            subtotal_ht=self.subtotal_ht, total_tax=self.total_tax, total_amount=self.total_amount,
            paid_amount=self.paid_amount, remaining_amount=self.remaining_amount, status=self.status,
        )


class PurchaseInvoiceItem(TimeStampedModel):
    purchase_invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name='line_items')
    article = models.ForeignKey('articles.Article', on_delete=models.SET_NULL, null=True, blank=True)
    description = models.TextField(blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.19'))
    tax_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    class Meta:
        db_table = 'purchase_invoice_items'

    def save(self, *args, **kwargs):
        def dec(v):
            return v if isinstance(v, Decimal) else Decimal(str(v or 0))
        self.quantity = dec(self.quantity)
        self.unit_cost = dec(self.unit_cost)
        self.tax_rate = dec(self.tax_rate)
        self.line_total = self.quantity * self.unit_cost
        self.tax_amount = self.line_total * self.tax_rate
        super().save(*args, **kwargs)
        if self.purchase_invoice_id:
            self.purchase_invoice.update_amounts()


class SupplierPayment(TimeStampedModel):
    """Règlement versé à un fournisseur, sur une facture d'achat ou non
    (avance, ou règlement repris d'Odoo sans facture rattachée)."""
    PAYMENT_METHODS = [
        ('cash', 'Espèces'), ('bank_transfer', 'Virement'), ('check', 'Chèque'),
        ('card', 'Carte'), ('other', 'Autre'),
    ]
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='supplier_payments')
    supplier = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='supplier_payments')
    purchase_invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name='payments',
                                         null=True, blank=True)
    amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='bank_transfer')
    payment_date = models.DateField()
    reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)

    # Retenue à la source opérée par la société sur le fournisseur : à
    # reverser au Trésor (compte 4362) et matérialisée par un certificat de
    # retenue remis au fournisseur. `amount` = montant imputé sur la facture
    # d'achat (net versé + retenue).
    withholding_rate = models.DecimalField(
        max_digits=6, decimal_places=3, default=0,
        help_text="Taux de retenue à la source en % (ex : 1, 1.5, 10)")
    withholding_amount = models.DecimalField(
        max_digits=15, decimal_places=3, default=0,
        help_text="Montant retenu à la source sur le fournisseur")

    class Meta:
        db_table = 'supplier_payments'
        ordering = ['-payment_date', '-created_at']

    @property
    def net_paid(self):
        """Montant effectivement versé au fournisseur (règlement moins retenue)."""
        return (self.amount or ZERO) - (self.withholding_amount or ZERO)

    def save(self, *args, **kwargs):
        if self.withholding_rate and not self.withholding_amount and self.amount:
            self.withholding_amount = (
                Decimal(str(self.amount)) * Decimal(str(self.withholding_rate)) / Decimal('100')
            ).quantize(Decimal('0.001'))
        if self.withholding_amount > (self.amount or ZERO):
            raise ValidationError("La retenue ne peut pas dépasser le montant du règlement.")
        super().save(*args, **kwargs)
        if self.purchase_invoice_id:
            self.purchase_invoice.update_amounts()

    def delete(self, *args, **kwargs):
        inv = self.purchase_invoice
        super().delete(*args, **kwargs)
        if inv:
            inv.update_amounts()


class PurchaseOrder(TimeStampedModel):
    """
    Bon de commande fournisseur : cycle Brouillon → Envoyée → Reçue → Facturée.
    Une fois reçue, la commande se convertit en facture d'achat.
    """

    STATUS_CHOICES = [
        ('draft', 'Brouillon'),
        ('sent', 'Envoyée'),
        ('received', 'Reçue'),
        ('invoiced', 'Facturée'),
        ('cancelled', 'Annulée'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='purchase_orders')
    supplier = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='purchase_orders')

    order_number = models.CharField(max_length=50, blank=True, help_text="N° de bon de commande (auto)")
    order_date = models.DateField(default=timezone.now)
    expected_date = models.DateField(null=True, blank=True, help_text="Date de livraison prévue")

    subtotal_ht = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    total_tax = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    total_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft', db_index=True)
    notes = models.TextField(blank=True)
    received_at = models.DateTimeField(null=True, blank=True)

    converted_invoice = models.ForeignKey(
        PurchaseInvoice, on_delete=models.SET_NULL, null=True, blank=True, related_name='source_order')
    converted_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='created_purchase_orders')

    class Meta:
        db_table = 'purchase_orders'
        ordering = ['-order_date', '-created_at']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['supplier', 'order_date']),
        ]
        constraints = [
            # Le numéro est engendré par société ; rien n'empêchait jusqu'ici
            # deux bons de commande d'une même société de porter le même, si
            # deux enregistrements se croisaient.
            models.UniqueConstraint(
                fields=['company', 'order_number'],
                condition=~models.Q(order_number=''),
                name='uniq_purchase_order_number_per_company',
            ),
        ]

    def __str__(self):
        return f"BC {self.order_number} - {self.supplier_id}"

    def generate_order_number(self):
        yy = datetime.now().year % 100
        return next_number(PurchaseOrder, 'order_number', f'BC{yy:02d}/',
                           company_id=self.company_id, width=4)

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.order_number:
                self.order_number = self.generate_order_number()
            super().save(*args, **kwargs)

    def update_amounts(self):
        lines = self.line_items.all()
        self.subtotal_ht = lines.aggregate(t=Sum('line_total'))['t'] or ZERO
        self.total_tax = lines.aggregate(t=Sum('tax_amount'))['t'] or ZERO
        self.total_amount = self.subtotal_ht + self.total_tax
        PurchaseOrder.objects.filter(pk=self.pk).update(
            subtotal_ht=self.subtotal_ht, total_tax=self.total_tax, total_amount=self.total_amount,
        )

    def can_convert_to_invoice(self):
        return self.status in ('sent', 'received') and not self.converted_invoice

    def convert_to_invoice(self, user=None):
        if not self.can_convert_to_invoice():
            raise ValidationError("Ce bon de commande ne peut pas être facturé.")
        invoice = PurchaseInvoice.objects.create(
            company=self.company, supplier=self.supplier,
            invoice_number=f'BC {self.order_number}',
            invoice_date=timezone.now().date(),
            notes=self.notes, created_by=user,
        )
        for it in self.line_items.all():
            PurchaseInvoiceItem.objects.create(
                purchase_invoice=invoice, article=it.article, description=it.description,
                quantity=it.received_quantity if it.received_quantity else it.quantity,
                unit_cost=it.unit_cost, tax_rate=it.tax_rate,
            )
        self.status = 'invoiced'
        self.converted_invoice = invoice
        self.converted_at = timezone.now()
        self.save()
        return invoice


class PurchaseOrderItem(TimeStampedModel):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name='line_items')
    article = models.ForeignKey('articles.Article', on_delete=models.SET_NULL, null=True, blank=True)
    description = models.TextField(blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    received_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.19'))
    tax_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    class Meta:
        db_table = 'purchase_order_items'

    def save(self, *args, **kwargs):
        def dec(v):
            return v if isinstance(v, Decimal) else Decimal(str(v or 0))
        self.quantity = dec(self.quantity)
        self.unit_cost = dec(self.unit_cost)
        self.tax_rate = dec(self.tax_rate)
        self.received_quantity = dec(self.received_quantity)
        self.line_total = self.quantity * self.unit_cost
        self.tax_amount = self.line_total * self.tax_rate
        super().save(*args, **kwargs)
        if self.purchase_order_id:
            self.purchase_order.update_amounts()

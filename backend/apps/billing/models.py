# backend/apps/billing/models.py
from django.db import models, transaction
from django.core.exceptions import ValidationError
from decimal import Decimal, InvalidOperation
from apps.core.fields import BlindIndexField, EncryptedCharField
from apps.core.models import TimeStampedModel
from apps.core.numbering import next_number
from datetime import datetime, timedelta
from django.utils import timezone


def _to_decimal(value):
    """Coerce a value to Decimal (JSON floats included), defaulting to 0."""
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value if value is not None else 0))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal('0')


def accounted_invoices(queryset):
    """
    Restreint un queryset de factures à celles qui **existent comptablement**.

    Le filtre naïf — exclure les brouillons et les annulées — écartait aussi les
    factures soldées par un avoir : l'application les passe en ``cancelled``
    parce qu'il n'y a plus rien à recouvrer, mais elles ont un numéro légal,
    elles figurent au journal des ventes, et c'est l'avoir qui les
    contrepasse. Les retirer en gardant l'avoir laissait un chiffre d'affaires
    et une TVA **négatifs** là où la paire devait s'annuler.

    Restent donc exclus : les brouillons, qui n'existent pas fiscalement, et les
    factures annulées sans avoir, qui n'ont jamais été émises.
    """
    return queryset.exclude(status='draft').exclude(
        models.Q(status='cancelled') & models.Q(credited_amount__lte=0))


def signed_amount(field, prefix=''):
    """
    Somme d'un montant de facture, **avoirs comptés en négatif**.

    Un avoir est enregistré avec des montants positifs — c'est son sens
    comptable qui est inverse, pas son montant. Toute somme de factures qui
    l'ignore compte l'annulation comme une vente de plus : une facture de
    1 000 DT soldée par son avoir affichait 2 000 DT de chiffre d'affaires et
    le double de TVA collectée. Tout agrégat de chiffre d'affaires doit passer
    par ici.

    Les montants sont ramenés en **dinars** au passage : une base qui mélange
    des factures en euros et en dinars ne s'additionne pas, et le total obtenu
    ne veut rien dire. ``exchange_rate`` vaut 1 sur une facture en dinars, donc
    le cas courant est inchangé.

    ``prefix`` permet de sommer depuis les lignes (``invoice__``) autant que
    depuis les factures — le cours, lui, se lit toujours sur la facture.
    """
    en_dinars = models.F(field) * models.F(f'{prefix}exchange_rate')
    return models.Sum(models.Case(
        models.When(**{f'{prefix}document_type': 'credit_note'}, then=-en_dinars),
        default=en_dinars,
        output_field=models.DecimalField(max_digits=15, decimal_places=3),
    ))


def default_sales_team(company_id, contact_id):
    """Équipe de vente proposée pour une nouvelle facture de ce client."""
    from apps.contacts.models import Contact
    team = Contact.objects.filter(pk=contact_id).values_list('sales_team', flat=True).first()
    if team:
        return team
    return (Invoice.objects.filter(company_id=company_id, contact_id=contact_id)
            .exclude(sales_team='').order_by('-invoice_date', '-id')
            .values_list('sales_team', flat=True).first()) or ''


class Invoice(TimeStampedModel):
    """Invoice model matching the screenshot functionality"""
    
    # Company and Client Information
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='invoices')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='invoices')
    
    # Facture ou avoir (note de crédit). Légalement une facture émise ne se
    # modifie pas : on la corrige en émettant un avoir qui la référence.
    DOCUMENT_TYPES = [
        ('invoice', 'Facture'),
        ('credit_note', 'Avoir'),
    ]
    document_type = models.CharField(max_length=20, choices=DOCUMENT_TYPES, default='invoice', db_index=True)
    reversed_invoice = models.ForeignKey(
        'self', on_delete=models.PROTECT, null=True, blank=True,
        related_name='credit_notes', help_text="Facture d'origine corrigée par cet avoir",
    )

    # Invoice Identification. Le numéro légal (séquence continue) n'est
    # attribué qu'à la validation — les brouillons n'en ont pas, ce qui
    # garantit une numérotation sans trous même si un brouillon est supprimé.
    # Unique **par société** (voir la contrainte en Meta) : chaque société tient
    # sa propre série légale. Une unicité globale forçait les sociétés à se
    # partager une seule suite — la deuxième démarrait au numéro où la première
    # s'était arrêtée, et deux sociétés facturant le même jour se renvoyaient
    # mutuellement des trous dans leur série.
    invoice_number = models.CharField(max_length=50, null=True, blank=True, help_text="e.g., 25/001551")
    journal_reference = models.CharField(max_length=50, blank=True, help_text="e.g., 25/001564")
    # Bon de commande du CLIENT (son n° à lui) : imprimé dans « BC N° » quand la
    # facture ne vient pas d'un devis Mizan. Repris d'Odoo (num_command).
    client_order_ref = models.CharField(max_length=100, blank=True, verbose_name="N° bon de commande client")
    client_order_date = models.DateField(null=True, blank=True, verbose_name="Date du bon de commande")
    
    # Dates
    invoice_date = models.DateField()
    due_date = models.DateField()
    
    # Invoice Status
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('open', 'Open'),
        ('paid', 'Paid'), 
        ('partially_paid', 'Partially Paid'),
        ('overdue', 'Overdue'),
        ('cancelled', 'Cancelled'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')

    # True when the source record was archived in the origin system (Odoo active=False).
    # Archived invoices are kept but excluded from accounting reports, like Odoo.
    is_archived = models.BooleanField(default=False, db_index=True)

    # Chantier/mission facturé. Vide = facture hors projet. Alimente le chiffre
    # d'affaires du projet et donc sa marge (voir apps.projects).
    project = models.ForeignKey(
        'projects.Project', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='invoices',
    )

    # Financial Information
    currency = models.ForeignKey('core.Currency', on_delete=models.SET_NULL, null=True)
    # Cours de la devise en dinars au jour du document. Le grand livre est tenu
    # en dinars : sans ce cours, une facture en euros était portée au journal
    # comme si ses montants étaient des dinars, et le chiffre d'affaires
    # additionnait des devises différentes. 1 pour une facture en dinars.
    exchange_rate = models.DecimalField(
        max_digits=12, decimal_places=6, default=Decimal('1.000000'),
        help_text="Cours de la devise en dinars à la date du document")

    # Amounts (calculated from line items)
    subtotal_ht = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Amount before tax")
    total_tax = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Total tax amount")
    fodec_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="FODEC amount")
    stamp_duty = models.DecimalField(max_digits=15, decimal_places=3, default=Decimal('1.000'), help_text="Stamp duty (Droit de timbre)")
    total_discount = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Total discount amount")
    total_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Final total amount")
    
    # Payment tracking
    paid_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    remaining_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    # Montant TTC couvert par les avoirs émis sur cette facture. Calculé depuis
    # les avoirs (``credit_notes``) : ce qui a été avoiré n'est plus réclamable
    # au client et sort donc des impayés et des relances.
    credited_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    # Facture électronique TTN (El Fatoora) — voir apps/billing/einvoice/.
    # submitting : signée, dépôt en cours ou à retenter (erreur réseau) ;
    # pending : acceptée au dépôt, en attente du verdict TTN.
    TTN_STATUS_CHOICES = [
        ('not_submitted', 'Non soumise'),
        ('submitting', 'Dépôt en cours'),
        ('pending', 'En attente TTN'),
        ('validated', 'Validée TTN'),
        ('rejected', 'Rejetée TTN'),
    ]
    TTN_LOCKING_STATUSES = ('submitting', 'pending', 'validated')
    ttn_status = models.CharField(max_length=20, choices=TTN_STATUS_CHOICES,
                                  default='not_submitted', blank=True, db_index=True)
    ttn_reference = models.CharField(max_length=100, blank=True,
                                     help_text='Référence unique retournée par TTN')
    ttn_submitted_at = models.DateTimeField(null=True, blank=True)
    ttn_validated_at = models.DateTimeField(null=True, blank=True)
    ttn_last_attempt_at = models.DateTimeField(null=True, blank=True)
    ttn_attempts = models.PositiveSmallIntegerField(default=0)
    ttn_submission_id = models.CharField(max_length=100, blank=True,
                                         help_text='Identifiant de dépôt TTN (idSaveEfact)')
    ttn_rejection_reason = models.TextField(blank=True)
    ttn_qr_code = models.TextField(blank=True, help_text='QR code légal TTN (ReferenceCEV)')
    teif_xml = models.TextField(blank=True, help_text='Dernier XML TEIF signé (ou validé par TTN)')
    teif_sha256 = models.CharField(max_length=64, blank=True)
    
    # Additional Information
    notes = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True, help_text="Internal notes not visible to client")
    
    # Sales team
    sales_team = models.CharField(max_length=100, blank=True, help_text="e.g., Tunisie")
    assigned_user = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)
    
    # Timestamps
    sent_at = models.DateTimeField(null=True, blank=True)
    payment_registered_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        db_table = 'invoices'
        ordering = ['-invoice_date', '-created_at']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['contact', 'invoice_date']),
            models.Index(fields=['due_date', 'status']),
            models.Index(fields=['invoice_number']),
        ]
        constraints = [
            # Une série légale par société : deux sociétés peuvent porter le
            # même numéro, une même société jamais deux fois le sien. Les
            # brouillons (numéro nul) ne consomment rien et ne se gênent pas.
            models.UniqueConstraint(
                fields=['company', 'invoice_number'],
                name='uniq_invoice_number_per_company',
            ),
        ]
    
    def __str__(self):
        return f"Invoice {self.invoice_number or f'Brouillon #{self.pk}'} - {self.contact.name}"

    @property
    def exists_in_accounting(self):
        """
        Vrai quand la facture doit figurer au grand livre et aux états.

        Voir ``accounted_invoices`` : une facture soldée par un avoir porte le
        statut ``cancelled`` pour l'exploitation, mais son écriture reste — la
        supprimer laisserait l'avoir seul au journal, donc une vente négative.
        """
        if self.status == 'draft':
            return False
        if self.status == 'cancelled':
            return (self.credited_amount or Decimal('0')) > 0
        return True

    @property
    def is_locked(self):
        """
        Facture verrouillée : émise au client (sent_at), payée (même
        partiellement) ou annulée. Ses données de fond (dates, tiers, lignes,
        montants) ne doivent plus changer — toute correction passe par un
        avoir. Une facture 'open' non envoyée reste modifiable (le flux
        passages ajoute des lignes aux factures ouvertes du mois).
        """
        return bool(self.sent_at) or self.status in ('paid', 'cancelled') \
            or (self.paid_amount or Decimal('0')) > 0 \
            or self.ttn_status in self.TTN_LOCKING_STATUSES

    def save(self, *args, **kwargs):
        self._enforce_immutability()

        with transaction.atomic():
            # Numéro légal attribué à la sortie du brouillon uniquement. Un
            # brouillon annulé n'en consomme pas : il n'a jamais existé
            # fiscalement, et lui donner un numéro ferait un trou dans la série.
            if not self.invoice_number and self.status not in ('draft', 'cancelled'):
                self.invoice_number = self.generate_invoice_number()

            # Équipe de vente (agence, région…) — c'est elle qui
            # range la facture dans l'état des impayés par PV. Par défaut celle
            # du client, sinon celle de sa dernière facture.
            if not self.pk and not self.sales_team and self.contact_id:
                self.sales_team = default_sales_team(self.company_id, self.contact_id)

            # Set due date if not provided (30 days from invoice date)
            if self.invoice_date and not self.due_date:
                self.due_date = self.invoice_date + timedelta(days=30)

            # Generate journal reference if not provided
            if not self.journal_reference and self.invoice_number:
                self.journal_reference = f"{self.invoice_number.replace('/', '')}"

            super().save(*args, **kwargs)

        # Update calculated amounts only after the object has been saved (has pk)
        if self.pk:
            self.update_amounts()

    # Champs de fond figés une fois la facture verrouillée. Les notes, la date
    # d'échéance et l'affectation commerciale restent modifiables ; les statuts
    # et montants payés évoluent via les paiements et les actions dédiées.
    _IMMUTABLE_FIELDS = ('invoice_date', 'contact_id', 'company_id',
                         'document_type', 'reversed_invoice_id', 'currency_id')

    def _enforce_immutability(self):
        if not self.pk:
            return
        old = Invoice.objects.filter(pk=self.pk).values(
            'status', 'sent_at', 'paid_amount', 'invoice_number', 'ttn_status',
            *self._IMMUTABLE_FIELDS,
        ).first()
        if old is None:
            return
        # Une facture déposée à TTN est figée : le XML signé fait foi.
        locked = bool(old['sent_at']) or old['status'] in ('paid', 'cancelled') \
            or (old['paid_amount'] or Decimal('0')) > 0 \
            or old['ttn_status'] in self.TTN_LOCKING_STATUSES
        if not locked:
            return
        for field in self._IMMUTABLE_FIELDS:
            if getattr(self, field) != old[field]:
                raise ValidationError(
                    f"Facture {old['invoice_number']} verrouillée (émise ou payée) : "
                    f"le champ '{field}' ne peut plus être modifié. Créez un avoir."
                )
        if old['invoice_number'] and self.invoice_number != old['invoice_number']:
            raise ValidationError(
                "Le numéro d'une facture émise ne peut pas changer "
                "(continuité de la numérotation)."
            )

    def generate_invoice_number(self):
        """
        Numéro légal séquentiel et continu, ex : 25/001551 (facture) ou
        AV25/000012 (avoir). Série propre à chaque société (chaque assujetti),
        par type et par an. ``save`` est atomique : le verrou de
        ``next_number`` tient jusqu'à l'enregistrement.
        """
        current_year = datetime.now().year % 100
        prefix = f"AV{current_year:02d}/" if self.document_type == 'credit_note' \
            else f"{current_year:02d}/"
        return next_number(Invoice, 'invoice_number', prefix,
                           company_id=self.company_id, width=6)
    
    def update_amounts(self):
        """Calculate and update all financial amounts"""
        from django.db.models import Sum
        
        # Calculate subtotal from line items
        line_items = self.line_items.all()
        self.subtotal_ht = line_items.aggregate(total=Sum('line_total'))['total'] or Decimal('0.00')
        
        # Calculate total tax
        self.total_tax = line_items.aggregate(total=Sum('tax_amount'))['total'] or Decimal('0.00')
        
        # Calculate FODEC
        self.fodec_amount = line_items.aggregate(total=Sum('fodec_amount'))['total'] or Decimal('0.00')
        
        # Calculate total discount
        self.total_discount = line_items.aggregate(total=Sum('discount_amount'))['total'] or Decimal('0.00')
        
        # Stamp duty is set by the user (default 1.000 DT for Tunisian invoices)
        # and must be preserved as entered; it only counts towards the total
        # once the invoice has content. (Avant, il était remis à 0 de façon
        # persistante quand la facture était créée avant ses lignes, ce qui
        # faisait perdre le timbre au recalcul suivant.)
        effective_stamp = self.stamp_duty if self.subtotal_ht > 0 else Decimal('0.000')

        # Calculate final total. subtotal_ht est DÉJÀ net de remise (line_total =
        # quantité×prix − remise), donc on ne resoustrait PAS total_discount ici
        # (sinon la remise serait comptée deux fois).
        self.total_amount = self.subtotal_ht + self.total_tax + self.fodec_amount + effective_stamp
        
        # Montant déjà avoiré : il vient en déduction de ce que doit le client.
        self.credited_amount = self.credited_total()

        # Calculate remaining amount
        self.remaining_amount = self.total_amount - self.paid_amount - self.credited_amount
        fully_credited = self.credited_amount > 0 and self.credited_amount >= self.creditable_base()
        if fully_credited:
            # La vente est annulée : on ne laisse pas traîner le résidu du timbre
            # (non restituable) dans les impayés et les relances.
            self.remaining_amount = Decimal('0.000')

        # Update status based on payments. A cancelled invoice is never touched,
        # and an unpaid invoice must never be marked 'paid' just because its total
        # is still 0 (e.g. right after creation, before its line items exist).
        net_due = self.total_amount - self.credited_amount
        if self.status != 'cancelled':
            if fully_credited and self.paid_amount <= 0:
                self.status = 'cancelled'   # intégralement annulée par avoir
            elif net_due > 0 and self.paid_amount >= net_due:
                self.status = 'paid'
            elif self.paid_amount > 0:
                self.status = 'partially_paid'
            elif self.status == 'draft':
                pass  # keep as draft until explicitly opened/sent
            elif self.document_type == 'credit_note':
                self.status = 'open'  # un avoir n'est jamais "en retard"
            elif self.due_date and self.due_date < timezone.now().date():
                self.status = 'overdue'
            else:
                self.status = 'open'

        # Save without triggering recursion
        Invoice.objects.filter(pk=self.pk).update(
            subtotal_ht=self.subtotal_ht,
            total_tax=self.total_tax,
            fodec_amount=self.fodec_amount,
            total_discount=self.total_discount,
            stamp_duty=self.stamp_duty,
            total_amount=self.total_amount,
            paid_amount=self.paid_amount,
            credited_amount=self.credited_amount,
            remaining_amount=self.remaining_amount,
            status=self.status
        )

        # Un avoir modifie le solde de la facture qu'il corrige.
        if self.document_type == 'credit_note' and self.reversed_invoice_id:
            self.reversed_invoice.update_amounts()

    def creditable_base(self):
        """
        Montant maximum qu'on peut avoirer sur cette facture.

        Le droit de timbre n'est pas restituable et ne figure donc jamais sur un
        avoir : la base avoirable est le total TTC hors timbre.
        """
        return (self.total_amount or Decimal('0')) - (self.stamp_duty or Decimal('0'))

    def credited_total(self):
        """Somme TTC des avoirs émis sur cette facture (brouillons exclus)."""
        from django.db.models import Sum

        if not self.pk or self.document_type != 'invoice':
            return Decimal('0.000')
        total = self.credit_notes.exclude(status__in=('draft', 'cancelled')).aggregate(
            total=Sum('total_amount'))['total']
        return total or Decimal('0.000')
    
    def is_overdue(self):
        """Check if invoice is overdue"""
        return self.due_date < timezone.now().date() and self.status in ['open', 'partially_paid']
    
    def days_until_due(self):
        """Get days until invoice is due (negative if overdue)"""
        delta = self.due_date - timezone.now().date()
        return delta.days


class InvoiceItem(TimeStampedModel):
    """Invoice line items matching the screenshot"""
    
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='line_items')
    
    # Product/Service Information
    article = models.ForeignKey(
        'articles.Article', on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Article du catalogue — référence unique depuis la fusion des « produits » dans les articles")
    description = models.TextField(help_text="e.g., Travaux d'assainissement (3D) Mois de août")
    
    # Quantities and Pricing
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=1)
    unit_price = models.DecimalField(max_digits=12, decimal_places=3, help_text="Price per unit")
    
    # Discounts
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, help_text="Discount percentage")
    discount_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Calculated discount amount")
    
    # Tax Information
    tax_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.19'), help_text="Tax rate (e.g., 0.19 for 19%)")
    tax_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Calculated tax amount")
    
    # FODEC (Fonds de Développement de la Compétitivité)
    fodec_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.01'), help_text="Taux FODEC (1%)")
    fodec_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Montant FODEC")
    apply_fodec = models.BooleanField(default=False, help_text="Appliquer FODEC")
    
    # Calculated amounts
    line_subtotal = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Quantity × Unit Price")
    line_total = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Final line total after discount")
    
    # Additional fields
    sequence = models.PositiveIntegerField(default=1, help_text="Order of items in invoice")
    
    class Meta:
        db_table = 'invoice_items'
        ordering = ['sequence', 'created_at']
        indexes = [
            models.Index(fields=['invoice', 'sequence']),
        ]
    
    def __str__(self):
        return f"{self.invoice.invoice_number} - {self.description[:50]}"

    def _assert_invoice_editable(self):
        """Une facture verrouillée (émise/payée) a des lignes intangibles."""
        if self.invoice_id and self.invoice.is_locked:
            raise ValidationError(
                f"Les lignes de la facture {self.invoice.invoice_number} sont "
                f"verrouillées (facture émise ou payée). Créez un avoir."
            )

    def delete(self, *args, **kwargs):
        self._assert_invoice_editable()
        super().delete(*args, **kwargs)

    def save(self, *args, **kwargs):
        self._assert_invoice_editable()

        # Auto-populate unit price from article if article is selected and unit_price is not set
        if self.article and not self.unit_price:
            self.unit_price = self.article.sale_price
        
        # Auto-populate description from article if article is selected and description is empty
        if self.article and not self.description.strip():
            self.description = self.article.name
            
        # Calculate amounts
        self.calculate_amounts()
        super().save(*args, **kwargs)
        
        # Update invoice totals
        if self.invoice_id:
            self.invoice.update_amounts()
    
    def calculate_amounts(self):
        """Calculate line item amounts"""
        # Coerce to Decimal: values coming from JSON (via an untyped ListField)
        # may still be Python floats, and Decimal * float raises TypeError.
        self.quantity = _to_decimal(self.quantity)
        self.unit_price = _to_decimal(self.unit_price)
        self.discount_percent = _to_decimal(self.discount_percent)
        self.tax_rate = _to_decimal(self.tax_rate)
        self.fodec_rate = _to_decimal(self.fodec_rate)

        # Line subtotal (quantity × unit price)
        self.line_subtotal = self.quantity * self.unit_price

        # Discount amount
        if self.discount_percent > 0:
            self.discount_amount = self.line_subtotal * (self.discount_percent / 100)
        else:
            self.discount_amount = Decimal('0.00')

        # Line total after discount
        self.line_total = self.line_subtotal - self.discount_amount

        # FODEC : assis sur le HT après remise. Il se calcule AVANT la TVA,
        # parce qu'il en fait partie de l'assiette (voir ci-dessous).
        if self.apply_fodec:
            self.fodec_amount = self.line_total * self.fodec_rate
        else:
            self.fodec_amount = Decimal('0.00')

        # TVA sur HT + FODEC. Le FODEC est une taxe sur le chiffre d'affaires
        # comprise dans la base d'imposition à la TVA : la calculer sur le seul
        # HT sous-déclare la TVA de 1 % du FODEC-able, et c'est un redressement
        # automatique en contrôle.
        self.tax_amount = (self.line_total + self.fodec_amount) * self.tax_rate

    def get_total_with_tax(self):
        """Get line total including tax"""
        return self.line_total + self.tax_amount
    
    def get_total_with_all_taxes(self):
        """Get line total including all taxes (TVA + FODEC)"""
        return self.line_total + self.tax_amount + self.fodec_amount


class Payment(TimeStampedModel):
    """Payment tracking for invoices"""
    
    # Relations
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='payments')
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='payments')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='payments')
    
    # Payment Information
    # Unique **par société**, pas globalement : le numéro est engendré par
    # société (PAY-26-000001 recommence à 1 pour chacune), et une unicité
    # globale faisait échouer le premier règlement de toute nouvelle société
    # sur une collision. Voir la contrainte dans Meta.
    payment_number = models.CharField(max_length=50, blank=True)
    amount = models.DecimalField(max_digits=15, decimal_places=3)
    currency = models.ForeignKey('core.Currency', on_delete=models.SET_NULL, null=True)
    # Cours appliqué à l'encaissement (voir ``Invoice.exchange_rate``). C'est
    # celui du jour du règlement, qui n'est pas celui de la facture.
    exchange_rate = models.DecimalField(
        max_digits=12, decimal_places=6, default=Decimal('1.000000'),
        help_text="Cours de la devise en dinars à la date du règlement")

    # Retenue à la source tunisienne : part du règlement que le client retient
    # et reverse lui-même au Trésor (1 % régime réel, 10 % honoraires, etc.).
    # `amount` reste le montant imputé sur la facture (net encaissé + retenue) ;
    # la retenue est comptabilisée en avance d'impôt (compte 4364).
    withholding_rate = models.DecimalField(
        max_digits=6, decimal_places=3, default=0,
        help_text="Taux de retenue à la source en % (ex : 1, 1.5, 10)")
    withholding_amount = models.DecimalField(
        max_digits=15, decimal_places=3, default=0,
        help_text="Montant retenu à la source par le client")
    
    # Payment Method
    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('bank_transfer', 'Bank Transfer'),
        ('check', 'Check'),
        ('traite', 'Traite'),
        ('credit_card', 'Credit Card'),
        ('other', 'Other'),
    ]
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='bank_transfer')
    
    # Payment Status
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='completed')
    
    # Dates
    payment_date = models.DateField()
    processed_at = models.DateTimeField(auto_now_add=True)
    
    # Additional Information
    reference = models.CharField(max_length=100, blank=True, help_text="Bank reference, check number, etc.")
    check_number = models.CharField(max_length=50, blank=True, verbose_name="N° de chèque / effet")
    bank_name = models.CharField(max_length=100, blank=True, verbose_name="Banque du tireur")
    notes = models.TextField(blank=True)
    
    # User who registered the payment
    recorded_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True)
    
    class Meta:
        db_table = 'payments'
        ordering = ['-payment_date', '-created_at']
        indexes = [
            models.Index(fields=['invoice', 'payment_date']),
            models.Index(fields=['company', 'status']),
            models.Index(fields=['payment_date', 'status']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'payment_number'],
                name='uniq_payment_number_per_company',
            ),
        ]
    
    def __str__(self):
        return f"Payment {self.payment_number or self.id} - {self.amount} {self.currency}"

    @property
    def net_received(self):
        """Montant effectivement encaissé (règlement moins retenue à la source)."""
        return (self.amount or Decimal('0')) - (self.withholding_amount or Decimal('0'))

    def save(self, *args, **kwargs):
        # Retenue calculée depuis le taux si non saisie manuellement.
        self.withholding_rate = _to_decimal(self.withholding_rate)
        self.withholding_amount = _to_decimal(self.withholding_amount)
        if self.withholding_rate > 0 and self.withholding_amount == 0 and self.amount:
            self.withholding_amount = (
                _to_decimal(self.amount) * self.withholding_rate / Decimal('100')
            ).quantize(Decimal('0.001'))
        if self.withholding_amount > _to_decimal(self.amount):
            raise ValidationError("La retenue à la source ne peut pas dépasser le montant du règlement.")

        with transaction.atomic():
            if not self.payment_number:
                self.payment_number = self.generate_payment_number()
            super().save(*args, **kwargs)

        # Update invoice paid amount
        if self.invoice_id and self.status == 'completed':
            self.update_invoice_payments()
    
    def generate_payment_number(self):
        current_year = datetime.now().year % 100
        return next_number(Payment, 'payment_number', f"PAY-{current_year:02d}-",
                           company_id=self.company_id, width=6)
    
    def update_invoice_payments(self):
        """Update invoice paid amount"""
        from django.db.models import Sum
        
        total_paid = self.invoice.payments.filter(status='completed').aggregate(
            total=Sum('amount')
        )['total'] or Decimal('0.00')
        
        self.invoice.paid_amount = total_paid
        self.invoice.save()


class SalesOrder(TimeStampedModel):
    """Sales Order/Quote model (Devis)"""
    
    # Company and Client Information
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='sales_orders')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='sales_orders')
    
    # Sales Order Identification
    # Unique par société (contrainte en Meta) : le numéro est déjà engendré par
    # société, une unicité globale empêchait toute nouvelle société d'émettre
    # son premier devis — DEV26/000001 étant déjà pris ailleurs.
    order_number = models.CharField(max_length=50, help_text="e.g., DEV25/001234")
    
    # Dates
    order_date = models.DateTimeField(default=timezone.now)
    validity_date = models.DateField(help_text="Date de fin de validité")
    
    # Sales Order Status
    STATUS_CHOICES = [
        ('draft', 'Brouillon'),
        ('sent', 'Envoyé'),
        ('confirmed', 'Confirmé'),
        ('converted', 'Converti en facture'),
        ('expired', 'Expiré'),
        ('cancelled', 'Annulé'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')

    # Chantier/mission devisé. Un devis rattaché donne au projet son montant
    # vendu prévisionnel avant même la première facture (voir apps.projects).
    project = models.ForeignKey(
        'projects.Project', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='quotes',
    )

    # Financial Information
    currency = models.ForeignKey('core.Currency', on_delete=models.SET_NULL, null=True)

    # Payment Terms
    payment_terms = models.CharField(max_length=100, default='30 jours', help_text="Conditions de règlement")
    
    # Delivery Information
    delivery_policy = models.CharField(max_length=200, blank=True, help_text="Politique d'expédition")
    deliver_on_availability = models.BooleanField(default=True, help_text="Livrer chaque article dès disponibilité")
    
    # Sales Information
    vendor = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='vendor_orders')
    sales_team = models.CharField(max_length=100, blank=True, help_text="Équipe de vente")
    client_reference = models.CharField(max_length=100, blank=True, help_text="Référence client")
    
    # Tax Configuration
    TAX_REGIMES = [
        ('normal', 'Régime Normal'),
        ('export', 'Import/Export + DOM-TOM'),
        ('exempt', 'Exonération TVA'),
    ]
    tax_regime = models.CharField(max_length=20, choices=TAX_REGIMES, default='normal')
    
    # Calculated amounts (from line items)
    subtotal_ht = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Montant HT")
    total_tax = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Total TVA")
    fodec_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="FODEC")
    stamp_duty = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Droit de timbre")
    total_discount = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Total remise")
    total_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Total")
    
    # Additional Information
    notes = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True, help_text="Notes internes non visibles au client")
    
    # Conversion tracking
    converted_invoice = models.ForeignKey(Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name='source_order')
    converted_at = models.DateTimeField(null=True, blank=True)
    
    # Timestamps
    sent_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    # Acceptation en ligne (signature depuis le portail client)
    signature_data = models.TextField(blank=True, help_text="Signature manuscrite (image PNG en base64)")
    signer_name = models.CharField(max_length=200, blank=True, help_text="Nom du signataire")
    signed_at = models.DateTimeField(null=True, blank=True)
    signer_ip = models.CharField(max_length=64, blank=True, help_text="Adresse IP au moment de la signature")
    signer_user_agent = models.CharField(max_length=255, blank=True)

    # Empreinte SHA-256 du PDF au moment exact de la signature. C'est elle qui
    # donne sa valeur à la signature : sans elle, on prouve que quelqu'un a
    # signé « un » devis, pas qu'il a signé CELUI-CI dans CETTE version.
    document_hash = models.CharField(max_length=64, blank=True)

    # Jeton de signature propre au devis, indépendant du portail du client.
    # Permet d'envoyer un devis à un interlocuteur qui n'a pas d'accès portail,
    # et de savoir que c'est bien par ce lien-là qu'il a été ouvert.
    # Chiffré : qui détient ce jeton peut consulter et signer le devis. Il
    # reste réversible parce que le lien est réaffiché et renvoyé par email ;
    # la recherche passe par le blind index (apps.core.fields.lookup).
    signature_token = EncryptedCharField(max_length=64, blank=True, default='')
    signature_token_bidx = BlindIndexField(source='signature_token')
    signature_link_sent_at = models.DateTimeField(null=True, blank=True)

    # Accusé d'ouverture (fonctionnalité billing.tracking).
    first_viewed_at = models.DateTimeField(null=True, blank=True)
    last_viewed_at = models.DateTimeField(null=True, blank=True)
    view_count = models.PositiveIntegerField(default=0)

    # Refus explicite du client, avec son motif. Un devis refusé pour cause de
    # prix ne se retravaille pas comme un devis refusé pour cause de délai.
    refused_at = models.DateTimeField(null=True, blank=True)
    refusal_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = 'sales_orders'
        ordering = ['-order_date', '-created_at']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['contact', 'order_date']),
            models.Index(fields=['validity_date', 'status']),
            models.Index(fields=['order_number']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'order_number'],
                name='uniq_sales_order_number_per_company',
            ),
        ]
    
    def __str__(self):
        return f"Devis {self.order_number} - {self.contact.name}"
    
    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.order_number:
                self.order_number = self.generate_order_number()
            super().save(*args, **kwargs)

        # Update calculated amounts
        self.update_amounts()
    
    def generate_order_number(self):
        """Numéro de devis, ex : DEV25/001234."""
        current_year = datetime.now().year % 100
        return next_number(SalesOrder, 'order_number', f"DEV{current_year:02d}/",
                           company_id=self.company_id, width=6)
    
    def update_amounts(self):
        """Calculate and update all financial amounts"""
        from django.db.models import Sum
        
        # Calculate subtotal from line items
        line_items = self.line_items.all()
        self.subtotal_ht = line_items.aggregate(total=Sum('line_total'))['total'] or Decimal('0.00')
        
        # Calculate TVA
        self.total_tax = line_items.aggregate(total=Sum('tax_amount'))['total'] or Decimal('0.00')
        
        # Calculate FODEC (1% of HT amount for certain products)
        self.fodec_amount = line_items.aggregate(
            total=Sum('fodec_amount')
        )['total'] or Decimal('0.00')
        
        # Calculate total discount
        self.total_discount = line_items.aggregate(total=Sum('discount_amount'))['total'] or Decimal('0.00')
        
        # Le droit de timbre est saisi par l'utilisateur (1,000 DT par défaut).
        # On le force seulement à 0 pour un devis vide.
        if self.subtotal_ht <= 0:
            self.stamp_duty = Decimal('0.000')

        # Calculate final total. subtotal_ht est déjà net de remise -> on ne
        # resoustrait pas total_discount (évite de compter la remise deux fois).
        self.total_amount = self.subtotal_ht + self.total_tax + self.fodec_amount + self.stamp_duty

        # Save without triggering recursion
        SalesOrder.objects.filter(pk=self.pk).update(
            subtotal_ht=self.subtotal_ht,
            total_tax=self.total_tax,
            fodec_amount=self.fodec_amount,
            total_discount=self.total_discount,
            stamp_duty=self.stamp_duty,
            total_amount=self.total_amount
        )
    
    def is_expired(self):
        """Check if sales order is expired"""
        return self.validity_date < timezone.now().date() and self.status not in ['confirmed', 'converted', 'cancelled']
    
    def can_convert_to_invoice(self):
        """Check if order can be converted to invoice.

        A quote can be turned into an invoice at any stage as long as it hasn't
        already been converted or cancelled (a freshly created draft included).
        """
        return self.status not in ('converted', 'cancelled') and not self.converted_invoice
    
    def convert_to_invoice(self, user=None):
        """Convert sales order to invoice"""
        if not self.can_convert_to_invoice():
            raise ValidationError("Cannot convert this sales order to invoice")
        
        # La facture naît en **brouillon**, et non « ouverte ».
        #
        # Sortir du brouillon consomme un numéro légal (voir ``Invoice.save``).
        # Créer la facture directement ouverte revenait donc à numéroter un
        # document que personne n'avait relu — et qui reste modifiable tant
        # qu'il n'est ni envoyé ni payé (``is_locked``). Un numéro de la série
        # légale se retrouvait attribué à des montants encore susceptibles de
        # changer.
        #
        # L'utilisateur valide ensuite explicitement, par « Confirmer et
        # ouvrir » — le même geste que pour une facture saisie à la main. Le
        # numéro n'est attribué qu'à ce moment.
        invoice = Invoice.objects.create(
            company=self.company,
            contact=self.contact,
            status='draft',
            invoice_date=timezone.now().date(),
            due_date=timezone.now().date() + timedelta(days=30),
            currency=self.currency,
            sales_team=self.sales_team,
            assigned_user=self.vendor,
            notes=self.notes,
            internal_notes=self.internal_notes
        )
        
        # Copy line items (keep TVA *and* FODEC from the quote)
        for order_item in self.line_items.all():
            InvoiceItem.objects.create(
                invoice=invoice,
                article=order_item.article,
                description=order_item.description,
                quantity=order_item.quantity,
                unit_price=order_item.unit_price,
                discount_percent=order_item.discount_percent,
                tax_rate=order_item.tax_rate,
                fodec_rate=order_item.fodec_rate,
                apply_fodec=order_item.apply_fodec,
            )

        # Carry the stamp duty (Droit de timbre) chosen on the quote over to the
        # invoice. It was zeroed while the invoice was still empty, so restore it
        # now that it has line items, then recompute the totals.
        invoice.stamp_duty = self.stamp_duty or Decimal('0.000')
        invoice.save()

        # Update status and link
        self.status = 'converted'
        self.converted_invoice = invoice
        self.converted_at = timezone.now()
        self.save()
        
        return invoice

    def ensure_signature_token(self):
        """Jeton du lien de signature, créé à la demande.

        Rotatif : régénérer le jeton invalide l'ancien lien. C'est le geste à
        faire quand un devis part au mauvais destinataire.
        """
        import secrets

        if not self.signature_token:
            self.signature_token = secrets.token_urlsafe(32)[:64]
            # Le blind index doit être réécrit avec le jeton, sinon le lien
            # envoyé au client ne serait retrouvé par aucune requête.
            self.save(update_fields=['signature_token', 'signature_token_bidx'])
        return self.signature_token


class QuoteEvent(TimeStampedModel):
    """
    Journal de vie d'un devis : envoyé, ouvert, téléchargé, signé, refusé.

    C'est à la fois l'accusé d'ouverture vendu au commercial (« il a regardé le
    devis trois fois hier, relance-le ») et la chaîne de preuve d'une signature
    électronique. Les deux ont besoin exactement des mêmes informations —
    horodatage, adresse IP, navigateur — donc une seule table les porte.

    Table en écriture seule : on n'y modifie ni n'y supprime jamais rien. Un
    journal qu'on peut réécrire ne prouve plus rien.
    """

    KIND_CHOICES = [
        ('link_sent', 'Lien de signature envoyé'),
        ('opened', 'Devis ouvert'),
        ('downloaded', 'PDF téléchargé'),
        ('signed', 'Devis signé'),
        ('refused', 'Devis refusé'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='quote_events',
    )
    sales_order = models.ForeignKey(
        SalesOrder, on_delete=models.CASCADE, related_name='events',
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, db_index=True)

    ip = models.CharField(max_length=64, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    actor_name = models.CharField(max_length=200, blank=True)
    # Canal d'accès : portail client général ou lien de signature du devis.
    source = models.CharField(max_length=20, blank=True)
    meta = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = 'quote_events'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['sales_order', 'kind']),
            models.Index(fields=['company', 'created_at']),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} — devis {self.sales_order_id}"


class SalesOrderItem(TimeStampedModel):
    """Sales Order line items"""
    
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name='line_items')
    
    # Product/Service Information
    article = models.ForeignKey(
        'articles.Article', on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Article du catalogue — référence unique depuis la fusion des « produits » dans les articles")
    description = models.TextField(help_text="Description du produit/service")
    
    # Quantities and Pricing
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=1)
    unit_price = models.DecimalField(max_digits=12, decimal_places=3, help_text="Prix unitaire")
    
    # Discounts
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, help_text="Remise %")
    discount_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Montant remise")
    
    # Tax Information
    tax_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.19'), help_text="Taux TVA")
    tax_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Montant TVA")
    
    # FODEC (Fonds de Développement de la Compétitivité)
    fodec_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.01'), help_text="Taux FODEC (1%)")
    fodec_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Montant FODEC")
    apply_fodec = models.BooleanField(default=False, help_text="Appliquer FODEC")
    
    # Calculated amounts
    line_subtotal = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Quantité × Prix unitaire")
    line_total = models.DecimalField(max_digits=12, decimal_places=3, default=0, help_text="Total ligne après remise")
    
    # Additional fields
    sequence = models.PositiveIntegerField(default=1, help_text="Ordre des articles")
    
    class Meta:
        db_table = 'sales_order_items'
        ordering = ['sequence', 'created_at']
        indexes = [
            models.Index(fields=['sales_order', 'sequence']),
        ]
    
    def __str__(self):
        return f"{self.sales_order.order_number} - {self.description[:50]}"
    
    def save(self, *args, **kwargs):
        # Auto-populate unit price from article if article is selected and unit_price is not set
        if self.article and not self.unit_price:
            self.unit_price = self.article.sale_price
        
        # Auto-populate description from article if article is selected and description is empty
        if self.article and not self.description.strip():
            self.description = self.article.name
            
        # Calculate amounts
        self.calculate_amounts()
        super().save(*args, **kwargs)
        
        # Update sales order totals
        if self.sales_order_id:
            self.sales_order.update_amounts()
    
    def calculate_amounts(self):
        """Calculate line item amounts"""
        # Coerce to Decimal (JSON floats would break Decimal arithmetic).
        self.quantity = _to_decimal(self.quantity)
        self.unit_price = _to_decimal(self.unit_price)
        self.discount_percent = _to_decimal(self.discount_percent)
        self.tax_rate = _to_decimal(self.tax_rate)
        self.fodec_rate = _to_decimal(self.fodec_rate)

        # Line subtotal (quantity × unit price)
        self.line_subtotal = self.quantity * self.unit_price

        # Discount amount
        if self.discount_percent > 0:
            self.discount_amount = self.line_subtotal * (self.discount_percent / 100)
        else:
            self.discount_amount = Decimal('0.00')

        # Line total after discount
        self.line_total = self.line_subtotal - self.discount_amount

        # FODEC assis sur le HT après remise, calculé avant la TVA : il entre
        # dans l'assiette de celle-ci (même règle que sur la facture, sans quoi
        # le devis n'annoncerait pas le montant qui sera facturé).
        if self.apply_fodec:
            self.fodec_amount = self.line_total * self.fodec_rate
        else:
            self.fodec_amount = Decimal('0.00')

        # TVA sur HT + FODEC.
        self.tax_amount = (self.line_total + self.fodec_amount) * self.tax_rate

    def get_total_with_all_taxes(self):
        """Get line total including all taxes"""
        return self.line_total + self.tax_amount + self.fodec_amount


# TaxRate is defined in apps.fiscal.models - we'll import and use that one

class InvoiceReminder(TimeStampedModel):
    """Relance d'impayé envoyée pour une facture, à un niveau donné (J+X).

    Sert d'anti-doublon : une facture ne reçoit qu'une seule relance par niveau.
    """
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='invoice_reminders')
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='reminders')
    level_days = models.PositiveIntegerField(help_text='Niveau de relance (jours après échéance)')
    sent_to = models.EmailField()
    success = models.BooleanField(default=True)
    error = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = 'invoice_reminders'
        constraints = [
            models.UniqueConstraint(fields=['invoice', 'level_days'],
                                    name='uniq_reminder_per_level'),
        ]
        indexes = [models.Index(fields=['company', 'created_at'])]

    def __str__(self):
        return f"Relance J+{self.level_days} {self.invoice_id} -> {self.sent_to}"


class RecurringInvoice(TimeStampedModel):
    """Modèle de facture récurrente (abonnement) : génère automatiquement des
    factures selon une périodicité, sans intervention manuelle.

    La tâche Celery ``generate_recurring_invoices`` traite chaque nuit les
    modèles dont ``next_run`` est atteint : elle crée une facture (brouillon,
    ou validée + envoyée si ``auto_send``), puis avance ``next_run``.
    """
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='recurring_invoices')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='recurring_invoices')
    title = models.CharField(max_length=200, help_text="Libellé interne, ex. « Maintenance mensuelle »")
    currency = models.ForeignKey('core.Currency', on_delete=models.SET_NULL, null=True)

    FREQUENCY_CHOICES = [
        ('weekly', 'Hebdomadaire'),
        ('monthly', 'Mensuelle'),
        ('quarterly', 'Trimestrielle'),
        ('yearly', 'Annuelle'),
    ]
    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default='monthly')
    interval = models.PositiveIntegerField(default=1, help_text="Tous les N cycles (ex. 2 = tous les 2 mois)")

    next_run = models.DateField(help_text="Prochaine date de génération")
    end_date = models.DateField(null=True, blank=True, help_text="Arrêt après cette date (optionnel)")
    due_days = models.PositiveIntegerField(default=30, help_text="Échéance = date d'émission + N jours")

    auto_send = models.BooleanField(default=False, help_text="Valider et envoyer par email dès génération")
    is_active = models.BooleanField(default=True)

    notes = models.TextField(blank=True)
    last_generated_at = models.DateTimeField(null=True, blank=True)
    generated_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'recurring_invoices'
        ordering = ['next_run']
        indexes = [models.Index(fields=['company', 'is_active', 'next_run'])]

    def __str__(self):
        return f"{self.title} — {self.contact.name}"

    def advance_next_run(self):
        """Avance ``next_run`` d'un cycle (frequency × interval)."""
        from dateutil.relativedelta import relativedelta
        step = {
            'weekly': relativedelta(weeks=self.interval),
            'monthly': relativedelta(months=self.interval),
            'quarterly': relativedelta(months=3 * self.interval),
            'yearly': relativedelta(years=self.interval),
        }[self.frequency]
        self.next_run = self.next_run + step
        # Désactive si on a dépassé la date de fin.
        if self.end_date and self.next_run > self.end_date:
            self.is_active = False


class RecurringInvoiceItem(TimeStampedModel):
    """Ligne d'un modèle de facture récurrente (copiée à chaque génération)."""
    recurring = models.ForeignKey(RecurringInvoice, on_delete=models.CASCADE, related_name='line_items')
    article = models.ForeignKey('articles.Article', on_delete=models.SET_NULL, null=True, blank=True)
    description = models.TextField()
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=1)
    unit_price = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.19'))
    fodec_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.01'))
    apply_fodec = models.BooleanField(default=False)
    sequence = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = 'recurring_invoice_items'
        ordering = ['sequence']


class OnlinePaymentAttempt(TimeStampedModel):
    """Session de paiement en ligne (portail client) auprès d'une passerelle
    tunisienne (Konnect/Paymee). Le webhook vérifié la passe à « completed »
    et crée le règlement — idempotent."""

    STATUS_CHOICES = [
        ('pending', 'En attente'),
        ('completed', 'Payée'),
        ('failed', 'Échouée'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='online_payment_attempts')
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE,
                                related_name='online_payment_attempts')
    gateway = models.CharField(max_length=20)                 # konnect | paymee
    reference = models.CharField(max_length=100, db_index=True)  # ref passerelle
    amount = models.DecimalField(max_digits=15, decimal_places=3)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    raw = models.JSONField(default=dict, blank=True, help_text="Dernière réponse passerelle")

    class Meta:
        db_table = 'online_payment_attempts'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.gateway}:{self.reference} ({self.status})'


class DeliveryNote(TimeStampedModel):
    """Bon de livraison : liste des articles/quantités remis au client,
    signé à la réception. Sans montants légaux (ce n'est pas une facture) ;
    peut être généré depuis une facture ou créé librement."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='delivery_notes')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='delivery_notes')
    invoice = models.ForeignKey(Invoice, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='delivery_notes')
    number = models.CharField(max_length=50, blank=True)   # BL26/000123, unique par société
    delivery_date = models.DateField()
    delivery_address = models.CharField(max_length=255, blank=True,
                                        help_text="Adresse de livraison si différente du siège")
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        db_table = 'delivery_notes'
        ordering = ['-delivery_date', '-id']
        indexes = [models.Index(fields=['company', 'delivery_date'])]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'number'],
                condition=~models.Q(number=''),
                name='uniq_delivery_note_number_per_company',
            ),
        ]

    def __str__(self):
        return f'BL {self.number}'

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.number:
                # Séquence annuelle simple (pas de contrainte légale de type facture).
                self.number = next_number(
                    DeliveryNote, 'number', f'BL{datetime.now().year % 100:02d}/',
                    company_id=self.company_id, width=6)
            super().save(*args, **kwargs)


class DeliveryNoteItem(TimeStampedModel):
    delivery_note = models.ForeignKey(DeliveryNote, on_delete=models.CASCADE, related_name='items')
    description = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    unit = models.CharField(max_length=30, blank=True, help_text="Ex. pièce, kg, carton")

    class Meta:
        db_table = 'delivery_note_items'
        ordering = ['id']

    def __str__(self):
        return self.description


# Facture électronique (configuration, archive probante, journal) : modèles
# définis dans leur propre module, enregistrés ici sous l'application billing.
from .einvoice.models import EInvoiceConfig, EInvoiceDocument, EInvoiceEvent  # noqa: E402,F401

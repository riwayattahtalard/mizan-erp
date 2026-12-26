# backend/apps/contracts/models.py
from django.db import models
from django.core.exceptions import ValidationError
from decimal import Decimal
from apps.core.models import TimeStampedModel


class Contract(TimeStampedModel):
    """Main contract model with company isolation"""
    
    # Company and Relations
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='contracts')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='contracts')
    
    # Contract Identification
    # Unique par société (contrainte en Meta) : la référence est saisie par
    # l'utilisateur, et une unicité globale interdisait à une deuxième société
    # d'employer sa propre numérotation — « CTR-2026-0001 » étant déjà pris.
    contract_number = models.CharField(max_length=50)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    
    # Contract Type
    CONTRACT_TYPES = [
        ('service', 'Service Contract'),
        ('maintenance', 'Maintenance Contract'),
        ('cleaning', 'Cleaning Contract'),
        ('supply', 'Supply Contract'),
        ('consulting', 'Consulting Contract'),
        ('subscription', 'Subscription'),
        ('one_time', 'One-time Service'),
    ]
    contract_type = models.CharField(max_length=20, choices=CONTRACT_TYPES, default='service')
    
    # Duration and Dates
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    renewal_date = models.DateField(null=True, blank=True)
    
    # Auto-renewal Settings
    auto_renewal = models.BooleanField(default=False)
    renewal_period_months = models.IntegerField(default=12, help_text="Renewal period in months")
    renewal_notice_days = models.IntegerField(default=30, help_text="Notice period for renewal in days")
    
    # Financial Terms
    total_value = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    currency = models.ForeignKey('core.Currency', on_delete=models.SET_NULL, null=True)
    
    # Payment Terms
    PAYMENT_FREQUENCIES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('semi_annual', 'Semi-Annual'),
        ('annual', 'Annual'),
        ('one_time', 'One Time'),
        ('milestone', 'Milestone Based'),
    ]
    payment_frequency = models.CharField(max_length=20, choices=PAYMENT_FREQUENCIES, default='monthly')
    payment_terms_days = models.IntegerField(default=30, help_text="Payment due days")
    
    # Status Management
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('pending_approval', 'Pending Approval'),
        ('active', 'Active'),
        ('suspended', 'Suspended'),
        ('expired', 'Expired'),
        ('terminated', 'Terminated'),
        ('completed', 'Completed'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    
    # Financial Tracking
    total_invoiced = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    total_paid = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    outstanding_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    
    # Assignment and Management
    assigned_user = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_contracts')
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, related_name='created_contracts')
    approved_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_contracts')
    approved_at = models.DateTimeField(null=True, blank=True)
    
    # Performance Metrics
    performance_rating = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True, help_text="Average performance rating 1-5")
    client_satisfaction = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True, help_text="Client satisfaction 1-5")
    
    # Terms and Conditions
    terms_and_conditions = models.TextField(blank=True)
    special_clauses = models.TextField(blank=True)
    cancellation_terms = models.TextField(blank=True)
    
    # Internal Notes
    notes = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True)
    
    class Meta:
        db_table = 'contracts'
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['contact', 'status']),
            models.Index(fields=['contract_number']),
            models.Index(fields=['start_date', 'end_date']),
            models.Index(fields=['assigned_user']),
            models.Index(fields=['renewal_date']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'contract_number'],
                name='uniq_contract_number_per_company',
            ),
        ]
    
    def __str__(self):
        return f"{self.contract_number} - {self.contact.get_display_name()}"
    
    def clean(self):
        # Ensure contact belongs to same company
        if self.contact and self.contact.company != self.company:
            raise ValidationError("Contact must belong to the same company")
        
        # Ensure end_date is after start_date
        if self.end_date and self.end_date <= self.start_date:
            raise ValidationError("End date must be after start date")
    
    def get_duration_months(self):
        """Get contract duration in months"""
        if self.end_date:
            delta = self.end_date - self.start_date
            return int(delta.days / 30.44)  # Average days per month
        return None
    
    def get_monthly_value(self):
        """Calculate monthly contract value"""
        if self.payment_frequency == 'monthly':
            return self.total_value
        elif self.payment_frequency == 'quarterly':
            return self.total_value / 3
        elif self.payment_frequency == 'annual':
            return self.total_value / 12
        return self.total_value
    
    def is_renewable(self):
        """Check if contract is eligible for renewal"""
        from django.utils import timezone
        
        if not self.renewal_date:
            return False
        
        notice_date = self.renewal_date - timezone.timedelta(days=self.renewal_notice_days)
        return timezone.now().date() >= notice_date
    
    def days_until_expiry(self):
        """Get days until contract expires"""
        if self.end_date:
            from django.utils import timezone
            delta = self.end_date - timezone.now().date()
            return delta.days
        return None
    
    def get_payment_schedule(self):
        """Generate payment schedule for the contract"""
        if not self.start_date or not self.end_date:
            return []
        
        from dateutil.relativedelta import relativedelta
        import calendar
        
        schedule = []
        current_date = self.start_date
        
        # Determine payment interval
        if self.payment_frequency == 'monthly':
            interval = relativedelta(months=1)
        elif self.payment_frequency == 'quarterly':
            interval = relativedelta(months=3)
        elif self.payment_frequency == 'semi_annual':
            interval = relativedelta(months=6)
        elif self.payment_frequency == 'annual':
            interval = relativedelta(years=1)
        else:
            return []  # One-time or milestone payments handled separately
        
        payment_amount = self.get_monthly_value()
        invoice_number = 1
        
        while current_date <= self.end_date:
            # Calculate due date
            due_date = current_date + relativedelta(days=self.payment_terms_days)
            
            schedule.append({
                'invoice_number': f"{self.contract_number}-{invoice_number:03d}",
                'period_start': current_date,
                'period_end': min(current_date + interval - relativedelta(days=1), self.end_date),
                'invoice_date': current_date,
                'due_date': due_date,
                'amount': payment_amount,
                'currency': self.currency.code if self.currency else 'TND'
            })
            
            current_date += interval
            invoice_number += 1
        
        return schedule


class ContractLine(TimeStampedModel):
    """Individual line items in contracts"""
    
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name='lines')
    # PROTECT et non CASCADE : supprimer un article du catalogue ne doit pas
    # effacer en silence les lignes des contrats qui s'y réfèrent — l'ancien
    # CASCADE faisait disparaître l'engagement commercial avec le produit.
    article = models.ForeignKey(
        'articles.Article', on_delete=models.PROTECT, related_name='contract_lines')
    site = models.ForeignKey('sites.Site', on_delete=models.CASCADE, null=True, blank=True)
    
    # Line Details
    description = models.TextField(blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=1)
    # Trois décimales : le dinar se compte en millimes, comme partout ailleurs.
    unit_price = models.DecimalField(max_digits=12, decimal_places=3)
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    
    # Calculated Fields
    line_total = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    
    # Service Specific
    service_frequency = models.CharField(max_length=20, blank=True, help_text="Override service frequency")
    special_instructions = models.TextField(blank=True)
    
    class Meta:
        db_table = 'contract_lines'
        indexes = [
            models.Index(fields=['contract', 'article']),
            models.Index(fields=['site']),
        ]
    
    def __str__(self):
        return f"{self.article.name} - {self.contract.contract_number}"
    
    def save(self, *args, **kwargs):
        # Calculate line total.
        # ``Decimal('100') `` et non ``100`` : la remise par défaut vaut 0 (un
        # entier), et ``0 / 100`` produit un float que Python refuse de
        # multiplier par un Decimal. Créer une ligne de contrat sans remise
        # explicite levait donc une TypeError — aucun test ne passait par là.
        subtotal = Decimal(self.quantity) * Decimal(self.unit_price)
        discount = Decimal(self.discount_percent or 0) / Decimal('100')
        self.line_total = subtotal - (subtotal * discount)
        
        # Le total du contrat est recalculé par contracts.signals (création,
        # modification et suppression de ligne).
        super().save(*args, **kwargs)


class ContractRenewal(TimeStampedModel):
    """Track contract renewals"""
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('completed', 'Completed'),
    ]
    
    original_contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name='renewals')
    new_contract = models.ForeignKey(Contract, on_delete=models.SET_NULL, null=True, blank=True, related_name='renewed_from')
    
    # Renewal Details
    renewal_date = models.DateField()
    new_start_date = models.DateField()
    new_end_date = models.DateField()
    new_total_value = models.DecimalField(max_digits=15, decimal_places=3)
    
    # Terms Changes
    value_change_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    terms_changes = models.TextField(blank=True, help_text="Description of any term changes")
    
    # Status and Approval
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    requested_by = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='requested_renewals')
    approved_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_renewals')
    approved_at = models.DateTimeField(null=True, blank=True)
    
    # Client Response
    client_accepted = models.BooleanField(null=True, blank=True)
    client_response_date = models.DateField(null=True, blank=True)
    client_notes = models.TextField(blank=True)
    
    class Meta:
        db_table = 'contract_renewals'
        indexes = [
            models.Index(fields=['original_contract', 'status']),
            models.Index(fields=['renewal_date']),
        ]
        ordering = ['-created_at']
    
    def __str__(self):
        return f"Renewal - {self.original_contract.contract_number}"


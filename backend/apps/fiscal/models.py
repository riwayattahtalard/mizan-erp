# backend/apps/fiscal/models.py
from django.db import models
from django.core.exceptions import ValidationError
from apps.core.models import TimeStampedModel


class FiscalData(TimeStampedModel):
    """Fiscal information for contacts (Tunisian tax system)"""
    
    contact = models.OneToOneField('contacts.Contact', on_delete=models.CASCADE, related_name='fiscal_data')
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)  # Denormalized for performance
    
    # Tunisian Fiscal Fields
    unique_identifier = models.CharField(max_length=20, help_text="Matricule fiscal unique (6 digits)")
    control_key = models.CharField(max_length=20, help_text="Clé de contrôle (H)")
    tva_code = models.CharField(max_length=20, help_text="Code TVA (A)")
    category_code = models.CharField(max_length=20, help_text="Code catégorie (M)")
    establishment_number = models.CharField(max_length=10, help_text="Numéro d'établissement secondaire (000)")
    
    # Computed Fields
    fiscal_registration = models.CharField(max_length=50, blank=True, help_text="Matricule fiscal complet")
    vat_number = models.CharField(max_length=50, blank=True, help_text="Numéro TVA complet")
    
    # Additional Registration Numbers
    commerce_register = models.CharField(max_length=50, blank=True, help_text="Registre de commerce")
    cnss_number = models.CharField(max_length=50, blank=True, help_text="Numéro CNSS")
    customs_code = models.CharField(max_length=50, blank=True, help_text="Code douane")
    
    # Tax Information
    tax_regime = models.CharField(max_length=50, default='normal', choices=[
        ('normal', 'Régime Normal'),
        ('simplified', 'Régime Simplifié'),
        ('forfait', 'Régime Forfaitaire'),
        ('exempt', 'Exonéré'),
    ])
    
    vat_regime = models.CharField(max_length=50, default='standard', choices=[
        ('standard', 'Taux Standard'),
        ('reduced', 'Taux Réduit'),
        ('exempt', 'Exonéré'),
        ('suspended', 'Suspendu'),
    ])
    
    # Fiscal Periods
    fiscal_year_start = models.DateField(null=True, blank=True, help_text="Début exercice fiscal")
    fiscal_year_end = models.DateField(null=True, blank=True, help_text="Fin exercice fiscal")
    
    # Status
    is_vat_registered = models.BooleanField(default=False)
    is_tax_resident = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    
    # Validation dates
    validated_at = models.DateTimeField(null=True, blank=True)
    validated_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)
    
    class Meta:
        db_table = 'fiscal_data'
        indexes = [
            models.Index(fields=['company', 'unique_identifier']),
            models.Index(fields=['fiscal_registration']),
            models.Index(fields=['vat_number']),
            models.Index(fields=['commerce_register']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'unique_identifier'],
                name='unique_fiscal_id_per_company'
            ),
        ]
    
    def __str__(self):
        return f"Fiscal Data - {self.contact.get_display_name()}"
    
    def clean(self):
        # Ensure contact belongs to same company
        if self.contact and self.contact.company != self.company:
            raise ValidationError("Contact must belong to the same company")
        
        # Validate Tunisian fiscal format
        if self.unique_identifier and len(self.unique_identifier) != 6:
            raise ValidationError("Unique identifier must be 6 digits")
        
        if self.control_key and len(self.control_key) != 1:
            raise ValidationError("Control key must be 1 character")
    
    def save(self, *args, **kwargs):
        # Auto-generate fiscal registration and VAT number
        if self.unique_identifier and self.control_key and self.tva_code and self.category_code and self.establishment_number:
            self.fiscal_registration = f"{self.unique_identifier}{self.control_key}{self.tva_code}{self.category_code}"
            self.vat_number = f"{self.unique_identifier}{self.control_key}{self.tva_code}{self.category_code}{self.establishment_number}"
        
        super().save(*args, **kwargs)
    
    def get_formatted_fiscal_number(self):
        """Get formatted fiscal number for display"""
        if self.fiscal_registration:
            return f"{self.fiscal_registration[:6]}-{self.fiscal_registration[6:]}"
        return ""
    
    def get_formatted_vat_number(self):
        """Get formatted VAT number for display"""
        if self.vat_number:
            parts = [
                self.vat_number[:6],
                self.vat_number[6:7],
                self.vat_number[7:8],
                self.vat_number[8:9],
                self.vat_number[9:]
            ]
            return "-".join(parts)
        return ""


class FiscalYear(TimeStampedModel):
    """Fiscal year management for companies"""
    
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='fiscal_years')
    
    # Year Details
    name = models.CharField(max_length=50)  # e.g., "2024", "FY 2023-2024"
    start_date = models.DateField()
    end_date = models.DateField()
    
    # Status
    is_current = models.BooleanField(default=False)
    is_closed = models.BooleanField(default=False)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)
    
    # Settings
    declaration_frequency = models.CharField(max_length=20, default='monthly', choices=[
        ('monthly', 'Mensuelle'),
        ('quarterly', 'Trimestrielle'),
        ('annual', 'Annuelle'),
    ])
    
    class Meta:
        db_table = 'fiscal_years'
        unique_together = ['company', 'name']
        indexes = [
            models.Index(fields=['company', 'is_current']),
            models.Index(fields=['start_date', 'end_date']),
        ]
        ordering = ['-start_date']
    
    def __str__(self):
        return f"{self.name} ({self.company.name})"
    
    def clean(self):
        # Ensure end_date is after start_date
        if self.end_date <= self.start_date:
            raise ValidationError("End date must be after start date")
        
        # Ensure only one current fiscal year per company
        if self.is_current:
            existing_current = FiscalYear.objects.filter(
                company=self.company,
                is_current=True
            ).exclude(id=self.id)
            if existing_current.exists():
                raise ValidationError("Only one fiscal year can be current per company")
    
    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)
    
    def get_quarters(self):
        """Get quarters for this fiscal year"""
        from datetime import timedelta
        import calendar
        
        quarters = []
        current_date = self.start_date
        quarter_num = 1
        
        while current_date < self.end_date:
            # Calculate quarter end (3 months later)
            if current_date.month <= 9:
                quarter_end = current_date.replace(
                    month=current_date.month + 3,
                    day=calendar.monthrange(current_date.year, current_date.month + 3)[1]
                )
            else:
                # Handle year transition
                quarter_end = current_date.replace(
                    year=current_date.year + 1,
                    month=current_date.month - 9,
                    day=calendar.monthrange(current_date.year + 1, current_date.month - 9)[1]
                )
            
            # Don't exceed fiscal year end
            if quarter_end > self.end_date:
                quarter_end = self.end_date
            
            quarters.append({
                'number': quarter_num,
                'name': f"Q{quarter_num} {self.name}",
                'start_date': current_date,
                'end_date': quarter_end,
            })
            
            current_date = quarter_end + timedelta(days=1)
            quarter_num += 1
        
        return quarters
    
    def get_months(self):
        """Get months for this fiscal year"""
        from datetime import timedelta
        import calendar
        
        months = []
        current_date = self.start_date
        
        while current_date < self.end_date:
            # Get last day of month
            month_end = current_date.replace(
                day=calendar.monthrange(current_date.year, current_date.month)[1]
            )
            
            # Don't exceed fiscal year end
            if month_end > self.end_date:
                month_end = self.end_date
            
            months.append({
                'name': current_date.strftime('%B %Y'),
                'start_date': current_date,
                'end_date': month_end,
                'month': current_date.month,
                'year': current_date.year,
            })
            
            # Move to next month
            if current_date.month == 12:
                current_date = current_date.replace(year=current_date.year + 1, month=1, day=1)
            else:
                current_date = current_date.replace(month=current_date.month + 1, day=1)
        
        return months


class TaxRate(TimeStampedModel):
    """Tax rates for different types of taxes"""
    
    TAX_TYPES = [
        ('vat', 'TVA'),
        ('income_tax', 'Impôt sur le Revenu'),
        ('corporate_tax', 'Impôt sur les Sociétés'),
        ('withholding_tax', 'Retenue à la Source'),
        ('stamp_duty', 'Droit de Timbre'),
    ]
    
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='tax_rates')
    
    # Tax Details
    tax_type = models.CharField(max_length=20, choices=TAX_TYPES)
    name = models.CharField(max_length=100)
    rate = models.DecimalField(max_digits=5, decimal_places=4, help_text="Rate as decimal (e.g., 0.19 for 19%)")
    
    # Validity
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    
    # Description
    description = models.TextField(blank=True)
    legal_reference = models.CharField(max_length=255, blank=True)
    
    class Meta:
        db_table = 'tax_rates'
        indexes = [
            models.Index(fields=['company', 'tax_type', 'is_active']),
            models.Index(fields=['effective_from', 'effective_to']),
        ]
        ordering = ['-effective_from']
    
    def __str__(self):
        return f"{self.name} ({self.rate * 100}%)"
    
    def get_percentage(self):
        """Get rate as percentage"""
        return self.rate * 100
    
    def is_valid_for_date(self, date):
        """Check if rate is valid for a specific date"""
        if date < self.effective_from:
            return False
        if self.effective_to and date > self.effective_to:
            return False
        return self.is_active


class ObligationFiling(TimeStampedModel):
    """Trace du dépôt d'une échéance légale de la société elle-même.

    Le calendrier des échéances (déclaration mensuelle, CNSS, acomptes…) est
    calculé, pas stocké : voir ``apps.fiscal.deadlines``. Ce modèle ne retient
    que le fait qu'une occurrence donnée a été déposée, pour que le tableau de
    bord distingue « à faire » de « fait ».

    Les montants déclarés ne sont pas recopiés ici : ils se recalculent depuis
    le grand livre (accounting/reports/monthly-tax). Un cabinet suit ses
    clients comme autant de sociétés, chacune avec ses propres dépôts.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='obligation_filings',
    )
    # Code de l'obligation, tel que défini dans apps.fiscal.deadlines.OBLIGATIONS
    # (ex. « monthly_tax »). Volontairement libre : le calendrier légal évolue
    # plus vite qu'un choices figé en base.
    code = models.CharField(max_length=40)
    # Identifiant de la période concernée : « 2026-06 », « 2026-T2 », « 2026 ».
    period_key = models.CharField(max_length=20)
    due_date = models.DateField(help_text="Date limite légale de cette occurrence")

    filed_at = models.DateField(help_text="Date de dépôt effective")
    amount_paid = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True)
    reference = models.CharField(max_length=100, blank=True, help_text="N° de quittance / référence de télédéclaration")
    notes = models.TextField(blank=True)

    filed_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='obligation_filings',
    )

    class Meta:
        db_table = 'fiscal_obligation_filings'
        verbose_name = "dépôt d'obligation fiscale"
        verbose_name_plural = "dépôts d'obligations fiscales"
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'code', 'period_key'],
                name='unique_obligation_filing_per_period',
            ),
        ]
        indexes = [
            models.Index(fields=['company', 'due_date']),
        ]
        ordering = ['-due_date']

    def __str__(self):
        return f"{self.code} {self.period_key} — déposée le {self.filed_at}"

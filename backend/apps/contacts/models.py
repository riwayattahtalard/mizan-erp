# backend/apps/contacts/models.py
from django.db import models, transaction
from django.core.exceptions import ValidationError
from django.contrib.postgres.search import SearchVectorField
from django.contrib.postgres.indexes import GinIndex
from apps.core.fields import BlindIndexField, EncryptedCharField
from apps.core.models import TimeStampedModel
from apps.customfields.mixins import CustomDataModel


class Contact(CustomDataModel, TimeStampedModel):
    """Client/Contact model with company isolation"""
    
    # Company Association (Multi-tenancy)
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='contacts')

    # Effacement RGPD : la fiche reste (ses factures en dépendent) mais ses
    # données personnelles sont parties. Le drapeau évite de la confondre avec
    # une fiche incomplète et sert de preuve qu'on a répondu à la demande.
    is_anonymized = models.BooleanField(
        default=False, db_index=True, verbose_name="Anonymisé (RGPD)")
    anonymized_at = models.DateTimeField(null=True, blank=True)
    
    # Linked Company (when this contact represents a company)
    linked_company = models.ForeignKey('companies.Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='linked_contacts', help_text="Company this contact represents")
    
    # Basic Information
    name = models.CharField(max_length=255)
    company_name = models.CharField(max_length=255, blank=True)
    is_company = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    
    # Client Type (Tunisian Classification)
    CLIENT_TYPES = [
        ('particulier', 'Particulier'),
        ('societe', 'Société'),
    ]
    client_type = models.CharField(max_length=50, choices=CLIENT_TYPES, default='particulier')
    
    # Contact Person (if is_company=True)
    contact_person_name = models.CharField(max_length=255, blank=True)
    contact_person_title = models.CharField(max_length=100, blank=True)
    contact_person_email = models.EmailField(blank=True)
    contact_person_phone = models.CharField(max_length=50, blank=True)
    
    # Address Information
    street = models.CharField(max_length=255, blank=True)
    street2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    zip_code = models.CharField(max_length=50, blank=True)
    state = models.CharField(max_length=100, blank=True)
    country = models.ForeignKey('core.Country', on_delete=models.SET_NULL, null=True, blank=True)

    # Géolocalisation du siège (pour la carte et l'optimisation de tournées, au
    # même titre que les sites — un passage peut se faire au siège du client).
    latitude = models.DecimalField(max_digits=10, decimal_places=8, null=True, blank=True)
    longitude = models.DecimalField(max_digits=11, decimal_places=8, null=True, blank=True)
    GEO_SOURCES = [
        ('', 'Aucune'),
        ('gps', 'GPS terrain (précis)'),
        ('manual', 'Saisie manuelle'),
        ('region', 'Géocodage région (approx.)'),
    ]
    geo_source = models.CharField(max_length=10, choices=GEO_SOURCES, blank=True, default='')
    geo_updated_at = models.DateTimeField(null=True, blank=True)

    # Contact Information
    phone = models.CharField(max_length=50, blank=True)
    mobile = models.CharField(max_length=50, blank=True)
    fax = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)
    
    # Social Media
    linkedin_url = models.URLField(blank=True)
    facebook_url = models.URLField(blank=True)
    twitter_handle = models.CharField(max_length=50, blank=True)
    
    # National Identity Information (Tunisia)
    cin_number = models.CharField(max_length=8, blank=True, help_text="Numéro CIN (8 chiffres)")
    cin_issue_date = models.DateField(null=True, blank=True, help_text="Date de délivrance CIN")
    cin_document = models.FileField(upload_to='cin_documents/', blank=True, null=True, help_text="Copie du CIN")
    
    # Business Classification
    is_customer = models.BooleanField(default=False)
    is_supplier = models.BooleanField(default=False)
    is_partner = models.BooleanField(default=False)
    
    # Category and Tags
    category = models.ForeignKey('ContactCategory', on_delete=models.SET_NULL, null=True, blank=True)
    tags = models.ManyToManyField('ContactTag', blank=True)
    
    # Customer/Supplier Specific
    customer_code = models.CharField(max_length=50, blank=True)

    # Jeton du portail client : lien public en lecture seule vers ses factures.
    # Nul = portail non activé ; régénérer le jeton révoque l'ancien lien.
    # Chiffré : ce jeton vaut mot de passe (qui l'a, voit les factures). Il
    # reste réversible car apps.billing.services reconstruit le lien du portail
    # à chaque envoi de facture. La recherche passe par le blind index —
    # utiliser apps.core.fields.lookup(), jamais filter(portal_token=...).
    portal_token = EncryptedCharField(max_length=64, null=True, blank=True)
    portal_token_bidx = BlindIndexField(source='portal_token', null=True, unique=True)
    supplier_code = models.CharField(max_length=50, blank=True)
    credit_limit = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    payment_terms = models.CharField(max_length=100, blank=True)
    
    # Hierarchy (within same company)
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='children')
    commercial_partner = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='commercial_contacts')
    
    # Assignment and Access Control
    assigned_user = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_contacts')
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, related_name='created_contacts')
    
    # Sales Team Assignment
    sales_team = models.CharField(max_length=100, blank=True, help_text="Équipe de vente (e.g., Tunisie)")
    
    # Business Information
    industry = models.CharField(max_length=100, blank=True)
    employee_count = models.IntegerField(null=True, blank=True)
    annual_revenue = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    
    # Preferences
    language = models.CharField(max_length=10, default='fr_FR')
    preferred_contact_method = models.CharField(max_length=50, default='email', choices=[
        ('email', 'Email'),
        ('phone', 'Phone'),
        ('mail', 'Mail'),
        ('sms', 'SMS'),
    ])
    
    # Status and Lifecycle
    # Pas de statut « prospect » : le suivi commercial vit dans les
    # opportunités CRM (étapes), pas sur la fiche du tiers.
    STATUS_CHOICES = [
        ('customer', 'Client actif'),
        ('occasional', 'Client ponctuel'),
        ('terminated', 'Client résilié'),
        ('inactive', 'Inactive'),
        ('archived', 'Archived'),
    ]
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='customer')
    
    # Dates
    first_contact_date = models.DateField(null=True, blank=True)
    last_contact_date = models.DateField(null=True, blank=True)
    next_action_date = models.DateField(null=True, blank=True)
    
    # Notes and Comments
    notes = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True, help_text="Internal notes not visible to contact")
    
    # Search
    search_vector = SearchVectorField(null=True, blank=True)
    
    class Meta:
        db_table = 'contacts'
        indexes = [
            models.Index(fields=['company', 'name']),
            models.Index(fields=['company', 'is_company', 'is_customer']),
            models.Index(fields=['assigned_user']),
            models.Index(fields=['status', 'active']),
            models.Index(fields=['is_customer', 'active']),
            models.Index(fields=['is_supplier', 'active']),
            models.Index(fields=['created_at']),
            models.Index(fields=['last_contact_date']),
            GinIndex(fields=['search_vector']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'email'],
                name='unique_email_per_company',
                condition=models.Q(email__isnull=False, email__gt='')
            ),
            models.UniqueConstraint(
                fields=['company', 'customer_code'],
                name='unique_customer_code_per_company',
                condition=models.Q(customer_code__isnull=False, customer_code__gt='')
            ),
        ]
    
    def __str__(self):
        display_name = self.company_name if self.is_company and self.company_name else self.name
        return f"{display_name} ({self.company.name})"
    
    # Compte client auxiliaire, sur le modèle repris d'Odoo (411100011…) :
    # « 4111 » + numéro sur 5 chiffres, suite du plus grand déjà attribué.
    CUSTOMER_CODE_PREFIX = '4111'
    CUSTOMER_CODE_WIDTH = 5

    def save(self, *args, **kwargs):
        """Attribue un code client (compte auxiliaire) à tout client qui n'en a
        pas — c'est la colonne « Compte client » des états comptables. Une
        saisie manuelle est respectée. Le verrou de numérotation (sur la
        société) est tenu jusqu'à l'insertion : deux créations simultanées ne
        peuvent pas recevoir le même code."""
        if not (self.is_customer and not self.customer_code and self.company_id
                and not self.is_anonymized):
            return super().save(*args, **kwargs)
        from apps.core.numbering import next_number
        with transaction.atomic():
            self.customer_code = next_number(
                Contact, 'customer_code', self.CUSTOMER_CODE_PREFIX,
                company_id=self.company_id, width=self.CUSTOMER_CODE_WIDTH)
            update_fields = kwargs.get('update_fields')
            if update_fields is not None and 'customer_code' not in update_fields:
                kwargs['update_fields'] = [*update_fields, 'customer_code']
            return super().save(*args, **kwargs)

    def clean(self):
        # Ensure parent belongs to same company
        if self.parent and self.parent.company != self.company:
            raise ValidationError("Parent contact must belong to the same company")
        
        # Ensure commercial partner belongs to same company
        if self.commercial_partner and self.commercial_partner.company != self.company:
            raise ValidationError("Commercial partner must belong to the same company")
        
        # Validate customer code uniqueness within company
        if self.customer_code:
            existing = Contact.objects.filter(
                company=self.company,
                customer_code=self.customer_code
            ).exclude(id=self.id)
            if existing.exists():
                raise ValidationError("Customer code must be unique within company")
    
    def has_access(self, user):
        """Check if user has access to this contact"""
        return (
            user.companies.filter(id=self.company_id).exists() or
            self.assigned_user == user or
            self.created_by == user
        )
    
    def get_display_name(self):
        """Get the best display name for this contact"""
        if self.is_company:
            return self.company_name or self.name
        return self.name
    
    def get_primary_address(self):
        """Get formatted primary address"""
        address_parts = [
            self.street,
            self.street2,
            f"{self.zip_code} {self.city}".strip(),
            self.state,
            self.country.name if self.country else None
        ]
        return ', '.join(filter(None, address_parts))
    
    def get_total_invoiced(self):
        """Get total amount invoiced to this contact"""
        # This would be calculated from invoices/contracts
        return self.contracts.aggregate(
            total=models.Sum('total_invoiced')
        )['total'] or 0
    
    def get_open_contracts(self):
        """Get active contracts for this contact"""
        return self.contracts.filter(status='active')
    
    def update_last_contact_date(self):
        """Update last contact date to today"""
        from django.utils import timezone
        self.last_contact_date = timezone.now().date()
        self.save(update_fields=['last_contact_date'])


class ContactCategory(TimeStampedModel):
    """Categories for organizing contacts"""
    
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='contact_categories')
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    color = models.CharField(max_length=7, default='#3B82F6', help_text="Hex color code")
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='children')
    
    # Settings
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    
    class Meta:
        db_table = 'contact_categories'
        unique_together = ['company', 'name']
        ordering = ['sort_order', 'name']
    
    def __str__(self):
        return f"{self.name} ({self.company.name})"


class ContactTag(TimeStampedModel):
    """Tags for flexible contact organization"""
    
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='contact_tags')
    name = models.CharField(max_length=50)
    color = models.CharField(max_length=7, default='#6B7280', help_text="Hex color code")
    
    class Meta:
        db_table = 'contact_tags'
        unique_together = ['company', 'name']
        ordering = ['name']
    
    def __str__(self):
        return f"{self.name} ({self.company.name})"


class ContactAddress(TimeStampedModel):
    """Multiple addresses for contacts"""
    
    ADDRESS_TYPES = [
        ('billing', 'Billing'),
        ('shipping', 'Shipping'),
        ('office', 'Office'),
        ('home', 'Home'),
        ('other', 'Other'),
    ]
    
    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name='addresses')
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)
    
    # Address Type
    address_type = models.CharField(max_length=20, choices=ADDRESS_TYPES)
    name = models.CharField(max_length=100, blank=True, help_text="Address name/label")
    
    # Address Details
    street = models.CharField(max_length=255)
    street2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    zip_code = models.CharField(max_length=20)
    state = models.CharField(max_length=100, blank=True)
    country = models.ForeignKey('core.Country', on_delete=models.CASCADE)
    
    # Settings
    is_primary = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    
    class Meta:
        db_table = 'contact_addresses'
        indexes = [
            models.Index(fields=['contact', 'address_type']),
            models.Index(fields=['contact', 'is_primary']),
        ]
    
    def __str__(self):
        return f"{self.get_address_type_display()} - {self.contact.get_display_name()}"
    
    def get_formatted_address(self):
        """Get formatted address string"""
        parts = [
            self.street,
            self.street2,
            f"{self.zip_code} {self.city}".strip(),
            self.state,
            self.country.name
        ]
        return ', '.join(filter(None, parts))
    
    def save(self, *args, **kwargs):
        # Ensure only one primary address per type per contact
        if self.is_primary:
            ContactAddress.objects.filter(
                contact=self.contact,
                address_type=self.address_type,
                is_primary=True
            ).exclude(id=self.id).update(is_primary=False)
        
        super().save(*args, **kwargs)


class Convention(TimeStampedModel):
    """Conventions for contacts with monthly values"""
    
    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name='conventions')
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)
    
    # Convention Details
    date_convention = models.DateField(null=True, blank=True)
    date_start = models.DateField(null=True, blank=True, help_text="Du")
    date_end = models.DateField(null=True, blank=True, help_text="Au")
    article = models.ForeignKey('articles.Article', on_delete=models.SET_NULL, null=True, blank=True)
    
    # Monthly Values (integers)
    january = models.IntegerField(default=0)
    february = models.IntegerField(default=0)
    march = models.IntegerField(default=0)
    april = models.IntegerField(default=0)
    may = models.IntegerField(default=0)
    june = models.IntegerField(default=0)
    july = models.IntegerField(default=0)
    august = models.IntegerField(default=0)
    september = models.IntegerField(default=0)
    october = models.IntegerField(default=0)
    november = models.IntegerField(default=0)
    december = models.IntegerField(default=0)
    
    class Meta:
        db_table = 'contact_conventions'
        indexes = [
            models.Index(fields=['contact', 'date_convention']),
            models.Index(fields=['company', 'date_start']),
            models.Index(fields=['article']),
        ]
        ordering = ['-date_convention', '-created_at']
    
    def __str__(self):
        return f"Convention - {self.contact.get_display_name()} ({self.date_convention or 'No date'})"
    
    def clean(self):
        # Ensure contact belongs to same company
        if self.contact and self.contact.company != self.company:
            raise ValidationError("Contact must belong to the same company")
        
        # Ensure article belongs to same company (if set)
        if self.article and self.article.company != self.company:
            raise ValidationError("Article must belong to the same company")
    
    def get_monthly_values(self):
        """Get monthly values as a dictionary"""
        return {
            'january': self.january,
            'february': self.february,
            'march': self.march,
            'april': self.april,
            'may': self.may,
            'june': self.june,
            'july': self.july,
            'august': self.august,
            'september': self.september,
            'october': self.october,
            'november': self.november,
            'december': self.december,
        }
# backend/apps/companies/models.py
from decimal import Decimal

from django.db import models
from django.core.exceptions import ValidationError
from apps.core.fields import (
    BlindIndexField, EncryptedCharField, EncryptedJSONField,
)
from apps.core.models import TimeStampedModel


class Company(TimeStampedModel):
    """Main tenant model - each company is a separate business entity"""
    
    # Basic Information
    name = models.CharField(max_length=255)
    legal_name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to='company_logos/', blank=True, null=True)
    
    # Registration Information
    registration_number = models.CharField(max_length=50, unique=True)
    tax_id = models.CharField(max_length=50, unique=True)
    
    # Address
    street = models.CharField(max_length=255, blank=True)
    street2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    zip_code = models.CharField(max_length=50, blank=True)
    state = models.CharField(max_length=100, blank=True)
    country = models.ForeignKey('core.Country', on_delete=models.SET_NULL, null=True)
    
    # Contact Information
    phone = models.CharField(max_length=50, blank=True)
    mobile = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)
    
    # Business Settings
    default_currency = models.ForeignKey('core.Currency', on_delete=models.SET_NULL, null=True)
    fiscal_year_start = models.DateField(default='2024-01-01')
    # Verrou de période comptable : aucune écriture ne peut être créée, modifiée
    # ou supprimée à cette date ou avant. C'est ce qui garantit au comptable que
    # les mois déjà déclarés (TVA, CNSS) ne bougeront plus derrière lui.
    accounting_lock_date = models.DateField(
        null=True, blank=True,
        help_text="Écritures figées jusqu'à cette date incluse",
    )
    # Le grand livre de cette société vient d'un autre système (import Odoo,
    # cabinet comptable). L'application cesse alors de produire ses propres
    # écritures : deux comptabilités sur les mêmes pièces ne s'additionnent pas,
    # elles se contredisent.
    external_ledger = models.BooleanField(
        default=False,
        help_text="Le grand livre provient d'un système externe : pas de comptabilisation automatique",
    )
    business_sector = models.CharField(max_length=100, blank=True)

    # Bank details shown on invoice / sales-order PDFs (issuer block).
    bank_name = models.CharField(max_length=100, blank=True)
    bank_agency = models.CharField(max_length=100, blank=True)
    bank_rib = models.CharField(max_length=100, blank=True, help_text='RIB / C.C.B')

    # Per-company look of the invoice/sales-order PDFs (font, colours, logo
    # position, section toggles, margins…). See apps.billing.pdf_config.
    pdf_settings = models.JSONField(default=dict, blank=True)

    # Envoi d'emails (factures/devis) : méthode et identifiants SMTP propres à
    # la société. Voir apps.core.emailing. Jamais d'envoi automatique.
    # Chiffré : contient le mot de passe SMTP (CHIFFREMENT_DONNEES.md).
    email_settings = EncryptedJSONField(default=dict, blank=True)

    # Paiement en ligne (portail client) : passerelle tunisienne par société.
    # Voir apps.billing.online_payments. {gateway: none|konnect|paymee, api_key,
    # wallet_id (Konnect), base_url (option, sandbox)}. Jamais de prélèvement
    # automatique : le client clique « Payer » et paie chez la passerelle.
    # Chiffré : contient la clé API de la passerelle.
    payment_settings = EncryptedJSONField(default=dict, blank=True)

    # Relances SMS : passerelle HTTP générique par société (Orange, WinSMS,
    # TunisieSMS…). {enabled, method: GET|POST, url: gabarit avec {phone} et
    # {message}}. Voir apps.core.sms. Envoi uniquement sur clic (pas d'auto).
    # Chiffré : l'URL de la passerelle porte la clé d'accès.
    sms_settings = EncryptedJSONField(default=dict, blank=True)

    # Relances automatiques d'impayés (désactivées par défaut) : niveaux J+X,
    # ciblage tous clients / sélection, date plancher. Voir apps.billing.reminders.
    reminder_settings = models.JSONField(default=dict, blank=True)

    # Envoi du planning aux clients par email : objet/texte modifiables, envoi
    # automatique mensuel du planning du mois suivant (désactivé par défaut).
    # Voir apps.scheduling.client_planning.
    planning_mail_settings = models.JSONField(default=dict, blank=True)

    # Passages planifiés non pointés à date dépassée : annulés chaque nuit
    # (« à reprogrammer »). À désactiver quand les passages sont clôturés depuis
    # le web par un responsable, sans l'application mobile des équipes.
    auto_cancel_overdue_passages = models.BooleanField(
        default=True, help_text="Annuler chaque nuit les passages dépassés non pointés")

    # Profil fiscal : détermine le calendrier des échéances légales affiché sur
    # le tableau de bord (voir apps.fiscal.deadlines). Les valeurs par défaut
    # correspondent au cas le plus fréquent (SARL/SA assujettie avec salariés) ;
    # une échéance de trop vaut mieux qu'une échéance manquée.
    TAXPAYER_TYPE_CHOICES = [
        ('morale', 'Personne morale (SARL, SA, SUARL…)'),
        ('physique', 'Personne physique'),
    ]
    taxpayer_type = models.CharField(
        max_length=20, choices=TAXPAYER_TYPE_CHOICES, default='morale',
        help_text="Détermine la date limite de la déclaration mensuelle (15 ou 28 du mois suivant)",
    )
    is_vat_registered = models.BooleanField(
        default=True, help_text="Société assujettie à la TVA",
    )
    has_employees = models.BooleanField(
        default=True, help_text="Société employeuse (déclarations CNSS et déclaration de l'employeur)",
    )
    # Taux d'impôt sur les bénéfices, en pourcentage. 15 % est le taux de droit
    # commun ; 35 % vise notamment banques, assurances et télécoms, 10 %
    # l'agriculture et l'artisanat. Sert à estimer les acomptes provisionnels.
    corporate_tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('15.00'),
        help_text="Taux d'impôt sur les bénéfices en % (15 % de droit commun)",
    )


    # Subscription/Plan Information
    # Libellés commerciaux dans apps.companies.features.PLAN_LABELS — les clés
    # techniques restent inchangées pour ne pas migrer les sociétés existantes.
    PLAN_CHOICES = [
        ('free', 'Mizan Essentiel'),
        ('starter', 'Mizan Pro'),
        ('professional', 'Mizan Business'),
        ('enterprise', 'Mizan Entreprise'),
    ]
    plan = models.CharField(max_length=50, choices=PLAN_CHOICES, default='starter')
    plan_expires_at = models.DateTimeField(null=True, blank=True)

    # Dérogations à la grille du plan, par fonctionnalité. Permet de vendre une
    # option à la carte, d'ouvrir une avant-première ou de couper une fonction
    # sans changer le plan ni redéployer. Voir apps.companies.features.
    #   {"billing.esign": true, "ai.actions": {"enabled": true, "until": "2026-12-31"}}
    feature_overrides = models.JSONField(default=dict, blank=True)

    # Applications clientes souscrites (web, agent, admin) : chaque app mobile
    # est un produit facturable à part. ``None`` = toutes les apps (valeur par
    # défaut et comportement des sociétés antérieures au champ).
    # Voir apps.companies.entitlements.
    enabled_apps = models.JSONField(default=None, null=True, blank=True)

    # Status
    is_active = models.BooleanField(default=True)
    is_verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    
    # Metadata
    created_by = models.ForeignKey(
        'users.User', 
        on_delete=models.SET_NULL, 
        null=True, 
        related_name='created_companies'
    )
    
    class Meta:
        db_table = 'companies'
        ordering = ['name', 'id']
        verbose_name_plural = 'companies'
        indexes = [
            models.Index(fields=['name']),
            models.Index(fields=['is_active']),
            models.Index(fields=['plan']),
            models.Index(fields=['created_at']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['registration_number'],
                name='unique_registration_number'
            ),
            models.UniqueConstraint(
                fields=['tax_id'],
                name='unique_tax_id'
            ),
        ]
    
    def __str__(self):
        return self.name
    
    def get_active_users_count(self):
        """Get count of active users in this company"""
        return self.usercompanyrole_set.filter(is_active=True).count()
    
    def get_admin_users(self):
        """Get all admin users for this company"""
        from apps.users.models import User
        return User.objects.filter(
            usercompanyrole__company=self,
            usercompanyrole__role__in=['super_admin', 'company_admin'],
            usercompanyrole__is_active=True
        )
    
    def can_add_users(self):
        """La société peut-elle encore ajouter un utilisateur actif ?"""
        from apps.companies.features import quota_exceeded
        return not quota_exceeded(self.id, 'users', self.get_active_users_count())

    def has_feature(self, key):
        """Raccourci de lecture. Le contrôle d'accès passe par ``HasFeature``."""
        from apps.companies.features import company_has_feature
        return company_has_feature(self.id, key)


    def get_storage_usage(self):
        """Calculate storage usage for this company"""
        # This would calculate actual storage usage
        # For now, return a placeholder
        return {
            'used_mb': 0,
            'limit_mb': self.get_storage_limit(),
            'percentage': 0
        }
    
    def get_storage_limit(self):
        """Plafond de stockage en Mo, issu de la grille tarifaire."""
        from apps.companies.features import get_quota
        return get_quota(self.id, 'storage_mb') or 1024

    def clean(self):
        """Valide les dérogations : une clé inconnue ouvrirait un produit facturé."""
        super().clean()
        from apps.companies.features import normalize_overrides
        try:
            self.feature_overrides = normalize_overrides(self.feature_overrides)
        except ValueError as exc:
            raise ValidationError({'feature_overrides': str(exc)})


class CompanyInvitation(TimeStampedModel):
    """Model to track company invitations for new companies"""
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
    ]
    
    # Invitee Information
    email = models.EmailField()
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    
    # Company Information (to be created)
    company_name = models.CharField(max_length=255)
    company_legal_name = models.CharField(max_length=255)
    company_email = models.EmailField()
    company_phone = models.CharField(max_length=50, blank=True)
    
    # Invitation Details
    # Chiffré : ce jeton crée une société et son compte administrateur.
    token = EncryptedCharField(max_length=100)
    token_bidx = BlindIndexField(source='token', unique=True)
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='pending')
    expires_at = models.DateTimeField()
    
    # Metadata
    invited_by = models.ForeignKey(
        'users.User', 
        on_delete=models.CASCADE, 
        related_name='sent_company_invitations',
        null=True,
        blank=True
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_company = models.ForeignKey(
        Company, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='invitation'
    )
    
    class Meta:
        db_table = 'company_invitations'
        indexes = [
            models.Index(fields=['email']),
            # La recherche par jeton passe par token_bidx, déjà indexé.
            models.Index(fields=['status', 'expires_at']),
        ]
    
    def __str__(self):
        return f"Company invitation for {self.company_name} to {self.email}"
    
    def is_expired(self):
        from django.utils import timezone
        return timezone.now() > self.expires_at
    
    def can_be_accepted(self):
        return self.status == 'pending' and not self.is_expired()


class CompanySubscription(TimeStampedModel):
    """Track company subscriptions and billing"""
    
    SUBSCRIPTION_STATUS = [
        ('active', 'Active'),
        ('past_due', 'Past Due'),
        ('cancelled', 'Cancelled'),
        ('expired', 'Expired'),
    ]
    
    company = models.OneToOneField(Company, on_delete=models.CASCADE, related_name='subscription')
    
    # Subscription Details
    plan = models.CharField(max_length=50, choices=Company.PLAN_CHOICES)
    status = models.CharField(max_length=50, choices=SUBSCRIPTION_STATUS, default='active')
    
    # Billing
    monthly_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    annual_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    billing_cycle = models.CharField(max_length=50, default='monthly', choices=[
        ('monthly', 'Monthly'),
        ('annual', 'Annual'),
    ])
    
    # Dates
    started_at = models.DateTimeField()
    current_period_start = models.DateTimeField()
    current_period_end = models.DateTimeField()
    cancelled_at = models.DateTimeField(null=True, blank=True)
    
    # Limits
    user_limit = models.IntegerField(default=5)
    storage_limit_mb = models.IntegerField(default=1024)
    api_requests_limit = models.IntegerField(default=1000)
    
    # External IDs (for payment processors)
    stripe_subscription_id = models.CharField(max_length=100, blank=True)
    stripe_customer_id = models.CharField(max_length=100, blank=True)
    
    class Meta:
        db_table = 'company_subscriptions'
    
    def __str__(self):
        return f"{self.company.name} - {self.get_plan_display()}"
    
    def is_active(self):
        return self.status == 'active'
    
    def days_until_expiry(self):
        from django.utils import timezone
        if self.current_period_end:
            delta = self.current_period_end - timezone.now()
            return delta.days
        return 0
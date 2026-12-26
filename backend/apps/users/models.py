# backend/apps/users/models.py
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.core.exceptions import ValidationError

from apps.core.fields import BlindIndexField, EncryptedCharField


class User(AbstractUser):
    """Extended user model with company association"""
    
    # Personal Info
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20, blank=True)
    avatar = models.ImageField(upload_to='avatars/', blank=True, null=True)

    # Zone de rattachement d'une équipe terrain (gouvernorat/région + ville de
    # base). Purement organisationnel/indicatif : une équipe peut malgré tout se
    # voir assigner des passages dans d'autres régions (rien n'est verrouillé).
    region = models.CharField(max_length=100, blank=True, help_text="Région/gouvernorat de base de l'équipe")
    city = models.CharField(max_length=100, blank=True, help_text="Ville de base de l'équipe")
    
    # Company Association
    companies = models.ManyToManyField(
        'companies.Company',
        through='UserCompanyRole',
        through_fields=('user', 'company'),
        blank=True
    )
    default_company = models.ForeignKey(
        'companies.Company', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='default_users'
    )
    
    # User Settings
    language = models.CharField(max_length=10, default='fr_FR', choices=[
        ('fr_FR', 'Français'),
        ('en_US', 'English'),
        ('ar_TN', 'العربية'),
    ])
    timezone = models.CharField(max_length=50, default='Africa/Tunis')
    theme = models.CharField(max_length=20, default='light', choices=[
        ('light', 'Light'),
        ('dark', 'Dark'),
        ('auto', 'Auto'),
    ])

    # Canaux de notification, communs à toutes les sociétés de la personne.
    # Les filtres par société (catégories, heures calmes) sont dans
    # notifications.NotificationSettings.
    email_notifications = models.BooleanField(default=True)
    push_notifications = models.BooleanField(default=True)

    # Profile Settings
    profile_visibility = models.CharField(max_length=20, default='company', choices=[
        ('public', 'Public'),
        ('company', 'Company Only'),
        ('private', 'Private'),
    ])
    
    # Status
    is_active = models.BooleanField(default=True)
    last_login_company = models.ForeignKey(
        'companies.Company', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='last_login_users'
    )
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'users'
        indexes = [
            models.Index(fields=['email']),
            models.Index(fields=['is_active']),
            models.Index(fields=['created_at']),
        ]
    
    def __str__(self):
        return self.get_full_name() or self.username
    
    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()
    
    def get_company_role(self, company):
        """Get user's role in a specific company"""
        try:
            return self.usercompanyrole_set.get(company=company, is_active=True)
        except UserCompanyRole.DoesNotExist:
            return None
    
    def has_company_access(self, company):
        """Check if user has access to a company"""
        return self.companies.filter(id=company.id, usercompanyrole__is_active=True).exists()
    
    def can_switch_to_company(self, company):
        """Check if user can switch to a company"""
        return self.has_company_access(company)


class UserCompanyRole(models.Model):
    """Intermediate model for user-company relationship with roles"""
    
    ROLE_CHOICES = [
        ('super_admin', 'Super Admin'),          # Can manage everything across companies
        ('company_admin', 'Company Admin'),      # Can manage company and users
        ('manager', 'Manager'),                  # Can manage contacts and contracts
        ('user', 'User'),                        # Can view and edit assigned records
        ('agent', 'Agent'),                      # Field worker (ouvrier) — visits clients
        # Expert-comptable externe : accède aux dossiers de plusieurs sociétés
        # clientes, uniquement sur ce qui sert à tenir la comptabilité.
        ('accountant', 'Expert-comptable'),
        ('viewer', 'Viewer'),                    # Read-only access
    ]
    
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    
    # Granular Permissions
    can_create_contacts = models.BooleanField(default=False)
    can_edit_contacts = models.BooleanField(default=False)
    can_delete_contacts = models.BooleanField(default=False)
    can_manage_users = models.BooleanField(default=False)
    can_view_financials = models.BooleanField(default=False)
    can_export_data = models.BooleanField(default=False)
    can_manage_sites = models.BooleanField(default=False)
    can_manage_contracts = models.BooleanField(default=False)
    can_manage_company_settings = models.BooleanField(default=False)
    
    # Assignment restrictions
    can_see_all_contacts = models.BooleanField(default=False)  # If False, only sees assigned contacts
    can_assign_contacts = models.BooleanField(default=False)   # Can assign contacts to others

    # Sections de l'application accessibles à l'utilisateur.
    # None = accès complet (legacy / admin) ; liste = uniquement ces modules.
    allowed_modules = models.JSONField(null=True, blank=True, default=None)

    # Status and metadata
    is_active = models.BooleanField(default=True)
    invited_at = models.DateTimeField(auto_now_add=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        User, 
        on_delete=models.SET_NULL, 
        null=True, 
        related_name='created_roles'
    )
    
    class Meta:
        db_table = 'user_company_roles'
        ordering = ['company_id', 'user_id']
        unique_together = ['user', 'company']
        indexes = [
            models.Index(fields=['user', 'company', 'is_active']),
            models.Index(fields=['company', 'role']),
            models.Index(fields=['role', 'is_active']),
        ]
    
    def __str__(self):
        return f"{self.user.get_full_name()} - {self.company.name} ({self.get_role_display()})"
    
    def clean(self):
        """Validate role permissions"""
        if self.role == 'viewer' and any([
            self.can_create_contacts,
            self.can_edit_contacts,
            self.can_delete_contacts,
            self.can_manage_users,
        ]):
            raise ValidationError("Viewer role cannot have write permissions")
    
    def save(self, *args, **kwargs):
        self.clean()
        
        # Auto-set permissions based on role
        if self.role == 'super_admin':
            self._set_admin_permissions()
        elif self.role == 'company_admin':
            self._set_company_admin_permissions()
        elif self.role == 'manager':
            self._set_manager_permissions()
        elif self.role == 'user':
            self._set_user_permissions()
        elif self.role == 'agent':
            self._set_agent_permissions()
        elif self.role == 'accountant':
            self._set_accountant_permissions()
        elif self.role == 'viewer':
            self._set_viewer_permissions()

        super().save(*args, **kwargs)

    def _set_accountant_permissions(self):
        """Droits d'un expert-comptable externe.

        Il consulte et exporte tout ce qui sert à tenir la comptabilité, mais
        n'administre rien : ni les utilisateurs, ni les réglages de la société,
        ni les contacts. C'est un intervenant extérieur avec un mandat précis,
        pas un administrateur de plus — et la distinction compte le jour où le
        cabinet change.

        Les sections accessibles sont fixées explicitement : sans cela, il
        hériterait de l'accès complet réservé aux comptes non restreints et
        verrait la paie de tous les salariés.
        """
        self.can_create_contacts = False
        self.can_edit_contacts = False
        self.can_delete_contacts = False
        self.can_manage_users = False
        self.can_view_financials = True
        self.can_export_data = True
        self.can_manage_sites = False
        self.can_manage_contracts = False
        self.can_manage_company_settings = False
        self.can_see_all_contacts = True
        self.can_assign_contacts = False
        if self.allowed_modules is None:
            self.allowed_modules = [
                'accounting', 'billing', 'purchasing', 'documents', 'contacts']

    def _set_agent_permissions(self):
        """Set permissions for a field agent (ouvrier).

        An agent only carries out client visits: read-only on contacts (so they
        can see the clients they're assigned to) and no management rights.
        """
        self.can_create_contacts = False
        self.can_edit_contacts = False
        self.can_delete_contacts = False
        self.can_manage_users = False
        self.can_view_financials = False
        self.can_export_data = False
        self.can_manage_sites = False
        self.can_manage_contracts = False
        self.can_manage_company_settings = False
        self.can_see_all_contacts = False
        self.can_assign_contacts = False
    
    def _set_admin_permissions(self):
        """Set permissions for super admin"""
        self.can_create_contacts = True
        self.can_edit_contacts = True
        self.can_delete_contacts = True
        self.can_manage_users = True
        self.can_view_financials = True
        self.can_export_data = True
        self.can_manage_sites = True
        self.can_manage_contracts = True
        self.can_manage_company_settings = True
        self.can_see_all_contacts = True
        self.can_assign_contacts = True
    
    def _set_company_admin_permissions(self):
        """Set permissions for company admin"""
        self.can_create_contacts = True
        self.can_edit_contacts = True
        self.can_delete_contacts = True
        self.can_manage_users = True
        self.can_view_financials = True
        self.can_export_data = True
        self.can_manage_sites = True
        self.can_manage_contracts = True
        self.can_manage_company_settings = True
        self.can_see_all_contacts = True
        self.can_assign_contacts = True
    
    def _set_manager_permissions(self):
        """Set permissions for manager"""
        self.can_create_contacts = True
        self.can_edit_contacts = True
        self.can_delete_contacts = False
        self.can_manage_users = False
        self.can_view_financials = True
        self.can_export_data = True
        self.can_manage_sites = True
        self.can_manage_contracts = True
        self.can_manage_company_settings = False
        self.can_see_all_contacts = True
        self.can_assign_contacts = True
    
    def _set_user_permissions(self):
        """Set permissions for regular user"""
        self.can_create_contacts = True
        self.can_edit_contacts = True
        self.can_delete_contacts = False
        self.can_manage_users = False
        self.can_view_financials = False
        self.can_export_data = False
        self.can_manage_sites = False
        self.can_manage_contracts = False
        self.can_manage_company_settings = False
        self.can_see_all_contacts = False
        self.can_assign_contacts = False
    
    def _set_viewer_permissions(self):
        """Set permissions for viewer"""
        self.can_create_contacts = False
        self.can_edit_contacts = False
        self.can_delete_contacts = False
        self.can_manage_users = False
        self.can_view_financials = False
        self.can_export_data = False
        self.can_manage_sites = False
        self.can_manage_contracts = False
        self.can_manage_company_settings = False
        self.can_see_all_contacts = False
        self.can_assign_contacts = False


class UserInvitation(models.Model):
    """Model to track user invitations to companies"""
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
    ]
    
    email = models.EmailField()
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=UserCompanyRole.ROLE_CHOICES)
    # Chiffré : ce jeton crée un compte dans la société. Unicité portée par le
    # blind index, la valeur chiffrée changeant à chaque écriture.
    token = EncryptedCharField(max_length=100)
    token_bidx = BlindIndexField(source='token', unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    
    invited_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_invitations')
    invited_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    
    # Custom permissions for this invitation
    custom_permissions = models.JSONField(default=dict, blank=True)
    
    class Meta:
        db_table = 'user_invitations'
        indexes = [
            models.Index(fields=['email', 'company']),
            # La recherche par jeton passe par token_bidx, déjà indexé.
            models.Index(fields=['status', 'expires_at']),
        ]
    
    def __str__(self):
        return f"Invitation for {self.email} to {self.company.name}"
    
    def is_expired(self):
        from django.utils import timezone
        return timezone.now() > self.expires_at
    
    def can_be_accepted(self):
        return self.status == 'pending' and not self.is_expired()
"""
Modèles de la facture électronique : configuration, archive probante, journal.

L'archive (``EInvoiceDocument``) et le journal (``EInvoiceEvent``) sont en
ajout seul : Django refuse toute modification ou suppression, et une migration
pose en plus des déclencheurs PostgreSQL qui la refusent au niveau de la base,
y compris pour un script ou une requête SQL directe. Une facture de 2027 doit
pouvoir être restituée intacte en 2037.
"""
import hashlib
from datetime import date

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.fields import EncryptedCharField, EncryptedTextField
from apps.core.models import TimeStampedModel

RETENTION_YEARS = 10


class EInvoiceConfig(TimeStampedModel):
    """Paramètres El Fatoora d'une société : accès TTN, certificat, niveau."""

    ENVIRONMENTS = [
        ('simulation', 'Simulation (aucun envoi à TTN)'),
        ('test', 'Pré-production TTN'),
        ('production', 'Production TTN'),
    ]
    SIGNER_TYPES = [
        ('pkcs12', 'Certificat logiciel (.p12)'),
        ('pkcs11', 'HSM / jeton PKCS#11'),
        ('digigo', 'DigiGo — signature à distance TunTrust'),
    ]
    TSA_PROVIDERS = [
        ('rfc3161', 'Autorité RFC 3161 (Tunstamp…)'),
        ('digigo', 'Horodatage DigiGo'),
    ]
    LEVELS = [
        ('B', 'XAdES-B (exigé par TTN)'),
        ('T', 'XAdES-T (+ horodatage)'),
        ('LT', 'XAdES-LT (+ preuves de révocation)'),
        ('LTA', 'XAdES-LTA (+ horodatage d’archive)'),
    ]

    company = models.OneToOneField('companies.Company', on_delete=models.CASCADE,
                                   related_name='einvoice_config')
    is_enabled = models.BooleanField(default=False)
    environment = models.CharField(max_length=20, choices=ENVIRONMENTS, default='simulation')

    ttn_login = EncryptedCharField(max_length=100, blank=True)
    ttn_password = EncryptedCharField(max_length=200, blank=True)
    ttn_endpoint = models.URLField(blank=True, help_text='Vide = adresse par défaut de l’environnement')

    signer_type = models.CharField(max_length=10, choices=SIGNER_TYPES, default='pkcs12')
    pkcs12_data = EncryptedTextField(blank=True, help_text='Fichier .p12 en base64, chiffré')
    pkcs12_password = EncryptedCharField(max_length=200, blank=True)
    pkcs11_params = models.JSONField(default=dict, blank=True,
                                     help_text='{"library", "token_label", "key_label"}')
    pkcs11_pin = EncryptedCharField(max_length=100, blank=True)
    # DigiGo : identifiants d'intégrateur (AED) remis par TunTrust, et porteur
    # du certificat (son e-mail DigiGo) qui signe au nom de la société.
    digigo_base_url = models.URLField(blank=True, help_text='Vide = https://digigo.tuntrust.tn/tunsign-proxy-webapp')
    digigo_client_id = models.CharField(max_length=100, blank=True)
    digigo_client_secret = EncryptedCharField(max_length=200, blank=True)
    digigo_credential_id = models.EmailField(blank=True, help_text='E-mail DigiGo du signataire')
    digigo_redirect_uri = models.URLField(blank=True,
                                          help_text='URL de retour enregistrée chez TunTrust (page /billing/einvoice/digigo)')
    digigo_jwt_certificate = models.TextField(blank=True, help_text='Certificat PEM de vérification des jetons DigiGo')
    signer_role = models.CharField(max_length=100, blank=True,
                                   help_text='Qualité du signataire (ClaimedRole), ex. Gérant')

    # Métadonnées du certificat installé : seules informations exposées par l'API.
    cert_subject = models.CharField(max_length=500, blank=True)
    cert_issuer = models.CharField(max_length=500, blank=True)
    cert_serial = models.CharField(max_length=100, blank=True)
    cert_not_before = models.DateTimeField(null=True, blank=True)
    cert_not_after = models.DateTimeField(null=True, blank=True)
    cert_fingerprint = models.CharField(max_length=64, blank=True)

    signature_level = models.CharField(max_length=3, choices=LEVELS, default='B')
    archive_level = models.CharField(max_length=3, choices=LEVELS, default='B',
                                     help_text="Niveau de la copie d'archive (≥ niveau déposé)")
    tsa_provider = models.CharField(max_length=10, choices=TSA_PROVIDERS, default='rfc3161')
    tsa_url = models.URLField(blank=True, help_text='Tunstamp ou autre autorité RFC 3161')
    tsa_username = models.CharField(max_length=100, blank=True)
    tsa_password = EncryptedCharField(max_length=200, blank=True)

    class Meta:
        db_table = 'einvoice_configs'

    def __str__(self):
        return f'E-facture {self.company}'

    @property
    def has_certificate(self):
        if self.signer_type == 'digigo':
            return bool(self.digigo_client_id and self.digigo_client_secret and self.digigo_credential_id)
        return bool(self.pkcs12_data) if self.signer_type == 'pkcs12' else bool(self.pkcs11_params)

    @property
    def has_timestamping(self):
        return bool(self.digigo_client_id and self.digigo_client_secret) if self.tsa_provider == 'digigo' \
            else bool(self.tsa_url)


class _AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('Archive e-facture : modification interdite.')

    def delete(self):
        raise ValidationError('Archive e-facture : suppression interdite.')


class EInvoiceDocument(models.Model):
    """Copie probante d'un XML signé (déposé, validé par TTN ou ré-horodaté)."""

    KINDS = [
        ('signed', 'Signé et déposé'),
        ('ttn', 'Validé par TTN'),
        ('archive', "Copie d'archive (LT/LTA)"),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.PROTECT,
                                related_name='einvoice_documents')
    invoice = models.ForeignKey('billing.Invoice', on_delete=models.PROTECT,
                                related_name='einvoice_documents')
    kind = models.CharField(max_length=10, choices=KINDS)
    # Environnement au moment de l'archivage : seuls les documents de
    # pré-production et de production ont une valeur légale.
    environment = models.CharField(max_length=20, default='production', db_index=True)
    version = models.PositiveIntegerField(default=1)
    content = models.TextField()
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    signature_level = models.CharField(max_length=3, blank=True)
    cert_fingerprint = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Sans contrainte en base : une suppression d'utilisateur ne doit pas
    # tenter de réécrire l'archive (refusé par les déclencheurs).
    created_by = models.ForeignKey('users.User', on_delete=models.DO_NOTHING, null=True, blank=True,
                                   db_constraint=False, related_name='+')
    retain_until = models.DateField()

    objects = _AppendOnlyQuerySet.as_manager()

    class Meta:
        db_table = 'einvoice_documents'
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['invoice', 'kind'])]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Archive e-facture : un document archivé ne se modifie pas.')
        config = EInvoiceConfig.objects.filter(company_id=self.company_id).only('environment').first()
        self.environment = config.environment if config else 'production'
        raw = self.content.encode('utf-8')
        self.sha256 = hashlib.sha256(raw).hexdigest()
        self.size = len(raw)
        if not self.retain_until:
            today = date.today()
            try:
                self.retain_until = today.replace(year=today.year + RETENTION_YEARS)
            except ValueError:  # 29 février
                self.retain_until = today.replace(year=today.year + RETENTION_YEARS, day=28)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Archive e-facture : suppression interdite.')

    @property
    def integrity_ok(self):
        return hashlib.sha256(self.content.encode('utf-8')).hexdigest() == self.sha256


class EInvoiceEvent(models.Model):
    """Journal du cycle de vie : qui, quand, avec quel certificat, quel résultat."""

    KINDS = [
        ('previewed', 'Aperçu consulté'),
        ('signed', 'Signée'),
        ('sign_failed', 'Échec de signature'),
        ('submitted', 'Déposée à TTN'),
        ('submit_error', 'Erreur de dépôt'),
        ('adopted', 'Dépôt antérieur retrouvé'),
        ('validated', 'Validée par TTN'),
        ('rejected', 'Rejetée par TTN'),
        ('consulted', 'Statut consulté'),
        ('archived', 'Copie d’archive produite'),
        ('downloaded', 'XML téléchargé'),
        ('verified', 'Signature vérifiée'),
        ('pdf_signed', 'PDF signé (PAdES)'),
        ('document_signed', 'Document signé (CAdES/ASiC)'),
        ('document_verified', 'Document vérifié'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.PROTECT,
                                related_name='einvoice_events')
    # Vide pour la signature d'un document hors facture (contrat, bon…).
    invoice = models.ForeignKey('billing.Invoice', on_delete=models.PROTECT, null=True, blank=True,
                                related_name='einvoice_events')
    kind = models.CharField(max_length=20, choices=KINDS)
    message = models.TextField(blank=True)
    actor = models.ForeignKey('users.User', on_delete=models.DO_NOTHING, null=True, blank=True,
                              db_constraint=False, related_name='+')
    actor_name = models.CharField(max_length=200, blank=True)
    cert_serial = models.CharField(max_length=100, blank=True)
    document = models.ForeignKey(EInvoiceDocument, on_delete=models.PROTECT, null=True, blank=True)
    meta = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = _AppendOnlyQuerySet.as_manager()

    class Meta:
        db_table = 'einvoice_events'
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['invoice', 'created_at'])]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Journal e-facture : un événement ne se modifie pas.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Journal e-facture : suppression interdite.')

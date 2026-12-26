from django.core.exceptions import ValidationError
from django.db import models
from django.contrib.contenttypes.models import ContentType
from django.contrib.contenttypes.fields import GenericForeignKey


class TimeStampedModel(models.Model):
    """Abstract base model with created and updated timestamps"""
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        abstract = True


class Country(models.Model):
    """Country model for address information"""
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=2, unique=True)
    phone_code = models.CharField(max_length=10, blank=True)
    
    class Meta:
        db_table = 'countries'
        verbose_name_plural = 'countries'
        ordering = ['name']
    
    def __str__(self):
        return self.name


class Currency(models.Model):
    """Currency model for financial operations"""
    name = models.CharField(max_length=50)
    code = models.CharField(max_length=3, unique=True)  # TND, EUR, USD
    symbol = models.CharField(max_length=5)
    is_active = models.BooleanField(default=True)
    
    class Meta:
        db_table = 'currencies'
        verbose_name_plural = 'currencies'
        ordering = ['name']
    
    def __str__(self):
        return f"{self.name} ({self.code})"


class ActivityLog(models.Model):
    """Track user activities within companies"""
    
    ACTIVITY_TYPES = [
        ('contact_created', 'Contact Created'),
        ('contact_updated', 'Contact Updated'),
        ('contact_deleted', 'Contact Deleted'),
        ('site_created', 'Site Created'),
        ('site_updated', 'Site Updated'),
        ('site_deleted', 'Site Deleted'),
        ('user_invited', 'User Invited'),
        ('user_role_changed', 'User Role Changed'),
        ('company_created', 'Company Created'),
        ('company_updated', 'Company Updated'),
        ('company_switched', 'Company Switched'),
        ('data_exported', 'Data Exported'),
        # Trace automatique posée par apps.core.audit sur les modèles
        # dont la modification engage la société (paie, écritures,
        # barèmes, droits, contrats, pièces).
        ('record_changed', 'Enregistrement modifié'),
        ('contract_created', 'Contract Created'),
        ('contract_updated', 'Contract Updated'),
        ('contract_deleted', 'Contract Deleted'),
        ('invoice_created', 'Invoice Created'),
        ('invoice_validated', 'Invoice Validated'),
        ('invoice_deleted', 'Invoice Deleted'),
        ('invoice_credit_note', 'Invoice Credit Note'),
        ('journal_entry_created', 'Journal Entry Created'),
        ('accounting_period_locked', 'Accounting Period Locked'),
        ('fiscal_year_closed', 'Fiscal Year Closed'),
        ('fiscal_year_reopened', 'Fiscal Year Reopened'),
        ('sales_order_created', 'Sales Order Created'),
        ('article_created', 'Article Created'),
        ('article_updated', 'Article Updated'),
        ('article_deleted', 'Article Deleted'),
        ('purchase_invoice_created', 'Purchase Invoice Created'),
        ('purchase_order_created', 'Purchase Order Created'),
        ('appointment_created', 'Appointment Created'),
        ('appointment_completed', 'Appointment Completed'),
        ('appointment_deleted', 'Appointment Deleted'),
    ]
    
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='activities')
    user = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='activities')
    activity_type = models.CharField(max_length=50, choices=ACTIVITY_TYPES)
    description = models.TextField()
    
    # Related objects (generic foreign key for flexibility)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, null=True, blank=True)
    object_id = models.PositiveIntegerField(null=True, blank=True)
    content_object = GenericForeignKey('content_type', 'object_id')
    
    # Metadata
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'activity_logs'
        indexes = [
            models.Index(fields=['company', 'timestamp']),
            models.Index(fields=['user', 'timestamp']),
            models.Index(fields=['activity_type', 'timestamp']),
        ]
        ordering = ['-timestamp']
    
    def __str__(self):
        return f"{self.user.get_full_name()} - {self.get_activity_type_display()}"

class DocumentFolder(TimeStampedModel):
    """Dossier de classement des pièces.

    Une GED sans arborescence tient tant qu'il y a cinquante fichiers ; à cinq
    mille, la recherche plein texte ne suffit plus, parce qu'on cherche souvent
    « tous les contrats de 2025 » et non un document précis dont on connaîtrait
    le nom.

    L'arborescence est **facultative** : un document sans dossier reste
    parfaitement accessible depuis la fiche à laquelle il est rattaché. Imposer
    un classement à qui n'en veut pas transformerait chaque dépôt de pièce en
    décision.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='document_folders')
    name = models.CharField(max_length=120, verbose_name="Nom")
    parent = models.ForeignKey(
        'self', on_delete=models.CASCADE, null=True, blank=True,
        related_name='children', verbose_name="Dossier parent")
    description = models.CharField(max_length=250, blank=True)

    class Meta:
        db_table = 'document_folders'
        verbose_name = 'dossier documentaire'
        verbose_name_plural = 'dossiers documentaires'
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'parent', 'name'],
                name='document_folder_unique_name_per_parent'),
        ]

    def __str__(self):
        return self.full_path

    @property
    def full_path(self):
        """Chemin complet, borné en profondeur.

        La borne protège d'une boucle qu'un import mal formé aurait pu écrire
        avant que ``clean`` n'existe : sans elle, l'affichage d'une liste de
        dossiers boucle indéfiniment.
        """
        segments, courant, vus = [], self, set()
        while courant is not None and courant.pk not in vus and len(segments) < 12:
            segments.append(courant.name)
            vus.add(courant.pk)
            courant = courant.parent
        return ' / '.join(reversed(segments))

    def clean(self):
        if not self.parent_id:
            return
        if self.pk and self.parent_id == self.pk:
            raise ValidationError(
                {'parent': "Un dossier ne peut pas être son propre parent."})
        if self.parent.company_id != self.company_id:
            raise ValidationError(
                {'parent': "Le dossier parent appartient à une autre société."})

        vus = {self.pk} if self.pk else set()
        courant = self.parent
        while courant is not None:
            if courant.pk in vus:
                raise ValidationError(
                    {'parent': "Ce classement crée une boucle."})
            vus.add(courant.pk)
            courant = courant.parent


class Document(TimeStampedModel):
    """
    Pièce jointe rattachée à n'importe quel objet du système.

    Elle remplace quatre modèles qui décrivaient la même chose pour quatre
    propriétaires différents — ``ContactDocument``, ``SiteDocument``,
    ``ContractDocument``, ``FiscalDocument``. Chacun avait son upload, son
    contrôle de type et son chemin de stockage, si bien qu'il n'existait ni
    recherche documentaire globale, ni politique de rétention commune, et qu'il
    fallait corriger quatre endroits le jour où le stockage change ou qu'une
    faille d'upload est trouvée.

    Les champs propres à certains usages — version et signature pour un
    contrat, numéro et validité pour une pièce fiscale — sont conservés comme
    colonnes facultatives plutôt que noyés dans un JSON : ce sont eux qu'on
    veut pouvoir filtrer (« les contrats non signés », « les pièces expirées »).
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='documents')

    # Propriétaire générique : contact, site, contrat, dossier fiscal, et
    # demain n'importe quoi d'autre sans nouveau modèle.
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    owner = GenericForeignKey('content_type', 'object_id')

    # Le type reste une chaîne libre : « contrat signé », « CIN », « patente »
    # n'ont de sens que par rapport à leur propriétaire, et figer une liste
    # commune obligerait à la rouvrir à chaque nouvel usage.
    document_type = models.CharField(max_length=40, blank=True, verbose_name="Type")
    title = models.CharField(max_length=255, verbose_name="Titre")
    description = models.TextField(blank=True, verbose_name="Description")

    file = models.FileField(upload_to='documents/%Y/%m/', verbose_name="Fichier")
    file_size = models.PositiveIntegerField(default=0, verbose_name="Taille (octets)")
    mime_type = models.CharField(max_length=120, blank=True)

    folder = models.ForeignKey(
        DocumentFolder, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='documents', verbose_name="Dossier")

    uploaded_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='uploaded_documents')
    is_confidential = models.BooleanField(
        default=False, verbose_name="Confidentiel",
        help_text="Réservé aux rôles d'administration de la société")

    issue_date = models.DateField(null=True, blank=True, verbose_name="Date d'émission")
    expiry_date = models.DateField(null=True, blank=True, verbose_name="Date d'expiration")

    # Propres aux contrats
    version = models.CharField(max_length=20, blank=True)
    is_signed = models.BooleanField(default=False)
    signed_date = models.DateField(null=True, blank=True)

    # Propres aux pièces fiscales
    document_number = models.CharField(max_length=100, blank=True)
    is_valid = models.BooleanField(default=True)

    # Numéro de la version courante. ``file`` porte toujours la dernière ;
    # les précédentes sont archivées dans ``DocumentVersion``. Ce choix évite
    # de toucher au code existant, qui lit ``document.file`` partout et
    # continue d'obtenir la bonne pièce.
    version_number = models.PositiveIntegerField(default=1)

    # --- Conservation ---
    # Durée pendant laquelle la pièce ne peut pas être supprimée. Distincte de
    # la date d'expiration, qui dit quand un document cesse d'être *valable*
    # (une attestation périmée) : une pièce périmée doit souvent être conservée
    # bien plus longtemps qu'elle n'est valable.
    retention_until = models.DateField(
        null=True, blank=True, verbose_name="À conserver jusqu'au")
    legal_hold = models.BooleanField(
        default=False, verbose_name="Gel probatoire",
        help_text="Litige ou contrôle en cours : suppression interdite sans échéance")

    class Meta:
        db_table = 'documents'
        verbose_name = "Document"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['company', 'content_type', 'object_id']),
            models.Index(fields=['company', 'document_type']),
            models.Index(fields=['company', 'expiry_date']),
        ]

    def __str__(self):
        return self.title or f"Document #{self.pk}"

    @property
    def is_expired(self):
        from django.utils import timezone
        return bool(self.expiry_date and self.expiry_date < timezone.now().date())

    @property
    def is_retained(self):
        """La pièce est-elle sous obligation de conservation ?"""
        from django.utils import timezone

        if self.legal_hold:
            return True
        return bool(self.retention_until and self.retention_until >= timezone.now().date())

    def push_version(self, nouveau_fichier, user=None, note=''):
        """Remplace le fichier courant, en archivant le précédent.

        Écraser sans archiver est le défaut classique des GED maison : on
        remplace un contrat par sa version corrigée, et la version signée que
        le client détient devient introuvable côté éditeur.
        """
        from django.utils import timezone

        if self.file:
            DocumentVersion.objects.create(
                document=self, version_number=self.version_number,
                file=self.file, file_size=self.file_size,
                mime_type=self.mime_type, uploaded_by=self.uploaded_by,
                note=note[:250])

        self.file = nouveau_fichier
        self.file_size = 0          # recalculé au save
        self.version_number += 1
        if user is not None:
            self.uploaded_by = user
        self.save()
        return self

    def save(self, *args, **kwargs):
        # La taille se déduit du fichier : la demander à l'appelant, c'est
        # accepter qu'elle soit fausse un jour sur deux.
        if self.file and not self.file_size:
            try:
                self.file_size = self.file.size
            except (OSError, ValueError):
                self.file_size = 0
        super().save(*args, **kwargs)


class DocumentVersion(models.Model):
    """Version antérieure d'une pièce.

    Seules les versions **remplacées** vivent ici ; la courante reste sur le
    document. C'est ce qui permet à tout le code existant de continuer à lire
    ``document.file`` sans savoir qu'un historique existe.
    """

    document = models.ForeignKey(
        Document, on_delete=models.CASCADE, related_name='versions')
    version_number = models.PositiveIntegerField()
    file = models.FileField(upload_to='documents/versions/%Y/%m/')
    file_size = models.PositiveIntegerField(default=0)
    mime_type = models.CharField(max_length=120, blank=True)
    uploaded_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='document_versions')
    note = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'document_versions'
        verbose_name = 'version de document'
        verbose_name_plural = 'versions de document'
        ordering = ['-version_number']
        constraints = [
            models.UniqueConstraint(
                fields=['document', 'version_number'],
                name='document_version_unique_number'),
        ]

    def __str__(self):
        return f'{self.document_id} v{self.version_number}'

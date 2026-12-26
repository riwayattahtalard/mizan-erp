"""
CRM léger — pipeline d'opportunités et tâches de relance commerciale.

Se branche sur l'existant : Contact (client/prospect) et SalesOrder (devis).
Une opportunité suit une affaire potentielle d'étape en étape jusqu'à
Gagné / Perdu ; les tâches sont des rappels datés (« rappeler le 15 »).
"""
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


# Probabilité par défaut appliquée quand on change d'étape sans la préciser.
STAGE_DEFAULT_PROBABILITY = {
    'prospect': 10,
    'qualified': 30,
    'quote_sent': 50,
    'negotiation': 70,
    'won': 100,
    'lost': 0,
}


class Opportunity(TimeStampedModel):
    """Une affaire potentielle dans le pipeline commercial (kanban)."""

    STAGE_CHOICES = [
        ('prospect', 'Prospect'),
        ('qualified', 'Qualifié'),
        ('quote_sent', 'Devis envoyé'),
        ('negotiation', 'Négociation'),
        ('won', 'Gagné'),
        ('lost', 'Perdu'),
    ]
    OPEN_STAGES = ('prospect', 'qualified', 'quote_sent', 'negotiation')

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='opportunities')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='opportunities')
    title = models.CharField(max_length=200, help_text="Objet de l'affaire (ex. « Contrat nettoyage siège 2026 »)")
    # Pas de ``choices`` : les étapes ouvertes sont personnalisables par société
    # (PipelineStage) ; la validation se fait dans le serializer. STAGE_CHOICES
    # reste la référence des étapes par défaut + won/lost structurels.
    stage = models.CharField(max_length=40, default='prospect')
    amount = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Montant estimé (TND)")
    probability = models.PositiveSmallIntegerField(default=10, help_text="Probabilité de gain (%)")
    expected_close = models.DateField(null=True, blank=True, help_text="Échéance prévue de signature")
    notes = models.TextField(blank=True)
    # Devis rattaché (facultatif) : fait le lien avec la facturation.
    sales_order = models.ForeignKey('billing.SalesOrder', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='opportunities')
    assigned_to = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='opportunities')
    position = models.PositiveIntegerField(default=0, help_text="Ordre dans la colonne du kanban")
    lost_reason = models.CharField(max_length=200, blank=True, help_text="Raison de la perte (si Perdu)")
    closed_at = models.DateTimeField(null=True, blank=True, help_text="Date de passage à Gagné/Perdu")
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='created_opportunities')
    # Valeurs des champs personnalisés définis par la société
    # (apps.customfields, cible « crm.opportunity »).
    custom_data = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = 'crm_opportunities'
        verbose_name_plural = 'Opportunities'
        ordering = ['position', '-created_at']
        indexes = [
            models.Index(fields=['company', 'stage']),
            models.Index(fields=['contact', 'stage']),
            models.Index(fields=['expected_close', 'stage']),
        ]

    def __str__(self):
        return f"{self.title} — {self.contact.name}"

    @property
    def is_open(self):
        # Les étapes personnalisées sont toutes « ouvertes » ; seuls won/lost ferment.
        return self.stage not in ('won', 'lost')

    @property
    def weighted_amount(self):
        """Montant pondéré par la probabilité (prévision de vente)."""
        return self.amount * self.probability / 100

    def save(self, *args, **kwargs):
        # Horodate la clôture au premier passage à Gagné/Perdu.
        if self.stage in ('won', 'lost') and not self.closed_at:
            self.closed_at = timezone.now()
        elif self.stage not in ('won', 'lost'):
            self.closed_at = None
            self.lost_reason = ''
        super().save(*args, **kwargs)


class OpportunityTask(TimeStampedModel):
    """Rappel de relance commerciale : « rappeler ce client le 15 »."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='crm_tasks')
    # Rattachée à une opportunité et/ou directement à un contact.
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, null=True, blank=True,
                                    related_name='tasks')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, null=True, blank=True,
                                related_name='crm_tasks')
    title = models.CharField(max_length=200, help_text="Ex. « Relancer DEV26/000123 par téléphone »")
    due_date = models.DateField(help_text="Date du rappel")
    done = models.BooleanField(default=False)
    done_at = models.DateTimeField(null=True, blank=True)
    assigned_to = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='crm_tasks')
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='created_crm_tasks')

    class Meta:
        db_table = 'crm_tasks'
        ordering = ['done', 'due_date', 'id']
        indexes = [
            models.Index(fields=['company', 'done', 'due_date']),
        ]

    def __str__(self):
        return f"{self.title} ({self.due_date})"

    def save(self, *args, **kwargs):
        # Horodate l'accomplissement (et le retire si on ré-ouvre la tâche).
        if self.done and not self.done_at:
            self.done_at = timezone.now()
        elif not self.done:
            self.done_at = None
        super().save(*args, **kwargs)


class Activity(TimeStampedModel):
    """
    Timeline d'activité commerciale : chaque échange avec un client/prospect
    (appel, email, WhatsApp, réunion, note) tracé chronologiquement, rattaché
    au contact et éventuellement à une opportunité.
    """

    KIND_CHOICES = [
        ('call', 'Appel'),
        ('email', 'Email'),
        ('whatsapp', 'WhatsApp'),
        ('meeting', 'Réunion'),
        ('note', 'Note'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='crm_activities')
    contact = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, null=True, blank=True,
                                related_name='crm_activities')
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, null=True, blank=True,
                                    related_name='activities')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default='note')
    summary = models.CharField(max_length=250, help_text="Ex. « Appel : intéressé, rappeler après l'Aïd »")
    details = models.TextField(blank=True)
    happened_at = models.DateTimeField(default=timezone.now)
    # Suivi d'ouverture des emails : pixel invisible portant ce jeton.
    email_token = models.CharField(max_length=48, blank=True, default='', db_index=True)
    opened_at = models.DateTimeField(null=True, blank=True, help_text="Première ouverture de l'email")
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='crm_activities')

    class Meta:
        db_table = 'crm_activities'
        verbose_name_plural = 'Activities'
        ordering = ['-happened_at', '-id']
        indexes = [
            models.Index(fields=['company', 'contact', '-happened_at']),
            models.Index(fields=['company', 'opportunity', '-happened_at']),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} — {self.summary}"


class SalesTarget(TimeStampedModel):
    """Objectif mensuel d'un commercial : montant à gagner (opportunités Gagné)."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='sales_targets')
    user = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='sales_targets')
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=15, decimal_places=3, default=0, help_text="Objectif (TND)")

    class Meta:
        db_table = 'crm_sales_targets'
        ordering = ['-year', '-month', 'user_id']
        constraints = [
            models.UniqueConstraint(fields=['company', 'user', 'year', 'month'],
                                    name='unique_sales_target_per_month'),
        ]

    def __str__(self):
        return f"{self.user_id} {self.year}-{self.month:02d} : {self.amount}"


# Étapes par défaut du pipeline, semées pour chaque société à la première
# utilisation. Gagné/Perdu sont structurels (hors table) : seules les étapes
# intermédiaires (ouvertes) sont personnalisables.
DEFAULT_STAGES = [
    ('prospect', 'Prospect', 10),
    ('qualified', 'Qualifié', 30),
    ('quote_sent', 'Devis envoyé', 50),
    ('negotiation', 'Négociation', 70),
]
RESERVED_STAGE_KEYS = ('won', 'lost')


class PipelineStage(TimeStampedModel):
    """Étape (ouverte) du pipeline, personnalisable par société."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='pipeline_stages')
    key = models.SlugField(max_length=40, help_text="Identifiant stable (stocké sur les opportunités)")
    label = models.CharField(max_length=60)
    position = models.PositiveSmallIntegerField(default=0)
    default_probability = models.PositiveSmallIntegerField(default=10, help_text="Probabilité (%) appliquée à l'arrivée dans l'étape")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'crm_pipeline_stages'
        ordering = ['position', 'id']
        constraints = [
            models.UniqueConstraint(fields=['company', 'key'], name='unique_stage_key_per_company'),
        ]

    def __str__(self):
        return f"{self.label} ({self.key})"


def get_company_stages(company_id):
    """Étapes actives de la société, semées avec les défauts au premier appel."""
    qs = PipelineStage.objects.filter(company_id=company_id)
    if not qs.exists():
        PipelineStage.objects.bulk_create([
            PipelineStage(company_id=company_id, key=k, label=l, position=i, default_probability=p)
            for i, (k, l, p) in enumerate(DEFAULT_STAGES)
        ])
        qs = PipelineStage.objects.filter(company_id=company_id)
    return list(qs.filter(is_active=True).order_by('position', 'id'))


class EmailTemplate(TimeStampedModel):
    """Modèle d'email commercial. Variables : {client}, {titre}, {montant},
    {societe}, {utilisateur} — remplacées à l'envoi."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='crm_email_templates')
    name = models.CharField(max_length=100)
    subject = models.CharField(max_length=200)
    body = models.TextField()

    class Meta:
        db_table = 'crm_email_templates'
        ordering = ['name']

    def __str__(self):
        return self.name


# --------------------------------------------------------------------------- #
# Niveau 3 : capture de leads, séquences de relance, suivi d'ouverture
# --------------------------------------------------------------------------- #

def _new_token():
    import secrets
    return secrets.token_urlsafe(24)


class LeadForm(TimeStampedModel):
    """Formulaire public de capture de leads : le prospect remplit, une
    opportunité arrive dans le pipeline. Lien partageable (site web, QR,
    signature d'email…)."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='lead_forms')
    name = models.CharField(max_length=100, help_text="Usage interne (ex. « Site web », « Salon 2026 »)")
    title = models.CharField(max_length=150, default='Demande de devis',
                             help_text="Titre affiché au prospect")
    token = models.CharField(max_length=48, unique=True, default=_new_token)
    is_active = models.BooleanField(default=True)
    leads_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'crm_lead_forms'
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class Sequence(TimeStampedModel):
    """Séquence de relance : cadence d'actions (emails auto / rappels) sur
    N jours, appliquée à une opportunité tant qu'elle reste ouverte."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='crm_sequences')
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'crm_sequences'
        ordering = ['name']

    def __str__(self):
        return self.name


class SequenceStep(TimeStampedModel):
    """Étape d'une séquence : à J+N, envoyer un email (modèle) ou créer un
    rappel (tâche à faire à la main : appel, WhatsApp…)."""

    KIND_CHOICES = [
        ('email', 'Email automatique'),
        ('task', 'Rappel (tâche)'),
    ]

    sequence = models.ForeignKey(Sequence, on_delete=models.CASCADE, related_name='steps')
    day_offset = models.PositiveSmallIntegerField(default=0, help_text="Jours après l'inscription (J+N)")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='email')
    email_template = models.ForeignKey(EmailTemplate, on_delete=models.SET_NULL, null=True, blank=True)
    task_title = models.CharField(max_length=200, blank=True,
                                  help_text="Ex. « Relancer par téléphone » (si type rappel)")

    class Meta:
        db_table = 'crm_sequence_steps'
        ordering = ['day_offset', 'id']

    def __str__(self):
        return f"J+{self.day_offset} {self.get_kind_display()}"


class SequenceEnrollment(TimeStampedModel):
    """Inscription d'une opportunité à une séquence. La tâche quotidienne
    exécute les étapes arrivées à échéance ; l'inscription s'arrête seule
    quand l'opportunité est gagnée/perdue."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='crm_enrollments')
    sequence = models.ForeignKey(Sequence, on_delete=models.CASCADE, related_name='enrollments')
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name='enrollments')
    started_on = models.DateField(auto_now_add=True)
    last_step_done = models.SmallIntegerField(default=-1, help_text="Index de la dernière étape exécutée")
    is_done = models.BooleanField(default=False)
    stopped_reason = models.CharField(max_length=100, blank=True)

    class Meta:
        db_table = 'crm_sequence_enrollments'
        constraints = [
            models.UniqueConstraint(fields=['sequence', 'opportunity'],
                                    name='unique_enrollment_per_sequence_opportunity'),
        ]

    def __str__(self):
        return f"{self.opportunity_id} -> {self.sequence_id}"

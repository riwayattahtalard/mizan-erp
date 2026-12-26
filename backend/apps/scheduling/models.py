from datetime import datetime, date as date_cls

from django.db import models

from apps.core.models import TimeStampedModel


class Appointment(TimeStampedModel):
    """
    A planned visit of a field agent (ouvrier) to a client.

    The schedule is built in advance (agent + client + day + arrival time, with an
    optional departure time). On site, the agent scans the client's QR code at
    entry and exit, which records ``check_in_at`` / ``check_out_at`` and gives the
    real duration of the operation.
    """

    STATUS_CHOICES = [
        ('planned', 'Planifié'),
        ('in_progress', 'En cours'),
        ('done', 'Terminé'),
        ('cancelled', 'Annulé'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='appointments')
    agent = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='appointments')
    client = models.ForeignKey('contacts.Contact', on_delete=models.CASCADE, related_name='appointments')
    # Site précis visité (agence/succursale du client). Vide = siège du client.
    site = models.ForeignKey(
        'sites.Site', on_delete=models.SET_NULL, null=True, blank=True, related_name='appointments',
    )
    # Facture liée (passage facturé). Vide = passage non facturé.
    invoice = models.ForeignKey(
        'billing.Invoice', on_delete=models.SET_NULL, null=True, blank=True, related_name='appointments',
    )
    # Chantier/mission auquel ce passage se rattache. Vide = passage isolé.
    # Rattaché, il alimente le temps passé et le coût réel du projet
    # (voir apps.projects).
    project = models.ForeignKey(
        'projects.Project', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='appointments',
    )

    date = models.DateField(db_index=True)
    start_time = models.TimeField(help_text="Heure d'arrivée prévue")
    end_time = models.TimeField(null=True, blank=True, help_text="Heure de départ prévue (optionnel)")

    # Pointage réel via scan QR sur le terrain.
    check_in_at = models.DateTimeField(null=True, blank=True, help_text="Scan d'entrée chez le client")
    check_out_at = models.DateTimeField(null=True, blank=True, help_text="Scan de sortie de chez le client")

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='planned', db_index=True)
    notes = models.TextField(blank=True)

    created_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='created_appointments',
    )

    # ---- Qualité de l'intervention (repris de sites.SiteVisit) -----------
    # SiteVisit décrivait la même chose qu'un passage — agent, site, statut,
    # heures prévues et réelles — sans jamais être branché au produit. Ses
    # trois seuls champs utiles vivent désormais ici, où ils portent sur
    # l'intervention réellement effectuée et pointée.
    QUALITY_RATINGS = [
        (1, 'Très insuffisant'),
        (2, 'Insuffisant'),
        (3, 'Correct'),
        (4, 'Bien'),
        (5, 'Excellent'),
    ]
    quality_rating = models.PositiveSmallIntegerField(
        choices=QUALITY_RATINGS, null=True, blank=True,
        verbose_name="Qualité du travail",
        help_text="Évaluation interne, saisie par le responsable")
    client_satisfaction = models.PositiveSmallIntegerField(
        choices=QUALITY_RATINGS, null=True, blank=True,
        verbose_name="Satisfaction du client")
    requires_follow_up = models.BooleanField(
        default=False, db_index=True, verbose_name="Suivi à prévoir",
        help_text="Un point reste à traiter chez ce client")
    follow_up_notes = models.TextField(
        blank=True, verbose_name="Ce qui reste à faire")

    class Meta:
        db_table = 'appointments'
        ordering = ['date', 'start_time']
        indexes = [
            models.Index(fields=['company', 'date']),
            models.Index(fields=['agent', 'date']),
            models.Index(fields=['client', 'date']),
            models.Index(fields=['status', 'date']),
        ]

    def __str__(self):
        return f"{self.agent_id} → {self.client_id} ({self.date} {self.start_time})"

    @property
    def planned_duration_minutes(self):
        if self.start_time and self.end_time:
            base = date_cls(2000, 1, 1)
            start = datetime.combine(base, self.start_time)
            end = datetime.combine(base, self.end_time)
            return max(0, int((end - start).total_seconds() // 60))
        return None

    @property
    def actual_duration_minutes(self):
        if self.check_in_at and self.check_out_at:
            return max(0, int((self.check_out_at - self.check_in_at).total_seconds() // 60))
        return None


class PassageRequest(TimeStampedModel):
    """
    Demande de validation manuelle d'un pointage (entrée ou sortie) lorsque
    l'agent ne peut pas scanner le QR du client — typiquement quand le
    responsable sur site est absent.

    L'agent crée la demande depuis le mobile et attend ; un responsable la
    valide ou la refuse depuis l'app web. À la validation, le ``check_in_at`` /
    ``check_out_at`` est posé sur le rendez-vous correspondant (horodaté à la
    création de la demande, l'agent étant sur place à ce moment-là).
    """

    KIND_CHOICES = [
        ('check_in', 'Entrée'),
        ('check_out', 'Sortie'),
    ]
    STATUS_CHOICES = [
        ('pending', 'En attente'),
        ('approved', 'Acceptée'),
        ('rejected', 'Refusée'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='passage_requests',
    )
    appointment = models.ForeignKey(
        Appointment, on_delete=models.CASCADE, related_name='passage_requests',
    )
    agent = models.ForeignKey(
        'users.User', on_delete=models.CASCADE, related_name='passage_requests',
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', db_index=True)

    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='resolved_passage_requests',
    )

    class Meta:
        db_table = 'passage_requests'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['agent', 'status']),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} {self.get_status_display()} — appt {self.appointment_id}"


class AppointmentProduct(models.Model):
    """A product/article used by the agent during an intervention."""

    appointment = models.ForeignKey(
        Appointment, on_delete=models.CASCADE, related_name='products_used',
    )
    article = models.ForeignKey(
        'articles.Article', on_delete=models.SET_NULL, null=True, blank=True,
    )
    article_name = models.CharField(max_length=255, blank=True, help_text="Nom au moment de l'usage")
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=1)

    class Meta:
        db_table = 'appointment_products'

    def __str__(self):
        return f"{self.article_name or self.article_id} x{self.quantity}"


class PlanningMailLog(TimeStampedModel):
    """
    Trace d'un envoi du planning mensuel à un client (manuel ou automatique).

    Sert d'historique (« dernier envoi le … ») et d'anti-doublon pour l'envoi
    automatique : un client ne reçoit qu'une fois automatiquement le planning
    d'un mois donné. Seuls les envois réussis bloquent un nouvel envoi auto ;
    un échec est retenté au passage suivant de la tâche.
    """

    TRIGGER_CHOICES = [
        ('manual', 'Manuel'),
        ('auto', 'Automatique'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='planning_mail_logs',
    )
    client = models.ForeignKey(
        'contacts.Contact', on_delete=models.CASCADE, related_name='planning_mail_logs',
    )
    month = models.DateField(help_text="Premier jour du mois envoyé")
    sent_to = models.EmailField()
    trigger = models.CharField(max_length=10, choices=TRIGGER_CHOICES, default='manual')
    success = models.BooleanField(default=True)
    error = models.TextField(blank=True)
    sent_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='planning_mails_sent',
    )

    class Meta:
        db_table = 'planning_mail_logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['company', 'month']),
            models.Index(fields=['client', 'month']),
        ]

    def __str__(self):
        return f"Planning {self.month:%Y-%m} → {self.sent_to} ({self.trigger})"

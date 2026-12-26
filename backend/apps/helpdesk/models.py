"""
Assistance : capter la demande entrante qui n'était nulle part.

Une entreprise de services reçoit chaque jour des appels qui ne sont ni un
passage prévu, ni un devis, ni une facture : « la machine du deuxième étage ne
démarre plus », « personne n'est venu ce matin », « il manque un bidon sur la
livraison ». Ces demandes se traitent au téléphone et disparaissent avec l'appel.

Elles ne disparaissent pas sans conséquence. Ce qui n'est pas enregistré n'entre
pas dans la marge d'un contrat : un client qui appelle quatre fois par semaine
coûte quatre déplacements que rien ne rattache à son forfait, et la
renégociation annuelle se fait sans ce chiffre. Ce module existe d'abord pour
que ce coût devienne visible.

Deux principes de conception.

**Le délai se décompte, il ne se déclare pas.** Les échéances de réponse et de
résolution sont calculées à la création, à partir de la politique de la société.
Un engagement de service qu'on saisit à la main n'est pas un engagement, c'est
une intention.

**Le ticket n'est pas une conversation.** Le fil de discussion existe déjà
(``apps.comments``) et sert ici sans rien réimplémenter. Le ticket porte l'état,
les délais et le rattachement ; le fil porte ce qui s'est dit.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.numbering import next_number
from apps.customfields.mixins import CustomDataModel

PRIORITES = [
    ('low', 'Basse'),
    ('normal', 'Normale'),
    ('high', 'Haute'),
    ('urgent', 'Urgente'),
]

# Délais de référence, en heures, quand la société n'a rien paramétré. Ils
# valent mieux qu'une absence de délai : sans échéance, aucun ticket n'est
# jamais en retard, et l'écran de suivi ne sert à rien.
DELAIS_PAR_DEFAUT = {
    'urgent': (2, 8),
    'high': (4, 24),
    'normal': (8, 72),
    'low': (24, 168),
}


class SlaPolicy(TimeStampedModel):
    """Engagement de délai pour un niveau de priorité."""

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='sla_policies')
    priority = models.CharField(max_length=10, choices=PRIORITES)

    first_response_hours = models.PositiveIntegerField(
        default=8, verbose_name="Délai de première réponse (h)")
    resolution_hours = models.PositiveIntegerField(
        default=72, verbose_name="Délai de résolution (h)")

    class Meta:
        db_table = 'helpdesk_sla_policies'
        verbose_name = 'engagement de délai'
        verbose_name_plural = 'engagements de délai'
        ordering = ['company', 'priority']
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'priority'], name='sla_unique_priority_per_company'),
        ]

    def __str__(self):
        return f'{self.get_priority_display()} — {self.resolution_hours} h'


def delais_pour(company_id, priority):
    """Délais applicables : ceux de la société, sinon les délais de référence."""
    politique = SlaPolicy.objects.filter(
        company_id=company_id, priority=priority).first()
    if politique is not None:
        return politique.first_response_hours, politique.resolution_hours
    return DELAIS_PAR_DEFAUT.get(priority, DELAIS_PAR_DEFAUT['normal'])


class Ticket(CustomDataModel, TimeStampedModel):
    """Une demande entrante, de sa réception à sa clôture."""

    STATUSES = [
        ('new', 'Nouveau'),
        ('open', 'En cours'),
        ('pending', 'En attente du client'),
        ('resolved', 'Résolu'),
        ('closed', 'Clôturé'),
    ]

    SOURCES = [
        ('phone', 'Appel téléphonique'),
        ('email', 'E-mail'),
        ('whatsapp', 'WhatsApp'),
        ('portal', 'Portail client'),
        ('internal', 'Signalement interne'),
        ('field', 'Constat terrain'),
    ]

    # États où le chronomètre ne tourne plus : le ticket est sorti du flux.
    ETATS_FERMES = ('resolved', 'closed')

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='tickets')
    number = models.CharField(max_length=20, blank=True, verbose_name="N°")

    contact = models.ForeignKey(
        'contacts.Contact', on_delete=models.PROTECT, related_name='tickets',
        verbose_name="Client")
    site = models.ForeignKey(
        'sites.Site', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='tickets', verbose_name="Site")
    equipment = models.ForeignKey(
        'sites.SiteEquipment', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='tickets', verbose_name="Équipement")
    # Rattachement au contrat : c'est lui qui rend le coût du support visible
    # dans la marge, et qui dira à la renégociation si le forfait est tenable.
    contract = models.ForeignKey(
        'contracts.Contract', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='tickets', verbose_name="Contrat")

    subject = models.CharField(max_length=200, verbose_name="Objet")
    description = models.TextField(blank=True, verbose_name="Description")
    category = models.CharField(max_length=60, blank=True, verbose_name="Catégorie")

    priority = models.CharField(
        max_length=10, choices=PRIORITES, default='normal', db_index=True)
    status = models.CharField(
        max_length=10, choices=STATUSES, default='new', db_index=True)
    source = models.CharField(max_length=10, choices=SOURCES, default='phone')

    assigned_to = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='assigned_tickets', verbose_name="Affecté à")
    created_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='created_tickets')

    # Échéances calculées à la création — jamais saisies (voir docstring).
    response_due_at = models.DateTimeField(null=True, blank=True)
    resolution_due_at = models.DateTimeField(null=True, blank=True)
    first_response_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    resolution = models.TextField(blank=True, verbose_name="Résolution")

    # Intervention née du ticket, quand la réponse ne pouvait pas être
    # téléphonique. C'est ce lien qui rattache un déplacement à la demande qui
    # l'a provoqué.
    appointment = models.ForeignKey(
        'scheduling.Appointment', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='tickets', verbose_name="Intervention")
    # Un ticket sous contrat est couvert ; les autres se facturent. La distinction
    # est portée par le ticket lui-même, parce qu'elle se décide à la prise
    # d'appel et non au moment de facturer.
    is_billable = models.BooleanField(default=False, verbose_name="Facturable")

    class Meta:
        db_table = 'helpdesk_tickets'
        verbose_name = 'ticket'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['company', 'priority', 'status']),
            models.Index(fields=['contact', 'created_at']),
            models.Index(fields=['resolution_due_at']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'number'],
                condition=~models.Q(number=''),
                name='uniq_ticket_number_per_company',
            ),
        ]

    def __str__(self):
        return f'{self.number or self.pk} — {self.subject}'

    def clean(self):
        """Le site doit appartenir au client du ticket.

        Un site porte plusieurs contacts (propriétaire, syndic, exploitant) :
        on vérifie l'appartenance, pas l'égalité. Un site sans contact déclaré
        n'est pas refusé — beaucoup de sites sont saisis avant que leur
        rattachement ne soit renseigné, et bloquer là ferait échouer la prise
        d'appel, c'est-à-dire au pire moment.
        """
        if not (self.site_id and self.contact_id):
            return
        rattachements = self.site.contacts.all()
        if rattachements.exists() and not rattachements.filter(pk=self.contact_id).exists():
            raise ValidationError(
                {'site': "Ce site n'est pas rattaché à ce client."})

    # ---- Numérotation ---------------------------------------------------

    def generate_number(self):
        annee = timezone.now().year % 100
        return next_number(Ticket, 'number', f'TK{annee:02d}/',
                           company_id=self.company_id, width=4)

    # ---- Délais ---------------------------------------------------------

    def compute_deadlines(self, depuis=None):
        """(Re)calcule les échéances à partir de la priorité.

        Recalculé aussi quand la priorité change : un ticket requalifié en
        urgent après coup doit être tenu au délai des urgents, sinon la
        requalification n'a aucun effet.
        """
        base = depuis or self.created_at or timezone.now()
        reponse, resolution = delais_pour(self.company_id, self.priority)
        self.response_due_at = base + timedelta(hours=reponse)
        self.resolution_due_at = base + timedelta(hours=resolution)

    @property
    def is_open(self):
        return self.status not in self.ETATS_FERMES

    @property
    def response_breached(self):
        """Première réponse hors délai.

        Une fois la réponse donnée, le dépassement est figé : il reste vrai
        pour toujours, sinon les statistiques de respect du délai se réécriraient
        à chaque consultation.
        """
        if not self.response_due_at:
            return False
        reference = self.first_response_at or timezone.now()
        return reference > self.response_due_at

    @property
    def resolution_breached(self):
        if not self.resolution_due_at:
            return False
        reference = self.resolved_at or timezone.now()
        return reference > self.resolution_due_at

    @property
    def is_breached(self):
        return self.response_breached or self.resolution_breached

    def save(self, *args, **kwargs):
        nouveau = self.pk is None
        with transaction.atomic():
            if not self.number:
                self.number = self.generate_number()
            super().save(*args, **kwargs)
        if nouveau:
            # Les échéances partent de la date de création : la calculer avant
            # l'insertion donnerait une base légèrement décalée, et surtout
            # ``created_at`` n'existe pas encore.
            self.compute_deadlines()
            Ticket.objects.filter(pk=self.pk).update(
                response_due_at=self.response_due_at,
                resolution_due_at=self.resolution_due_at)

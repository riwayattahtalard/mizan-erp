"""
Recrutement et intégration.

Deux moments où une entreprise perd du temps et de l'information.

**Le recrutement** : les candidatures arrivent par e-mail, dans la boîte de
quelqu'un. Trois mois plus tard, on rouvre un poste et personne ne retrouve les
douze candidats déjà rencontrés — on recommence de zéro. Le vivier est ce qu'un
suivi de candidatures produit gratuitement, et c'est souvent sa valeur
principale.

**L'intégration** : le premier jour d'un salarié dépend de quatre services —
matériel, accès, contrat, formation — et chacun découvre son rôle le matin même.
Un parcours d'intégration transforme quatre oublis possibles en une liste
partagée.

Le lien entre les deux est ce qui justifie de les traiter ensemble : **une
candidature retenue devient un salarié sans ressaisie**, et son parcours
d'intégration démarre au même instant.
"""
import secrets
from datetime import date

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel
from apps.customfields.mixins import CustomDataModel


def _token():
    return secrets.token_urlsafe(24)


class JobPosting(TimeStampedModel):
    """Un poste ouvert."""

    STATUSES = [
        ('draft', 'Brouillon'),
        ('open', 'Ouvert'),
        ('closed', 'Pourvu ou clos'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='job_postings')
    title = models.CharField(max_length=150, verbose_name="Intitulé du poste")
    department = models.CharField(max_length=80, blank=True, verbose_name="Service")
    contract_type = models.CharField(
        max_length=20, blank=True, verbose_name="Type de contrat",
        help_text="CDI, CDD, SIVP, stage — repris tel quel sur la fiche employé")
    location = models.CharField(max_length=120, blank=True, verbose_name="Lieu")
    description = models.TextField(blank=True)

    positions = models.PositiveSmallIntegerField(
        default=1, verbose_name="Postes à pourvoir")
    status = models.CharField(max_length=10, choices=STATUSES, default='draft', db_index=True)

    # Lien public de candidature. Même mécanique que les formulaires de capture
    # de leads : pas de compte à créer pour postuler, sinon personne ne postule.
    token = models.CharField(max_length=48, unique=True, default=_token)
    is_public = models.BooleanField(
        default=False, verbose_name="Formulaire public activé")

    opened_at = models.DateField(null=True, blank=True)
    closed_at = models.DateField(null=True, blank=True)
    manager = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='job_postings', verbose_name="Responsable du recrutement")

    class Meta:
        db_table = 'recruitment_job_postings'
        verbose_name = 'poste à pourvoir'
        verbose_name_plural = 'postes à pourvoir'
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['company', 'status'])]

    def __str__(self):
        return self.title

    @property
    def is_open(self):
        return self.status == 'open'

    @property
    def hired_count(self):
        return self.applications.filter(stage='hired').count()

    def save(self, *args, **kwargs):
        if self.status == 'open' and not self.opened_at:
            self.opened_at = date.today()
        if self.status == 'closed' and not self.closed_at:
            self.closed_at = date.today()
        super().save(*args, **kwargs)


class JobApplication(CustomDataModel, TimeStampedModel):
    """Une candidature, de sa réception à la décision.

    Rattachée à un poste, mais le poste peut être supprimé sans emporter la
    candidature : c'est précisément quand un poste est clos que son vivier
    prend de la valeur.
    """

    STAGES = [
        ('new', 'Reçue'),
        ('screening', 'Présélection'),
        ('interview', 'Entretien'),
        ('offer', 'Proposition faite'),
        ('hired', 'Recruté'),
        ('rejected', 'Écarté'),
        ('pool', 'Vivier'),
    ]

    # Étapes où le dossier est clos : le chronomètre du délai de recrutement
    # s'y arrête.
    ETAPES_FINALES = ('hired', 'rejected', 'pool')

    SOURCES = [
        ('form', 'Formulaire public'),
        ('email', 'Candidature spontanée'),
        ('referral', 'Recommandation'),
        ('agency', 'Cabinet de recrutement'),
        ('internal', 'Candidature interne'),
        ('other', 'Autre'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='job_applications')
    posting = models.ForeignKey(
        JobPosting, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='applications', verbose_name="Poste")

    first_name = models.CharField(max_length=80, verbose_name="Prénom")
    last_name = models.CharField(max_length=80, verbose_name="Nom")
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    resume = models.FileField(
        upload_to='recruitment/%Y/%m/', null=True, blank=True, verbose_name="CV")

    source = models.CharField(max_length=12, choices=SOURCES, default='form')
    stage = models.CharField(max_length=12, choices=STAGES, default='new', db_index=True)
    rating = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Appréciation",
        help_text="1 à 5 — sert à retrouver les bons profils dans le vivier")

    interview_at = models.DateTimeField(null=True, blank=True, verbose_name="Entretien le")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)

    # Salarié créé à l'embauche. C'est ce lien qui garantit qu'on ne ressaisit
    # rien, et qu'on retrouve d'où vient un salarié deux ans plus tard.
    employee = models.OneToOneField(
        'hr.Employee', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='application', verbose_name="Fiche employé")

    class Meta:
        db_table = 'recruitment_applications'
        verbose_name = 'candidature'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['company', 'stage']),
            models.Index(fields=['posting', 'stage']),
        ]

    def __str__(self):
        return f'{self.first_name} {self.last_name}'

    @property
    def full_name(self):
        return f'{self.first_name} {self.last_name}'.strip()

    @property
    def is_open(self):
        return self.stage not in self.ETAPES_FINALES

    @property
    def days_open(self):
        """Délai de traitement, figé à la décision.

        Le laisser courir après la décision ferait croître indéfiniment le
        délai moyen de recrutement d'un poste pourtant pourvu.
        """
        from django.utils import timezone

        fin = self.decided_at or timezone.now()
        return (fin - self.created_at).days if self.created_at else None

    def clean(self):
        if self.rating is not None and not (1 <= self.rating <= 5):
            raise ValidationError({'rating': "L'appréciation va de 1 à 5."})


class OnboardingTemplate(TimeStampedModel):
    """Parcours type d'intégration, réutilisable d'une embauche à l'autre."""

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='onboarding_templates')
    name = models.CharField(max_length=120, verbose_name="Libellé")
    # Facultatif : un parcours peut viser un poste précis (technicien terrain)
    # ou servir de parcours par défaut.
    job_title = models.CharField(max_length=150, blank=True, verbose_name="Poste visé")
    is_default = models.BooleanField(default=False, verbose_name="Parcours par défaut")

    class Meta:
        db_table = 'recruitment_onboarding_templates'
        verbose_name = "parcours d'intégration"
        verbose_name_plural = "parcours d'intégration"
        ordering = ['name']

    def __str__(self):
        return self.name


class OnboardingTemplateStep(models.Model):
    """Étape d'un parcours type."""

    template = models.ForeignKey(
        OnboardingTemplate, on_delete=models.CASCADE, related_name='steps')
    order = models.PositiveSmallIntegerField(default=1)
    label = models.CharField(max_length=200, verbose_name="À faire")
    # Service responsable, en clair : les parcours d'intégration traversent des
    # équipes qui n'ont pas toutes un compte dans l'application.
    owner_role = models.CharField(
        max_length=20, blank=True, verbose_name="Rôle responsable")
    # Décalage par rapport au jour d'entrée. Négatif = avant l'arrivée, ce qui
    # est le cas de la moitié des tâches utiles (matériel commandé, accès créés).
    day_offset = models.SmallIntegerField(
        default=0, verbose_name="Jour",
        help_text="0 = jour d'entrée, -3 = trois jours avant")

    class Meta:
        db_table = 'recruitment_onboarding_template_steps'
        ordering = ['order', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['template', 'order'], name='onboarding_unique_step_order'),
        ]

    def __str__(self):
        return self.label


class OnboardingTask(TimeStampedModel):
    """Tâche d'intégration réelle, rattachée à un salarié."""

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='onboarding_tasks')
    employee = models.ForeignKey(
        'hr.Employee', on_delete=models.CASCADE, related_name='onboarding_tasks')

    label = models.CharField(max_length=200)
    due_date = models.DateField(null=True, blank=True)
    owner_role = models.CharField(max_length=20, blank=True)
    assigned_to = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='onboarding_tasks')

    done = models.BooleanField(default=False)
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='completed_onboarding_tasks')

    class Meta:
        db_table = 'recruitment_onboarding_tasks'
        verbose_name = "tâche d'intégration"
        verbose_name_plural = "tâches d'intégration"
        ordering = ['due_date', 'id']
        indexes = [
            models.Index(fields=['company', 'done']),
            models.Index(fields=['employee', 'done']),
        ]

    def __str__(self):
        return self.label

    @property
    def is_overdue(self):
        return bool(not self.done and self.due_date and self.due_date < date.today())

    def save(self, *args, **kwargs):
        from django.utils import timezone

        if self.done and self.done_at is None:
            self.done_at = timezone.now()
        if not self.done:
            self.done_at = None
            self.done_by = None
        super().save(*args, **kwargs)

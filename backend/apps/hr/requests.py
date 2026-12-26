"""
Demandes du salarié : ce qui se demandait au bureau, en passant.

Une attestation de travail, une avance, un changement de RIB : ces demandes se
font aujourd'hui de vive voix, se notent sur un papier et se perdent. Le coût
n'est pas l'oubli d'une attestation — c'est qu'aucune trace ne subsiste de qui a
demandé quoi, ni de qui a accepté.

Le changement de coordonnées bancaires mérite une mention particulière : c'est
le vecteur de fraude classique en paie (un tiers obtient l'accès à un compte et
détourne un salaire). Il ne passe donc pas par une modification directe du
profil mais par une demande, tracée et validée par quelqu'un d'autre.
"""
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class EmployeeRequest(TimeStampedModel):
    """Demande adressée par un salarié à son employeur."""

    KINDS = [
        ('work_certificate', 'Attestation de travail'),
        ('salary_certificate', 'Attestation de salaire'),
        ('advance', 'Avance sur salaire'),
        ('bank_details', 'Changement de coordonnées bancaires'),
        ('personal_data', 'Mise à jour de mes coordonnées'),
        ('other', 'Autre demande'),
    ]

    STATUSES = [
        ('pending', 'En attente'),
        ('approved', 'Acceptée'),
        ('refused', 'Refusée'),
        ('cancelled', 'Annulée'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='employee_requests')
    employee = models.ForeignKey(
        'hr.Employee', on_delete=models.CASCADE, related_name='requests')

    kind = models.CharField(max_length=20, choices=KINDS, verbose_name="Nature")
    message = models.TextField(blank=True, verbose_name="Précisions")
    # Montant, pour une avance. Nul ailleurs.
    amount = models.DecimalField(
        max_digits=12, decimal_places=3, null=True, blank=True,
        verbose_name="Montant demandé")

    status = models.CharField(
        max_length=10, choices=STATUSES, default='pending', db_index=True)
    decided_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='decided_employee_requests')
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=250, blank=True)

    class Meta:
        db_table = 'hr_employee_requests'
        verbose_name = 'demande du salarié'
        verbose_name_plural = 'demandes des salariés'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['employee', 'created_at']),
        ]

    def __str__(self):
        return f'{self.get_kind_display()} — {self.employee_id}'

    @property
    def is_decided(self):
        return self.status != 'pending'

    def decide(self, status_, user=None, note=''):
        self.status = status_
        self.decided_by = user
        self.decided_at = timezone.now()
        self.decision_note = note[:250]
        self.save(update_fields=[
            'status', 'decided_by', 'decided_at', 'decision_note', 'updated_at'])
        return self

# backend/apps/ai/models.py
"""
Actions proposées par l'assistant, en attente de confirmation humaine.

Le principe qui gouverne tout le module : **le modèle ne fait rien, il
propose**. Quand il choisit un outil d'écriture, le serveur construit la charge
utile, la valide, la range ici avec un résumé lisible — et s'arrête. L'écriture
n'a lieu qu'après confirmation explicite, et elle rejoue *exactement* ce que le
serveur a préparé, jamais ce que le client renvoie.

Cette séparation n'est pas de la prudence décorative. Elle rend inoffensive
l'injection de consignes dans une conversation : au pire, un utilisateur voit
apparaître une proposition absurde qu'il refuse. Elle laisse aussi une trace de
qui a proposé quoi, et qui a validé.
"""
from datetime import timedelta

from django.db import models
from django.utils.timezone import now

from apps.core.models import TimeStampedModel

# Au-delà, la proposition est périmée : le contexte de la conversation a
# changé, et confirmer une action décidée il y a une heure n'a plus de sens.
PROPOSAL_TTL = timedelta(minutes=15)


class PendingAction(TimeStampedModel):
    """Une action préparée par l'assistant, pas encore exécutée."""

    STATUS_CHOICES = [
        ('pending', 'En attente'),
        ('confirmed', 'Exécutée'),
        ('cancelled', 'Annulée'),
        ('expired', 'Périmée'),
        ('failed', 'Échec'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='ai_actions',
    )
    user = models.ForeignKey(
        'users.User', on_delete=models.CASCADE, related_name='ai_actions',
        help_text="Qui a demandé — et seul à pouvoir confirmer",
    )

    tool = models.CharField(max_length=60)
    # Charge utile construite par le serveur pendant la prévisualisation. Le
    # client ne la renvoie jamais : il ne transmet qu'un identifiant.
    payload = models.JSONField(default=dict)
    summary = models.TextField(help_text="Résumé lisible montré avant confirmation")

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', db_index=True)
    expires_at = models.DateTimeField()

    resolved_at = models.DateTimeField(null=True, blank=True)
    result = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = 'ai_pending_actions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['user', 'status']),
        ]

    def __str__(self):
        return f"{self.tool} ({self.get_status_display()})"

    @property
    def is_expired(self):
        return self.status == 'pending' and now() >= self.expires_at

    @property
    def is_actionable(self):
        return self.status == 'pending' and not self.is_expired

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = now() + PROPOSAL_TTL
        super().save(*args, **kwargs)


class AIBriefing(TimeStampedModel):
    """Le briefing du matin : ce qui mérite l'attention du dirigeant aujourd'hui.

    Produit par une tâche de nuit (``apps.ai.tasks.generate_daily_briefings``)
    et non à l'ouverture du tableau de bord : un modèle local met plusieurs
    secondes à répondre, et personne n'attend devant un écran vide. Le coût est
    payé une fois par société et par jour, pas une fois par consultation.

    ``content`` est de la rédaction, ``data`` la source. La distinction est la
    même que dans ``run_agent`` et pour la même raison : le modèle explique,
    il n'est pas l'autorité sur le chiffre. L'interface affiche les montants
    depuis ``data``.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='ai_briefings',
    )
    for_date = models.DateField(db_index=True, help_text="Journée couverte par le briefing")

    content = models.TextField(help_text="Le texte rédigé, montants vérifiés")
    data = models.JSONField(
        default=list, blank=True,
        help_text="Résultats bruts des outils : la version exacte des chiffres",
    )
    # Quels outils ont alimenté ce briefing. Sert à décider qui a le droit de le
    # lire : un utilisateur qui n'a pas le module d'un des outils n'a pas à
    # recevoir, par la bande, un résumé de ce que son menu lui cache.
    tools = models.JSONField(default=list, blank=True)

    model = models.CharField(max_length=100, blank=True, help_text="Modèle qui a rédigé")
    # Montants que le modèle a inventés et qu'on a neutralisés. Non vide =
    # signal de dérive à surveiller, pas une simple curiosité.
    neutralized_amounts = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = 'ai_briefings'
        ordering = ['-for_date']
        constraints = [
            models.UniqueConstraint(fields=['company', 'for_date'],
                                    name='uniq_briefing_per_company_day'),
        ]

    def __str__(self):
        return f"Briefing {self.company_id} du {self.for_date}"

"""
Règles « si ceci, alors cela », définies par la société.

Ce module existe pour une raison simple : la plupart des demandes clientes ne
sont pas des fonctions manquantes, ce sont des rappels manquants. « Prévenez-moi
quand un contrat arrive à échéance », « alertez le commercial si une affaire
stagne », « marquez la facture en litige au-delà de 60 jours ». Chacune, codée
en dur, coûte un développement et un déploiement ; toutes ensemble, elles sont
une seule fonctionnalité.

Trois garde-fous structurent le modèle, parce qu'une automatisation qui se
trompe est bien plus coûteuse qu'une fonction absente :

* les conditions ne se combinent qu'en **ET** — un éditeur d'expressions
  booléennes produit des règles que leur auteur lui-même ne sait plus relire
  six mois après ; deux règles séparées font le même travail et se lisent ;
* les champs modifiables sont **énumérés dans le registre**, jamais déduits :
  aucune règle ne peut réécrire un montant ou un numéro légal ;
* chaque déclenchement laisse une trace (``AutomationRun``) : une
  automatisation silencieuse qui part de travers est indétectable autrement.
"""
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel


class AutomationRule(TimeStampedModel):
    """Une règle : un déclencheur, des conditions, des actions."""

    TRIGGERS = [
        ('created', "À la création"),
        ('updated', "À chaque modification"),
        ('field_changed', "Quand un champ change"),
        ('date_reached', "Quand une date approche ou est dépassée"),
    ]

    OPERATORS = [
        ('eq', 'est égal à'), ('ne', 'est différent de'),
        ('gt', 'est supérieur à'), ('gte', 'est supérieur ou égal à'),
        ('lt', 'est inférieur à'), ('lte', 'est inférieur ou égal à'),
        ('contains', 'contient'), ('in', 'fait partie de'),
        ('empty', 'est vide'), ('not_empty', "n'est pas vide"),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='automation_rules')
    name = models.CharField(max_length=120, verbose_name="Libellé")
    # Clé du registre (apps.automations.registry).
    target = models.CharField(max_length=60, db_index=True, verbose_name="Objet")

    trigger = models.CharField(
        max_length=20, choices=TRIGGERS, default='created', verbose_name="Déclencheur")
    # Renseigné pour le déclencheur « quand un champ change ».
    watched_field = models.CharField(max_length=60, blank=True, verbose_name="Champ surveillé")
    # Renseignés pour le déclencheur de date.
    date_field = models.CharField(max_length=60, blank=True, verbose_name="Date de référence")
    date_offset_days = models.IntegerField(
        default=0, verbose_name="Décalage en jours",
        help_text="Négatif = avant la date (rappel), positif = après (relance)")

    # [{"field": "status", "op": "eq", "value": "overdue"}] — toutes vraies.
    conditions = models.JSONField(default=list, blank=True, verbose_name="Conditions")

    is_active = models.BooleanField(default=True, verbose_name="Active")
    # Une règle qui ne joue qu'une fois par objet. Indispensable au déclencheur
    # de date, qui repasse tous les jours sur les mêmes enregistrements : sans
    # cela, un contrat expiré enverrait une alerte chaque matin jusqu'à ce
    # qu'on la coupe.
    run_once = models.BooleanField(
        default=True, verbose_name="Une seule fois par enregistrement")

    created_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='automation_rules')

    class Meta:
        db_table = 'automation_rules'
        verbose_name = "règle d'automatisation"
        verbose_name_plural = "règles d'automatisation"
        ordering = ['target', 'name']
        indexes = [
            models.Index(fields=['company', 'target', 'is_active']),
            models.Index(fields=['trigger', 'is_active']),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if self.trigger == 'field_changed' and not self.watched_field:
            raise ValidationError(
                {'watched_field': "Indiquez le champ à surveiller."})
        if self.trigger == 'date_reached' and not self.date_field:
            raise ValidationError(
                {'date_field': "Indiquez la date de référence."})
        if not isinstance(self.conditions, list):
            raise ValidationError({'conditions': "Format attendu : une liste de conditions."})


class AutomationAction(models.Model):
    """Ce que fait la règle quand elle se déclenche.

    Deux actions seulement, et c'est délibéré. Prévenir quelqu'un couvre
    l'essentiel des besoins réels ; modifier un champ couvre le reste. Tout ce
    qui écrit vers l'extérieur — envoyer au client, appeler un service tiers —
    attend le module de webhooks, qui devra porter ses propres signature,
    réessais et journal d'appels : bâclé ici, ce serait la fonction qui envoie
    trois fois la même relance à un client.
    """

    ACTION_TYPES = [
        ('notify', 'Prévenir quelqu\'un'),
        ('set_field', 'Modifier un champ'),
    ]

    RECIPIENTS = [
        ('role', "Les titulaires d'un rôle"),
        ('user', 'Une personne désignée'),
        ('owner', "Le responsable de l'enregistrement"),
    ]

    rule = models.ForeignKey(
        AutomationRule, on_delete=models.CASCADE, related_name='actions')
    order = models.PositiveSmallIntegerField(default=1)
    action_type = models.CharField(
        max_length=20, choices=ACTION_TYPES, default='notify', verbose_name="Action")

    # --- Prévenir ---
    recipient_type = models.CharField(
        max_length=10, choices=RECIPIENTS, default='role', blank=True)
    recipient_role = models.CharField(max_length=20, blank=True)
    recipient_user = models.ForeignKey(
        'users.User', on_delete=models.CASCADE, null=True, blank=True,
        related_name='automation_actions')
    message = models.CharField(
        max_length=300, blank=True, verbose_name="Message",
        help_text="{objet} est remplacé par le libellé de l'enregistrement")

    # --- Modifier un champ ---
    field_name = models.CharField(max_length=60, blank=True, verbose_name="Champ")
    field_value = models.CharField(max_length=200, blank=True, verbose_name="Nouvelle valeur")

    class Meta:
        db_table = 'automation_actions'
        verbose_name = "action d'automatisation"
        verbose_name_plural = "actions d'automatisation"
        ordering = ['rule', 'order', 'id']

    def __str__(self):
        return self.get_action_type_display()

    def clean(self):
        if self.action_type == 'notify':
            if self.recipient_type == 'role' and not self.recipient_role:
                raise ValidationError({'recipient_role': "Rôle requis."})
            if self.recipient_type == 'user' and not self.recipient_user_id:
                raise ValidationError({'recipient_user': "Personne requise."})
            if not self.message:
                raise ValidationError({'message': "Message requis."})
        elif self.action_type == 'set_field':
            if not self.field_name:
                raise ValidationError({'field_name': "Champ requis."})


class AutomationRun(models.Model):
    """Trace d'un déclenchement.

    C'est la pièce qui rend le module utilisable en confiance. Une règle qui se
    déclenche trop, pas assez, ou sur le mauvais enregistrement ne se diagnostique
    pas autrement : sans journal, l'utilisateur constate un symptôme (« j'ai reçu
    quinze alertes ») sans jamais pouvoir remonter à la cause.
    """

    STATUSES = [
        ('success', 'Exécutée'),
        ('failed', 'En échec'),
    ]

    rule = models.ForeignKey(
        AutomationRule, on_delete=models.CASCADE, related_name='runs')
    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='automation_runs')
    # Référence libre plutôt que clé générique : le journal doit survivre à la
    # suppression de l'enregistrement qui l'a provoqué.
    object_id = models.PositiveIntegerField()
    object_label = models.CharField(max_length=250, blank=True)

    status = models.CharField(max_length=10, choices=STATUSES, default='success')
    detail = models.CharField(max_length=500, blank=True)
    ran_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'automation_runs'
        verbose_name = "déclenchement"
        ordering = ['-ran_at', '-id']
        indexes = [
            models.Index(fields=['company', 'ran_at']),
            # Sert au contrôle « une seule fois par enregistrement », interrogé
            # à chaque évaluation d'une règle en mode ``run_once``.
            models.Index(fields=['rule', 'object_id']),
        ]

    def __str__(self):
        return f'{self.rule_id} → {self.object_id} ({self.status})'

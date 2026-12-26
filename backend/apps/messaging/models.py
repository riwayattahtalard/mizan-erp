# backend/apps/messaging/models.py
"""
Messagerie interne (chat) entre utilisateurs d'une même société.

Une ``Conversation`` est soit directe (2 participants, dédupliquée), soit de
groupe (nom + n participants). Le suivi de lecture est par participant via
``last_read_at`` : un message est non lu s'il est plus récent que ce repère
et émis par quelqu'un d'autre.
"""
from django.db import models
from django.utils import timezone

from apps.companies.models import Company
from apps.users.models import User


class Conversation(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='conversations')
    is_group = models.BooleanField(default=False)
    name = models.CharField(max_length=150, blank=True, default='')
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    participants = models.ManyToManyField(
        User, through='ConversationParticipant', related_name='conversations',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Repère de tri de la liste des conversations (mis à jour à chaque message).
    last_message_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = 'chat_conversations'
        ordering = ['-last_message_at']
        indexes = [models.Index(fields=['company', '-last_message_at'])]

    def __str__(self):
        return self.name or f'Conversation #{self.pk}'


class ConversationParticipant(models.Model):
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name='participant_links',
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='conversation_links')
    joined_at = models.DateTimeField(auto_now_add=True)
    last_read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'chat_participants'
        constraints = [
            models.UniqueConstraint(
                fields=['conversation', 'user'], name='uniq_participant_per_conversation',
            ),
        ]

    def __str__(self):
        return f'{self.user} @ {self.conversation_id}'


class Message(models.Model):
    class AttachmentType(models.TextChoices):
        AUDIO = 'audio', 'Audio'
        IMAGE = 'image', 'Image'
        FILE = 'file', 'Fichier'
        # Entrée d'historique d'appel dans le fil (aucun fichier associé).
        CALL = 'call', 'Appel'

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    # SET_NULL : l'historique de la conversation survit à la suppression du compte.
    sender = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name='sent_messages',
    )
    content = models.TextField(blank=True, default='')
    # Pièce jointe (message vocal, image...) servie via /api/v1/media/ (authentifié).
    attachment = models.FileField(upload_to='chat/%Y/%m/', null=True, blank=True)
    attachment_type = models.CharField(
        max_length=10, choices=AttachmentType.choices, blank=True, default='',
    )
    # Durée d'un message vocal (affichée avant lecture).
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    # Suppression douce : la bulle reste (« Message supprimé »), le contenu
    # et la pièce jointe sont effacés définitivement.
    is_deleted = models.BooleanField(default=False)
    edited_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'chat_messages'
        ordering = ['created_at']
        indexes = [models.Index(fields=['conversation', 'created_at'])]

    def __str__(self):
        return f'Message #{self.pk} ({self.conversation_id})'


class CallLog(models.Model):
    """
    Historique des appels vocaux, tenu par le serveur pendant la signalisation
    (le client ne peut ni l'omettre ni le falsifier). La durée n'est comptée
    qu'à partir du décroché.
    """
    class Status(models.TextChoices):
        RINGING = 'ringing', 'Sonnerie'          # en cours (jamais clôturé si crash)
        ANSWERED = 'answered', 'Répondu'
        MISSED = 'missed', 'Manqué'
        REJECTED = 'rejected', 'Refusé'
        CANCELLED = 'cancelled', 'Annulé'
        BUSY = 'busy', 'Occupé'

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='calls')
    caller = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='+')
    callee = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='+')
    call_id = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RINGING)
    started_at = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = 'chat_calls'
        ordering = ['-started_at']
        indexes = [models.Index(fields=['conversation', '-started_at'])]

    def __str__(self):
        return f'Appel {self.call_id} ({self.get_status_display()})'

"""
API publique : clés d'accès et webhooks.

Deux principes gouvernent ce module.

**Une clé n'ouvre jamais plus qu'une personne.** Une clé agit *au nom d'un
utilisateur*, dans une société : elle hérite exactement de ses droits, et rien
de plus. Toute la chaîne d'autorisation existante — appartenance à la société,
sections autorisées, fonctionnalités de l'offre — s'applique sans nouveau
chemin de contournement. C'est la seule façon d'éviter qu'une intégration
devienne le trou de sécurité de l'application.

**Le secret n'est montré qu'une fois.** Seule son empreinte est conservée ;
une clé perdue se révoque et se recrée. Pouvoir relire un secret en base
signifierait qu'une fuite de la base est une fuite de toutes les intégrations.
"""
import hashlib
import secrets

from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel

# Préfixe visible des clés. Il rend une fuite reconnaissable : un secret qui
# commence par ``mzn_live_`` se repère dans un dépôt public ou un journal.
KEY_PREFIX = 'mzn_live_'


def hash_secret(secret):
    """Empreinte du secret. SHA-256 suffit : le secret est long et aléatoire,
    il n'a pas la faible entropie d'un mot de passe humain."""
    return hashlib.sha256(secret.encode('utf-8')).hexdigest()


class ApiKey(TimeStampedModel):
    SCOPES = [
        ('read', 'Lecture seule'),
        ('write', 'Lecture et écriture'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='api_keys')
    name = models.CharField(max_length=100, help_text="À quoi sert cette clé")

    # Identité empruntée par la clé. Ses droits sont ceux de cet utilisateur.
    user = models.ForeignKey('users.User', on_delete=models.CASCADE,
                             related_name='api_keys')

    # Partie publique du secret, affichable et cherchable.
    token_id = models.CharField(max_length=16, unique=True, db_index=True)
    secret_hash = models.CharField(max_length=64)

    scope = models.CharField(max_length=10, choices=SCOPES, default='read')
    # Restriction facultative aux seules sections listées, en plus des droits
    # de l'utilisateur. Vide = les droits de l'utilisateur, sans élargissement.
    allowed_modules = models.JSONField(default=list, blank=True)

    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    last_used_ip = models.GenericIPAddressField(null=True, blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='api_keys_created')

    class Meta:
        db_table = 'api_keys'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} ({self.token_id})"

    @property
    def is_active(self):
        if self.revoked_at:
            return False
        return not (self.expires_at and self.expires_at <= timezone.now())

    @property
    def status(self):
        if self.revoked_at:
            return 'revoked'
        if self.expires_at and self.expires_at <= timezone.now():
            return 'expired'
        return 'active'

    @classmethod
    def issue(cls, **champs):
        """
        Crée une clé et renvoie ``(cle, secret_en_clair)``.

        Le secret n'est renvoyé qu'ici : il n'existe nulle part ailleurs.
        """
        token_id = secrets.token_hex(6)
        secret = secrets.token_urlsafe(32)
        cle = cls.objects.create(
            token_id=token_id, secret_hash=hash_secret(secret), **champs,
        )
        return cle, f"{KEY_PREFIX}{token_id}.{secret}"

    def revoke(self):
        if not self.revoked_at:
            self.revoked_at = timezone.now()
            self.save(update_fields=['revoked_at', 'updated_at'])
        return self


class WebhookEndpoint(TimeStampedModel):
    """
    Une URL prévenue quand un événement se produit.

    Le secret sert à signer chaque envoi : sans signature, n'importe qui
    connaissant l'URL pourrait fabriquer de faux événements chez le
    destinataire.
    """

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='webhooks')
    name = models.CharField(max_length=100)
    url = models.URLField(max_length=500)
    secret = models.CharField(max_length=64)
    # Événements souscrits. Vide = aucun : un webhook qui reçoit tout par
    # défaut envoie chez le client des données qu'il n'a pas demandées.
    events = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    # Désactivation automatique après trop d'échecs consécutifs : marteler une
    # URL morte pendant des semaines finit par faire blacklister l'expéditeur.
    consecutive_failures = models.PositiveSmallIntegerField(default=0)
    disabled_reason = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='webhooks_created')

    class Meta:
        db_table = 'webhook_endpoints'
        ordering = ['name']

    def __str__(self):
        return f"{self.name} → {self.url}"

    @staticmethod
    def new_secret():
        return secrets.token_urlsafe(32)[:64]


class WebhookDelivery(TimeStampedModel):
    """
    Une tentative d'envoi, conservée avec sa réponse.

    Sans ce journal, un webhook qui n'arrive pas se débogue par téléphone :
    l'émetteur jure qu'il a envoyé, le destinataire jure qu'il n'a rien reçu.
    """

    STATUS = [
        ('pending', 'En attente'),
        ('succeeded', 'Reçu'),
        ('failed', 'Échoué'),
    ]

    endpoint = models.ForeignKey(WebhookEndpoint, on_delete=models.CASCADE,
                                 related_name='deliveries')
    event = models.CharField(max_length=60, db_index=True)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=12, choices=STATUS, default='pending', db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    # Tronquée : un destinataire qui répond une page HTML de 2 Mo ne doit pas
    # faire gonfler la base à chaque échec.
    response_body = models.CharField(max_length=1000, blank=True)
    error = models.CharField(max_length=500, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'webhook_deliveries'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['endpoint', 'status'])]

    def __str__(self):
        return f"{self.event} → {self.endpoint.name} ({self.status})"

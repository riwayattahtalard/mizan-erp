"""
Fils de discussion attachés aux enregistrements.

Le besoin est banal et pourtant mal couvert : « pourquoi cette facture est-elle
bloquée ? », « le client a rappelé, il paie vendredi », « attention, ne pas
livrer avant l'accord ». Aujourd'hui ces phrases vivent dans WhatsApp et dans
les têtes — donc elles disparaissent quand la personne change de poste, et
personne ne les retrouve six mois plus tard quand le litige remonte.

Trois choix structurent le modèle.

**Le fil est plat.** Pas de réponses imbriquées : sur un enregistrement, une
conversation compte cinq messages, pas cinquante, et l'arborescence coûterait
plus en complexité d'affichage qu'elle ne rapporterait en lisibilité.

**Un message effacé laisse sa place.** La suppression est logique, pas
physique : effacer réellement un message d'un fil rend illisibles les réponses
qui y font référence, et efface une trace que le contexte d'un litige peut
rendre nécessaire.

**Le droit de commenter est le droit de lire.** Le registre nomme le module
dont dépend chaque fiche ; personne ne commente ce qu'il n'a pas le droit de
voir, sans quoi une mention deviendrait un canal de fuite.
"""
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models

from apps.core.models import TimeStampedModel


class Comment(TimeStampedModel):
    """Un message dans le fil d'un enregistrement."""

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='comments')

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    target = GenericForeignKey('content_type', 'object_id')

    # Clé du registre, dupliquée pour filtrer sans jointure sur ContentType et
    # survivre à la désinstallation d'une application.
    target_key = models.CharField(max_length=60, db_index=True)

    author = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='comments')
    # Message écrit depuis le portail : l'auteur n'est pas un utilisateur de
    # l'application mais le client lui-même. Les deux champs sont exclusifs.
    author_contact = models.ForeignKey(
        'contacts.Contact', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='portal_comments')
    body = models.TextField(verbose_name="Message")

    # Visibilité. Interne par défaut, et c'est délibéré : rendre un message
    # visible du client doit être un geste conscient. L'inverse — publier par
    # défaut et penser à cocher « interne » — finit par envoyer au client une
    # remarque qui ne lui était pas destinée.
    is_internal = models.BooleanField(
        default=True, verbose_name="Note interne",
        help_text="Décoché : le message est visible du client dans son portail")

    # Personnes explicitement interpellées : elles reçoivent une notification.
    # Stockées en relation plutôt que déduites du texte à la lecture — le
    # libellé d'un compte peut changer, la mention doit rester valable.
    mentions = models.ManyToManyField(
        'users.User', blank=True, related_name='comment_mentions')

    edited_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'object_comments'
        verbose_name = 'commentaire'
        ordering = ['created_at', 'id']
        indexes = [
            models.Index(fields=['content_type', 'object_id', 'created_at']),
            models.Index(fields=['company', 'target_key']),
            models.Index(fields=['content_type', 'object_id', 'is_internal']),
        ]

    def __str__(self):
        return f'{self.target_key}#{self.object_id} — {self.body[:40]}'

    @property
    def author_label(self):
        """Qui parle, côté application ou côté client."""
        if self.author_contact_id:
            return self.author_contact.name
        if self.author_id:
            return self.author.get_full_name() or self.author.username
        return 'Utilisateur retiré'

    @property
    def is_from_client(self):
        return self.author_contact_id is not None

    @property
    def is_deleted(self):
        return self.deleted_at is not None

    @property
    def is_edited(self):
        return self.edited_at is not None

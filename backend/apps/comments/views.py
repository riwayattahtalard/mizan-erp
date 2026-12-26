"""
API des fils de discussion.

Une seule route, paramétrée par la fiche visée : ``/comments/<cle>/<id>/``.
Ouvrir une route par type d'objet obligerait chaque application à recopier le
même contrôle d'accès — et à l'oublier une fois sur deux.
"""
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.comments import registry
from apps.comments.access import can_moderate, mentionnables, resolve_target
from apps.comments.models import Comment
from apps.comments.serializers import CommentSerializer
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.tenant import get_request_company_id


def _notifier_mentions(comment, commentable, objet, auteur):
    """Prévient les personnes interpellées.

    L'auteur est écarté : se notifier soi-même est du bruit, et c'est le premier
    reproche fait à ce genre de fonction.
    """
    from apps.notifications.models import NotificationPriority, NotificationType
    from apps.notifications.services import NotificationService

    destinataires = [u for u in comment.mentions.all() if u.pk != getattr(auteur, 'pk', None)]
    if not destinataires:
        return

    NotificationService.create_for_users(
        recipients=destinataires,
        company=comment.company,
        title=f'{auteur.get_full_name() or auteur.username} vous a mentionné',
        message=f'{commentable.describe_obj(objet)} — {comment.body[:200]}',
        notification_type=NotificationType.SYSTEM_ALERT,
        priority=NotificationPriority.MEDIUM,
        related_object=objet,
        action_url=commentable.url_for(objet),
        created_by=auteur,
    )


class CommentViewSet(viewsets.ModelViewSet):
    """Fil d'un enregistrement. La fiche et l'identifiant viennent de l'URL."""

    serializer_class = CommentSerializer
    permission_classes = BASE_PERMISSIONS
    # Le cloisonnement ne vient pas d'une section mais de l'objet commenté :
    # c'est ``resolve_target`` qui tranche, à chaque appel.
    required_modules = set()
    pagination_class = None

    def _cible(self):
        return resolve_target(
            self.request,
            self.kwargs['target_key'],
            self.kwargs['object_id'])

    def get_queryset(self):
        commentable, objet, company_id = self._cible()
        from django.contrib.contenttypes.models import ContentType

        return (Comment.objects
                .filter(company_id=company_id,
                        content_type=ContentType.objects.get_for_model(objet),
                        object_id=objet.pk)
                .select_related('author')
                .prefetch_related('mentions')
                .order_by('created_at', 'id'))

    def perform_create(self, serializer):
        from django.contrib.contenttypes.models import ContentType

        commentable, objet, company_id = self._cible()
        mentions = serializer.validated_data.pop('mentions', [])

        # Une mention ne peut viser que quelqu'un qui a déjà accès à la fiche :
        # sinon la notification elle-même devient une fuite, en portant le
        # libellé du document dans son message.
        autorises = set(
            mentionnables(company_id, commentable.module).values_list('id', flat=True))
        retenues = [u for u in mentions if u.pk in autorises]

        comment = serializer.save(
            company_id=company_id,
            content_type=ContentType.objects.get_for_model(objet),
            object_id=objet.pk,
            target_key=commentable.key,
            author=self.request.user)
        comment.mentions.set(retenues)
        _notifier_mentions(comment, commentable, objet, self.request.user)

    def perform_update(self, serializer):
        if not can_moderate(self.request, self.get_object()):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Vous ne pouvez modifier que vos propres messages.")
        # ``edited_at`` rend la modification visible : un message réécrit
        # silencieusement après coup vaut moins qu'un message assumé.
        serializer.save(edited_at=timezone.now())

    def perform_destroy(self, instance):
        if not can_moderate(self.request, instance):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Vous ne pouvez effacer que vos propres messages.")
        instance.deleted_at = timezone.now()
        instance.body = ''
        instance.save(update_fields=['deleted_at', 'body', 'updated_at'])
        instance.mentions.clear()

    @action(detail=False, methods=['get'])
    def mentionable(self, request, **kwargs):
        """Comptes proposés à l'autocomplétion des mentions."""
        commentable, _objet, company_id = self._cible()
        return Response([
            {'id': u.id, 'name': u.get_full_name() or u.username}
            for u in mentionnables(company_id, commentable.module).order_by('first_name')
        ])

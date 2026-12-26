# backend/apps/messaging/views.py
from datetime import datetime, timezone as dt_timezone

from django.db.models import Count, F, Prefetch, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.permissions import BASE_PERMISSIONS, HasCompanyAccess, HasModuleAccess
from apps.core.tenant import get_request_company_id
from apps.users.models import User
from .models import Conversation, ConversationParticipant, Message
from .serializers import (
    CallLogSerializer,
    ConversationCreateSerializer,
    ConversationSerializer,
    EditMessageSerializer,
    MessageSerializer,
    RenameConversationSerializer,
    SendMessageSerializer,
    UpdateParticipantsSerializer,
)
from . import services

# Nombre de messages renvoyés par page (du plus récent au plus ancien).
MESSAGE_PAGE_SIZE = 50

# Repère « jamais lu » pour Coalesce (comparaison SQL avec created_at).
_EPOCH = Value(datetime(1970, 1, 1, tzinfo=dt_timezone.utc))


def _attachment_type(attachment):
    """Catégorie d'une pièce jointe d'après son content-type d'upload."""
    if not attachment:
        return ''
    content_type = getattr(attachment, 'content_type', '') or ''
    if content_type.startswith('audio/'):
        return Message.AttachmentType.AUDIO
    if content_type.startswith('image/'):
        return Message.AttachmentType.IMAGE
    return Message.AttachmentType.FILE


class ConversationViewSet(mixins.ListModelMixin,
                          mixins.RetrieveModelMixin,
                          viewsets.GenericViewSet):
    """
    Conversations de l'utilisateur courant dans sa société active.

    L'accès est doublement restreint : société validée (tenant) ET participation
    à la conversation — un membre de la société ne voit jamais les conversations
    des autres.
    """
    serializer_class = ConversationSerializer
    permission_classes = BASE_PERMISSIONS
    required_modules = {'messaging'}
    pagination_class = None

    def get_queryset(self):
        company_id = get_request_company_id(self.request)
        if not company_id:
            return Conversation.objects.none()
        return (
            Conversation.objects
            .filter(company_id=company_id, participant_links__user=self.request.user)
            .prefetch_related(
                'participants',
                'participant_links',
                Prefetch(
                    'messages',
                    queryset=Message.objects.order_by('-created_at')[:1],
                    to_attr='last_msg',
                ),
            )
            .order_by('-last_message_at')
            .distinct()
        )

    def create(self, request, *args, **kwargs):
        """Crée une conversation (ou renvoie la conversation directe existante)."""
        company_id = get_request_company_id(request, raise_exception=True)
        serializer = ConversationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        participant_ids = set(data['participant_ids'])
        participant_ids.add(request.user.id)

        # Tous les participants doivent être des membres actifs de la société.
        valid_ids = set(
            User.objects.filter(
                id__in=participant_ids,
                companies__id=company_id,
                usercompanyrole__company_id=company_id,
                usercompanyrole__is_active=True,
            ).values_list('id', flat=True)
        )
        if valid_ids != participant_ids:
            return Response(
                {'detail': "Certains participants n'appartiennent pas à cette société."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(participant_ids) < 2:
            return Response(
                {'detail': 'Une conversation requiert au moins un autre participant.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        is_group = data['is_group'] or len(participant_ids) > 2

        if not is_group:
            # Conversation directe : dédupliquée sur la paire de participants.
            # (une conversation non-groupe a toujours exactement 2 participants,
            # inutile de compter — contenir les deux suffit)
            other_id = next(iter(participant_ids - {request.user.id}))
            existing = (
                Conversation.objects
                .filter(company_id=company_id, is_group=False)
                .filter(participant_links__user_id=request.user.id)
                .filter(participant_links__user_id=other_id)
                .first()
            )
            if existing:
                out = self.get_serializer(self._reload(existing.id))
                return Response(out.data, status=status.HTTP_200_OK)

        conversation = Conversation.objects.create(
            company_id=company_id,
            is_group=is_group,
            name=data['name'] if is_group else '',
            created_by=request.user,
        )
        ConversationParticipant.objects.bulk_create([
            ConversationParticipant(conversation=conversation, user_id=uid)
            for uid in participant_ids
        ])

        services.notify_conversation_created(
            conversation,
            {uid: {'conversation_id': conversation.id} for uid in participant_ids
             if uid != request.user.id},
        )
        out = self.get_serializer(self._reload(conversation.id))
        return Response(out.data, status=status.HTTP_201_CREATED)

    def _reload(self, conversation_id):
        """Recharge avec les prefetch du queryset (last_msg, participants)."""
        return self.get_queryset().get(id=conversation_id)

    # ---- Messages ----------------------------------------------------------

    @action(detail=True, methods=['get', 'post'])
    def messages(self, request, pk=None):
        conversation = self.get_object()

        if request.method == 'POST':
            serializer = SendMessageSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data

            attachment = data.get('attachment')
            message = Message.objects.create(
                conversation=conversation,
                sender=request.user,
                content=data.get('content', ''),
                attachment=attachment,
                attachment_type=_attachment_type(attachment),
                duration_seconds=data.get('duration_seconds'),
            )
            now = timezone.now()
            Conversation.objects.filter(id=conversation.id).update(last_message_at=now)
            # L'expéditeur a évidemment « lu » la conversation jusqu'ici.
            conversation.participant_links.filter(user=request.user).update(last_read_at=now)

            data = MessageSerializer(message, context={'request': request}).data
            services.notify_new_message(message, data)
            return Response(data, status=status.HTTP_201_CREATED)

        # GET : pagination en arrière via ?before=<message_id>.
        qs = conversation.messages.select_related('sender')
        before = request.query_params.get('before')
        if before and str(before).isdigit():
            qs = qs.filter(id__lt=int(before))
        batch = list(qs.order_by('-id')[:MESSAGE_PAGE_SIZE + 1])
        has_more = len(batch) > MESSAGE_PAGE_SIZE
        batch = list(reversed(batch[:MESSAGE_PAGE_SIZE]))
        return Response({
            'results': MessageSerializer(batch, many=True, context={'request': request}).data,
            'has_more': has_more,
        })

    @action(detail=True, methods=['patch', 'delete'],
            url_path=r'messages/(?P<message_id>[0-9]+)')
    def message_detail(self, request, pk=None, message_id=None):
        """Modifie (texte uniquement) ou supprime un de SES messages."""
        conversation = self.get_object()
        message = conversation.messages.filter(id=message_id).first()
        if message is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if message.sender_id != request.user.id:
            return Response(
                {'detail': 'Seul l’auteur du message peut le modifier ou le supprimer.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if message.is_deleted:
            return Response({'detail': 'Message déjà supprimé.'}, status=status.HTTP_400_BAD_REQUEST)

        if request.method == 'DELETE':
            # Suppression douce : la bulle reste, le contenu disparaît pour tous.
            if message.attachment:
                message.attachment.delete(save=False)
            message.is_deleted = True
            message.content = ''
            message.attachment = None
            message.attachment_type = ''
            message.duration_seconds = None
            message.save()
            services.notify_message_deleted(conversation, message.id)
            return Response({'status': 'deleted', 'id': message.id})

        # PATCH : édition du texte uniquement.
        if message.attachment_type:
            return Response(
                {'detail': 'Une pièce jointe ne peut pas être modifiée.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = EditMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        message.content = serializer.validated_data['content']
        message.edited_at = timezone.now()
        message.save(update_fields=['content', 'edited_at'])
        data = MessageSerializer(message, context={'request': request}).data
        services.notify_message_updated(conversation, data)
        return Response(data)

    @action(detail=False, methods=['get'])
    def search(self, request):
        """Recherche plein texte dans mes conversations (30 plus récents)."""
        q = (request.query_params.get('q') or '').strip()
        if len(q) < 2:
            return Response({'results': []})
        company_id = get_request_company_id(request)
        if not company_id:
            return Response({'results': []})
        messages = (
            Message.objects
            .filter(
                conversation__company_id=company_id,
                conversation__participant_links__user=request.user,
                is_deleted=False,
                content__icontains=q,
            )
            .select_related('sender')
            .order_by('-created_at')[:30]
        )
        return Response({
            'results': MessageSerializer(messages, many=True, context={'request': request}).data,
        })

    @action(detail=True, methods=['get'])
    def calls(self, request, pk=None):
        """Historique des appels de la conversation (50 plus récents)."""
        conversation = self.get_object()
        logs = conversation.calls.select_related('caller', 'callee')[:50]
        return Response(CallLogSerializer(logs, many=True).data)

    @action(detail=False, methods=['get'], url_path='call-history')
    def call_history(self, request):
        """Historique global de MES appels dans la société (50 plus récents)."""
        from django.db.models import Q
        from .models import CallLog

        company_id = get_request_company_id(request)
        if not company_id:
            return Response([])
        logs = (
            CallLog.objects
            .filter(conversation__company_id=company_id)
            .filter(Q(caller=request.user) | Q(callee=request.user))
            .select_related('caller', 'callee')[:50]
        )
        return Response(CallLogSerializer(logs, many=True).data)

    @action(detail=False, methods=['get'], url_path='ice-servers')
    def ice_servers(self, request):
        """Configuration ICE (STUN/TURN éphémère) pour les appels WebRTC."""
        from .turn import ice_servers
        return Response({'iceServers': ice_servers()})

    @action(detail=False, methods=['get'])
    def online(self, request):
        """Identifiants des utilisateurs de la société actuellement connectés au chat."""
        from .presence import online_user_ids
        company_id = get_request_company_id(request)
        if not company_id:
            return Response({'online': []})
        member_ids = list(
            User.objects.filter(
                usercompanyrole__company_id=company_id,
                usercompanyrole__is_active=True,
            ).values_list('id', flat=True)
        )
        return Response({'online': online_user_ids(company_id, member_ids)})

    @action(detail=True, methods=['post'])
    def read(self, request, pk=None):
        """Marque toute la conversation comme lue pour l'utilisateur courant."""
        conversation = self.get_object()
        now = timezone.now()
        conversation.participant_links.filter(user=request.user).update(last_read_at=now)
        services.notify_read(conversation, request.user.id, now)
        return Response({'status': 'ok', 'read_at': now.isoformat()})

    # ---- Gestion des groupes -------------------------------------------------

    @action(detail=True, methods=['post'])
    def rename(self, request, pk=None):
        """Renomme une conversation de groupe (tout participant peut le faire)."""
        conversation = self.get_object()
        if not conversation.is_group:
            return Response(
                {'detail': 'Une conversation directe ne peut pas être renommée.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = RenameConversationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        conversation.name = serializer.validated_data['name']
        conversation.save(update_fields=['name'])
        services.notify_conversation_updated(conversation)
        return Response(self.get_serializer(self._reload(conversation.id)).data)

    @action(detail=True, methods=['post'])
    def participants(self, request, pk=None):
        """
        Ajoute/retire des membres d'un groupe.

        Tout participant peut ajouter. Retirer quelqu'un d'autre est réservé au
        créateur du groupe ; chacun peut se retirer soi-même (= quitter), et le
        créateur ne peut pas être retiré par un tiers.
        """
        conversation = self.get_object()
        if not conversation.is_group:
            return Response(
                {'detail': "Les membres d'une conversation directe sont fixes."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        company_id = get_request_company_id(request, raise_exception=True)
        serializer = UpdateParticipantsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        add_ids = set(serializer.validated_data['add_ids'])
        remove_ids = set(serializer.validated_data['remove_ids'])

        if add_ids:
            valid_ids = set(
                User.objects.filter(
                    id__in=add_ids,
                    usercompanyrole__company_id=company_id,
                    usercompanyrole__is_active=True,
                ).values_list('id', flat=True)
            )
            if valid_ids != add_ids:
                return Response(
                    {'detail': "Certains participants n'appartiennent pas à cette société."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            existing = set(conversation.participant_links.values_list('user_id', flat=True))
            ConversationParticipant.objects.bulk_create([
                ConversationParticipant(conversation=conversation, user_id=uid)
                for uid in add_ids - existing
            ])

        removed = []
        if remove_ids:
            is_creator = conversation.created_by_id == request.user.id
            for uid in remove_ids:
                if uid == request.user.id:
                    pass  # quitter le groupe : toujours permis
                elif not is_creator:
                    return Response(
                        {'detail': 'Seul le créateur du groupe peut retirer un membre.'},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                elif uid == conversation.created_by_id:
                    return Response(
                        {'detail': 'Le créateur du groupe ne peut pas être retiré.'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            removed = list(
                conversation.participant_links.filter(user_id__in=remove_ids)
                .values_list('user_id', flat=True)
            )
            conversation.participant_links.filter(user_id__in=remove_ids).delete()

        # Les retirés sont prévenus aussi (leur liste doit se rafraîchir).
        services.notify_conversation_updated(conversation, extra_user_ids=removed)

        if request.user.id in remove_ids:
            return Response({'status': 'left'})
        return Response(self.get_serializer(self._reload(conversation.id)).data)

    @action(detail=False, methods=['get'], url_path='unread-count')
    def unread_count(self, request):
        """Total de messages non lus (badge du menu)."""
        company_id = get_request_company_id(request)
        if not company_id:
            return Response({'unread_count': 0})
        total = (
            ConversationParticipant.objects
            .filter(user=request.user, conversation__company_id=company_id)
            .annotate(unread=Count(
                'conversation__messages',
                filter=(
                    Q(conversation__messages__created_at__gt=Coalesce(F('last_read_at'), _EPOCH))
                    & ~Q(conversation__messages__sender=request.user)
                ),
            ))
            .aggregate(total=Coalesce(Sum('unread'), 0))['total']
        )
        return Response({'unread_count': total})

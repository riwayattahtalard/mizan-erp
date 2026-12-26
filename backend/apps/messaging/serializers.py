# backend/apps/messaging/serializers.py
from rest_framework import serializers

from apps.users.models import User
from .models import CallLog, Conversation, Message


class ChatUserSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'full_name', 'avatar']

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.username


class MessageSerializer(serializers.ModelSerializer):
    sender = ChatUserSerializer(read_only=True)
    attachment_url = serializers.SerializerMethodField()
    attachment_name = serializers.SerializerMethodField()
    attachment_size = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = [
            'id', 'conversation', 'sender', 'content', 'attachment_url',
            'attachment_type', 'attachment_name', 'attachment_size',
            'duration_seconds', 'is_deleted', 'edited_at', 'created_at',
        ]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Un message supprimé ne doit plus rien exposer de son contenu.
        if instance.is_deleted:
            data.update({
                'content': '', 'attachment_url': None, 'attachment_type': '',
                'attachment_name': None, 'attachment_size': None, 'duration_seconds': None,
            })
        return data

    def get_attachment_url(self, obj):
        """Chemin servi par la vue média authentifiée (JWT requis pour le lire)."""
        if not obj.attachment:
            return None
        return f'/api/v1/media/{obj.attachment.name}'

    def get_attachment_name(self, obj):
        if not obj.attachment:
            return None
        return obj.attachment.name.rsplit('/', 1)[-1]

    def get_attachment_size(self, obj):
        if not obj.attachment:
            return None
        try:
            return obj.attachment.size
        except OSError:
            return None


class ConversationSerializer(serializers.ModelSerializer):
    participants = ChatUserSerializer(many=True, read_only=True)
    last_message = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()
    display_name = serializers.SerializerMethodField()
    reads = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = [
            'id', 'is_group', 'name', 'display_name', 'participants', 'created_by',
            'last_message', 'unread_count', 'reads', 'last_message_at', 'created_at',
        ]
        read_only_fields = fields

    def get_reads(self, obj):
        """Repère de lecture par participant (accusés « Vu »)."""
        return {
            str(link.user_id): link.last_read_at.isoformat() if link.last_read_at else None
            for link in obj.participant_links.all()
        }

    def _request_user(self):
        request = self.context.get('request')
        return getattr(request, 'user', None)

    def get_display_name(self, obj):
        """Nom du groupe, ou nom de l'interlocuteur pour une conversation directe."""
        if obj.name:
            return obj.name
        me = self._request_user()
        others = [p for p in obj.participants.all() if me is None or p.id != me.id]
        if not others:
            return 'Conversation'
        return ', '.join((p.get_full_name() or p.username) for p in others)

    def get_last_message(self, obj):
        # ``last_msg`` est préchargé par la vue (Prefetch) pour éviter le N+1.
        messages = getattr(obj, 'last_msg', None)
        msg = messages[0] if messages else None
        if msg is None:
            return None
        return {
            'id': msg.id,
            'content': message_preview(msg),
            'sender_id': msg.sender_id,
            'created_at': msg.created_at.isoformat(),
        }

    def get_unread_count(self, obj):
        me = self._request_user()
        if me is None:
            return 0
        link = next((l for l in obj.participant_links.all() if l.user_id == me.id), None)
        if link is None:
            return 0
        qs = obj.messages.exclude(sender_id=me.id)
        if link.last_read_at:
            qs = qs.filter(created_at__gt=link.last_read_at)
        return qs.count()


class CallLogSerializer(serializers.ModelSerializer):
    caller = ChatUserSerializer(read_only=True)
    callee = ChatUserSerializer(read_only=True)

    class Meta:
        model = CallLog
        fields = [
            'id', 'conversation', 'caller', 'callee', 'status',
            'started_at', 'answered_at', 'ended_at', 'duration_seconds',
        ]
        read_only_fields = fields


class ConversationCreateSerializer(serializers.Serializer):
    participant_ids = serializers.ListField(
        child=serializers.IntegerField(), allow_empty=False, max_length=100,
    )
    name = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    is_group = serializers.BooleanField(required=False, default=False)


class SendMessageSerializer(serializers.Serializer):
    content = serializers.CharField(
        max_length=5000, trim_whitespace=True, required=False, allow_blank=True, default='',
    )
    attachment = serializers.FileField(required=False, allow_null=True)
    duration_seconds = serializers.IntegerField(required=False, min_value=0, max_value=3600)

    MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024

    def validate(self, attrs):
        if not attrs.get('content') and not attrs.get('attachment'):
            raise serializers.ValidationError('Message vide : texte ou pièce jointe requis.')
        attachment = attrs.get('attachment')
        if attachment and attachment.size > self.MAX_ATTACHMENT_BYTES:
            raise serializers.ValidationError('Pièce jointe trop volumineuse (15 Mo max).')
        return attrs


class RenameConversationSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150, trim_whitespace=True)


class EditMessageSerializer(serializers.Serializer):
    content = serializers.CharField(max_length=5000, trim_whitespace=True)


class UpdateParticipantsSerializer(serializers.Serializer):
    add_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list, max_length=100,
    )
    remove_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list, max_length=100,
    )


def message_preview(msg):
    """Aperçu court d'un message pour les listes de conversations et les push."""
    if msg.is_deleted:
        return 'Message supprimé'
    if msg.content:
        return msg.content[:200]
    if msg.attachment_type == Message.AttachmentType.AUDIO:
        return '🎤 Message vocal'
    if msg.attachment_type == Message.AttachmentType.IMAGE:
        return '🖼 Image'
    return '📎 Pièce jointe'

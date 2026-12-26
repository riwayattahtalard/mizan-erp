from rest_framework import serializers

from apps.comments.models import Comment


class CommentSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author_label', read_only=True)
    is_from_client = serializers.BooleanField(read_only=True)
    mention_names = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    body = serializers.CharField(trim_whitespace=True)

    class Meta:
        model = Comment
        fields = [
            'id', 'body', 'author', 'author_name', 'is_from_client',
            'is_internal', 'mentions', 'mention_names',
            'created_at', 'edited_at', 'deleted_at', 'can_edit',
        ]
        read_only_fields = [
            'author', 'author_name', 'created_at', 'edited_at', 'deleted_at']

    def get_mention_names(self, obj):
        return [u.get_full_name() or u.username for u in obj.mentions.all()]

    def get_can_edit(self, obj):
        from apps.comments.access import can_moderate

        request = self.context.get('request')
        if request is None or obj.is_deleted:
            return False
        return can_moderate(request, obj)

    def validate_body(self, value):
        if not value.strip():
            raise serializers.ValidationError("Un message vide ne dit rien.")
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.is_deleted:
            # Le message disparaît, sa place reste : sans elle, les réponses qui
            # y font référence deviennent incompréhensibles.
            data['body'] = ''
            data['mention_names'] = []
        return data

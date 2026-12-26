from rest_framework import serializers

from apps.core.tenant import get_request_company_id
from apps.customfields import registry, values
from apps.customfields.models import CustomFieldDefinition


class CustomDataSerializerMixin:
    """Valide ``custom_data`` sur n'importe quel serializer de fiche.

    À poser sur le serializer d'un modèle déclaré dans le registre. La fiche
    cible est déduite du modèle : la redemander en attribut de classe ouvrirait
    la porte à un serializer qui valide ses valeurs contre les définitions
    d'une autre fiche, ce qui ne se verrait qu'au moment où un champ disparaît.
    """

    def validate_custom_data(self, value):
        target = registry.for_model(self.Meta.model)
        if target is None:
            raise serializers.ValidationError(
                "Cette fiche n'accepte pas de champs personnalisés.")

        request = self.context.get('request')
        company_id = get_request_company_id(request) if request else None
        if not company_id:
            # Sans société résolue, on ne peut pas savoir quelles définitions
            # s'appliquent : mieux vaut refuser que d'écrire du JSON libre.
            raise serializers.ValidationError("Société non déterminée.")

        return values.clean(company_id, target.key, value)


class CustomFieldDefinitionSerializer(serializers.ModelSerializer):
    target_label = serializers.SerializerMethodField()
    field_type_display = serializers.CharField(
        source='get_field_type_display', read_only=True)

    class Meta:
        model = CustomFieldDefinition
        fields = [
            'id', 'target', 'target_label', 'key', 'label', 'field_type',
            'field_type_display', 'choices', 'help_text', 'is_required',
            'is_active', 'show_in_list', 'position', 'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def get_target_label(self, obj):
        target = registry.get(obj.target)
        return target.label if target else obj.target

    def validate_target(self, value):
        if registry.get(value) is None:
            connues = ', '.join(t.key for t in registry.all_targets()) or 'aucune'
            raise serializers.ValidationError(
                f'Fiche inconnue. Fiches extensibles : {connues}.')
        return value

    def validate_key(self, value):
        # La clé est l'identifiant des valeurs déjà écrites : la changer les
        # rendrait toutes orphelines, sans erreur visible.
        if self.instance and self.instance.key != value:
            raise serializers.ValidationError(
                "La clé d'un champ existant ne peut pas être modifiée. "
                "Créez un nouveau champ et désactivez celui-ci.")
        return value

    def validate(self, attrs):
        fusion = {
            'field_type': attrs.get(
                'field_type', getattr(self.instance, 'field_type', 'text')),
            'choices': attrs.get('choices', getattr(self.instance, 'choices', [])),
            'is_required': attrs.get(
                'is_required', getattr(self.instance, 'is_required', False)),
            'is_active': attrs.get(
                'is_active', getattr(self.instance, 'is_active', True)),
        }
        CustomFieldDefinition(**fusion).clean()
        return attrs

from rest_framework import serializers

from apps.automations import registry
from apps.automations.models import AutomationAction, AutomationRule, AutomationRun


class AutomationActionSerializer(serializers.ModelSerializer):
    action_type_display = serializers.CharField(
        source='get_action_type_display', read_only=True)
    recipient_user_name = serializers.CharField(
        source='recipient_user.get_full_name', read_only=True, default='')

    class Meta:
        model = AutomationAction
        fields = [
            'id', 'order', 'action_type', 'action_type_display',
            'recipient_type', 'recipient_role', 'recipient_user',
            'recipient_user_name', 'message', 'field_name', 'field_value',
        ]


class AutomationRuleSerializer(serializers.ModelSerializer):
    """Règle et ses actions en une seule ressource.

    Une règle sans action ne fait rien tout en paraissant active : les exposer
    séparément laisserait exister exactement cet état trompeur.
    """

    actions = AutomationActionSerializer(many=True)
    target_label = serializers.SerializerMethodField()
    trigger_display = serializers.CharField(source='get_trigger_display', read_only=True)
    last_run = serializers.SerializerMethodField()
    run_count = serializers.SerializerMethodField()

    class Meta:
        model = AutomationRule
        fields = [
            'id', 'name', 'target', 'target_label', 'trigger', 'trigger_display',
            'watched_field', 'date_field', 'date_offset_days', 'conditions',
            'is_active', 'run_once', 'actions', 'last_run', 'run_count',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def get_target_label(self, obj):
        target = registry.get(obj.target)
        return target.label if target else obj.target

    def get_last_run(self, obj):
        dernier = obj.runs.first()
        return None if dernier is None else {
            'ran_at': dernier.ran_at,
            'status': dernier.status,
            'object_label': dernier.object_label,
            'detail': dernier.detail,
        }

    def get_run_count(self, obj):
        return obj.runs.count()

    # ---- Validation ------------------------------------------------------

    def validate_target(self, value):
        if registry.get(value) is None:
            connus = ', '.join(t.key for t in registry.all_targets()) or 'aucun'
            raise serializers.ValidationError(
                f'Objet inconnu. Objets automatisables : {connus}.')
        return value

    def validate_actions(self, value):
        if not value:
            raise serializers.ValidationError(
                "Une règle sans action ne produit aucun effet.")
        for action in value:
            AutomationAction(**action).clean()
        return value

    def _target_de(self, attrs):
        cle = attrs.get('target') or getattr(self.instance, 'target', None)
        return registry.get(cle)

    def validate(self, attrs):
        target = self._target_de(attrs)
        if target is None:
            return attrs

        fusion = {
            'trigger': attrs.get('trigger', getattr(self.instance, 'trigger', 'created')),
            'watched_field': attrs.get(
                'watched_field', getattr(self.instance, 'watched_field', '')),
            'date_field': attrs.get('date_field', getattr(self.instance, 'date_field', '')),
            'conditions': attrs.get('conditions', getattr(self.instance, 'conditions', [])),
        }
        AutomationRule(**fusion).clean()

        noms = {f.name for f in target.fields}
        erreurs = {}

        for cle in ('watched_field', 'date_field'):
            valeur = fusion[cle]
            if valeur and valeur not in noms:
                erreurs[cle] = f'« {valeur} » n\'est pas un champ de {target.label}.'

        if fusion['date_field']:
            champ = target.field(fusion['date_field'])
            if champ and champ.kind != registry.DATE:
                erreurs['date_field'] = f'« {champ.label} » n\'est pas une date.'

        for index, condition in enumerate(fusion['conditions'] or []):
            nom = (condition or {}).get('field')
            if nom not in noms:
                erreurs[f'conditions[{index}]'] = (
                    f'« {nom} » n\'est pas un champ de {target.label}.')

        # Le contrôle décisif : une action ne peut écrire que dans un champ
        # explicitement déclaré modifiable. Sans lui, une règle pourrait
        # réécrire le montant d'une facture validée.
        for index, action in enumerate(attrs.get('actions', [])):
            if action.get('action_type') != 'set_field':
                continue
            champ = target.field(action.get('field_name'))
            if champ is None:
                erreurs[f'actions[{index}]'] = (
                    f'« {action.get("field_name")} » n\'est pas un champ de {target.label}.')
            elif not champ.writable:
                erreurs[f'actions[{index}]'] = (
                    f'« {champ.label} » ne peut pas être modifié par une règle.')

        if erreurs:
            raise serializers.ValidationError(erreurs)
        return attrs

    # ---- Écriture --------------------------------------------------------

    def create(self, validated_data):
        actions = validated_data.pop('actions')
        rule = AutomationRule.objects.create(**validated_data)
        AutomationAction.objects.bulk_create(
            [AutomationAction(rule=rule, **a) for a in actions])
        return rule

    def update(self, instance, validated_data):
        actions = validated_data.pop('actions', None)
        for champ, valeur in validated_data.items():
            setattr(instance, champ, valeur)
        instance.save()
        if actions is not None:
            instance.actions.all().delete()
            AutomationAction.objects.bulk_create(
                [AutomationAction(rule=instance, **a) for a in actions])
        return instance


class AutomationRunSerializer(serializers.ModelSerializer):
    rule_name = serializers.CharField(source='rule.name', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = AutomationRun
        fields = [
            'id', 'rule', 'rule_name', 'object_id', 'object_label',
            'status', 'status_display', 'detail', 'ran_at',
        ]
        read_only_fields = fields

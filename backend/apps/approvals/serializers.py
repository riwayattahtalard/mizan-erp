from rest_framework import serializers

from apps.approvals import registry
from apps.approvals.models import (
    ApprovalDecision, ApprovalPolicy, ApprovalRequest, ApprovalStep,
)


class ApprovalStepSerializer(serializers.ModelSerializer):
    approver_user_name = serializers.CharField(
        source='approver_user.get_full_name', read_only=True, default='')
    approver_type_display = serializers.CharField(
        source='get_approver_type_display', read_only=True)

    class Meta:
        model = ApprovalStep
        fields = [
            'id', 'order', 'name', 'approver_type', 'approver_type_display',
            'approver_role', 'approver_user', 'approver_user_name',
            'manager_level', 'fallback_role', 'allow_self_approval',
        ]

    def validate(self, attrs):
        # Le modèle porte déjà la règle ; on la rejoue ici pour que l'API
        # réponde 400 avec le champ fautif plutôt que 500 sur l'IntegrityError.
        instance = ApprovalStep(**{**self._current(), **attrs})
        instance.clean()
        return attrs

    def _current(self):
        if self.instance is None:
            return {}
        return {
            'approver_type': self.instance.approver_type,
            'approver_role': self.instance.approver_role,
            'approver_user_id': self.instance.approver_user_id,
            'manager_level': self.instance.manager_level,
        }


class ApprovalPolicySerializer(serializers.ModelSerializer):
    """Politique et ses étapes en une seule ressource.

    Les étapes n'ont aucun sens hors de leur politique : les exposer séparément
    obligerait l'interface à orchestrer trois appels pour créer un circuit, et
    laisserait exister des politiques sans étape — qui ne déclenchent rien tout
    en paraissant actives.
    """

    steps = ApprovalStepSerializer(many=True)
    document_type_label = serializers.SerializerMethodField()

    class Meta:
        model = ApprovalPolicy
        fields = [
            'id', 'document_type', 'document_type_label', 'name', 'is_active',
            'min_amount', 'max_amount', 'conditions', 'priority', 'steps',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def get_document_type_label(self, obj):
        doc = registry.get(obj.document_type)
        return doc.label if doc else obj.document_type

    def validate_document_type(self, value):
        if registry.get(value) is None:
            connus = ', '.join(d.key for d in registry.all_types()) or 'aucun'
            raise serializers.ValidationError(
                f"Type de document inconnu. Types déclarés : {connus}.")
        return value

    def validate_steps(self, value):
        if not value:
            raise serializers.ValidationError(
                "Une politique sans étape ne déclenche aucune validation.")
        rangs = [s.get('order', 0) for s in value]
        if len(set(rangs)) != len(rangs):
            raise serializers.ValidationError("Deux étapes portent le même rang.")
        return value

    def validate(self, attrs):
        instance = ApprovalPolicy(
            min_amount=attrs.get(
                'min_amount', getattr(self.instance, 'min_amount', None)),
            max_amount=attrs.get(
                'max_amount', getattr(self.instance, 'max_amount', None)),
        )
        instance.clean()
        return attrs

    def create(self, validated_data):
        steps = validated_data.pop('steps')
        policy = ApprovalPolicy.objects.create(**validated_data)
        ApprovalStep.objects.bulk_create(
            [ApprovalStep(policy=policy, **s) for s in steps])
        return policy

    def update(self, instance, validated_data):
        steps = validated_data.pop('steps', None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()

        if steps is not None:
            # Remplacement complet : conserver les étapes par identifiant
            # laisserait des rangs orphelins dès qu'on en retire une au milieu.
            # Les décisions déjà prises gardent leur rang (``step_order``).
            instance.steps.all().delete()
            ApprovalStep.objects.bulk_create(
                [ApprovalStep(policy=instance, **s) for s in steps])
        return instance


class ApprovalDecisionSerializer(serializers.ModelSerializer):
    approver_name = serializers.CharField(
        source='approver.get_full_name', read_only=True, default='')
    decision_display = serializers.CharField(source='get_decision_display', read_only=True)

    class Meta:
        model = ApprovalDecision
        fields = [
            'id', 'step_order', 'approver', 'approver_name',
            'decision', 'decision_display', 'comment', 'decided_at',
        ]


class ApprovalRequestSerializer(serializers.ModelSerializer):
    decisions = ApprovalDecisionSerializer(many=True, read_only=True)
    state_display = serializers.CharField(source='get_state_display', read_only=True)
    document_type_label = serializers.SerializerMethodField()
    requested_by_name = serializers.CharField(
        source='requested_by.get_full_name', read_only=True, default='')
    current_step_name = serializers.SerializerMethodField()
    steps_total = serializers.SerializerMethodField()
    can_decide = serializers.SerializerMethodField()
    is_stalled = serializers.SerializerMethodField()

    class Meta:
        model = ApprovalRequest
        fields = [
            'id', 'document_type', 'document_type_label', 'label', 'amount',
            'state', 'state_display', 'current_order', 'current_step_name',
            'steps_total', 'policy', 'object_id', 'requested_by',
            'requested_by_name', 'created_at', 'decided_at', 'decisions',
            'can_decide', 'is_stalled',
        ]
        read_only_fields = fields

    def get_document_type_label(self, obj):
        doc = registry.get(obj.document_type)
        return doc.label if doc else obj.document_type

    def get_current_step_name(self, obj):
        step = obj.current_step
        return (step.name or f'Étape {step.order}') if step else ''

    def get_steps_total(self, obj):
        return obj.policy.steps.count() if obj.policy_id else 0

    def get_can_decide(self, obj):
        from apps.approvals import engine

        request = self.context.get('request')
        return bool(request and engine.can_decide(obj, request.user))

    def get_is_stalled(self, obj):
        from apps.approvals import engine

        return engine.is_stalled(obj)

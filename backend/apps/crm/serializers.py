from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin

from apps.customfields.serializers import CustomDataSerializerMixin

from .models import (
    Activity, EmailTemplate, LeadForm, Opportunity, OpportunityTask,
    PipelineStage, SalesTarget, Sequence, SequenceEnrollment, SequenceStep,
)


class OpportunitySerializer(CustomDataSerializerMixin, serializers.ModelSerializer):
    contact_name = serializers.CharField(source='contact.name', read_only=True)
    assigned_to_name = serializers.SerializerMethodField()
    sales_order_number = serializers.CharField(source='sales_order.order_number', read_only=True)
    sales_order_status = serializers.CharField(source='sales_order.status', read_only=True)
    weighted_amount = serializers.SerializerMethodField()
    open_tasks = serializers.SerializerMethodField()
    score = serializers.SerializerMethodField()

    class Meta:
        model = Opportunity
        fields = [
            'id', 'contact', 'contact_name', 'title', 'stage', 'amount', 'probability',
            'expected_close', 'notes', 'sales_order', 'sales_order_number', 'sales_order_status',
            'assigned_to', 'assigned_to_name', 'position', 'lost_reason', 'closed_at',
            'weighted_amount', 'open_tasks', 'custom_data', 'score', 'created_at', 'updated_at',
        ]
        read_only_fields = ['closed_at', 'created_at', 'updated_at']

    def get_assigned_to_name(self, obj):
        u = obj.assigned_to
        return (u.get_full_name() or u.username) if u else None

    def get_weighted_amount(self, obj):
        return float(obj.weighted_amount)

    def get_open_tasks(self, obj):
        # Annoté par le viewset (prefetch) pour éviter le N+1.
        return getattr(obj, 'open_tasks_count', None) or 0

    def get_score(self, obj):
        """Score de chaleur 0-100 (règles simples) : probabilité (60 pts) +
        activité récente (25 pts) + échéance proche non dépassée (15 pts)."""
        from datetime import date, timedelta
        from django.utils import timezone
        if obj.stage in ('won', 'lost'):
            return None
        score = round(obj.probability * 0.6)
        last = getattr(obj, 'last_activity_at', None)
        if last:
            days = (timezone.now() - last).days
            score += 25 if days <= 7 else (12 if days <= 30 else 0)
        if obj.expected_close:
            today = date.today()
            if today <= obj.expected_close <= today + timedelta(days=30):
                score += 15
        return min(100, score)

    def validate_probability(self, value):
        if not 0 <= value <= 100:
            raise serializers.ValidationError('La probabilité doit être entre 0 et 100.')
        return value

    def validate_stage(self, value):
        # won/lost sont structurels ; le reste doit exister dans la config de la
        # société (ou être l'étape actuelle : opportunité sur une étape désactivée).
        from apps.core.tenant import get_request_company_id
        from .models import STAGE_DEFAULT_PROBABILITY, PipelineStage
        if value in ('won', 'lost'):
            return value
        if self.instance and self.instance.stage == value:
            return value
        request = self.context.get('request')
        company_id = get_request_company_id(request) if request else None
        if company_id and PipelineStage.objects.filter(company_id=company_id, key=value).exists():
            return value
        if value in STAGE_DEFAULT_PROBABILITY:
            return value  # étapes par défaut, même avant le premier seed
        raise serializers.ValidationError(f'Étape inconnue : « {value} ».')


class OpportunityTaskSerializer(serializers.ModelSerializer):
    contact_name = serializers.SerializerMethodField()
    opportunity_title = serializers.CharField(source='opportunity.title', read_only=True)
    assigned_to_name = serializers.SerializerMethodField()

    class Meta:
        model = OpportunityTask
        fields = [
            'id', 'opportunity', 'opportunity_title', 'contact', 'contact_name',
            'title', 'due_date', 'done', 'done_at', 'assigned_to', 'assigned_to_name',
            'created_at',
        ]
        read_only_fields = ['done_at', 'created_at']

    def get_contact_name(self, obj):
        # Contact direct, sinon celui de l'opportunité rattachée.
        c = obj.contact or (obj.opportunity.contact if obj.opportunity_id else None)
        return c.name if c else None

    def get_assigned_to_name(self, obj):
        u = obj.assigned_to
        return (u.get_full_name() or u.username) if u else None


class ActivitySerializer(serializers.ModelSerializer):
    contact_name = serializers.SerializerMethodField()
    opportunity_title = serializers.CharField(source='opportunity.title', read_only=True)
    created_by_name = serializers.SerializerMethodField()
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = Activity
        fields = [
            'id', 'contact', 'contact_name', 'opportunity', 'opportunity_title',
            'kind', 'kind_display', 'summary', 'details', 'happened_at', 'opened_at',
            'created_by', 'created_by_name', 'created_at',
        ]
        read_only_fields = ['created_by', 'created_at']

    def get_contact_name(self, obj):
        c = obj.contact or (obj.opportunity.contact if obj.opportunity_id else None)
        return c.name if c else None

    def get_created_by_name(self, obj):
        u = obj.created_by
        return (u.get_full_name() or u.username) if u else None

    def validate(self, attrs):
        if not attrs.get('contact') and not attrs.get('opportunity') and not self.instance:
            raise serializers.ValidationError('Rattachez l\'activité à un contact ou à une opportunité.')
        return attrs


class SalesTargetSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('amount',)
    user_name = serializers.SerializerMethodField()

    class Meta:
        model = SalesTarget
        fields = ['id', 'user', 'user_name', 'year', 'month', 'amount']

    def get_user_name(self, obj):
        return obj.user.get_full_name() or obj.user.username


class PipelineStageSerializer(serializers.ModelSerializer):
    class Meta:
        model = PipelineStage
        fields = ['id', 'key', 'label', 'position', 'default_probability', 'is_active']

    def validate_key(self, value):
        from .models import RESERVED_STAGE_KEYS
        if value in RESERVED_STAGE_KEYS:
            raise serializers.ValidationError('« won » et « lost » sont des étapes réservées.')
        return value

    def validate_default_probability(self, value):
        if not 0 <= value <= 100:
            raise serializers.ValidationError('La probabilité doit être entre 0 et 100.')
        return value


class EmailTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailTemplate
        fields = ['id', 'name', 'subject', 'body']


class LeadFormSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeadForm
        fields = ['id', 'name', 'title', 'token', 'is_active', 'leads_count', 'created_at']
        read_only_fields = ['token', 'leads_count', 'created_at']


class SequenceStepSerializer(serializers.ModelSerializer):
    email_template_name = serializers.CharField(source='email_template.name', read_only=True)

    class Meta:
        model = SequenceStep
        fields = ['id', 'day_offset', 'kind', 'email_template', 'email_template_name', 'task_title']

    def validate(self, attrs):
        kind = attrs.get('kind', getattr(self.instance, 'kind', 'email'))
        if kind == 'email' and not attrs.get('email_template'):
            raise serializers.ValidationError('Une étape email exige un modèle d\'email.')
        if kind == 'task' and not (attrs.get('task_title') or '').strip():
            raise serializers.ValidationError('Une étape rappel exige un intitulé de tâche.')
        return attrs


class SequenceSerializer(serializers.ModelSerializer):
    steps = SequenceStepSerializer(many=True)
    enrolled_count = serializers.SerializerMethodField()

    class Meta:
        model = Sequence
        fields = ['id', 'name', 'is_active', 'steps', 'enrolled_count']

    def get_enrolled_count(self, obj):
        return obj.enrollments.filter(is_done=False).count()

    def _write_steps(self, sequence, steps_data):
        sequence.steps.all().delete()
        for s in steps_data:
            SequenceStep.objects.create(sequence=sequence, **s)

    def create(self, validated_data):
        steps = validated_data.pop('steps', [])
        sequence = Sequence.objects.create(**validated_data)
        self._write_steps(sequence, steps)
        return sequence

    def update(self, instance, validated_data):
        steps = validated_data.pop('steps', None)
        instance = super().update(instance, validated_data)
        if steps is not None:
            self._write_steps(instance, steps)
        return instance


class SequenceEnrollmentSerializer(serializers.ModelSerializer):
    sequence_name = serializers.CharField(source='sequence.name', read_only=True)

    class Meta:
        model = SequenceEnrollment
        fields = ['id', 'sequence', 'sequence_name', 'opportunity', 'started_on',
                  'last_step_done', 'is_done', 'stopped_reason']
        read_only_fields = ['started_on', 'last_step_done', 'is_done', 'stopped_reason']

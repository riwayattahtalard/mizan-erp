from rest_framework import serializers

from apps.customfields.serializers import CustomDataSerializerMixin
from apps.recruitment.models import (
    JobApplication, JobPosting, OnboardingTask, OnboardingTemplate,
    OnboardingTemplateStep,
)


class JobPostingSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    application_count = serializers.SerializerMethodField()
    hired_count = serializers.IntegerField(read_only=True)
    public_path = serializers.SerializerMethodField()

    class Meta:
        model = JobPosting
        fields = [
            'id', 'title', 'department', 'contract_type', 'location',
            'description', 'positions', 'status', 'status_display',
            'is_public', 'public_path', 'opened_at', 'closed_at', 'manager',
            'application_count', 'hired_count', 'created_at',
        ]
        # Le jeton n'est jamais transmis en écriture : il identifie le lien
        # public, et le laisser choisir permettrait d'en deviner un autre.
        read_only_fields = ['opened_at', 'closed_at', 'created_at']

    def get_application_count(self, obj):
        return obj.applications.count()

    def get_public_path(self, obj):
        return f'/emploi/{obj.token}' if obj.is_public else ''


class JobApplicationSerializer(CustomDataSerializerMixin, serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    stage_display = serializers.CharField(source='get_stage_display', read_only=True)
    source_display = serializers.CharField(source='get_source_display', read_only=True)
    posting_title = serializers.CharField(
        source='posting.title', read_only=True, default='')
    days_open = serializers.IntegerField(read_only=True)
    is_open = serializers.BooleanField(read_only=True)

    class Meta:
        model = JobApplication
        fields = [
            'id', 'posting', 'posting_title', 'first_name', 'last_name',
            'full_name', 'email', 'phone', 'resume', 'source', 'source_display',
            'stage', 'stage_display', 'rating', 'interview_at', 'decided_at',
            'decision_note', 'employee', 'days_open', 'is_open',
            'custom_data', 'created_at',
        ]
        # L'embauche passe par l'action dédiée : elle crée une fiche employé,
        # ce qu'un PATCH ne doit pas pouvoir déclencher par mégarde.
        read_only_fields = ['employee', 'decided_at', 'created_at']

    def validate_rating(self, value):
        if value is not None and not (1 <= value <= 5):
            raise serializers.ValidationError("L'appréciation va de 1 à 5.")
        return value


class OnboardingTemplateStepSerializer(serializers.ModelSerializer):
    class Meta:
        model = OnboardingTemplateStep
        fields = ['id', 'order', 'label', 'owner_role', 'day_offset']


class OnboardingTemplateSerializer(serializers.ModelSerializer):
    steps = OnboardingTemplateStepSerializer(many=True)

    class Meta:
        model = OnboardingTemplate
        fields = ['id', 'name', 'job_title', 'is_default', 'steps', 'created_at']
        read_only_fields = ['created_at']

    def validate_steps(self, value):
        if not value:
            raise serializers.ValidationError(
                "Un parcours sans étape ne produit aucune tâche.")
        rangs = [s.get('order', 0) for s in value]
        if len(set(rangs)) != len(rangs):
            raise serializers.ValidationError("Deux étapes portent le même rang.")
        return value

    def create(self, validated_data):
        etapes = validated_data.pop('steps')
        parcours = OnboardingTemplate.objects.create(**validated_data)
        OnboardingTemplateStep.objects.bulk_create(
            [OnboardingTemplateStep(template=parcours, **e) for e in etapes])
        return parcours

    def update(self, instance, validated_data):
        etapes = validated_data.pop('steps', None)
        for champ, valeur in validated_data.items():
            setattr(instance, champ, valeur)
        instance.save()
        if etapes is not None:
            instance.steps.all().delete()
            OnboardingTemplateStep.objects.bulk_create(
                [OnboardingTemplateStep(template=instance, **e) for e in etapes])
        return instance


class OnboardingTaskSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)

    class Meta:
        model = OnboardingTask
        fields = ['id', 'employee', 'employee_name', 'label', 'due_date',
                  'owner_role', 'assigned_to', 'done', 'done_at', 'is_overdue']
        read_only_fields = ['employee', 'done_at']

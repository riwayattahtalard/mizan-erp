# backend/apps/projects/serializers.py
"""Sérialiseurs du module Projets."""
from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin

from .models import Expense, ExpenseCategory, LabourRate, Project, ProjectTask, TimeEntry


class ProjectTaskSerializer(serializers.ModelSerializer):
    assignee_name = serializers.CharField(source='assignee.get_full_name', read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)
    spent_hours = serializers.SerializerMethodField()

    class Meta:
        model = ProjectTask
        fields = [
            'id', 'project', 'name', 'description', 'kind', 'status',
            'assignee', 'assignee_name', 'due_date', 'estimated_hours',
            'is_billable', 'position', 'done_at', 'is_overdue', 'spent_hours',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['done_at', 'created_at', 'updated_at']

    def get_spent_hours(self, obj):
        minutes = sum(entry.minutes for entry in obj.time_entries.all())
        return round(minutes / 60, 2)

    def validate_project(self, project):
        """Une tâche ne peut pas atterrir dans le projet d'une autre société."""
        request = self.context.get('request')
        if request is not None:
            from apps.core.tenant import get_request_company_id
            company_id = get_request_company_id(request)
            if company_id and project.company_id != company_id:
                raise serializers.ValidationError("Projet inconnu.")
        return project


class ProjectSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('budget_amount', 'budget_hours', 'hourly_rate')
    date_ranges = (('start_date', 'end_date'),)
    client_name = serializers.CharField(source='client.name', read_only=True)
    site_name = serializers.CharField(source='site.designation', read_only=True)
    manager_name = serializers.CharField(source='manager.get_full_name', read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)
    task_counts = serializers.SerializerMethodField()

    class Meta:
        model = Project
        fields = [
            'id', 'code', 'name', 'description', 'client', 'client_name',
            'site', 'site_name', 'manager', 'manager_name',
            'billing_mode', 'status', 'start_date', 'end_date', 'closed_at',
            'budget_amount', 'budget_hours', 'alert_threshold_pct', 'hourly_rate',
            'color', 'tags', 'is_overdue', 'task_counts',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']
        extra_kwargs = {
            # Généré à la création, modifiable ensuite si le client a sa propre
            # nomenclature de chantiers.
            'code': {'required': False, 'allow_blank': True},
        }

    def get_task_counts(self, obj):
        counts = {'total': 0, 'done': 0, 'overdue': 0}
        for task in obj.tasks.all():
            counts['total'] += 1
            if task.status == 'done':
                counts['done'] += 1
            elif task.is_overdue:
                counts['overdue'] += 1
        return counts

    def validate(self, attrs):
        attrs = super().validate(attrs)
        instance = self.instance
        mode = attrs.get('billing_mode', getattr(instance, 'billing_mode', 'fixed'))
        client = attrs.get('client', getattr(instance, 'client', None))
        if mode == 'internal' and client:
            raise serializers.ValidationError(
                {'client': "Un projet interne n'a pas de client."})
        if mode != 'internal' and not client and not instance:
            raise serializers.ValidationError(
                {'client': "Un projet facturable doit avoir un client."})
        return attrs


class ProjectDetailSerializer(ProjectSerializer):
    """Fiche projet : ajoute les tâches et la rentabilité calculée."""
    tasks = ProjectTaskSerializer(many=True, read_only=True)
    financials = serializers.SerializerMethodField()

    class Meta(ProjectSerializer.Meta):
        fields = ProjectSerializer.Meta.fields + ['tasks', 'financials']

    def get_financials(self, obj):
        from .services import project_financials
        return project_financials(obj)


class TimeEntrySerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source='user.get_full_name', read_only=True)
    project_name = serializers.CharField(source='project.name', read_only=True)
    task_name = serializers.CharField(source='task.name', read_only=True)
    hours = serializers.FloatField(read_only=True)
    is_running = serializers.BooleanField(read_only=True)
    cost = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)
    billable_amount = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)

    class Meta:
        model = TimeEntry
        fields = [
            'id', 'project', 'project_name', 'task', 'task_name',
            'user', 'user_name', 'date', 'minutes', 'hours', 'note',
            'is_billable', 'source', 'started_at', 'stopped_at', 'is_running',
            'appointment', 'invoice', 'cost_rate', 'billing_rate',
            'cost', 'billable_amount', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            # Les taux sont figés par le serveur à la création : les laisser
            # ouverts permettrait de maquiller la marge d'un chantier.
            'cost_rate', 'billing_rate', 'source', 'appointment',
            'started_at', 'stopped_at', 'created_at', 'updated_at',
        ]

    def validate(self, attrs):
        instance = self.instance
        project = attrs.get('project', getattr(instance, 'project', None))
        task = attrs.get('task', getattr(instance, 'task', None))
        if task and project and task.project_id != project.id:
            raise serializers.ValidationError({'task': "La tâche n'appartient pas à ce projet."})
        if instance and instance.invoice_id:
            raise serializers.ValidationError(
                "Ce temps est déjà facturé : il ne peut plus être modifié.")
        minutes = attrs.get('minutes', getattr(instance, 'minutes', 0))
        if minutes is not None and minutes > 24 * 60:
            raise serializers.ValidationError(
                {'minutes': "Plus de 24 h sur une seule journée : vérifiez la saisie."})
        return attrs


class ExpenseCategorySerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('default_tax_rate', 'mileage_rate', 'monthly_cap')
    is_mileage = serializers.BooleanField(read_only=True)

    class Meta:
        model = ExpenseCategory
        fields = [
            'id', 'code', 'name', 'is_billable_default', 'requires_receipt',
            'default_tax_rate', 'mileage_rate', 'monthly_cap', 'accounting_account',
            'position', 'is_active', 'is_mileage',
        ]


class ExpenseSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source='user.get_full_name', read_only=True)
    category_name = serializers.CharField(source='category.name', read_only=True)
    project_name = serializers.CharField(source='project.name', read_only=True)
    reviewed_by_name = serializers.CharField(source='reviewed_by.get_full_name', read_only=True)
    is_editable = serializers.BooleanField(read_only=True)
    cost_amount = serializers.DecimalField(max_digits=12, decimal_places=3, read_only=True)
    ai_suggestion = serializers.SerializerMethodField()

    class Meta:
        model = Expense
        fields = [
            'id', 'user', 'user_name', 'project', 'project_name', 'task',
            'category', 'category_name', 'date', 'description', 'merchant',
            'amount_ht', 'tax_amount', 'amount_ttc', 'cost_amount', 'distance_km',
            'payment_method', 'receipt', 'status', 'submitted_at',
            'reviewed_by', 'reviewed_by_name', 'reviewed_at', 'review_note',
            'reimbursed_at', 'reimbursement_reference',
            'is_billable', 'rebilled_invoice', 'is_editable', 'ai_suggestion',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            # Tout ce qui relève du circuit de validation se pilote par les
            # actions dédiées, jamais par un PATCH : sinon l'auteur d'une note
            # se l'approuve lui-même en modifiant un champ.
            'status', 'submitted_at', 'reviewed_by', 'reviewed_at', 'review_note',
            'reimbursed_at', 'reimbursement_reference', 'rebilled_invoice',
            'created_at', 'updated_at',
        ]
        extra_kwargs = {
            # Non renseigné, c'est une note pour soi — le cas normal, et le
            # seul que l'agent terrain puisse saisir depuis le mobile.
            'user': {'required': False},
        }

    def get_ai_suggestion(self, obj):
        if not obj.ai_suggested_category_id:
            return None
        return {
            'category': obj.ai_suggested_category_id,
            'category_name': obj.ai_suggested_category.name,
            'confidence': obj.ai_confidence,
        }

    def validate(self, attrs):
        instance = self.instance
        if instance and not instance.is_editable:
            raise serializers.ValidationError(
                "Cette note est validée : elle ne peut plus être modifiée.")

        category = attrs.get('category', getattr(instance, 'category', None))
        distance = attrs.get('distance_km', getattr(instance, 'distance_km', 0)) or 0
        amount_ht = attrs.get('amount_ht', getattr(instance, 'amount_ht', 0)) or 0
        amount_ttc = attrs.get('amount_ttc', getattr(instance, 'amount_ttc', 0)) or 0

        if category and category.is_mileage:
            if not distance:
                raise serializers.ValidationError(
                    {'distance_km': "Distance requise pour une indemnité kilométrique."})
        elif not amount_ht and not amount_ttc:
            raise serializers.ValidationError(
                {'amount_ttc': "Montant requis."})

        project = attrs.get('project', getattr(instance, 'project', None))
        task = attrs.get('task', getattr(instance, 'task', None))
        if task and project and task.project_id != project.id:
            raise serializers.ValidationError({'task': "La tâche n'appartient pas à ce projet."})
        return attrs


class LabourRateSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('hourly_cost', 'hourly_price')
    user_name = serializers.CharField(source='user.get_full_name', read_only=True)

    class Meta:
        model = LabourRate
        fields = [
            'id', 'user', 'user_name', 'effective_from',
            'hourly_cost', 'hourly_price', 'label', 'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

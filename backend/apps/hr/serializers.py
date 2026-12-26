# backend/apps/hr/serializers.py
"""Sérialisation du module RH.

``company`` est systématiquement en lecture seule : il est injecté depuis le
contexte de la requête par ``CompanyFilterMixin``, jamais accepté du client.
C'est la frontière du tenant — la même règle que partout ailleurs.
"""
from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin

from apps.customfields.serializers import CustomDataSerializerMixin
from apps.hr.models import (
    AttendanceDay, AttendancePunch, Employee, IncomeTaxBracket, LeaveBalance,
    EmployeeRequest, LeaveRequest, LeaveType, PayrollPeriod, PayrollSettings, Payslip,
    PayslipLine, PublicHoliday, SocialContribution, WorkSchedule,
)


class WorkScheduleSerializer(serializers.ModelSerializer):
    monthly_hours = serializers.DecimalField(
        max_digits=8, decimal_places=2, read_only=True)
    daily_hours = serializers.DecimalField(
        max_digits=6, decimal_places=2, read_only=True)

    class Meta:
        model = WorkSchedule
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class EmployeeSerializer(CustomDataSerializerMixin, serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    seniority_months = serializers.SerializerMethodField()
    schedule_name = serializers.SerializerMethodField()

    class Meta:
        model = Employee
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']

    def get_seniority_months(self, obj):
        return obj.seniority_months()

    def get_schedule_name(self, obj):
        schedule = obj.schedule
        return schedule.name if schedule else None

    def validate(self, attrs):
        # Reprend les règles du modèle : sortie et fin de contrat ne peuvent
        # pas précéder l'embauche.
        instance = Employee(**{**self._current(), **attrs})
        instance.clean()
        return attrs

    def _current(self):
        if not self.instance:
            return {}
        return {
            'hire_date': self.instance.hire_date,
            'departure_date': self.instance.departure_date,
            'contract_end_date': self.instance.contract_end_date,
        }


class EmployeeBriefSerializer(serializers.ModelSerializer):
    """Version courte, pour les listes imbriquées."""

    full_name = serializers.CharField(read_only=True)

    class Meta:
        model = Employee
        fields = ['id', 'matricule', 'full_name', 'job_title', 'is_active']


class AttendancePunchSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    has_location = serializers.BooleanField(read_only=True)

    class Meta:
        model = AttendancePunch
        fields = '__all__'
        read_only_fields = ['company', 'corrected_by', 'created_at', 'updated_at']


class AttendanceDaySerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    worked_hours = serializers.DecimalField(
        max_digits=6, decimal_places=2, read_only=True)
    is_validated = serializers.BooleanField(read_only=True)

    class Meta:
        model = AttendanceDay
        fields = '__all__'
        read_only_fields = ['company', 'validated_by', 'validated_at',
                            'created_at', 'updated_at']


class PublicHolidaySerializer(serializers.ModelSerializer):
    class Meta:
        model = PublicHoliday
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class LeaveTypeSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('annual_quota_days', 'monthly_accrual_days')
    class Meta:
        model = LeaveType
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    leave_type_name = serializers.CharField(source='leave_type.name', read_only=True)
    leave_type_code = serializers.CharField(source='leave_type.code', read_only=True)
    # Le justificatif conditionne l'approbation (``LeaveRequest.clean``) : celui
    # qui décide doit le savoir sans avoir à connaître les codes de types par
    # cœur, d'autant qu'un client crée les siens.
    leave_type_requires_certificate = serializers.BooleanField(
        source='leave_type.requires_certificate', read_only=True)
    is_decided = serializers.BooleanField(read_only=True)

    class Meta:
        model = LeaveRequest
        fields = '__all__'
        # Le statut ne se pose pas directement : il résulte des actions
        # submit/approve/reject/cancel, qui débitent les soldes et écrivent les
        # journées. Le laisser modifiable ouvrirait un congé approuvé sans
        # aucun de ces effets.
        read_only_fields = ['company', 'status', 'days_count', 'requested_by',
                            'decided_by', 'decided_at', 'created_at', 'updated_at']


class LeaveBalanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    leave_type_name = serializers.CharField(source='leave_type.name', read_only=True)
    remaining_days = serializers.DecimalField(
        max_digits=6, decimal_places=1, read_only=True)

    class Meta:
        model = LeaveBalance
        fields = '__all__'
        read_only_fields = ['company', 'taken_days', 'created_at', 'updated_at']


class SocialContributionSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('employee_rate', 'employer_rate')
    date_ranges = (('effective_from', 'effective_to'),)
    class Meta:
        model = SocialContribution
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class IncomeTaxBracketSerializer(BoundsValidationMixin, serializers.ModelSerializer):
    non_negative_fields = ('from_amount', 'to_amount', 'rate')
    date_ranges = (('effective_from', 'effective_to'),)
    class Meta:
        model = IncomeTaxBracket
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class PayrollSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollSettings
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class PayrollPeriodSerializer(serializers.ModelSerializer):
    is_closed = serializers.BooleanField(read_only=True)
    payslip_count = serializers.SerializerMethodField()

    class Meta:
        model = PayrollPeriod
        fields = '__all__'
        read_only_fields = ['company', 'status', 'closed_at', 'closed_by',
                            'created_at', 'updated_at']

    def get_payslip_count(self, obj):
        return obj.payslips.count()


class PayslipLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayslipLine
        fields = ['id', 'kind', 'code', 'label', 'base', 'rate', 'quantity',
                  'amount', 'position']


class PayslipSerializer(serializers.ModelSerializer):
    employee_detail = EmployeeBriefSerializer(source='employee', read_only=True)
    lines = PayslipLineSerializer(many=True, read_only=True)
    period_label = serializers.SerializerMethodField()

    class Meta:
        model = Payslip
        fields = '__all__'
        # Tous les montants sont calculés : les rendre modifiables permettrait
        # d'écrire un net qui ne découle pas de la paie.
        read_only_fields = [f.name for f in Payslip._meta.fields
                            if f.name not in ('notes',)]

    def get_period_label(self, obj):
        return f'{obj.period.month:02d}/{obj.period.year}'


class EmployeeRequestSerializer(serializers.ModelSerializer):
    """Demande d'un salarié, vue des deux côtés."""

    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    decided_by_name = serializers.CharField(
        source='decided_by.get_full_name', read_only=True, default='')

    class Meta:
        model = EmployeeRequest
        fields = [
            'id', 'employee', 'employee_name', 'kind', 'kind_display',
            'message', 'amount', 'status', 'status_display',
            'decided_by', 'decided_by_name', 'decided_at', 'decision_note',
            'created_at',
        ]
        # La décision passe par les actions dédiées : la laisser transmissible
        # permettrait à un salarié d'approuver sa propre avance.
        read_only_fields = [
            'employee', 'status', 'decided_by', 'decided_at', 'decision_note',
            'created_at']

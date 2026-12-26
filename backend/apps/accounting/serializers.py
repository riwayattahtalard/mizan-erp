# backend/apps/accounting/serializers.py
from decimal import Decimal

from django.db import transaction
from rest_framework import serializers

from apps.accounting.cashflow import CashAccount, CashFlowEntry
from apps.accounting.budget import Budget, BudgetLine
from apps.accounting.firm import DocumentRequest
from apps.accounting.models import TaxAdjustment
from apps.accounting.models import (
    LedgerAccount, JournalEntry, JournalEntryLine, BankStatement, BankStatementLine,
    FixedAsset, DepreciationLine,
)

ZERO = Decimal('0.000')


class LedgerAccountSerializer(serializers.ModelSerializer):
    account_class_display = serializers.CharField(source='get_account_class_display', read_only=True)
    statement_display = serializers.CharField(source='get_statement_display', read_only=True)

    class Meta:
        model = LedgerAccount
        fields = [
            'id', 'code', 'name', 'account_class', 'account_class_display',
            'statement', 'statement_display', 'is_active',
        ]
        read_only_fields = ['id']


class JournalEntryLineSerializer(serializers.ModelSerializer):
    account_code = serializers.CharField(source='account.code', read_only=True)
    account_name = serializers.CharField(source='account.name', read_only=True)
    partner_name = serializers.CharField(source='partner.name', read_only=True, default=None)

    class Meta:
        model = JournalEntryLine
        fields = ['id', 'account', 'account_code', 'account_name', 'label',
                  'debit', 'credit', 'partner', 'partner_name']
        read_only_fields = ['id', 'account_code', 'account_name', 'partner_name']


class JournalEntrySerializer(serializers.ModelSerializer):
    """
    Écriture comptable, en lecture et en saisie manuelle.

    Une écriture *générée* (issue d'une facture, d'un règlement, de la paie…)
    est en lecture seule : elle se régénère depuis son document, la corriger à
    la main serait perdu au prochain enregistrement. Seules les écritures
    saisies à la main — typiquement des opérations diverses — sont modifiables.
    """

    lines = JournalEntryLineSerializer(many=True)
    journal_display = serializers.CharField(source='get_journal_display', read_only=True)
    total_debit = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)
    total_credit = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)
    is_generated = serializers.BooleanField(read_only=True)
    source = serializers.SerializerMethodField()

    class Meta:
        model = JournalEntry
        fields = [
            'id', 'journal', 'journal_display', 'entry_number', 'date', 'reference',
            'label', 'is_posted', 'total_debit', 'total_credit', 'lines',
            'is_generated', 'source', 'created_at',
        ]
        read_only_fields = ['entry_number', 'is_posted', 'total_debit', 'total_credit',
                            'is_generated', 'source', 'created_at']

    def get_source(self, obj):
        """Document d'origine d'une écriture générée, pour l'afficher en clair."""
        for attr, label in (
            ('source_invoice', 'Facture'),
            ('source_payment', 'Règlement client'),
            ('source_purchase_invoice', "Facture d'achat"),
            ('source_supplier_payment', 'Règlement fournisseur'),
            ('source_payroll_period', 'Paie'),
            ('source_expense', 'Note de frais'),
        ):
            if getattr(obj, f'{attr}_id', None):
                return {'type': attr, 'label': label, 'id': getattr(obj, f'{attr}_id')}
        return None

    def validate_lines(self, lines):
        if len(lines) < 2:
            raise serializers.ValidationError(
                "Une écriture comptable comporte au moins deux lignes.")

        total_debit = sum((line.get('debit') or ZERO) for line in lines)
        total_credit = sum((line.get('credit') or ZERO) for line in lines)
        if total_debit != total_credit:
            raise serializers.ValidationError(
                f"Écriture déséquilibrée : débit {total_debit} ≠ crédit {total_credit}.")
        if total_debit <= ZERO:
            raise serializers.ValidationError("Une écriture à zéro n'a pas de sens.")

        for line in lines:
            debit = line.get('debit') or ZERO
            credit = line.get('credit') or ZERO
            if debit < ZERO or credit < ZERO:
                raise serializers.ValidationError(
                    "Les montants doivent être positifs : on inverse le sens, pas le signe.")
            if debit > ZERO and credit > ZERO:
                raise serializers.ValidationError(
                    "Une ligne est soit au débit, soit au crédit, jamais les deux.")
        return lines

    def validate(self, attrs):
        company = self.context.get('company')
        entry_date = attrs.get('date') or getattr(self.instance, 'date', None)

        # Le verrou de période s'applique aussi à la date d'origine : on ne
        # déplace pas une écriture hors d'un mois figé.
        if company and entry_date:
            lock = company.accounting_lock_date
            if lock and entry_date <= lock:
                raise serializers.ValidationError({
                    'date': f"Période verrouillée jusqu'au {lock.strftime('%d/%m/%Y')}."})
            if self.instance and self.instance.date and lock and self.instance.date <= lock:
                raise serializers.ValidationError({
                    'date': f"Cette écriture est dans une période verrouillée "
                            f"(jusqu'au {lock.strftime('%d/%m/%Y')})."})

        # Les comptes doivent appartenir à la société courante.
        for line in attrs.get('lines', []):
            account = line.get('account')
            if company and account and account.company_id != company.id:
                raise serializers.ValidationError({
                    'lines': f"Le compte {account.code} n'appartient pas à cette société."})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        """
        Crée l'écriture manuelle et ses lignes, **en une seule transaction**.

        Le numéro de pièce vient du numéroteur commun, qui reprend la main si
        deux saisies concurrentes visent le même.

        L'atomicité n'est pas un détail de confort : ``ATOMIC_REQUESTS`` n'est
        pas activé, donc chaque écriture ORM était validée séparément. Entre
        l'insertion de l'en-tête et celle de la deuxième ligne, le grand livre
        exposait une écriture **déséquilibrée** — débit posé, crédit absent. Une
        lecture concurrente (ou un incident au mauvais moment) voyait une
        balance fausse, ce que la partie double est précisément censée rendre
        impossible.
        """
        from apps.accounting.services import posting

        lines = validated_data.pop('lines', [])
        entry = posting.create_entry(
            validated_data.pop('company'),
            validated_data.pop('journal', 'OD'),
            validated_data.pop('date'),
            **validated_data,
        )
        self._write_lines(entry, lines)
        return entry

    @transaction.atomic
    def update(self, instance, validated_data):
        """
        Modifie l'écriture et réécrit ses lignes, en une seule transaction.

        Le cas est encore plus net qu'à la création : les lignes sont
        supprimées puis réécrites. Sans transaction, l'écriture passait par un
        état **sans aucune ligne**, et un incident entre les deux la laissait
        vide pour de bon.
        """
        lines = validated_data.pop('lines', None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        if lines is not None:
            instance.lines.all().delete()
            self._write_lines(instance, lines)
        return instance

    def _write_lines(self, entry, lines):
        for line in lines:
            JournalEntryLine.objects.create(entry=entry, **line)


class BankStatementLineSerializer(serializers.ModelSerializer):
    payment_number = serializers.CharField(source='matched_payment.payment_number', read_only=True)
    payment_contact = serializers.CharField(source='matched_payment.contact.name', read_only=True)
    payment_invoice = serializers.CharField(source='matched_payment.invoice.invoice_number', read_only=True)
    # Volet décaissements : le tiers et la pièce du règlement fournisseur
    # rapproché, pour que l'écran affiche un débit comme il affiche un crédit.
    supplier_name = serializers.CharField(
        source='matched_supplier_payment.supplier.name', read_only=True)
    supplier_invoice = serializers.CharField(
        source='matched_supplier_payment.purchase_invoice.invoice_number', read_only=True)

    class Meta:
        model = BankStatementLine
        fields = ['id', 'date', 'label', 'reference', 'amount', 'status',
                  'matched_payment', 'payment_number', 'payment_contact', 'payment_invoice',
                  'matched_supplier_payment', 'supplier_name', 'supplier_invoice',
                  'matched_at']
        read_only_fields = fields


class BankStatementSerializer(serializers.ModelSerializer):
    total_lines = serializers.IntegerField(read_only=True)
    matched_lines = serializers.IntegerField(read_only=True)
    unmatched_lines = serializers.IntegerField(read_only=True)

    class Meta:
        model = BankStatement
        fields = ['id', 'label', 'bank_name', 'statement_date', 'source_filename',
                  'created_at', 'total_lines', 'matched_lines', 'unmatched_lines']
        read_only_fields = ['id', 'source_filename', 'created_at',
                            'total_lines', 'matched_lines', 'unmatched_lines']


class DepreciationLineSerializer(serializers.ModelSerializer):
    is_posted = serializers.BooleanField(read_only=True)
    entry_number = serializers.CharField(
        source='journal_entry.entry_number', read_only=True, default=None)

    class Meta:
        model = DepreciationLine
        fields = ['id', 'year', 'period_start', 'period_end', 'amount',
                  'accumulated', 'net_book_value', 'is_posted', 'entry_number', 'posted_at']
        read_only_fields = fields


class FixedAssetSerializer(serializers.ModelSerializer):
    """Immobilisation et son plan d'amortissement."""

    depreciation_lines = DepreciationLineSerializer(many=True, read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    asset_account_code = serializers.CharField(source='asset_account.code', read_only=True)
    supplier_name = serializers.CharField(source='supplier.name', read_only=True, default=None)
    accumulated = serializers.SerializerMethodField()
    net_book_value = serializers.SerializerMethodField()
    annual_rate = serializers.SerializerMethodField()

    class Meta:
        model = FixedAsset
        fields = [
            'id', 'reference', 'name', 'acquisition_date', 'in_service_date',
            'acquisition_cost', 'salvage_value', 'duration_years', 'annual_rate',
            'asset_account', 'asset_account_code', 'depreciation_account', 'expense_account',
            'supplier', 'supplier_name', 'source_purchase_invoice',
            'status', 'status_display', 'disposal_date', 'disposal_amount',
            'accumulated', 'net_book_value', 'notes',
            'depreciation_lines', 'created_at', 'updated_at',
        ]
        read_only_fields = ['status', 'status_display', 'disposal_date', 'disposal_amount',
                            'accumulated', 'net_book_value', 'annual_rate',
                            'depreciation_lines', 'created_at', 'updated_at']

    def get_accumulated(self, obj):
        """Amortissements réellement comptabilisés (pas seulement planifiés)."""
        return sum((line.amount for line in obj.depreciation_lines.all()
                    if line.journal_entry_id), Decimal('0.000'))

    def get_net_book_value(self, obj):
        return (obj.acquisition_cost or Decimal('0')) - self.get_accumulated(obj)

    def get_annual_rate(self, obj):
        return obj.annual_rate

    def validate(self, attrs):
        company = self.context.get('company')
        for field in ('asset_account', 'depreciation_account', 'expense_account'):
            account = attrs.get(field) or getattr(self.instance, field, None)
            if company and account and account.company_id != company.id:
                raise serializers.ValidationError({
                    field: f"Le compte {account.code} n'appartient pas à cette société."})

        cost = attrs.get('acquisition_cost', getattr(self.instance, 'acquisition_cost', None))
        salvage = attrs.get('salvage_value', getattr(self.instance, 'salvage_value', ZERO)) or ZERO
        if cost is not None and salvage >= cost:
            raise serializers.ValidationError({
                'salvage_value': "La valeur résiduelle doit rester inférieure à la valeur brute."})

        in_service = attrs.get('in_service_date', getattr(self.instance, 'in_service_date', None))
        acquired = attrs.get('acquisition_date', getattr(self.instance, 'acquisition_date', None))
        if in_service and acquired and in_service < acquired:
            raise serializers.ValidationError({
                'in_service_date': "La mise en service ne peut pas précéder l'acquisition."})
        return attrs


class CashAccountSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)
    is_stale = serializers.BooleanField(read_only=True)

    class Meta:
        model = CashAccount
        fields = ['id', 'name', 'kind', 'kind_display', 'balance', 'balance_date',
                  'overdraft_limit', 'is_active', 'is_stale']


class CashFlowEntrySerializer(serializers.ModelSerializer):
    direction_display = serializers.CharField(source='get_direction_display', read_only=True)
    recurrence_display = serializers.CharField(source='get_recurrence_display', read_only=True)

    class Meta:
        model = CashFlowEntry
        fields = ['id', 'label', 'direction', 'direction_display', 'amount',
                  'start_date', 'recurrence', 'recurrence_display', 'end_date',
                  'category', 'is_active']

    def validate(self, attrs):
        from apps.accounting.cashflow import CashFlowEntry

        CashFlowEntry(
            amount=attrs.get('amount', getattr(self.instance, 'amount', None)),
            start_date=attrs.get('start_date', getattr(self.instance, 'start_date', None)),
            end_date=attrs.get('end_date', getattr(self.instance, 'end_date', None)),
        ).clean()
        return attrs


class DocumentRequestSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    requested_by_name = serializers.CharField(
        source='requested_by.get_full_name', read_only=True, default='')
    is_overdue = serializers.BooleanField(read_only=True)

    class Meta:
        model = DocumentRequest
        fields = ['id', 'label', 'note', 'period', 'due_date', 'status',
                  'status_display', 'requested_by', 'requested_by_name',
                  'document', 'resolved_at', 'is_overdue', 'created_at']
        read_only_fields = ['requested_by', 'status', 'resolved_at', 'created_at']


class TaxAdjustmentSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = TaxAdjustment
        fields = ['id', 'fiscal_year', 'kind', 'kind_display', 'label',
                  'amount', 'note', 'account_code', 'created_at']
        read_only_fields = ['created_at']

    def validate_amount(self, value):
        # Le signe vient de la nature du retraitement, pas du montant : un
        # montant négatif en réintégration inverserait silencieusement l'effet.
        if value is None or value <= 0:
            raise serializers.ValidationError(
                "Le montant est positif ; c'est la nature qui donne le sens.")
        return value


class BudgetLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = BudgetLine
        fields = ['id', 'account_prefix', 'label', 'amount',
                  'alert_threshold_pct', 'is_blocking']

    def validate(self, attrs):
        BudgetLine(
            account_prefix=attrs.get(
                'account_prefix', getattr(self.instance, 'account_prefix', '')),
            amount=attrs.get('amount', getattr(self.instance, 'amount', None)),
        ).clean()
        return attrs


class BudgetSerializer(serializers.ModelSerializer):
    """Budget et ses lignes en une seule ressource.

    Un budget sans ligne ne budgète rien : les séparer laisserait exister des
    enveloppes vides qui paraissent actives.
    """

    lines = BudgetLineSerializer(many=True)
    line_count = serializers.SerializerMethodField()

    class Meta:
        model = Budget
        fields = ['id', 'name', 'fiscal_year', 'start_date', 'end_date',
                  'is_active', 'notes', 'lines', 'line_count', 'created_at']
        read_only_fields = ['created_at']

    def get_line_count(self, obj):
        return obj.lines.count()

    def validate_lines(self, value):
        if not value:
            raise serializers.ValidationError("Un budget sans ligne ne budgète rien.")
        prefixes = [l.get('account_prefix') for l in value]
        if len(set(prefixes)) != len(prefixes):
            raise serializers.ValidationError("Deux lignes visent le même poste.")
        return value

    def validate(self, attrs):
        Budget(
            start_date=attrs.get('start_date', getattr(self.instance, 'start_date', None)),
            end_date=attrs.get('end_date', getattr(self.instance, 'end_date', None)),
        ).clean()
        return attrs

    def create(self, validated_data):
        lignes = validated_data.pop('lines')
        budget = Budget.objects.create(**validated_data)
        BudgetLine.objects.bulk_create(
            [BudgetLine(budget=budget, **l) for l in lignes])
        return budget

    def update(self, instance, validated_data):
        lignes = validated_data.pop('lines', None)
        for champ, valeur in validated_data.items():
            setattr(instance, champ, valeur)
        instance.save()
        if lignes is not None:
            instance.lines.all().delete()
            BudgetLine.objects.bulk_create(
                [BudgetLine(budget=instance, **l) for l in lignes])
        return instance

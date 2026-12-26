# backend/apps/accounting/views.py
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import api_view, permission_classes, action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, HasCompanyAccess, CanViewFinancials, HasModuleAccess
from apps.core.utils import ActivityLogger
from apps.core.tenant import get_request_company_id
from apps.core.utils import parse_iso_date as _parse_date
from apps.core.tenant import get_request_company as _company
from apps.billing.models import Invoice, Payment
from apps.billing.services import company_logo_data_uri

from apps.accounting.models import (
    Budget, CashAccount, CashFlowEntry, DocumentRequest, FixedAsset,
    JournalEntry, LedgerAccount, TaxAdjustment,
)
from apps.accounting.serializers import (
    BudgetSerializer,
    CashAccountSerializer, CashFlowEntrySerializer, DocumentRequestSerializer,
    TaxAdjustmentSerializer,
    LedgerAccountSerializer, JournalEntrySerializer, FixedAssetSerializer,
)
from apps.accounting.services import posting
from apps.accounting.services import reports as report_services
from apps.accounting.services import export as export_service


# --------------------------------------------------------------------------- #
# Chart of accounts & journal entries (read-only listing)
# --------------------------------------------------------------------------- #
class LedgerAccountViewSet(viewsets.ModelViewSet):
    """
    Plan comptable de la société — désormais le seul.

    Il était doublé par ``articles.AccountingAccount``, qui portait les
    imputations des catégories d'articles sans jamais alimenter le moteur
    d'écritures : le paramétrage saisi n'atteignait pas le bilan.

    Écriture ouverte parce qu'une société ajoute réellement des comptes à son
    plan (sous-comptes clients en 411xxx, comptes de charges par activité).
    La suppression, elle, est refusée dès qu'un compte est mouvementé : un
    compte mouvementé fait partie de l'historique comptable, qui ne se réécrit
    pas.
    """

    serializer_class = LedgerAccountSerializer
    permission_classes = BASE_PERMISSIONS
    filterset_fields = ['account_class', 'statement', 'is_active']
    search_fields = ['code', 'name']
    ordering = ['code']

    # Le plan comptable est un référentiel lu au-delà de la comptabilité : la
    # fiche d'une catégorie d'articles y choisit ses comptes d'imputation. La
    # lecture est donc ouverte aux deux sections, l'écriture reste au comptable.
    @property
    def required_modules(self):
        if self.request.method in ('GET', 'HEAD', 'OPTIONS'):
            return {'accounting', 'articles'}
        return {'accounting'}

    def get_queryset(self):
        company_id = get_request_company_id(self.request)
        if not company_id:
            return LedgerAccount.objects.none()
        return LedgerAccount.objects.filter(company_id=company_id)

    def perform_create(self, serializer):
        serializer.save(company_id=get_request_company_id(self.request, raise_exception=True))

    def perform_destroy(self, instance):
        if instance.lines.exists():
            raise DRFValidationError(
                "Ce compte porte des écritures : il ne peut plus être supprimé. "
                "Désactivez-le pour le retirer des listes de saisie."
            )
        instance.delete()


class JournalEntryViewSet(viewsets.ModelViewSet):
    """
    Écritures comptables : consultation de tout le journal, saisie manuelle des
    opérations diverses.

    La saisie manuelle est le geste de base du comptable — régularisations,
    dotations aux amortissements, charges à payer, écritures d'ajustement. Les
    écritures produites par les documents de gestion restent intouchables : les
    modifier n'aurait aucun effet durable puisqu'elles se régénèrent.
    """

    serializer_class = JournalEntrySerializer
    permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
    filterset_fields = ['journal', 'date', 'is_posted']
    search_fields = ['entry_number', 'reference', 'label']
    ordering = ['-date', '-id']

    def get_queryset(self):
        company_id = get_request_company_id(self.request)
        if not company_id:
            return JournalEntry.objects.none()
        return (JournalEntry.objects
                .filter(company_id=company_id)
                .select_related('company')
                .prefetch_related('lines__account', 'lines__partner'))

    def get_serializer_context(self):
        return {**super().get_serializer_context(), 'company': _company(self.request)}

    def perform_create(self, serializer):
        company = _company(self.request)
        if not company:
            raise DRFValidationError({'error': 'Aucune société sélectionnée.'})
        # Le numéro de pièce est attribué par ``posting.create_entry`` au moment
        # de l'insertion : le calculer ici laissait une fenêtre pendant laquelle
        # une autre saisie pouvait prendre le même.
        entry = serializer.save(company=company, created_by=self.request.user)
        ActivityLogger.log_activity(
            user=self.request.user, company=company, activity_type='journal_entry_created',
            description=f'Écriture manuelle {entry.entry_number} — {entry.label}',
            related_object=entry, request=self.request,
        )

    def _assert_manual(self, entry, action):
        if entry.is_generated:
            raise DRFValidationError({
                'error': f"Cette écriture provient d'un document de gestion : elle ne peut pas "
                         f"être {action}. Corrigez le document, ou passez une écriture "
                         f"d'ajustement."
            })

    def perform_update(self, serializer):
        self._assert_manual(serializer.instance, 'modifiée')
        serializer.save()

    def perform_destroy(self, instance):
        self._assert_manual(instance, 'supprimée')
        try:
            instance.delete()
        except DjangoValidationError as exc:
            # Verrou de période : refus métier, pas erreur serveur.
            raise DRFValidationError({'error': '; '.join(exc.messages)})


class FixedAssetViewSet(viewsets.ModelViewSet):
    """
    Registre des immobilisations : biens, plan d'amortissement, dotation, cession.

    Le plan se recalcule à chaque enregistrement, sauf pour les annuités déjà
    comptabilisées — on ne réécrit pas une dotation partie au grand livre.
    """

    serializer_class = FixedAssetSerializer
    permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
    filterset_fields = ['status']
    search_fields = ['name', 'reference']
    ordering = ['-in_service_date', 'name']

    def get_queryset(self):
        company_id = get_request_company_id(self.request)
        if not company_id:
            return FixedAsset.objects.none()
        return (FixedAsset.objects.filter(company_id=company_id)
                .select_related('asset_account', 'supplier')
                .prefetch_related('depreciation_lines__journal_entry'))

    def get_serializer_context(self):
        return {**super().get_serializer_context(), 'company': _company(self.request)}

    def _rebuild(self, asset):
        """Recalcule le plan, en laissant passer un refus métier en 400."""
        from apps.accounting.services import assets as asset_services

        try:
            asset_services.build_schedule(asset)
        except asset_services.AssetError as exc:
            raise DRFValidationError({'error': str(exc)})

    def perform_create(self, serializer):
        company = _company(self.request)
        if not company:
            raise DRFValidationError({'error': 'Aucune société sélectionnée.'})
        asset = serializer.save(company=company, created_by=self.request.user)
        self._rebuild(asset)

    def perform_update(self, serializer):
        asset = serializer.save()
        if asset.status not in ('disposed', 'fully_depreciated'):
            self._rebuild(asset)

    def perform_destroy(self, instance):
        if instance.depreciation_lines.filter(journal_entry__isnull=False).exists():
            raise DRFValidationError({
                'error': "Des dotations de ce bien sont comptabilisées : il ne peut plus "
                         "être supprimé. Enregistrez plutôt sa cession ou sa mise au rebut."})
        instance.delete()

    @action(detail=True, methods=['post'])
    def dispose(self, request, pk=None):
        """Cession ou mise au rebut : ``{"date": "...", "amount": "0.000"}``."""
        from apps.accounting.services import assets as asset_services

        asset = self.get_object()
        disposal_date = _parse_date(request.data.get('date'), timezone.now().date())
        try:
            entry, gain = asset_services.dispose_asset(
                asset, disposal_date, request.data.get('amount') or 0, user=request.user)
        except asset_services.AssetError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({
            'asset': FixedAssetSerializer(asset, context={'request': request}).data,
            'entry_number': entry.entry_number if entry else None,
            'gain': gain,
            'gain_type': 'Plus-value' if gain >= 0 else 'Moins-value',
        })

    @action(detail=False, methods=['get'])
    def register(self, request):
        """État du registre à une date : brut, amortissements, VNC."""
        from apps.accounting.services import assets as asset_services

        company = _company(request)
        if not company:
            return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
        as_of = _parse_date(request.query_params.get('as_of'), timezone.now().date())
        return Response(asset_services.asset_register(company, as_of))

    @action(detail=False, methods=['post'], url_path='post-depreciation')
    def post_depreciation(self, request):
        """Comptabilise la dotation d'un exercice, tous biens confondus."""
        from apps.accounting.services import assets as asset_services

        company = _company(request)
        if not company:
            return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            year = int(request.data.get('year') or timezone.now().year)
        except (TypeError, ValueError):
            return Response({'error': 'Année invalide.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            entry, total = asset_services.post_depreciation(company, year, user=request.user)
        except asset_services.AssetError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({'year': year, 'entry_number': entry.entry_number, 'total': total},
                        status=status.HTTP_201_CREATED)


# --------------------------------------------------------------------------- #
# Sync: (re)post invoices & payments into the journal
# --------------------------------------------------------------------------- #
@api_view(['POST'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def sync_journal(request):
    """Generate/refresh journal entries from all invoices and payments."""
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    if not LedgerAccount.objects.filter(company=company).exists():
        return Response(
            {'error': "Plan comptable non initialisé. Lancez 'seed_tunisian_accounts'."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if company.external_ledger:
        return Response(
            {'error': "Le grand livre de cette société provient d'un système externe. "
                      "Comptabiliser depuis l'application créerait des écritures "
                      "concurrentes sur les mêmes pièces."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    from apps.purchasing.models import PurchaseInvoice, SupplierPayment
    from apps.hr.models import PayrollPeriod
    from apps.projects.models import Expense

    errors = []
    counters = {}

    # (clé de compteur, queryset, fonction de comptabilisation, libellé d'erreur)
    sources = [
        ('invoices', Invoice.objects.filter(company=company),
         posting.post_invoice, lambda o: f"Facture {o.invoice_number}"),
        ('payments', Payment.objects.filter(company=company),
         posting.post_payment, lambda o: f"Règlement {o.payment_number}"),
        ('purchase_invoices', PurchaseInvoice.objects.filter(company=company),
         posting.post_purchase_invoice, lambda o: f"Facture d'achat {o.invoice_number}"),
        ('supplier_payments', SupplierPayment.objects.filter(company=company),
         posting.post_supplier_payment, lambda o: f"Règlement fournisseur #{o.pk}"),
        ('payroll_periods', PayrollPeriod.objects.filter(company=company, status='closed'),
         posting.post_payroll_period, lambda o: f"Paie {o.month:02d}/{o.year}"),
        ('expenses', Expense.objects.filter(company=company, status__in=Expense.COUNTED_STATUSES),
         posting.post_expense, lambda o: f"Note de frais #{o.pk}"),
    ]

    for key, queryset, post_fn, describe in sources:
        posted = 0
        for obj in queryset:
            try:
                if post_fn(obj, created_by=request.user, repost=True):
                    posted += 1
            except posting.PostingError as exc:
                errors.append(f"{describe(obj)}: {exc}")
        counters[f'posted_{key}'] = posted

    # Les mouvements de stock des factures se rattrapent avec les écritures :
    # les documents antérieurs à leur mise en place n'en ont jamais produit, et
    # sans eux la valorisation du stock et l'écriture de variation portent sur
    # une matière incomplète.
    try:
        from apps.inventory import documents as stock_documents

        counters['stock_moves'] = stock_documents.resync_company(company)
    except Exception as exc:                  # le rattrapage comptable prime
        errors.append(f"Mouvements de stock : {exc}")

    return Response({**counters, 'errors': errors})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def accounting_lock(request):
    """
    Verrou de période comptable.

    ``GET`` renvoie la date de verrou courante. ``POST {"lock_date": "AAAA-MM-JJ"}``
    la déplace ; ``null`` lève le verrou.

    Ce qui est verrouillé ne bouge plus : ni saisie, ni modification, ni
    suppression d'écriture à cette date ou avant, y compris par la
    comptabilisation automatique. C'est la garantie qu'un mois déclaré (TVA,
    CNSS) reste conforme à ce qui a été déposé. Reculer le verrou est possible
    mais tracé — c'est une décision, pas une manipulation anodine.
    """
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    if request.method == 'GET':
        return Response({'lock_date': company.accounting_lock_date})

    raw = request.data.get('lock_date')
    if raw in (None, ''):
        new_lock = None
    else:
        new_lock = _parse_date(raw)
        if not new_lock:
            return Response({'error': "Date invalide (format attendu : AAAA-MM-JJ)."},
                            status=status.HTTP_400_BAD_REQUEST)

    previous = company.accounting_lock_date
    company.accounting_lock_date = new_lock
    company.save(update_fields=['accounting_lock_date'])

    ActivityLogger.log_activity(
        user=request.user, company=company, activity_type='accounting_period_locked',
        description=(f"Verrou comptable : {previous or 'aucun'} → {new_lock or 'levé'}"),
        request=request,
    )
    return Response({'lock_date': company.accounting_lock_date, 'previous': previous})


@api_view(['GET', 'POST', 'DELETE'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def fiscal_year_closing(request):
    """
    Clôture d'exercice. ``?year=2026``

    - ``GET`` : ce que donnerait la clôture (résultat, comptes à solder), sans rien écrire.
    - ``POST`` : clôture — solde les comptes de gestion vers le 120 et fige la période.
    - ``DELETE`` : réouvre l'exercice (supprime l'écriture de clôture, recule le verrou).
    """
    from apps.accounting.services import closing

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        year = int(request.query_params.get('year') or request.data.get('year')
                   or timezone.now().year)
    except (TypeError, ValueError):
        return Response({'error': 'Année invalide.'}, status=status.HTTP_400_BAD_REQUEST)

    if request.method == 'GET':
        return Response(closing.closing_preview(company, year))

    try:
        if request.method == 'POST':
            entry, resultat = closing.close_fiscal_year(company, year, user=request.user)
            ActivityLogger.log_activity(
                user=request.user, company=company, activity_type='fiscal_year_closed',
                description=f"Exercice {year} clôturé — résultat {resultat}",
                related_object=entry, request=request,
            )
            return Response({
                'year': year,
                'entry_number': entry.entry_number,
                'resultat': resultat,
                'accounting_lock_date': company.accounting_lock_date,
            }, status=status.HTTP_201_CREATED)

        removed = closing.reopen_fiscal_year(company, year, user=request.user)
        ActivityLogger.log_activity(
            user=request.user, company=company, activity_type='fiscal_year_reopened',
            description=f"Exercice {year} réouvert ({removed} écriture(s) supprimée(s))",
            request=request,
        )
        return Response({'year': year, 'removed': removed,
                         'accounting_lock_date': company.accounting_lock_date})
    except closing.ClosingError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def journal_status(request):
    """
    Documents non comptabilisés, par nature.

    La comptabilisation est automatique, mais elle peut échouer en silence
    (plan comptable incomplet, période verrouillée). Ce diagnostic dit au
    comptable ce qui manque au grand livre avant qu'il ne s'en aperçoive sur
    la balance.
    """
    from apps.purchasing.models import PurchaseInvoice, SupplierPayment
    from apps.hr.models import PayrollPeriod
    from apps.projects.models import Expense

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    checks = [
        ('invoices', 'Factures de vente',
         Invoice.objects.filter(company=company).exclude(status__in=('draft', 'cancelled'))
         .filter(journal_entries__isnull=True)),
        ('payments', 'Règlements clients',
         Payment.objects.filter(company=company, status='completed')
         .filter(journal_entries__isnull=True)),
        ('purchase_invoices', "Factures d'achat",
         PurchaseInvoice.objects.filter(company=company).exclude(status='cancelled')
         .filter(journal_entries__isnull=True)),
        ('supplier_payments', 'Règlements fournisseurs',
         SupplierPayment.objects.filter(company=company).filter(journal_entries__isnull=True)),
        ('payroll_periods', 'Périodes de paie clôturées',
         PayrollPeriod.objects.filter(company=company, status='closed')
         .filter(journal_entries__isnull=True)),
        ('expenses', 'Notes de frais validées',
         Expense.objects.filter(company=company, status__in=Expense.COUNTED_STATUSES)
         .filter(journal_entries__isnull=True)),
    ]

    rows = [{'key': key, 'label': label, 'count': queryset.count()} for key, label, queryset in checks]
    return Response({
        'company': company.name,
        'accounting_lock_date': company.accounting_lock_date,
        'rows': rows,
        'total_unposted': sum(r['count'] for r in rows),
        'chart_seeded': LedgerAccount.objects.filter(company=company).exists(),
    })


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def vat_declaration(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    today = timezone.now().date()
    year = int(request.query_params.get('year', today.year))
    month = int(request.query_params.get('month', today.month))
    return Response(report_services.vat_declaration(company, year, month))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def monthly_tax_declaration(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    today = timezone.now().date()
    year = int(request.query_params.get('year', today.year))
    month = int(request.query_params.get('month', today.month))
    return Response(report_services.monthly_tax_declaration(company, year, month))


_MONTHS_FR = ['', 'janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet',
              'août', 'septembre', 'octobre', 'novembre', 'décembre']


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def monthly_tax_declaration_pdf(request):
    """PDF imprimable de la déclaration mensuelle (aide au remplissage)."""
    from apps.core.utils.pdf import PDFGenerator

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    today = timezone.now().date()
    year = int(request.query_params.get('year', today.year))
    month = int(request.query_params.get('month', today.month))
    # Dépendance absente ≠ panne : le serveur va bien, c'est la capacité PDF
    # qui manque. Un 500 laisserait croire à un bug.
    if not PDFGenerator.is_available():
        return Response({'error': PDFGenerator.unavailable_message()},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)

    data = report_services.monthly_tax_declaration(company, year, month)
    pdf = PDFGenerator.generate('accounting/monthly_tax_pdf.html', {
        'company': company, 'company_logo': company_logo_data_uri(company), 'd': data,
        'period_label': f"{_MONTHS_FR[month]} {year}",
        'generated_at': timezone.now(),
    })
    if not pdf:
        return Response({'error': 'Failed to generate PDF'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    resp = HttpResponse(pdf, content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="declaration_{year}_{month:02d}.pdf"'
    return resp


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def sales_journal(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    date_from, date_to = _period(request)
    return Response(report_services.sales_journal(company, date_from, date_to))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def trial_balance(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    date_from, date_to = _period(request)
    return Response(report_services.trial_balance(company, date_from, date_to))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def general_ledger(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    date_from, date_to = _period(request)
    account = request.query_params.get('account') or None
    partner_ids = _partner_ids(request)
    return Response(report_services.general_ledger(company, date_from, date_to, account, partner_ids=partner_ids))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def income_statement(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    date_from, date_to = _period(request)
    return Response(report_services.income_statement(company, date_from, date_to))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def financial_notes(request):
    """Notes aux états financiers (NC 01), calculées depuis le grand livre."""
    from apps.accounting.services import notes_sce

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    return Response(notes_sce.build(
        company,
        _parse_date(request.query_params.get('date_from')),
        _parse_date(request.query_params.get('date_to')),
    ))


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def stock_variation(request):
    """
    Variation de stock de l'exercice. ``?year=2026``

    ``GET`` renvoie stock d'ouverture, de clôture et variation ; ``POST``
    comptabilise l'écriture.
    """
    from apps.accounting.services import stock_valuation

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        year = int(request.query_params.get('year') or request.data.get('year')
                   or timezone.now().year)
    except (TypeError, ValueError):
        return Response({'error': 'Année invalide.'}, status=status.HTTP_400_BAD_REQUEST)

    if request.method == 'GET':
        return Response(stock_valuation.variation_preview(company, year))

    try:
        entry, variation = stock_valuation.post_stock_variation(company, year, user=request.user)
    except stock_valuation.StockValuationError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({'year': year, 'entry_number': entry.entry_number, 'variation': variation},
                    status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def provisional_instalments(request):
    """Acomptes provisionnels estimés au titre de l'année demandée."""
    from apps.accounting.services import annual_tax

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    year = int(request.query_params.get('year') or timezone.now().year)
    return Response(annual_tax.provisional_instalments(company, year))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def employer_declaration(request):
    """Récapitulatif annuel des retenues à la source opérées (fournisseurs + salaires)."""
    from apps.accounting.services import annual_tax

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    year = int(request.query_params.get('year') or timezone.now().year - 1)
    return Response(annual_tax.employer_declaration(company, year))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def income_statement_sce(request):
    """État de résultat au format NC 01 (rubriques normalisées, comparatif N-1)."""
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    # Sans dates, le service prend l'exercice en cours : c'est la lecture
    # attendue d'un état financier.
    date_from = _parse_date(request.query_params.get('date_from'))
    date_to = _parse_date(request.query_params.get('date_to'))
    return Response(report_services.income_statement_sce(company, date_from, date_to))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def balance_sheet(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    as_of = _parse_date(request.query_params.get('as_of'), timezone.now().date())
    return Response(report_services.balance_sheet(company, as_of))


def _period(request):
    """Resolve date_from/date_to, defaulting to the current calendar year."""
    today = timezone.now().date()
    date_from = _parse_date(request.query_params.get('date_from'), date(today.year, 1, 1))
    date_to = _parse_date(request.query_params.get('date_to'), today)
    return date_from, date_to


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def partner_ledger(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    date_from, date_to = _period(request)
    partner = request.query_params.get('partner') or None
    return Response(report_services.partner_ledger(company, date_from, date_to, partner))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def aged_balance(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    as_of = _parse_date(request.query_params.get('as_of'), timezone.now().date())
    return Response(report_services.aged_balance(company, as_of))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def tax_report(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    date_from, date_to = _period(request)
    return Response(report_services.tax_report(company, date_from, date_to))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def revenue_by_partner(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    date_from, date_to = _period(request)
    return Response(report_services.revenue_by_partner(company, date_from, date_to))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def unpaid_invoices(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    date_from = _parse_date(request.query_params.get('date_from'))
    date_to = _parse_date(request.query_params.get('date_to'))
    partner = request.query_params.get('partner') or None
    return Response(report_services.unpaid_invoices(company, date_from, date_to, partner))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def unpaid_by_team(request):
    """Impayés par équipe de vente (« État par PV »)."""
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    return Response(report_services.unpaid_by_team(
        company, _parse_date(request.query_params.get('date_from')),
        _parse_date(request.query_params.get('date_to')), partner_ids=_partner_ids(request)))


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def revenue_by_month(request):
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    year = int(request.query_params.get('year', timezone.now().year))
    return Response(report_services.revenue_by_month(company, year, _month_param(request)))


def _month_param(request):
    """Mois optionnel du rapport mensuel (1-12) ; absent, 0 ou invalide = l'année."""
    raw = request.query_params.get('month', '')
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 12 else None


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def cashflow_forecast(request):
    """Prévision de trésorerie : encaissements attendus vs décaissements."""
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    weeks = int(request.query_params.get('weeks', 12))
    return Response(report_services.cashflow_forecast(company, weeks))


# --------------------------------------------------------------------------- #
# Export (Excel / PDF)
# --------------------------------------------------------------------------- #
def _partner_ids(request):
    """Parse the optional ``partners=1,2,3`` filter into a list of ints."""
    raw = request.query_params.get('partners', '')
    ids = [int(x) for x in raw.split(',') if x.strip().isdigit()]
    return ids or None


def _compute_report(request, company, key):
    """Run the report service matching ``key`` with the request's params."""
    today = timezone.now().date()
    partner_ids = _partner_ids(request)
    if key == 'vat':
        return report_services.vat_declaration(
            company, int(request.query_params.get('year', today.year)),
            int(request.query_params.get('month', today.month)))
    if key == 'rev_month':
        return report_services.revenue_by_month(
            company, int(request.query_params.get('year', today.year)), _month_param(request))
    if key == 'unpaid_team':
        return report_services.unpaid_by_team(
            company, _parse_date(request.query_params.get('date_from')),
            _parse_date(request.query_params.get('date_to')), partner_ids=partner_ids)
    if key == 'unpaid':
        return report_services.unpaid_invoices(
            company,
            _parse_date(request.query_params.get('date_from')),
            _parse_date(request.query_params.get('date_to')),
            request.query_params.get('partner') or None,
            partner_ids=partner_ids,
        )
    if key in ('bilan', 'aged'):
        as_of = _parse_date(request.query_params.get('as_of'), today)
        return (report_services.balance_sheet(company, as_of) if key == 'bilan'
                else report_services.aged_balance(company, as_of, partner_ids=partner_ids))
    date_from, date_to = _period(request)
    if key == 'ledger':
        return report_services.general_ledger(company, date_from, date_to,
                                              request.query_params.get('account') or None,
                                              partner_ids=partner_ids)
    if key == 'rev_client':
        return report_services.revenue_by_partner(company, date_from, date_to, partner_ids=partner_ids)
    if key == 'partners':
        return report_services.partner_ledger(company, date_from, date_to, partner_ids=partner_ids)
    if key == 'partner_detail':
        return report_services.partner_ledger(
            company, date_from, date_to, partner_id=request.query_params.get('partner') or None)
    dispatch = {
        'sales': report_services.sales_journal,
        'balance': report_services.trial_balance,
        'income': report_services.income_statement,
        'tax': report_services.tax_report,
        'entries': report_services.journal_export,
        'resultat_sce': report_services.income_statement_sce,
    }
    fn = dispatch.get(key)
    return fn(company, date_from, date_to) if fn else None


def _pdf_detail_flag(raw):
    """``?detail=`` : 1/0 pour forcer le détail ou la synthèse, absent = auto.

    Le PDF se replie sur la synthèse au-delà d'un certain nombre de lignes.
    Ce garde-fou reste, mais il ne décide plus seul : sur un encours proche du
    seuil, le même rapport basculait du détail à la synthèse d'un export à
    l'autre, ce qui passait pour une panne.
    """
    if raw is None:
        return None
    v = str(raw).strip().lower()
    if v in ('1', 'true', 'yes', 'detail'):
        return True
    if v in ('0', 'false', 'no', 'summary', 'synthese'):
        return False
    return None


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def export_report(request):
    """Download a report as .xlsx (default) or .pdf.

    ``?report=<key>&fmt=xlsx|pdf`` — en PDF, ``&detail=1`` impose le détail
    ligne à ligne et ``&detail=0`` la synthèse (défaut : automatique).
    """
    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    key = request.query_params.get('report', '')
    fmt = request.query_params.get('fmt', 'xlsx')  # 'format' is reserved by DRF
    data = _compute_report(request, company, key)
    if data is None:
        return Response({'error': f'Rapport inconnu: {key}'}, status=status.HTTP_400_BAD_REQUEST)

    title, tables = export_service.build_tables(key, data)
    if fmt == 'pdf':
        content = export_service.to_pdf(
            title, tables, detail=_pdf_detail_flag(request.query_params.get('detail')),
            company=company)
        if not content:
            return Response({'error': 'PDF indisponible (WeasyPrint manquant).'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        resp = HttpResponse(content, content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="{key}.pdf"'
        return resp

    content = export_service.to_xlsx(title, tables)
    resp = HttpResponse(
        content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{key}.xlsx"'
    return resp


class BankStatementViewSet(viewsets.ModelViewSet):
    """Relevés bancaires : import + rapprochement avec les paiements clients."""

    permission_classes = BASE_PERMISSIONS
    http_method_names = ['get', 'post', 'delete']

    def get_serializer_class(self):
        from apps.accounting.serializers import BankStatementSerializer
        return BankStatementSerializer

    def get_queryset(self):
        from django.db.models import Count, Q
        from apps.accounting.models import BankStatement
        company_id = get_request_company_id(self.request)
        if not company_id:
            return BankStatement.objects.none()
        # ``annotate()`` avec agrégat écarte le tri hérité de Meta (Django
        # l'omet pour ne pas l'ajouter au GROUP BY) : sans ce order_by
        # explicite, la pagination des relevés n'est pas déterministe.
        return BankStatement.objects.filter(company_id=company_id).annotate(
            total_lines=Count('lines'),
            matched_lines=Count('lines', filter=Q(lines__status='matched')),
            unmatched_lines=Count('lines', filter=Q(lines__status='unmatched')),
        ).order_by('-created_at', '-id')

    def create(self, request, *args, **kwargs):
        """Importe un relevé (multipart: file, label?, bank_name?) puis auto-rapproche."""
        from apps.accounting.models import BankStatement, BankStatementLine
        from apps.accounting.services import bank_reconciliation as reco
        from apps.companies.models import Company

        upload = request.FILES.get('file')
        if not upload:
            return Response({'error': 'Aucun fichier fourni.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            parsed = reco.parse_statement_file(upload.read(), upload.name)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        company = Company.objects.get(id=get_request_company_id(request))
        statement = BankStatement.objects.create(
            company=company,
            label=request.data.get('label') or upload.name,
            bank_name=request.data.get('bank_name', ''),
            statement_date=max((r['date'] for r in parsed if r['date']), default=None),
            source_filename=upload.name[:255],
            created_by=request.user,
        )
        BankStatementLine.objects.bulk_create([
            BankStatementLine(statement=statement, **row) for row in parsed
        ])
        auto_matched = reco.auto_match(statement, user=request.user)

        data = self.get_serializer(self.get_queryset().get(pk=statement.pk)).data
        data['auto_matched'] = auto_matched
        return Response(data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def lines(self, request, pk=None):
        """Lignes du relevé, avec suggestions de paiements pour les non-rapprochées."""
        from apps.accounting.serializers import BankStatementLineSerializer
        from apps.accounting.services import bank_reconciliation as reco

        statement = self.get_object()
        status_filter = request.query_params.get('status')
        qs = statement.lines.select_related(
            'matched_payment__contact', 'matched_payment__invoice',
            'matched_supplier_payment__supplier',
            'matched_supplier_payment__purchase_invoice')
        if status_filter:
            qs = qs.filter(status=status_filter)

        pris_clients = reco._matched_payment_ids(statement.company)
        pris_fournisseurs = reco._matched_supplier_payment_ids(statement.company)
        out = []
        for line in qs:
            item = BankStatementLineSerializer(line).data
            if line.status == 'unmatched':
                # Un crédit se suggère parmi les encaissements clients, un débit
                # parmi les règlements fournisseurs : jusqu'ici les débits ne
                # recevaient aucune suggestion et restaient à la main.
                if (line.amount or 0) > 0:
                    item['suggestions'] = [{
                        'kind': 'customer',
                        'id': p.id, 'payment_number': p.payment_number,
                        'payment_date': p.payment_date, 'amount': p.amount,
                        'contact': p.contact.name if p.contact_id else '',
                        'invoice': p.invoice.invoice_number if p.invoice_id else '',
                    } for p in reco.candidate_payments(line, exclude_payment_ids=pris_clients)]
                else:
                    item['suggestions'] = [{
                        'kind': 'supplier',
                        'id': p.id, 'payment_number': p.reference or f'F{p.pk}',
                        'payment_date': p.payment_date, 'amount': reco._net(p),
                        'contact': p.supplier.name if p.supplier_id else '',
                        'invoice': (p.purchase_invoice.invoice_number
                                    if p.purchase_invoice_id else ''),
                    } for p in reco.candidate_supplier_payments(
                        line, exclude_payment_ids=pris_fournisseurs)]
            out.append(item)
        return Response(out)

    def _get_line(self, statement, request):
        from apps.accounting.models import BankStatementLine
        try:
            return statement.lines.get(pk=request.data.get('line_id'))
        except (BankStatementLine.DoesNotExist, ValueError, TypeError):
            return None

    @action(detail=True, methods=['post'])
    def match(self, request, pk=None):
        """
        Rapproche une ligne avec un règlement : ``{line_id, payment_id, kind}``.

        ``kind`` vaut ``customer`` (défaut, encaissement) ou ``supplier``
        (décaissement). Sans lui, seuls les encaissements pouvaient être
        rapprochés et la moitié du relevé restait ouverte.
        """
        from django.utils import timezone as tz
        from apps.billing.models import Payment
        from apps.purchasing.models import SupplierPayment

        statement = self.get_object()
        line = self._get_line(statement, request)
        if line is None:
            return Response({'error': 'Ligne introuvable.'}, status=status.HTTP_400_BAD_REQUEST)

        kind = request.data.get('kind') or 'customer'
        model, champ, autre = (
            (SupplierPayment, 'matched_supplier_payment', 'matched_payment')
            if kind == 'supplier'
            else (Payment, 'matched_payment', 'matched_supplier_payment'))
        try:
            payment = model.objects.get(
                pk=request.data.get('payment_id'), company=statement.company)
        except model.DoesNotExist:
            return Response({'error': 'Règlement introuvable.'},
                            status=status.HTTP_400_BAD_REQUEST)

        setattr(line, champ, payment)
        setattr(line, autre, None)
        line.status = 'matched'
        line.matched_at = tz.now()
        line.matched_by = request.user
        line.save(update_fields=[champ, autre, 'status', 'matched_at', 'matched_by'])
        libelle = getattr(payment, 'payment_number', None) or payment.reference or f'#{payment.pk}'
        return Response({'message': f'Ligne rapprochée avec {libelle}.'})

    @action(detail=True, methods=['post'])
    def unmatch(self, request, pk=None):
        """Annule le rapprochement d'une ligne : {line_id}."""
        statement = self.get_object()
        line = self._get_line(statement, request)
        if line is None:
            return Response({'error': 'Ligne introuvable.'}, status=status.HTTP_400_BAD_REQUEST)
        line.matched_payment = None
        line.matched_supplier_payment = None
        line.status = 'unmatched'
        line.matched_at = None
        line.matched_by = None
        line.save(update_fields=['matched_payment', 'matched_supplier_payment',
                                 'status', 'matched_at', 'matched_by'])
        return Response({'message': 'Rapprochement annulé.'})

    @action(detail=True, methods=['post'])
    def ignore(self, request, pk=None):
        """Marque une ligne comme à ignorer (frais bancaires, etc.) : {line_id}."""
        statement = self.get_object()
        line = self._get_line(statement, request)
        if line is None:
            return Response({'error': 'Ligne introuvable.'}, status=status.HTTP_400_BAD_REQUEST)
        line.status = 'ignored'
        line.matched_payment = None
        line.matched_supplier_payment = None
        line.save(update_fields=['status', 'matched_payment', 'matched_supplier_payment'])
        return Response({'message': 'Ligne ignorée.'})

    @action(detail=True, methods=['post'], url_path='auto-match')
    def auto_match_action(self, request, pk=None):
        """Relance le rapprochement automatique sur les lignes restantes."""
        from apps.accounting.services import bank_reconciliation as reco
        statement = self.get_object()
        matched = reco.auto_match(statement, user=request.user)
        return Response({'message': f'{matched} ligne(s) rapprochée(s) automatiquement.', 'matched': matched})


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def tej_rs_export(request):
    """
    Fichier XML TEJ des certificats de retenue à la source du mois
    (règlements fournisseurs avec RS), prêt à déposer sur tej.finances.gov.tn.
    Renvoie 400 avec la liste complète des fiches à compléter si des données
    obligatoires manquent (matricule, email, téléphone des fournisseurs).
    """
    from apps.accounting.tej_rs import TejValidationError, build_tej_rs_xml

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    today = timezone.now().date()
    year = int(request.query_params.get('year', today.year))
    month = int(request.query_params.get('month', today.month))
    acte = int(request.query_params.get('acte', 0))

    try:
        filename, xml_bytes = build_tej_rs_xml(company, year, month, acte=acte)
    except TejValidationError as e:
        return Response({'error': 'Fichier TEJ impossible à générer.', 'details': e.errors},
                        status=status.HTTP_400_BAD_REQUEST)

    resp = HttpResponse(xml_bytes, content_type='application/xml')
    resp['Content-Disposition'] = f'attachment; filename="{filename}"'
    return resp


# --------------------------------------------------------------------------- #
# Échéances légales (calendrier fiscal & social de la société)
# --------------------------------------------------------------------------- #
@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def fiscal_deadlines(request):
    """
    Échéances fiscales et sociales à venir ou en retard, avec le montant de la
    déclaration mensuelle calculé depuis vos données. Voir apps.fiscal.deadlines.
    """
    from apps.fiscal.deadlines import upcoming_obligations

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    horizon = int(request.query_params.get('horizon_days', 45))
    with_amounts = request.query_params.get('amounts', '1') != '0'
    return Response(upcoming_obligations(company, horizon_days=horizon, with_amounts=with_amounts))


@api_view(['POST'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def mark_fiscal_deadline(request):
    """
    Marque une échéance comme déposée (``filed: false`` pour annuler).

    Corps : {code, period_key, due_date, filed: bool, filed_at?, amount_paid?,
    reference?}. L'app n'effectue aucune télédéclaration : c'est une trace
    déclarative saisie par l'utilisateur.
    """
    from apps.fiscal.deadlines import OBLIGATIONS_BY_CODE
    from apps.fiscal.models import ObligationFiling

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    code = request.data.get('code')
    period_key = request.data.get('period_key')
    if code not in OBLIGATIONS_BY_CODE or not period_key:
        return Response({'error': 'Échéance inconnue (code ou période invalide).'},
                        status=status.HTTP_400_BAD_REQUEST)

    if request.data.get('filed', True) is False:
        ObligationFiling.objects.filter(
            company=company, code=code, period_key=period_key,
        ).delete()
        return Response({'code': code, 'period_key': period_key, 'filed': False})

    due_date = _parse_date(request.data.get('due_date'))
    if not due_date:
        return Response({'error': "La date limite de l'échéance est requise."},
                        status=status.HTTP_400_BAD_REQUEST)

    filing, _created = ObligationFiling.objects.update_or_create(
        company=company, code=code, period_key=period_key,
        defaults={
            'due_date': due_date,
            'filed_at': _parse_date(request.data.get('filed_at'), timezone.now().date()),
            'amount_paid': request.data.get('amount_paid') or None,
            'reference': request.data.get('reference', ''),
            'filed_by': request.user,
        },
    )
    return Response({
        'code': filing.code,
        'period_key': filing.period_key,
        'filed': True,
        'filed_at': filing.filed_at.isoformat(),
    })


class CashAccountViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Comptes de trésorerie et leur solde connu."""

    serializer_class = CashAccountSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['accounting.bank']
    queryset = CashAccount.objects.all()
    pagination_class = None


class CashFlowEntryViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Mouvements attendus hors factures : salaires, impôts, échéances."""

    serializer_class = CashFlowEntrySerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['accounting.bank']
    queryset = CashFlowEntry.objects.all()
    filterset_fields = ['direction', 'is_active', 'recurrence']
    pagination_class = None


class DocumentRequestViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Pièces réclamées au client par le cabinet."""

    serializer_class = DocumentRequestSerializer
    permission_classes = BASE_PERMISSIONS
    queryset = DocumentRequest.objects.select_related('requested_by', 'document')
    filterset_fields = ['status']
    ordering = ['-created_at']

    def perform_create(self, serializer):
        serializer.save(company_id=get_request_company_id(self.request, raise_exception=True),
                        requested_by=self.request.user)

    def _cloturer(self, request, statut):
        demande = self.get_object()
        demande.status = statut
        demande.resolved_at = timezone.now()
        if statut == 'provided' and request.data.get('document'):
            from apps.core.models import Document

            piece = Document.objects.filter(
                pk=request.data['document'], company_id=demande.company_id).first()
            if piece is None:
                return Response({'error': 'Pièce introuvable.'},
                                status=status.HTTP_400_BAD_REQUEST)
            demande.document = piece
        demande.save(update_fields=['status', 'resolved_at', 'document', 'updated_at'])
        return Response(self.get_serializer(demande).data)

    @action(detail=True, methods=['post'])
    def provide(self, request, pk=None):
        """Marque la pièce comme fournie, en la rattachant si elle est déposée."""
        return self._cloturer(request, 'provided')

    @action(detail=True, methods=['post'])
    def waive(self, request, pk=None):
        """Sans objet — la pièce n'existera pas, et le dire évite qu'on la redemande."""
        return self._cloturer(request, 'waived')


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def firm_dossiers(request):
    """Vue cabinet : l'état de tous les dossiers accessibles, d'un seul écran.

    **Seule surface du produit qui traverse les sociétés.** Elle ne passe donc
    pas par ``get_request_company_id`` — qui n'en désigne qu'une — mais lit
    l'appartenance dans les rôles actifs de l'utilisateur.

    Deux contrôles, et il faut les deux. ``HasModuleAccess`` garde **l'écran** :
    un utilisateur cantonné aux contacts n'a pas à l'ouvrir, même vide — le
    contrôle de surface d'API le vérifie route par route. Le droit financier
    filtre ensuite **les lignes**, dossier par dossier : avoir la comptabilité
    ici ne dit rien de ce qu'on a le droit de voir ailleurs.
    """
    from apps.accounting.firm import etat_du_dossier
    from apps.users.models import UserCompanyRole

    if request.user.is_superuser:
        from apps.companies.models import Company

        societes = Company.objects.all().order_by('name')
    else:
        # Le filtre porte sur ``can_view_financials`` et non sur la liste de
        # modules : ``allowed_modules = None`` signifie « accès complet » pour
        # les comptes hérités, si bien qu'un agent créé sans modules explicites
        # ferait entrer son dossier dans l'écran du cabinet. Le droit financier,
        # lui, est posé par le rôle et vaut faux pour un agent.
        ids = (UserCompanyRole.objects
               .filter(user=request.user, is_active=True, can_view_financials=True)
               .values_list('company_id', flat=True))
        from apps.companies.models import Company

        societes = Company.objects.filter(id__in=list(ids)).order_by('name')

    return Response([etat_du_dossier(societe) for societe in societes])


# --------------------------------------------------------------------------- #
# Flux de trésorerie, résultat fiscal, liasse et exports en lot
# --------------------------------------------------------------------------- #
def _bornes_periode(request, company):
    """Bornes demandées, sinon l'exercice en cours."""
    from apps.accounting.services.bilan_sce import fiscal_year_bounds

    debut = request.query_params.get('date_from')
    fin = request.query_params.get('date_to')
    if debut and fin:
        return date.fromisoformat(debut), date.fromisoformat(fin)
    d, f, _ = fiscal_year_bounds(company, timezone.now().date())
    return (date.fromisoformat(debut) if debut else d,
            date.fromisoformat(fin) if fin else f)


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def cash_flow_statement(request):
    """État des flux de trésorerie (SCE, méthode directe)."""
    from apps.accounting.services import flux_tresorerie

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    debut, fin = _bornes_periode(request, company)
    return Response(flux_tresorerie.build(company, debut, fin))


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def tax_result(request):
    """Passage du résultat comptable au résultat fiscal."""
    from apps.accounting.services import resultat_fiscal

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    debut, fin = _bornes_periode(request, company)
    return Response(resultat_fiscal.build(company, debut, fin))


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def liasse_preview(request):
    """Contrôles de la liasse avant production : ce qui bloquerait un dépôt."""
    from apps.accounting import liasse

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    debut, fin = _bornes_periode(request, company)
    resultat = liasse.build(company, debut, fin)
    return Response({
        'company': resultat['company'],
        'fiscal_year': resultat['fiscal_year'],
        'date_from': resultat['date_from'],
        'date_to': resultat['date_to'],
        'files': [{'code': f['code'], 'label': f['label'], 'filename': f['filename'],
                   'size': len(f['content'])} for f in resultat['files']],
        'warnings': resultat['warnings'],
        'schema_validated': resultat['schema_validated'],
        'builder_version': resultat['builder_version'],
    })


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def liasse_export(request):
    """Les six fichiers XML de la liasse, en une archive."""
    from apps.accounting import liasse
    from apps.accounting.services import export as export_service

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    debut, fin = _bornes_periode(request, company)

    try:
        resultat = liasse.build(company, debut, fin,
                                strict=request.query_params.get('strict') == '1')
    except liasse.LiasseValidationError as exc:
        return Response({'error': 'Liasse non produite.', 'details': exc.errors},
                        status=status.HTTP_400_BAD_REQUEST)

    archive = export_service.to_zip(
        [(f['filename'], f['content']) for f in resultat['files']])
    reponse = HttpResponse(archive, content_type='application/zip')
    reponse['Content-Disposition'] = (
        f'attachment; filename="liasse_{resultat["fiscal_year"]}.zip"')
    # Les anomalies voyagent en en-tête : le fichier se télécharge, et le client
    # sait quand même ce qui cloche.
    if resultat['warnings']:
        reponse['X-Liasse-Warnings'] = str(len(resultat['warnings']))
    return reponse


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def fec_export(request):
    """Fichier des écritures comptables — format d'interchange, pas pièce légale."""
    from apps.accounting.services import fec

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    debut, fin = _bornes_periode(request, company)

    nom, contenu, nombre = fec.build_file(company, debut, fin)
    if not nombre:
        return Response({'error': "Aucune écriture comptabilisée sur la période."},
                        status=status.HTTP_400_BAD_REQUEST)
    reponse = HttpResponse(contenu, content_type='text/plain; charset=utf-8')
    reponse['Content-Disposition'] = f'attachment; filename="{nom}"'
    reponse['X-Fec-Lines'] = str(nombre)
    return reponse


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def batch_export(request):
    """Tous les rapports d'une période, en une archive.

    C'est le geste du cabinet en fin de mois : sortir le dossier, pas un
    rapport. Quinze téléchargements par dossier et par période, c'est ce qui
    fait garder l'ancien logiciel.
    """
    from apps.accounting.services import export as export_service, fec

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    debut, fin = _bornes_periode(request, company)

    demandes = request.query_params.get('reports')
    cles = ([c.strip() for c in demandes.split(',') if c.strip()]
            if demandes else list(export_service.LOT_PAR_DEFAUT))

    fichiers, echecs = [], []
    for cle in cles:
        try:
            data = _compute_report(request, company, cle)
            if data is None:
                echecs.append(cle)
                continue
            titre, tables = export_service.build_tables(cle, data)
            fichiers.append((f'{cle}.xlsx', export_service.to_xlsx(titre, tables)))
        except Exception:   # noqa: BLE001 — un rapport en échec ne doit pas
            # priver le cabinet des quatorze autres.
            echecs.append(cle)

    if request.query_params.get('fec') == '1':
        nom, contenu, nombre = fec.build_file(company, debut, fin)
        if nombre:
            fichiers.append((nom, contenu))

    if not fichiers:
        return Response({'error': "Aucun rapport n'a pu être produit.",
                         'failed': echecs},
                        status=status.HTTP_400_BAD_REQUEST)

    archive = export_service.to_zip(fichiers)
    reponse = HttpResponse(archive, content_type='application/zip')
    reponse['Content-Disposition'] = (
        f'attachment; filename="dossier_{fin.strftime("%Y%m%d")}.zip"')
    if echecs:
        reponse['X-Failed-Reports'] = ','.join(echecs)
    return reponse


class TaxAdjustmentViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Retraitements fiscaux saisis par le professionnel.

    Le passage du résultat comptable au résultat fiscal relève d'une
    appréciation : ces lignes sont sa décision, pas une déduction du système.
    """

    serializer_class = TaxAdjustmentSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['accounting.core']
    queryset = TaxAdjustment.objects.all()
    filterset_fields = ['fiscal_year', 'kind']
    pagination_class = None


# --------------------------------------------------------------------------- #
# Cabinet : calendrier consolidé, contrôles, export multi-dossiers
# --------------------------------------------------------------------------- #
def _dossiers_du_cabinet(user):
    """Sociétés où l'utilisateur a un rôle actif donnant accès aux finances.

    Répétée depuis ``firm_dossiers`` à dessein : ces vues traversent les
    sociétés, et une seule façon de lire l'appartenance vaut mieux que deux qui
    finiraient par diverger.
    """
    from apps.companies.models import Company
    from apps.users.models import UserCompanyRole

    if user.is_superuser:
        return Company.objects.all().order_by('name')
    ids = (UserCompanyRole.objects
           .filter(user=user, is_active=True, can_view_financials=True)
           .values_list('company_id', flat=True))
    return Company.objects.filter(id__in=list(ids)).order_by('name')


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def firm_calendar(request):
    """Échéances légales de tous les dossiers, la plus urgente en premier."""
    from apps.accounting.firm import calendrier

    horizon = int(request.query_params.get('horizon', 45))
    lookback = int(request.query_params.get('lookback', 30))
    return Response(calendrier(_dossiers_du_cabinet(request.user),
                               horizon_days=horizon, lookback_days=lookback))


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def closing_checks(request):
    """Ce qui empêche de clore le dossier courant."""
    from apps.accounting.firm import controles_cloture

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    debut, fin = _bornes_periode(request, company)
    return Response(controles_cloture(company, debut, fin))


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def firm_checks(request):
    """Contrôles de clôture sur tous les dossiers, en une passe."""
    from apps.accounting.firm import controles_cloture

    resultats = []
    for societe in _dossiers_du_cabinet(request.user):
        try:
            resultats.append(controles_cloture(societe))
        except Exception:   # noqa: BLE001 — un dossier en erreur ne prive pas
            # le cabinet de la vue d'ensemble.
            resultats.append({
                'company_id': societe.id, 'company_name': societe.name,
                'checks': [], 'blocking': None, 'total': 0,
                'ready_to_close': False, 'error': True,
            })
    return Response(resultats)


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def firm_batch_export(request):
    """Une archive par dossier, dans une archive.

    C'est le geste de fin d'exercice d'un cabinet. Le faire quarante fois à la
    main est précisément le travail que le produit prétend supprimer.
    """
    from apps.accounting.services import export as export_service, fec
    from apps.accounting.services.bilan_sce import fiscal_year_bounds

    cles = (request.query_params.get('reports') or '').split(',')
    cles = [c.strip() for c in cles if c.strip()] or list(export_service.LOT_PAR_DEFAUT)
    avec_fec = request.query_params.get('fec') == '1'

    dossiers, echecs = [], []
    for societe in _dossiers_du_cabinet(request.user):
        debut, fin, _ = fiscal_year_bounds(societe, timezone.now().date())
        if request.query_params.get('date_from'):
            debut = date.fromisoformat(request.query_params['date_from'])
        if request.query_params.get('date_to'):
            fin = date.fromisoformat(request.query_params['date_to'])

        fichiers = []
        for cle in cles:
            try:
                data = _compute_report(request, societe, cle)
                if data is None:
                    continue
                titre, tables = export_service.build_tables(cle, data)
                fichiers.append((f'{cle}.xlsx', export_service.to_xlsx(titre, tables)))
            except Exception:   # noqa: BLE001
                echecs.append(f'{societe.name}/{cle}')

        if avec_fec:
            try:
                nom, contenu, nombre = fec.build_file(societe, debut, fin)
                if nombre:
                    fichiers.append((nom, contenu))
            except Exception:   # noqa: BLE001
                echecs.append(f'{societe.name}/fec')

        if fichiers:
            # Un dossier par répertoire : ouvrir une archive de six cents
            # fichiers à plat ne se distingue pas d'une archive vide.
            prefixe = _nom_de_dossier(societe.name)
            dossiers.extend((f'{prefixe}/{nom}', contenu) for nom, contenu in fichiers)

    if not dossiers:
        return Response({'error': "Aucun rapport n'a pu être produit.", 'failed': echecs},
                        status=status.HTTP_400_BAD_REQUEST)

    archive = export_service.to_zip(dossiers)
    reponse = HttpResponse(archive, content_type='application/zip')
    reponse['Content-Disposition'] = (
        f'attachment; filename="cabinet_{timezone.now().date().isoformat()}.zip"')
    if echecs:
        reponse['X-Failed-Reports'] = ','.join(echecs[:20])
    return reponse


def _nom_de_dossier(nom):
    """Nom de société utilisable comme répertoire d'archive."""
    import re as _re

    return _re.sub(r'[^\w\-]+', '_', nom).strip('_')[:60] or 'dossier'


# --------------------------------------------------------------------------- #
# Reprise de balance
# --------------------------------------------------------------------------- #
@api_view(['POST'])
@permission_classes(BASE_PERMISSIONS)
def balance_import(request):
    """Reprise d'un dossier depuis une balance.

    Deux temps : sans ``confirm``, on décrit ce que l'import ferait ; avec, on
    l'écrit. Un import qui s'exécute d'abord et se raconte ensuite est un
    import qu'on n'ose pas relancer.
    """
    from apps.accounting.services import import_balance

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    fichier = request.FILES.get('file')
    if fichier is None:
        return Response({'error': 'Aucun fichier transmis.'},
                        status=status.HTTP_400_BAD_REQUEST)

    contenu = fichier.read()
    nom = (fichier.name or '').lower()
    if nom.endswith(('.xlsx', '.xls')):
        contenu = _xlsx_en_csv(contenu)
        if contenu is None:
            return Response(
                {'error': "Fichier Excel illisible. Enregistrez-le en CSV."},
                status=status.HTTP_400_BAD_REQUEST)

    try:
        lignes = import_balance.parse(contenu)
    except import_balance.BalanceImportError as exc:
        return Response({'error': 'Fichier non exploitable.', 'details': exc.errors},
                        status=status.HTTP_400_BAD_REQUEST)

    apercu = import_balance.preview(company, lignes)
    if request.data.get('confirm') not in ('1', 'true', True):
        return Response({'preview': apercu, 'applied': False})

    try:
        ouverture = date.fromisoformat(request.data['opening_date'])
    except (KeyError, ValueError):
        return Response({'error': "Date d'ouverture manquante ou invalide."},
                        status=status.HTTP_400_BAD_REQUEST)

    try:
        resultat = import_balance.apply(
            company, lignes, ouverture, user=request.user,
            create_missing=request.data.get('create_missing', True) not in ('0', 'false', False))
    except import_balance.BalanceImportError as exc:
        return Response({'error': 'Reprise refusée.', 'details': exc.errors},
                        status=status.HTTP_400_BAD_REQUEST)

    return Response({'preview': apercu, 'applied': True, 'result': resultat})


def _xlsx_en_csv(contenu):
    """Convertit la première feuille d'un classeur en CSV, ou None."""
    try:
        import io as _io

        from openpyxl import load_workbook
    except ImportError:
        return None

    try:
        classeur = load_workbook(_io.BytesIO(contenu), read_only=True, data_only=True)
        feuille = classeur[classeur.sheetnames[0]]
        tampon = _io.StringIO()
        import csv as _csv

        writer = _csv.writer(tampon, delimiter=';')
        for ligne in feuille.iter_rows(values_only=True):
            writer.writerow(['' if c is None else c for c in ligne])
        return tampon.getvalue()
    except Exception:   # noqa: BLE001 — classeur protégé, format exotique
        return None


class BudgetViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Enveloppes budgétaires et leur suivi."""

    serializer_class = BudgetSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['accounting.budgets']
    queryset = Budget.objects.prefetch_related('lines')
    filterset_fields = ['fiscal_year', 'is_active']
    ordering = ['-start_date']

    @action(detail=True, methods=['get'])
    def tracking(self, request, pk=None):
        """Consommé, engagé, disponible — ligne par ligne."""
        from apps.accounting.services import budget_tracking

        budget = self.get_object()
        borne = request.query_params.get('as_of')
        return Response(budget_tracking.track(
            budget, date.fromisoformat(borne) if borne else None))


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def budget_check(request):
    """Ce poste supporte-t-il cette dépense ?

    Interrogé avant d'engager une commande — au moment où la question se pose,
    et non à la lecture du compte de résultat un mois plus tard.
    """
    from apps.accounting.services import budget_tracking

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    compte = request.query_params.get('account')
    if not compte:
        return Response({'error': 'Compte requis.'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        montant = Decimal(str(request.query_params.get('amount') or 0))
    except Exception:   # noqa: BLE001
        return Response({'error': 'Montant invalide.'}, status=status.HTTP_400_BAD_REQUEST)

    return Response(budget_tracking.check_commitment(company, compte, montant))

# backend/apps/accounting/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter

from apps.accounting import views

router = DefaultRouter()
router.register(r'accounts', views.LedgerAccountViewSet, basename='ledger-account')
router.register(r'cash-accounts', views.CashAccountViewSet, basename='cash-account')
router.register(r'cash-entries', views.CashFlowEntryViewSet, basename='cash-entry')
router.register(r'document-requests', views.DocumentRequestViewSet,
                basename='document-request')
router.register(r'tax-adjustments', views.TaxAdjustmentViewSet,
                basename='tax-adjustment')
router.register(r'budgets', views.BudgetViewSet, basename='budget')
router.register(r'journal-entries', views.JournalEntryViewSet, basename='journal-entry')
router.register(r'bank-statements', views.BankStatementViewSet, basename='bank-statement')
router.register(r'fixed-assets', views.FixedAssetViewSet, basename='fixed-asset')

urlpatterns = [
    path('', include(router.urls)),
    path('sync/', views.sync_journal, name='accounting-sync'),
    path('journal-status/', views.journal_status, name='accounting-journal-status'),
    path('lock/', views.accounting_lock, name='accounting-lock'),
    path('closing/', views.fiscal_year_closing, name='accounting-closing'),

    # Rapports comptables tunisiens
    path('reports/vat-declaration/', views.vat_declaration, name='report-vat-declaration'),
    path('reports/monthly-tax/', views.monthly_tax_declaration, name='report-monthly-tax'),
    path('reports/monthly-tax/pdf/', views.monthly_tax_declaration_pdf, name='report-monthly-tax-pdf'),
    path('reports/tej-rs/', views.tej_rs_export, name='report-tej-rs'),
    path('reports/sales-journal/', views.sales_journal, name='report-sales-journal'),
    path('reports/trial-balance/', views.trial_balance, name='report-trial-balance'),
    path('reports/general-ledger/', views.general_ledger, name='report-general-ledger'),
    path('reports/income-statement/', views.income_statement, name='report-income-statement'),
    path('reports/income-statement-sce/', views.income_statement_sce, name='report-income-statement-sce'),
    path('reports/notes/', views.financial_notes, name='report-financial-notes'),
    path('reports/provisional-instalments/', views.provisional_instalments,
         name='report-provisional-instalments'),
    path('reports/employer-declaration/', views.employer_declaration,
         name='report-employer-declaration'),
    path('stock-variation/', views.stock_variation, name='accounting-stock-variation'),
    path('reports/balance-sheet/', views.balance_sheet, name='report-balance-sheet'),
    path('reports/partner-ledger/', views.partner_ledger, name='report-partner-ledger'),
    path('reports/aged-balance/', views.aged_balance, name='report-aged-balance'),
    path('reports/tax-report/', views.tax_report, name='report-tax-report'),
    path('reports/revenue-by-partner/', views.revenue_by_partner, name='report-revenue-by-partner'),
    path('reports/revenue-by-month/', views.revenue_by_month, name='report-revenue-by-month'),
    path('reports/unpaid-invoices/', views.unpaid_invoices, name='report-unpaid-invoices'),
    path('reports/unpaid-by-team/', views.unpaid_by_team, name='report-unpaid-by-team'),
    path('reports/cashflow-forecast/', views.cashflow_forecast, name='report-cashflow-forecast'),
    path('reports/cash-flow-statement/', views.cash_flow_statement,
         name='report-cash-flow-statement'),
    path('reports/tax-result/', views.tax_result, name='report-tax-result'),
    # Liasse fiscale : contrôle préalable, puis production des six XML.
    path('reports/liasse/', views.liasse_preview, name='report-liasse'),
    path('reports/liasse/export/', views.liasse_export, name='report-liasse-export'),
    path('reports/fec/', views.fec_export, name='report-fec'),
    path('reports/batch-export/', views.batch_export, name='report-batch-export'),
    # Vue cabinet : traverse les sociétés (voir firm_dossiers).
    path('firm/dossiers/', views.firm_dossiers, name='firm-dossiers'),
    path('firm/calendar/', views.firm_calendar, name='firm-calendar'),
    path('firm/checks/', views.firm_checks, name='firm-checks'),
    path('firm/batch-export/', views.firm_batch_export, name='firm-batch-export'),
    path('closing-checks/', views.closing_checks, name='closing-checks'),
    path('balance-import/', views.balance_import, name='balance-import'),
    path('budget-check/', views.budget_check, name='budget-check'),
    path('reports/export/', views.export_report, name='report-export'),

    # Calendrier des échéances légales (widget du tableau de bord)
    path('deadlines/', views.fiscal_deadlines, name='fiscal-deadlines'),
    path('deadlines/mark/', views.mark_fiscal_deadline, name='fiscal-deadlines-mark'),
]

import React, { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { RefreshCw, FileSpreadsheet, Download, ChevronDown, X, Check } from 'lucide-react'
import apiService from '../../services/api'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'
import BankReconciliation from './BankReconciliation'
import CashflowForecast from './CashflowForecast'
import LiassePage from './LiassePage'
import BudgetsPage from './BudgetsPage'
import MonthlyTaxDeclaration from './MonthlyTaxDeclaration'
import JournalEntries from './JournalEntries'
import FixedAssets from './FixedAssets'
import FinancialNotes from './FinancialNotes'

// Format a number as Tunisian Dinars: 1 234,567 DT (3 decimals = millimes)
const fmtTND = formatDT

const today = new Date()
const iso = (d: Date) => d.toISOString().slice(0, 10)
const yearStart = `${today.getFullYear()}-01-01`

type TabKey = 'vat' | 'monthly' | 'sales' | 'balance' | 'ledger' | 'income' | 'bilan'
  | 'partners' | 'aged' | 'tax' | 'rev_client' | 'rev_month' | 'unpaid' | 'unpaid_team' | 'bank' | 'cashflow' | 'entries' | 'assets' | 'resultat_sce' | 'notes' | 'liasse' | 'budgets'

const TAB_KEYS: TabKey[] = ['vat', 'monthly', 'sales', 'entries', 'balance', 'ledger', 'income', 'resultat_sce', 'bilan', 'notes', 'assets', 'partners', 'aged', 'tax', 'rev_client', 'rev_month', 'unpaid', 'unpaid_team', 'bank', 'cashflow', 'budgets', 'liasse']

// Onglets où un filtre par client est utile.
const CLIENT_TABS: TabKey[] = ['partners', 'aged', 'rev_client', 'unpaid', 'unpaid_team', 'ledger']

// Onglets dont le PDF sait se replier sur une synthèse quand le détail déborde
// (cf. build_tables côté serveur) : ce sont les seuls où le choix « détail
// ligne à ligne » change quelque chose.
const SUMMARY_TABS: TabKey[] = ['sales', 'ledger', 'entries', 'unpaid']

const AccountingPage: React.FC = () => {
  const { t } = useTranslation()
  // ?tab=… permet d'arriver directement sur le bon rapport (liens du tableau
  // de bord, notamment les échéances légales).
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedTab = searchParams.get('tab') as TabKey | null
  const [tab, setTab] = useState<TabKey>(
    requestedTab && TAB_KEYS.includes(requestedTab) ? requestedTab : 'vat'
  )
  const [loading, setLoading] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState<string | null>(null)

  // Détail des mouvements d'un client (drill-down du Livre des tiers).
  const [partnerDetail, setPartnerDetail] = useState<any | null>(null)
  const [partnerDetailLoading, setPartnerDetailLoading] = useState(false)

  // Period controls
  const [year, setYear] = useState(today.getFullYear())
  const [month, setMonth] = useState(today.getMonth() + 1)
  // État par mois : mois détaillé facture par facture (0 = toute l'année).
  const [revMonth, setRevMonth] = useState(today.getMonth() + 1)
  const [dateFrom, setDateFrom] = useState(yearStart)
  const [dateTo, setDateTo] = useState(iso(today))
  const [asOf, setAsOf] = useState(iso(today))

  // Impayés : période optionnelle (vide = tous les impayés, toutes dates).
  const [unpaidFrom, setUnpaidFrom] = useState('')
  const [unpaidTo, setUnpaidTo] = useState('')

  // Filtre par client (IDs) sur les rapports par tiers. Vide = tous les clients.
  // Filtre l'affichage et est transmis à l'export.
  const [selectedClients, setSelectedClients] = useState<number[]>([])

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      let res
      if (tab === 'vat') res = await apiService.getVatDeclaration(year, month)
      else if (tab === 'sales') res = await apiService.getSalesJournal(dateFrom, dateTo)
      else if (tab === 'balance') res = await apiService.getTrialBalance(dateFrom, dateTo)
      else if (tab === 'ledger') res = await apiService.getGeneralLedger(dateFrom, dateTo)
      else if (tab === 'income') res = await apiService.getIncomeStatement(dateFrom, dateTo)
      else if (tab === 'resultat_sce') res = await apiService.getIncomeStatementSce(dateFrom, dateTo)
      else if (tab === 'bilan') res = await apiService.getBalanceSheet(asOf)
      else if (tab === 'partners') res = await apiService.getPartnerLedger(dateFrom, dateTo)
      else if (tab === 'aged') res = await apiService.getAgedBalance(asOf)
      else if (tab === 'tax') res = await apiService.getTaxReport(dateFrom, dateTo)
      else if (tab === 'rev_client') res = await apiService.getRevenueByPartner(dateFrom, dateTo)
      else if (tab === 'rev_month') res = await apiService.getRevenueByMonth(year, revMonth)
      else if (tab === 'unpaid') res = await apiService.getUnpaidInvoices(unpaidFrom, unpaidTo)
      else if (tab === 'unpaid_team') res = await apiService.getUnpaidByTeam(unpaidFrom, unpaidTo)
      setData(res)
    } catch (e: any) {
      setError(e?.response?.data?.error || t('accounting.errors.loadReport'))
      setData(null)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setSelectedClients([])  // la sélection client ne vaut que pour le rapport courant
    setPartnerDetail(null)
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab])

  // La page reste montée d'une navigation à l'autre : sans cet effet, un lien
  // « /accounting?tab=monthly » depuis le tableau de bord n'ouvrirait pas
  // l'onglet demandé si l'on s'y trouve déjà.
  useEffect(() => {
    if (requestedTab && TAB_KEYS.includes(requestedTab) && requestedTab !== tab) {
      setTab(requestedTab)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestedTab])

  // Ouvre le détail chronologique des mouvements d'un client (Livre des tiers).
  const openPartnerDetail = async (partnerId: number) => {
    setPartnerDetailLoading(true)
    setError(null)
    try {
      const res = await apiService.getPartnerLedger(dateFrom, dateTo, String(partnerId))
      setPartnerDetail(res)
    } catch (e: any) {
      setError(e?.response?.data?.error || t('accounting.errors.loadPartner'))
    } finally {
      setPartnerDetailLoading(false)
    }
  }

  const currentParams = (): Record<string, any> => {
    // L'export ne reprend que les clients sélectionnés (vide = tous).
    const partners = CLIENT_TABS.includes(tab) && selectedClients.length > 0
      ? { partners: selectedClients.join(',') }
      : {}
    if (tab === 'vat') return { year, month }
    if (tab === 'rev_month') return { year, month: revMonth || undefined }
    if (tab === 'bilan' || tab === 'aged') return { as_of: asOf, ...partners }
    if (tab === 'unpaid' || tab === 'unpaid_team') return { date_from: unpaidFrom || undefined, date_to: unpaidTo || undefined, ...partners }
    return { date_from: dateFrom, date_to: dateTo, ...partners }
  }

  // Un export de grand livre met plusieurs secondes à se construire côté
  // serveur. Sans témoin d'activité, le bouton semblait ne rien faire : on
  // recliquait, on relançait le calcul, et on concluait que l'export était
  // cassé. Le format en cours sert d'état pour désactiver les deux boutons.
  const [exporting, setExporting] = useState<'xlsx' | 'pdf' | null>(null)

  // Coché par défaut : ce qu'on attend d'un export d'encours, c'est la liste des
  // factures. Décoché, on repasse à l'arbitrage automatique du serveur (détail
  // tant qu'il tient, synthèse au-delà de ~1200 lignes) ; coché, le détail sort
  // quel que soit le volume, borné par le plafond dur de 5000 lignes.
  const [pdfDetail, setPdfDetail] = useState(true)

  const handleExport = async (fmt: 'xlsx' | 'pdf') => {
    setExporting(fmt)
    setError(null)
    try {
      const params = currentParams()
      if (fmt === 'pdf' && pdfDetail && SUMMARY_TABS.includes(tab)) params.detail = 1
      await apiService.exportAccountingReport(tab, fmt, params)
    } catch (e: any) {
      const message = await apiService.readBlobError(e)
      setError(message || t('accounting.errors.export'))
    } finally {
      setExporting(null)
    }
  }

  const handleSync = async () => {
    setSyncing(true)
    setError(null)
    try {
      const res = await apiService.syncAccounting()
      if (res.errors?.length) setError(res.errors.join(' • '))
      await load()
    } catch (e: any) {
      setError(e?.response?.data?.error || t('accounting.errors.sync'))
    } finally {
      setSyncing(false)
    }
  }

  // Liste des clients du rapport courant (pour le sélecteur multi-clients).
  // Le Grand livre expose les tiers via accounts[].movements[], les autres via rows[].
  const clientOptions: { id: number; name: string }[] = (() => {
    if (!CLIENT_TABS.includes(tab) || !data) return []
    const src: any[] = tab === 'ledger'
      ? (data.accounts || []).flatMap((a: any) => a.movements || [])
      : (data.rows || [])
    return Array.from(
      new Map(
        src
          .filter((r: any) => r.partner_id != null)
          .map((r: any) => [r.partner_id as number, r.partner as string])
      ).entries()
    ).map(([id, name]) => ({ id: id as number, name: name as string }))
  })()

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t('accounting.title')}</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">{t('accounting.subtitle')}</p>
        </div>
        <button
          onClick={handleSync}
          disabled={syncing}
          className="inline-flex items-center gap-2 px-4 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700 disabled:opacity-50"
        >
          <RefreshCw className={`w-4 h-4 ${syncing ? 'animate-spin' : ''}`} />
          {syncing ? t('accounting.syncing') : t('accounting.sync')}
        </button>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-gray-700 flex flex-wrap gap-1">
        {TAB_KEYS.map((key) => (
          <button
            key={key}
            onClick={() => { setTab(key); setSearchParams({ tab: key }, { replace: true }) }}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${
              tab === key
                ? 'border-brand-600 text-brand-600 dark:border-brand-500 dark:text-brand-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200'
            }`}
          >
            {t(`accounting.tabs.${key}`)}
          </button>
        ))}
      </div>

      {/* Period controls */}
      {tab !== 'bank' && tab !== 'cashflow' && tab !== 'monthly' && tab !== 'entries' && tab !== 'assets' && tab !== 'notes' && tab !== 'liasse' && tab !== 'budgets' && (
      <div className="flex flex-wrap items-end gap-3 bg-gray-50 dark:bg-gray-800 p-4 rounded-lg">
        {tab === 'vat' && (
          <>
            <Field label={t('accounting.fields.year')}>
              <input type="number" value={year} onChange={(e) => setYear(+e.target.value)} className="input" />
            </Field>
            <Field label={t('accounting.fields.month')}>
              <select value={month} onChange={(e) => setMonth(+e.target.value)} className="input">
                {Array.from({ length: 12 }, (_, i) => (
                  <option key={i + 1} value={i + 1}>{i + 1}</option>
                ))}
              </select>
            </Field>
          </>
        )}
        {(tab === 'sales' || tab === 'balance' || tab === 'ledger' || tab === 'income'
          || tab === 'partners' || tab === 'tax' || tab === 'rev_client'
          || tab === 'resultat_sce') && (
          <>
            <Field label={t('accounting.fields.from')}><input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="input" /></Field>
            <Field label={t('accounting.fields.to')}><input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="input" /></Field>
          </>
        )}
        {(tab === 'bilan' || tab === 'aged') && (
          <Field label={t('accounting.fields.to')}><input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} className="input" /></Field>
        )}
        {tab === 'rev_month' && (
          <>
            <Field label={t('accounting.fields.year')}><input type="number" value={year} onChange={(e) => setYear(+e.target.value)} className="input" /></Field>
            <Field label={t('accounting.fields.month')}>
              <select value={revMonth} onChange={(e) => setRevMonth(+e.target.value)} className="input">
                <option value={0}>{t('accounting.allYear')}</option>
                {(t('accounting.monthsFull', { returnObjects: true }) as string[]).map((name, i) => (
                  <option key={i + 1} value={i + 1}>{name}</option>
                ))}
              </select>
            </Field>
          </>
        )}
        {(tab === 'unpaid' || tab === 'unpaid_team') && (
          <>
            <Field label={t('accounting.fields.fromOpt')}><input type="date" value={unpaidFrom} onChange={(e) => setUnpaidFrom(e.target.value)} className="input" /></Field>
            <Field label={t('accounting.fields.toOpt')}><input type="date" value={unpaidTo} onChange={(e) => setUnpaidTo(e.target.value)} className="input" /></Field>
          </>
        )}
        {CLIENT_TABS.includes(tab) && (
          <Field label={t('accounting.fields.clients')}>
            <div className="flex items-center gap-2">
              <ClientMultiSelect
                options={clientOptions}
                selected={selectedClients}
                onChange={setSelectedClients}
              />
              {selectedClients.length > 0 && (
                <button
                  type="button"
                  onClick={() => setSelectedClients([])}
                  className="text-xs text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-200 underline whitespace-nowrap"
                >
                  {t('accounting.reset')}
                </button>
              )}
            </div>
          </Field>
        )}
        <button onClick={load} className="px-4 py-2 bg-gray-800 text-white rounded-lg hover:bg-gray-900">
          {t('accounting.generate')}
        </button>
        <div className="ml-auto flex items-center gap-3">
          {SUMMARY_TABS.includes(tab) && (
            <label
              className="flex items-center gap-2 text-sm text-gray-600 dark:text-gray-300 cursor-pointer"
              title={t('accounting.pdfDetailHint')}
            >
              <input
                type="checkbox"
                checked={pdfDetail}
                onChange={(e) => setPdfDetail(e.target.checked)}
                data-testid="export-pdf-detail"
                className="rounded border-gray-300 text-brand-600 focus:ring-brand-500"
              />
              {t('accounting.pdfDetail')}
            </label>
          )}
          <button
            onClick={() => handleExport('xlsx')}
            disabled={exporting !== null}
            data-testid="export-xlsx"
            className="inline-flex items-center gap-1 px-3 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-50 text-sm"
          >
            {exporting === 'xlsx'
              ? <RefreshCw className="w-4 h-4 animate-spin" />
              : <Download className="w-4 h-4" />} Excel
          </button>
          <button
            onClick={() => handleExport('pdf')}
            disabled={exporting !== null}
            data-testid="export-pdf"
            className="inline-flex items-center gap-1 px-3 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 disabled:opacity-50 text-sm"
          >
            {exporting === 'pdf'
              ? <RefreshCw className="w-4 h-4 animate-spin" />
              : <Download className="w-4 h-4" />} PDF
          </button>
        </div>
      </div>
      )}

      {error && <div className="bg-red-50 text-red-700 px-4 py-3 rounded-lg text-sm">{error}</div>}

      {tab === 'entries' ? (
        <JournalEntries />
      ) : tab === 'assets' ? (
        <FixedAssets />
      ) : tab === 'notes' ? (
        <FinancialNotes dateFrom={dateFrom} dateTo={dateTo} />
      ) : tab === 'bank' ? (
        <BankReconciliation />
      ) : tab === 'monthly' ? (
        <MonthlyTaxDeclaration />
      ) : tab === 'cashflow' ? (
        <CashflowForecast />
      ) : tab === 'budgets' ? (
        <BudgetsPage />
      ) : tab === 'liasse' ? (
        <LiassePage />
      ) : loading || partnerDetailLoading ? (
        <div className="flex items-center justify-center py-16 text-gray-400">
          <FileSpreadsheet className="w-5 h-5 mr-2 animate-pulse" /> {t('common.loading')}
        </div>
      ) : tab === 'partners' && partnerDetail ? (
        <PartnerMovements
          detail={partnerDetail}
          onBack={() => setPartnerDetail(null)}
          onExport={(fmt) => apiService.exportAccountingReport('partner_detail', fmt, {
            date_from: dateFrom, date_to: dateTo, partner: partnerDetail.partner_id,
          })}
        />
      ) : (
        data && <ReportView tab={tab} data={data} selectedClients={selectedClients} onSelectPartner={openPartnerDetail} />
      )}
    </div>
  )
}

// Détail chronologique des mouvements d'un client (drill-down du Livre des tiers).
const PartnerMovements: React.FC<{ detail: any; onBack: () => void; onExport: (fmt: 'xlsx' | 'pdf') => void }> = ({ detail, onBack, onExport }) => {
  const { t } = useTranslation()
  return (
  <div className="space-y-3">
    <div className="flex items-center justify-between">
      <button onClick={onBack} className="text-sm text-brand-600 dark:text-brand-400 hover:underline">{t('accounting.backToPartners')}</button>
      <div className="flex gap-2">
        <button onClick={() => onExport('xlsx')} className="inline-flex items-center gap-1 px-3 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 text-sm">
          <Download className="w-4 h-4" /> Excel
        </button>
        <button onClick={() => onExport('pdf')} className="inline-flex items-center gap-1 px-3 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 text-sm">
          <Download className="w-4 h-4" /> PDF
        </button>
      </div>
    </div>
    <Card title={t('accounting.partnerMovements', { partner: detail.partner, company: detail.company })}>
      <table className="w-full">
        <thead className="bg-gray-50"><tr>
          <Th>{t('accounting.cols.date')}</Th><Th>{t('accounting.cols.journal')}</Th><Th>{t('accounting.cols.voucher')}</Th><Th>{t('accounting.cols.account')}</Th><Th>{t('accounting.cols.label')}</Th>
          <Th right>{t('accounting.cols.debit')}</Th><Th right>{t('accounting.cols.credit')}</Th><Th right>{t('accounting.cols.balance')}</Th>
        </tr></thead>
        <tbody className="divide-y divide-gray-100">
          {detail.movements?.map((m: any, i: number) => (
            <tr key={i}>
              <Td>{formatDate(m.date)}</Td><Td>{m.journal}</Td><Td>{m.entry_number}</Td><Td>{m.account}</Td><Td>{m.label}</Td>
              <Td right>{fmtTND(m.debit)}</Td><Td right>{fmtTND(m.credit)}</Td><Td right bold>{fmtTND(m.running_balance)}</Td>
            </tr>
          ))}
        </tbody>
        <tfoot className="bg-gray-50 font-semibold"><tr>
          <Td>{t('accounting.totals')}</Td><Td>—</Td><Td>—</Td><Td>—</Td><Td>—</Td>
          <Td right>{fmtTND(detail.total_debit)}</Td><Td right>{fmtTND(detail.total_credit)}</Td><Td right>{fmtTND(detail.balance)}</Td>
        </tr></tfoot>
      </table>
      {(!detail.movements || detail.movements.length === 0) && (
        <div className="text-center py-8 text-gray-400">{t('accounting.noMovements')}</div>
      )}
    </Card>
  </div>
  )
}

const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <label className="flex flex-col text-xs text-gray-600 dark:text-gray-400 gap-1">
    {label}
    {children}
  </label>
)

const Th: React.FC<{ children: React.ReactNode; right?: boolean }> = ({ children, right }) => (
  <th className={`px-3 py-2 text-xs font-semibold text-gray-600 dark:text-gray-400 uppercase ${right ? 'text-right' : 'text-left'}`}>{children}</th>
)
const Td: React.FC<{ children: React.ReactNode; right?: boolean; bold?: boolean }> = ({ children, right, bold }) => (
  <td className={`px-3 py-2 text-sm text-gray-900 dark:text-gray-150 ${right ? 'text-right tabular-nums' : ''} ${bold ? 'font-semibold text-gray-950 dark:text-white' : ''}`}>{children}</td>
)

const Card: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
  <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden">
    <div className="px-4 py-3 border-b border-gray-100 dark:border-gray-700 font-semibold text-gray-800 dark:text-white">{title}</div>
    {children}
  </div>
)

const ReportView: React.FC<{ tab: TabKey; data: any; selectedClients?: number[]; onSelectPartner?: (id: number) => void }> = ({ tab, data, selectedClients, onSelectPartner }) => {
  const { t } = useTranslation()
  // Filtre d'affichage par clients sélectionnés (vide = tous).
  const sel = new Set(selectedClients || [])
  const matchPartner = (partnerId: any) => sel.size === 0 || sel.has(partnerId)

  if (tab === 'vat') {
    return (
      <Card title={t('accounting.vatTitle', { month: data.period?.month, year: data.period?.year, company: data.company })}>
        <table className="w-full">
          <thead className="bg-gray-50"><tr><Th>{t('accounting.cols.rate')}</Th><Th right>{t('accounting.cols.taxableBase')}</Th><Th right>{t('accounting.cols.vat')}</Th></tr></thead>
          <tbody className="divide-y divide-gray-100">
            {data.taxable_base_by_rate?.map((r: any, i: number) => (
              <tr key={i}><Td>{r.rate_label}</Td><Td right>{fmtTND(r.base)}</Td><Td right>{fmtTND(r.vat)}</Td></tr>
            ))}
          </tbody>
        </table>
        <div className="p-4 grid grid-cols-2 md:grid-cols-3 gap-3 bg-gray-50 dark:bg-gray-900 text-sm">
          <Stat label={t('accounting.vat.totalHt')} value={fmtTND(data.total_ht)} />
          <Stat label={t('accounting.vat.vatCollected')} value={fmtTND(data.vat_collected)} />
          <Stat label={t('accounting.vat.vatDeductible')} value={fmtTND(data.vat_deductible)} />
          <Stat label={t('accounting.vat.fodec')} value={fmtTND(data.fodec_collected)} />
          <Stat label={t('accounting.vat.stampDuty')} value={fmtTND(data.stamp_duty)} />
          <Stat label={t('accounting.vat.vatDue')} value={fmtTND(data.vat_due)} highlight />
        </div>
      </Card>
    )
  }

  if (tab === 'sales') {
    return (
      <Card title={t('accounting.salesTitle', { company: data.company })}>
        <table className="w-full">
          <thead className="bg-gray-50"><tr><Th>{t('accounting.cols.date')}</Th><Th>{t('accounting.cols.invoiceNo')}</Th><Th>{t('accounting.cols.client')}</Th><Th right>{t('accounting.cols.ht')}</Th><Th right>{t('accounting.cols.vat')}</Th><Th right>{t('accounting.cols.stamp')}</Th><Th right>{t('accounting.cols.ttc')}</Th></tr></thead>
          <tbody className="divide-y divide-gray-100">
            {data.rows?.map((r: any, i: number) => (
              <tr key={i}>
                <Td>{formatDate(r.date)}</Td><Td>{r.invoice_number}</Td><Td>{r.client}</Td>
                <Td right>{fmtTND(r.ht)}</Td><Td right>{fmtTND(r.vat)}</Td><Td right>{fmtTND(r.stamp)}</Td><Td right bold>{fmtTND(r.ttc)}</Td>
              </tr>
            ))}
          </tbody>
          <tfoot className="bg-gray-50 font-semibold">
            <tr><Td>{t('accounting.totals')}</Td><Td>—</Td><Td>—</Td><Td right>{fmtTND(data.totals?.ht)}</Td><Td right>{fmtTND(data.totals?.vat)}</Td><Td right>{fmtTND(data.totals?.stamp)}</Td><Td right>{fmtTND(data.totals?.ttc)}</Td></tr>
          </tfoot>
        </table>
      </Card>
    )
  }

  if (tab === 'balance') {
    return (
      <Card title={t('accounting.balanceTitle', { company: data.company })}>
        <table className="w-full">
          <thead className="bg-gray-50"><tr><Th>{t('accounting.cols.account')}</Th><Th>{t('accounting.cols.name')}</Th><Th right>{t('accounting.cols.debit')}</Th><Th right>{t('accounting.cols.credit')}</Th><Th right>{t('accounting.cols.balanceD')}</Th><Th right>{t('accounting.cols.balanceC')}</Th></tr></thead>
          <tbody className="divide-y divide-gray-100">
            {data.rows?.map((r: any, i: number) => (
              <tr key={i}>
                <Td>{r.code}</Td><Td>{r.name}</Td>
                <Td right>{fmtTND(r.debit)}</Td><Td right>{fmtTND(r.credit)}</Td>
                <Td right>{fmtTND(r.balance_debit)}</Td><Td right>{fmtTND(r.balance_credit)}</Td>
              </tr>
            ))}
          </tbody>
          <tfoot className="bg-gray-50 font-semibold">
            <tr><Td>{t('accounting.totals')}</Td><Td>{data.totals?.is_balanced ? t('accounting.balanced') : t('accounting.unbalanced')}</Td><Td right>{fmtTND(data.totals?.debit)}</Td><Td right>{fmtTND(data.totals?.credit)}</Td><Td>—</Td><Td>—</Td></tr>
          </tfoot>
        </table>
      </Card>
    )
  }

  if (tab === 'ledger') {
    const r3 = (n: number) => Math.round(n * 1000) / 1000
    // Filtre par client : ne garde que les mouvements du/des tiers sélectionnés
    // et recalcule le solde courant + le solde du compte sur ces seuls mouvements.
    const accounts = (data.accounts || [])
      .map((acc: any) => {
        const movements = (acc.movements || []).filter((m: any) => matchPartner(m.partner_id))
        if (sel.size === 0) return acc
        let bal = 0
        const recomputed = movements.map((m: any) => {
          bal = r3(bal + (m.debit || 0) - (m.credit || 0))
          return { ...m, running_balance: bal }
        })
        return { ...acc, movements: recomputed, balance: bal }
      })
      .filter((acc: any) => (acc.movements?.length || 0) > 0)
    return (
      <div className="space-y-4">
        {sel.size > 0 && (
          <p className="text-xs text-gray-500 dark:text-gray-400">{t('accounting.ledgerFiltered', { count: sel.size })}</p>
        )}
        {accounts.map((acc: any) => (
          <Card key={acc.code} title={t('accounting.ledgerTitle', { code: acc.code, name: acc.name, balance: fmtTND(acc.balance) })}>
            <table className="w-full">
              <thead className="bg-gray-50"><tr><Th>{t('accounting.cols.date')}</Th><Th>{t('accounting.cols.journal')}</Th><Th>{t('accounting.cols.voucher')}</Th><Th>{t('accounting.cols.partner')}</Th><Th>{t('accounting.cols.label')}</Th><Th right>{t('accounting.cols.debit')}</Th><Th right>{t('accounting.cols.credit')}</Th><Th right>{t('accounting.cols.balance')}</Th></tr></thead>
              <tbody className="divide-y divide-gray-100">
                {acc.movements?.map((m: any, i: number) => (
                  <tr key={i}>
                    <Td>{formatDate(m.date)}</Td><Td>{m.journal}</Td><Td>{m.entry_number}</Td><Td>{m.partner || '—'}</Td><Td>{m.label}</Td>
                    <Td right>{fmtTND(m.debit)}</Td><Td right>{fmtTND(m.credit)}</Td><Td right>{fmtTND(m.running_balance)}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        ))}
        {accounts.length === 0 && <Empty />}
      </div>
    )
  }

  if (tab === 'income') {
    return (
      <Card title={t('accounting.incomeTitle', { company: data.company })}>
        <div className="grid md:grid-cols-2 gap-0 divide-x divide-gray-100">
          <Section title={t('accounting.produits')} rows={data.produits} total={data.total_produits} />
          <Section title={t('accounting.charges')} rows={data.charges} total={data.total_charges} />
        </div>
        <div className="p-4 bg-gray-50 dark:bg-gray-900 flex justify-between font-semibold dark:text-white">
          <span>{t('accounting.netResult', { type: data.resultat_type })}</span>
          <span className={data.resultat_net >= 0 ? 'text-green-600' : 'text-red-600'}>{fmtTND(data.resultat_net)}</span>
        </div>
      </Card>
    )
  }

  if (tab === 'partners') {
    return (
      <Card title={t('accounting.partnersTitle', { company: data.company })}>
        <p className="px-4 pt-3 text-xs text-gray-400 dark:text-gray-500">{t('accounting.partnersHint')}</p>
        <table className="w-full">
          <thead className="bg-gray-50"><tr><Th>{t('accounting.cols.partner')}</Th><Th right>{t('accounting.cols.debit')}</Th><Th right>{t('accounting.cols.credit')}</Th><Th right>{t('accounting.cols.balance')}</Th></tr></thead>
          <tbody className="divide-y divide-gray-100">
            {data.rows?.filter((r: any) => matchPartner(r.partner_id)).map((r: any, i: number) => (
              <tr
                key={i}
                onClick={() => r.partner_id != null && onSelectPartner?.(r.partner_id)}
                className="cursor-pointer hover:bg-brand-50 dark:hover:bg-brand-800/20"
              >
                <Td><span className="text-brand-700 hover:underline">{r.partner}</span></Td>
                <Td right>{fmtTND(r.debit)}</Td><Td right>{fmtTND(r.credit)}</Td><Td right bold>{fmtTND(r.balance)}</Td>
              </tr>
            ))}
          </tbody>
        </table>
        {(!data.rows || data.rows.length === 0) && <Empty />}
      </Card>
    )
  }

  if (tab === 'aged') {
    const labels: Record<string, string> = { not_due: t('accounting.buckets.not_due'), d0_30: t('accounting.buckets.d0_30'), d31_60: t('accounting.buckets.d31_60'), d61_90: t('accounting.buckets.d61_90'), d90_plus: t('accounting.buckets.d90_plus') }
    return (
      <Card title={t('accounting.agedTitle', { asOf: formatDate(data.as_of), company: data.company })}>
        <table className="w-full">
          <thead className="bg-gray-50"><tr>
            <Th>{t('accounting.cols.partner')}</Th>
            {data.buckets?.map((b: string) => <Th key={b} right>{labels[b] || b}</Th>)}
            <Th right>{t('accounting.total')}</Th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {data.rows?.filter((r: any) => matchPartner(r.partner_id)).map((r: any, i: number) => (
              <tr key={i}>
                <Td>{r.partner}</Td>
                {data.buckets?.map((b: string) => <Td key={b} right>{fmtTND(r[b])}</Td>)}
                <Td right bold>{fmtTND(r.total)}</Td>
              </tr>
            ))}
          </tbody>
          <tfoot className="bg-gray-50 font-semibold"><tr>
            <Td>{t('accounting.totals')}</Td>
            {data.buckets?.map((b: string) => <Td key={b} right>{fmtTND(data.totals?.[b])}</Td>)}
            <Td right>{fmtTND(data.totals?.total)}</Td>
          </tr></tfoot>
        </table>
        {(!data.rows || data.rows.length === 0) && <Empty />}
      </Card>
    )
  }

  if (tab === 'tax') {
    return (
      <Card title={t('accounting.taxTitle', { company: data.company })}>
        <table className="w-full">
          <thead className="bg-gray-50"><tr><Th>{t('accounting.cols.account')}</Th><Th>{t('accounting.cols.name')}</Th><Th right>{t('accounting.cols.debit')}</Th><Th right>{t('accounting.cols.credit')}</Th><Th right>{t('accounting.cols.balance')}</Th></tr></thead>
          <tbody className="divide-y divide-gray-100">
            {data.rows?.map((r: any, i: number) => (
              <tr key={i}><Td>{r.code}</Td><Td>{r.name}</Td><Td right>{fmtTND(r.debit)}</Td><Td right>{fmtTND(r.credit)}</Td><Td right bold>{fmtTND(r.balance)}</Td></tr>
            ))}
          </tbody>
          <tfoot className="bg-gray-50 font-semibold"><tr><Td>{t('accounting.netTaxes')}</Td><Td>—</Td><Td right>{fmtTND(data.totals?.debit)}</Td><Td right>{fmtTND(data.totals?.credit)}</Td><Td right>{fmtTND(data.totals?.net)}</Td></tr></tfoot>
        </table>
      </Card>
    )
  }

  if (tab === 'rev_client') {
    return (
      <Card title={t('accounting.revClientTitle', { company: data.company })}>
        <table className="w-full">
          <thead className="bg-gray-50"><tr><Th>{t('accounting.cols.client')}</Th><Th right>{t('accounting.cols.invoiceCount')}</Th><Th right>{t('accounting.cols.revHt')}</Th><Th right>{t('accounting.cols.revTtc')}</Th></tr></thead>
          <tbody className="divide-y divide-gray-100">
            {data.rows?.filter((r: any) => matchPartner(r.partner_id)).map((r: any, i: number) => (
              <tr key={i}><Td>{r.partner}</Td><Td right>{r.count}</Td><Td right>{fmtTND(r.ht)}</Td><Td right bold>{fmtTND(r.ttc)}</Td></tr>
            ))}
          </tbody>
          <tfoot className="bg-gray-50 font-semibold"><tr><Td>{t('accounting.totals')}</Td><Td right>{data.totals?.count}</Td><Td right>{fmtTND(data.totals?.ht)}</Td><Td right>{fmtTND(data.totals?.ttc)}</Td></tr></tfoot>
        </table>
      </Card>
    )
  }

  if (tab === 'rev_month') {
    const monthNames = t('accounting.months', { returnObjects: true }) as string[]
    return (
      <div className="space-y-4">
      <Card title={t('accounting.revMonthTitle', { company: data.company, year: data.year })}>
        <table className="w-full">
          <thead className="bg-gray-50"><tr><Th>{t('accounting.cols.monthCol')}</Th><Th right>{t('accounting.cols.invoiceCount')}</Th><Th right>{t('accounting.cols.revHt')}</Th><Th right>{t('accounting.cols.revTtc')}</Th></tr></thead>
          <tbody className="divide-y divide-gray-100">
            {data.months?.map((m: any) => (
              <tr key={m.month}><Td>{monthNames[m.month - 1]}</Td><Td right>{m.count}</Td><Td right>{fmtTND(m.ht)}</Td><Td right>{fmtTND(m.ttc)}</Td></tr>
            ))}
          </tbody>
          <tfoot className="bg-gray-50 font-semibold"><tr><Td>{t('accounting.totalYear', { year: data.year })}</Td><Td right>{data.totals?.count}</Td><Td right>{fmtTND(data.totals?.ht)}</Td><Td right>{fmtTND(data.totals?.ttc)}</Td></tr></tfoot>
        </table>
      </Card>
      <RevMonthDetail data={data} />
      </div>
    )
  }

  if (tab === 'unpaid_team') {
    return <UnpaidByTeam data={data} matchPartner={matchPartner} />
  }

  if (tab === 'unpaid') {
    const groups = (data.rows || []).filter((g: any) => matchPartner(g.partner_id))
    const statusLabel: Record<string, string> = {
      sent: t('accounting.unpaid.status.sent'), overdue: t('accounting.unpaid.status.overdue'), partially_paid: t('accounting.unpaid.status.partially_paid'), draft: t('accounting.unpaid.status.draft'),
    }
    return (
      <div className="space-y-4">
        <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg px-4 py-3 flex flex-wrap items-center gap-x-8 gap-y-2">
          <div>
            <div className="text-xs text-gray-500 dark:text-gray-400">{t('accounting.unpaid.totalDue')}</div>
            <div className="text-xl font-bold text-red-600 dark:text-red-500">{fmtTND(data.totals?.remaining)}</div>
          </div>
          <div>
            <div className="text-xs text-gray-500 dark:text-gray-400">{t('accounting.unpaid.unpaidInvoices')}</div>
            <div className="text-lg font-semibold text-gray-800 dark:text-white">{data.totals?.count ?? 0}</div>
          </div>
          <div>
            <div className="text-xs text-gray-500 dark:text-gray-400">{t('accounting.unpaid.clientsConcerned')}</div>
            <div className="text-lg font-semibold text-gray-800 dark:text-white">{groups.length}</div>
          </div>
          <div className="ml-auto text-xs text-gray-400 dark:text-gray-500">{t('accounting.unpaid.asOf', { date: formatDate(data.as_of) })}</div>
        </div>

        {groups.map((g: any) => (
          <Card key={g.partner_id} title={t('accounting.unpaid.groupTitle', { partner: g.partner, total: fmtTND(g.total), count: g.count })}>
            <table className="w-full">
              <thead className="bg-gray-50"><tr>
                <Th>{t('accounting.cols.invoiceNo')}</Th><Th>{t('accounting.cols.date')}</Th><Th>{t('accounting.cols.dueDate')}</Th><Th right>{t('accounting.cols.overdueDays')}</Th>
                <Th>{t('accounting.cols.status')}</Th><Th right>{t('accounting.total')}</Th><Th right>{t('accounting.cols.paid')}</Th><Th right>{t('accounting.cols.remaining')}</Th>
              </tr></thead>
              <tbody className="divide-y divide-gray-100">
                {g.invoices?.map((inv: any, i: number) => (
                  <tr key={i}>
                    <Td>{inv.invoice_number}</Td>
                    <Td>{formatDate(inv.invoice_date)}</Td>
                    <Td>{inv.due_date ? formatDate(inv.due_date) : '—'}</Td>
                    <Td right>{inv.overdue_days > 0 ? <span className="text-red-600 font-medium">{inv.overdue_days}</span> : '—'}</Td>
                    <Td>{statusLabel[inv.status] || inv.status}</Td>
                    <Td right>{fmtTND(inv.total)}</Td>
                    <Td right>{fmtTND(inv.paid)}</Td>
                    <Td right bold>{fmtTND(inv.remaining)}</Td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="bg-gray-50 font-semibold">
                <tr><Td>{t('accounting.unpaid.subtotal', { partner: g.partner })}</Td><Td>—</Td><Td>—</Td><Td>—</Td><Td>—</Td><Td>—</Td><Td>—</Td><Td right>{fmtTND(g.total)}</Td></tr>
              </tfoot>
            </table>
          </Card>
        ))}
        {groups.length === 0 && (
          <div className="text-center py-12 text-gray-400">{t('accounting.unpaid.none')}</div>
        )}
      </div>
    )
  }

  if (tab === 'resultat_sce') return <ResultatSceView data={data} />

  // bilan
  return <BilanView data={data} />
}

/**
 * État de résultat au format SCE (NC 01) : rubriques normalisées et soldes
 * intermédiaires en cascade. Les charges s'affichent en positif, précédées de
 * « (-) » — c'est la présentation de la norme, et elle se lit de haut en bas.
 */
const ResultatSceView: React.FC<{ data: any }> = ({ data }) => {
  const { t } = useTranslation()
  const [open, setOpen] = useState<Record<string, boolean>>({})

  const prevLabel = data.previous_period
    ? t('accounting.resultatSce.prevPeriod', { year: new Date(data.previous_period.end).getFullYear() })
    : t('accounting.resultatSce.prevShort')

  return (
    <div className="space-y-4">
      <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg px-4 py-3 flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="font-semibold text-gray-800 dark:text-white">
          {t('accounting.resultatSce.title', {
            from: formatDate(data.period?.start), to: formatDate(data.period?.end), company: data.company,
          })}
        </div>
        {data.fiscal_year?.label && (
          <div className="text-xs px-2 py-1 rounded bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-300">
            {t('accounting.bilan.fiscalYear', { label: data.fiscal_year.label })}
          </div>
        )}
        <div className={`ml-auto text-sm font-semibold ${data.resultat_net >= 0 ? 'text-green-600' : 'text-red-600'}`}>
          {t('accounting.netResult', { type: data.resultat_type })} : {fmtTND(data.resultat_net)}
        </div>
      </div>

      <Card title={t('accounting.resultatSce.card')}>
        <table className="w-full">
          <thead className="bg-gray-50 dark:bg-gray-900">
            <tr>
              <Th>{t('accounting.bilan.rubrique')}</Th>
              <Th right>{t('accounting.resultatSce.period')}</Th>
              <Th right>{prevLabel}</Th>
            </tr>
          </thead>
          {(data.sections || []).map((section: any) => (
            <tbody key={section.key} className="divide-y divide-gray-100 dark:divide-gray-700">
              <tr className="bg-gray-50/70 dark:bg-gray-900/60">
                <td colSpan={3} className="px-3 py-2 text-xs font-semibold uppercase tracking-wide text-gray-600 dark:text-gray-400">
                  {section.label}
                </td>
              </tr>
              {(section.rubriques || []).map((rub: any) => {
                const key = `${section.key}.${rub.key}`
                const accounts = rub.accounts || []
                const expanded = !!open[key]
                return (
                  <React.Fragment key={key}>
                    <tr
                      className={accounts.length ? 'cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700/40' : ''}
                      onClick={accounts.length ? () => setOpen((o) => ({ ...o, [key]: !o[key] })) : undefined}
                    >
                      <Td>
                        <span className="inline-flex items-center gap-1 pl-3">
                          {accounts.length > 0 && (
                            <ChevronDown className={`w-3.5 h-3.5 text-gray-400 transition-transform ${expanded ? '' : '-rotate-90'}`} />
                          )}
                          {rub.is_deduction && <span className="text-gray-400">(-)</span>}
                          {rub.label}
                        </span>
                      </Td>
                      <Td right>{fmtTND(rub.amount)}</Td>
                      <Td right>{fmtTND(rub.amount_prev)}</Td>
                    </tr>
                    {expanded && accounts.map((acc: any, i: number) => (
                      <tr key={i} className="bg-gray-50/50 dark:bg-gray-900/40 text-xs">
                        <td className="px-3 py-1.5 pl-12 text-gray-500 dark:text-gray-400">
                          {acc.code} — {acc.name}
                        </td>
                        <td className="px-3 py-1.5 text-right tabular-nums text-gray-500 dark:text-gray-400">{fmtTND(acc.amount)}</td>
                        <td />
                      </tr>
                    ))}
                  </React.Fragment>
                )
              })}
            </tbody>
          ))}
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {(data.subtotals || []).map((sub: any, i: number) => {
              const isNet = i === (data.subtotals.length - 1)
              return (
                <tr key={sub.key} className={isNet
                  ? 'bg-brand-50 dark:bg-gray-900 border-t-2 border-gray-200 dark:border-gray-700'
                  : 'bg-gray-50 dark:bg-gray-900'}>
                  <Td bold>{sub.label}</Td>
                  <Td right bold>{fmtTND(sub.amount)}</Td>
                  <Td right bold>{fmtTND(sub.amount_prev)}</Td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </Card>

      {data.unclassified?.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 dark:bg-amber-900/20 dark:border-amber-700 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
          {t('accounting.bilan.unclassified', {
            count: data.unclassified.length,
            codes: data.unclassified.map((u: any) => u.code || '?').join(', '),
          })}
        </div>
      )}
    </div>
  )
}

// Bilan au format SCE (NC 01) : sections normalisées, colonnes
// Brut / Amortissements / Net et comparatif de l'exercice précédent. Chaque
// rubrique se déplie sur le détail des comptes qui la composent.
const BilanView: React.FC<{ data: any }> = ({ data }) => {
  const { t } = useTranslation()
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const toggle = (key: string) => setOpen(o => ({ ...o, [key]: !o[key] }))

  const prevLabel = data.previous_as_of
    ? t('accounting.bilan.netPrev', { date: formatDate(data.previous_as_of) })
    : t('accounting.bilan.netPrevShort')

  const renderSide = (sideKey: 'actif' | 'passif', withAmort: boolean) => {
    const side = data[sideKey] || {}
    const span = withAmort ? 5 : 3
    return (
      <table className="w-full">
        <thead className="bg-gray-50 dark:bg-gray-900">
          <tr>
            <Th>{t('accounting.bilan.rubrique')}</Th>
            {withAmort && <Th right>{t('accounting.bilan.gross')}</Th>}
            {withAmort && <Th right>{t('accounting.bilan.amort')}</Th>}
            <Th right>{t('accounting.bilan.net')}</Th>
            <Th right>{prevLabel}</Th>
          </tr>
        </thead>
        {(side.sections || []).map((section: any) => (
          <tbody key={section.key} className="divide-y divide-gray-100 dark:divide-gray-700">
            <tr className="bg-gray-50/70 dark:bg-gray-900/60">
              <td colSpan={span} className="px-3 py-2 text-xs font-semibold uppercase tracking-wide text-gray-600 dark:text-gray-400">
                {section.label}
              </td>
            </tr>
            {(section.rubriques || []).map((rub: any) => {
              const key = `${section.key}.${rub.key}`
              const accounts = rub.accounts || []
              const expanded = !!open[key]
              return (
                <React.Fragment key={key}>
                  <tr
                    className={accounts.length ? 'cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700/40' : ''}
                    onClick={accounts.length ? () => toggle(key) : undefined}
                  >
                    <Td>
                      <span className="inline-flex items-center gap-1 pl-3">
                        {accounts.length > 0 && (
                          <ChevronDown className={`w-3.5 h-3.5 text-gray-400 transition-transform ${expanded ? '' : '-rotate-90'}`} />
                        )}
                        {rub.label}
                      </span>
                    </Td>
                    {withAmort && <Td right>{fmtTND(rub.brut)}</Td>}
                    {withAmort && <Td right>{rub.amortissements ? `(${fmtTND(rub.amortissements)})` : '—'}</Td>}
                    <Td right bold>{fmtTND(rub.net)}</Td>
                    <Td right>{fmtTND(rub.net_prev)}</Td>
                  </tr>
                  {expanded && accounts.map((acc: any, i: number) => (
                    <tr key={i} className="bg-gray-50/50 dark:bg-gray-900/40 text-xs">
                      <td className="px-3 py-1.5 pl-12 text-gray-500 dark:text-gray-400">
                        {acc.code ? `${acc.code} — ${acc.name}` : acc.name}
                      </td>
                      {withAmort && <td className="px-3 py-1.5 text-right tabular-nums text-gray-500 dark:text-gray-400">{fmtTND(acc.brut)}</td>}
                      {withAmort && <td className="px-3 py-1.5 text-right tabular-nums text-gray-500 dark:text-gray-400">{acc.amortissements ? `(${fmtTND(acc.amortissements)})` : '—'}</td>}
                      <td className="px-3 py-1.5 text-right tabular-nums text-gray-500 dark:text-gray-400">{fmtTND(acc.net)}</td>
                      <td />
                    </tr>
                  ))}
                </React.Fragment>
              )
            })}
            <tr className="bg-gray-50 dark:bg-gray-900 font-medium">
              <Td>{t('accounting.bilan.sectionTotal', { section: section.label })}</Td>
              {withAmort && <Td right>{fmtTND(section.total_brut)}</Td>}
              {withAmort && <Td right>{section.total_amortissements ? `(${fmtTND(section.total_amortissements)})` : '—'}</Td>}
              <Td right bold>{fmtTND(section.total_net)}</Td>
              <Td right>{fmtTND(section.total_net_prev)}</Td>
            </tr>
          </tbody>
        ))}
        <tfoot className="bg-brand-50 dark:bg-gray-900 font-semibold border-t-2 border-gray-200 dark:border-gray-700">
          <tr>
            <Td bold>{t(sideKey === 'actif' ? 'accounting.bilan.totalAssets' : 'accounting.bilan.totalLiabilities')}</Td>
            {withAmort && <Td right bold>{fmtTND(side.total_brut)}</Td>}
            {withAmort && <Td right bold>{side.total_amortissements ? `(${fmtTND(side.total_amortissements)})` : '—'}</Td>}
            <Td right bold>{fmtTND(side.total_net)}</Td>
            <Td right bold>{fmtTND(side.total_net_prev)}</Td>
          </tr>
        </tfoot>
      </table>
    )
  }

  return (
    <div className="space-y-4">
      <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg px-4 py-3 flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="font-semibold text-gray-800 dark:text-white">
          {t('accounting.bilanTitle', { asOf: formatDate(data.as_of), company: data.company })}
        </div>
        {data.fiscal_year?.label && (
          <div className="text-xs px-2 py-1 rounded bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-300">
            {t('accounting.bilan.fiscalYear', { label: data.fiscal_year.label })}
          </div>
        )}
        <div className={`ml-auto text-sm ${data.is_balanced ? 'text-green-600 dark:text-green-500' : 'text-red-600 dark:text-red-500'}`}>
          {data.is_balanced
            ? t('accounting.bilanBalanced')
            : `${t('accounting.bilanUnbalanced')} — ${t('accounting.bilan.gap', { amount: fmtTND(data.ecart) })}`}
        </div>
      </div>

      <Card title={t('accounting.bilan.assets')}>{renderSide('actif', true)}</Card>
      <Card title={t('accounting.bilan.liabilities')}>{renderSide('passif', false)}</Card>

      {data.unclassified?.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 dark:bg-amber-900/20 dark:border-amber-700 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
          {t('accounting.bilan.unclassified', {
            count: data.unclassified.length,
            codes: data.unclassified.map((u: any) => u.code || '?').join(', '),
          })}
        </div>
      )}
    </div>
  )
}

/** Impayés par équipe de vente (« État par PV » d'Odoo) : équipe > client > factures. */
const UnpaidByTeam: React.FC<{ data: any; matchPartner: (id: number) => boolean }> = ({ data, matchPartner }) => {
  const { t } = useTranslation()
  const keys = ['paid', 'ht', 'tva', 'stamp', 'ttc', 'remaining'] as const
  const labels: Record<string, string> = {
    paid: t('accounting.unpaidTeam.paid'), ht: t('accounting.cols.htGross'), tva: t('accounting.cols.tva'),
    stamp: t('accounting.cols.stamp'), ttc: t('accounting.cols.ttc'), remaining: t('accounting.cols.remaining'),
  }
  const teams: any[] = data.rows || []
  return (
    <div className="space-y-4">
      <Card title={t('accounting.unpaidTeam.summary')}>
        <table className="w-full text-sm">
          <thead className="bg-gray-50"><tr>
            <Th>{t('accounting.unpaidTeam.team')}</Th><Th right>{t('accounting.cols.invoiceCount')}</Th>
            {keys.map((k) => <Th key={k} right>{labels[k]}</Th>)}
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {teams.map((tm) => (
              <tr key={tm.team}><Td>{tm.team || t('accounting.unpaidTeam.noTeam')}</Td><Td right>{tm.count}</Td>
                {keys.map((k) => <Td key={k} right>{fmtTND(tm[k])}</Td>)}</tr>
            ))}
          </tbody>
          <tfoot className="bg-gray-50 font-semibold"><tr><Td>{t('accounting.totals')}</Td><Td right>{data.totals?.count}</Td>
            {keys.map((k) => <Td key={k} right>{fmtTND(data.totals?.[k])}</Td>)}</tr></tfoot>
        </table>
      </Card>
      {teams.map((tm) => {
        const clients = (tm.clients || []).filter((cl: any) => matchPartner(cl.partner_id))
        if (clients.length === 0) return null
        return (
          <Card key={tm.team} title={`${tm.team || t('accounting.unpaidTeam.noTeam')} — ${fmtTND(tm.remaining)}`}>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50"><tr>
                  <Th>{t('accounting.cols.clientAccount')}</Th><Th>{t('accounting.cols.client')}</Th>
                  <Th>{t('accounting.cols.invoiceNo')}</Th><Th>{t('accounting.cols.date')}</Th>
                  {keys.map((k) => <Th key={k} right>{labels[k]}</Th>)}
                </tr></thead>
                <tbody className="divide-y divide-gray-100">
                  {clients.map((cl: any) => (
                    <React.Fragment key={cl.partner_id}>
                      {cl.invoices.map((i: any) => (
                        <tr key={i.invoice_number}>
                          <Td>{cl.code}</Td><Td>{cl.partner}</Td><Td>{i.invoice_number}</Td><Td>{formatDate(i.invoice_date)}</Td>
                          {keys.map((k) => <Td key={k} right>{fmtTND(i[k])}</Td>)}
                        </tr>
                      ))}
                      <tr className="bg-gray-50/60 font-medium">
                        <Td>{''}</Td><Td>{t('accounting.unpaidTeam.clientTotal', { client: cl.partner })}</Td><Td>{''}</Td><Td>{''}</Td>
                        {keys.map((k) => <Td key={k} right>{fmtTND(cl[k])}</Td>)}
                      </tr>
                    </React.Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )
      })}
    </div>
  )
}

/** Détail facture par facture de l'état par mois — colonnes du rapport mensuel d'Odoo. */
const RevMonthDetail: React.FC<{ data: any }> = ({ data }) => {
  const { t } = useTranslation()
  const rows: any[] = data.invoices || []
  const tot = data.invoice_totals || {}
  const monthsFull = t('accounting.monthsFull', { returnObjects: true }) as string[]
  const period = data.month ? `${monthsFull[data.month - 1]} ${data.year}` : String(data.year)
  const keys = ['ht_gross', 'discount', 'ht', 'tva', ...(data.has_fodec ? ['fodec'] : []), 'stamp', 'ttc']
  const labels: Record<string, string> = {
    ht_gross: t('accounting.cols.htGross'), discount: t('accounting.cols.discount'), ht: t('accounting.cols.htNet'),
    tva: t('accounting.cols.tva'), fodec: 'FODEC', stamp: t('accounting.cols.stamp'), ttc: t('accounting.cols.ttc'),
  }
  return (
    <Card title={t('accounting.revMonthDetail', { period, count: rows.length })}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-gray-50"><tr>
            <Th>{t('accounting.cols.invoiceNo')}</Th><Th>{t('accounting.cols.clientAccount')}</Th>
            <Th>{t('accounting.cols.client')}</Th><Th>{t('accounting.cols.date')}</Th>
            {keys.map((k) => <Th key={k} right>{labels[k]}</Th>)}
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {rows.length === 0 && (
              <tr><td colSpan={4 + keys.length} className="px-4 py-6 text-center text-gray-500">{t('accounting.noInvoices')}</td></tr>
            )}
            {rows.map((r) => (
              <tr key={r.id}>
                <Td>{r.number}</Td><Td>{r.account}</Td><Td>{r.partner}</Td><Td>{formatDate(r.date)}</Td>
                {keys.map((k) => <Td key={k} right>{fmtTND(r[k])}</Td>)}
              </tr>
            ))}
          </tbody>
          {rows.length > 0 && (
            <tfoot className="bg-gray-50 font-semibold"><tr>
              <Td>{t('accounting.totals')}</Td><Td>{''}</Td><Td>{''}</Td><Td>{''}</Td>
              {keys.map((k) => <Td key={k} right>{fmtTND(tot[k])}</Td>)}
            </tr></tfoot>
          )}
        </table>
      </div>
    </Card>
  )
}

const Section: React.FC<{ title: string; rows: any[]; total: any }> = ({ title, rows, total }) => {
  const { t } = useTranslation()
  return (
  <div>
    <div className="px-4 py-2 bg-gray-50 dark:bg-gray-900 font-semibold text-gray-700 dark:text-gray-300">{title}</div>
    <table className="w-full">
      <tbody className="divide-y divide-gray-100">
        {rows?.map((r: any, i: number) => (
          <tr key={i}><Td>{r.code}</Td><Td>{r.name}</Td><Td right>{fmtTND(r.amount)}</Td></tr>
        ))}
      </tbody>
      <tfoot className="bg-gray-50 font-semibold"><tr><Td>{t('accounting.total')}</Td><Td>—</Td><Td right>{fmtTND(total)}</Td></tr></tfoot>
    </table>
  </div>
  )
}

const Stat: React.FC<{ label: string; value: string; highlight?: boolean }> = ({ label, value, highlight }) => (
  <div className={`flex flex-col ${highlight ? 'text-brand-700 font-bold' : ''}`}>
    <span className="text-xs text-gray-500 dark:text-gray-400">{label}</span>
    <span>{value}</span>
  </div>
)

const Empty: React.FC = () => {
  const { t } = useTranslation()
  return (
    <div className="text-center py-12 text-gray-400">{t('accounting.empty')}</div>
  )
}

// Sélecteur multi-clients : par défaut « Tous les clients ». La sélection filtre
// l'affichage et est reprise à l'export. Bouton « Réinitialiser » pour tout revoir.
const ClientMultiSelect: React.FC<{
  options: { id: number; name: string }[]
  selected: number[]
  onChange: (ids: number[]) => void
}> = ({ options, selected, onChange }) => {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [])

  const filtered = options.filter(o => o.name?.toLowerCase().includes(query.trim().toLowerCase()))
  const toggle = (id: number) =>
    onChange(selected.includes(id) ? selected.filter(x => x !== id) : [...selected, id])

  const label = selected.length === 0
    ? t('accounting.allClients')
    : t('accounting.clientsSelected', { count: selected.length })

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className="input min-w-[14rem] flex items-center justify-between gap-2"
        disabled={options.length === 0}
      >
        <span className="truncate">{options.length === 0 ? t('accounting.noClient') : label}</span>
        <ChevronDown className="w-4 h-4 text-gray-400 flex-shrink-0" />
      </button>

      {open && options.length > 0 && (
        <div className="absolute z-30 mt-1 w-72 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg shadow-lg">
          <div className="p-2 border-b border-gray-100 dark:border-gray-700">
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('accounting.searchClient')}
              className="input w-full text-sm"
            />
          </div>
          <div className="max-h-60 overflow-auto py-1">
            {filtered.length === 0 ? (
              <div className="px-3 py-3 text-sm text-gray-400 text-center">{t('accounting.noResult')}</div>
            ) : filtered.map(o => (
              <button
                type="button"
                key={o.id}
                onClick={() => toggle(o.id)}
                className="w-full flex items-center gap-2 px-3 py-1.5 text-sm hover:bg-gray-50 dark:hover:bg-gray-700 text-left dark:text-gray-200"
              >
                <span className={`w-4 h-4 flex items-center justify-center rounded border ${selected.includes(o.id) ? 'bg-brand-600 border-brand-600' : 'border-gray-300'}`}>
                  {selected.includes(o.id) && <Check className="w-3 h-3 text-white" />}
                </span>
                <span className="truncate">{o.name}</span>
              </button>
            ))}
          </div>
          <div className="flex items-center justify-between px-3 py-2 border-t border-gray-100 dark:border-gray-700 text-xs">
            <button type="button" onClick={() => onChange([])} className="inline-flex items-center gap-1 text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-200">
              <X className="w-3 h-3" /> {t('accounting.reset')}
            </button>
            <button type="button" onClick={() => setOpen(false)} className="text-brand-600 dark:text-blue-450 hover:underline">{t('accounting.close')}</button>
          </div>
        </div>
      )}
    </div>
  )
}

export default AccountingPage

import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { CalendarRange, Users, Building2, Package, Clock, CheckCircle2, AlertTriangle, ListChecks, BellRing, Check, X, LogIn, LogOut, Pencil } from 'lucide-react'

import { apiService } from '../../services/api'
import ProductsEditModal from './ProductsEditModal'
import ValidatePassageModal from './ValidatePassageModal'
import { useSort, SortTh } from '../../components/ui/useSort'
import { formatDate } from '../../utils/date'

interface Agent { id: number; name: string }
interface PassageReq {
  id: number; agent_name?: string; client_name?: string; client_address?: string;
  kind: 'check_in' | 'check_out'; kind_display?: string; created_at?: string;
}

const today = new Date()
const iso = (d: Date) => d.toISOString().slice(0, 10)
const monthStart = () => iso(new Date(today.getFullYear(), today.getMonth(), 1))
// Fin de mois : inclut les passages planifiés à venir (ex. demain) dans « Ce mois ».
const monthEnd = () => iso(new Date(today.getFullYear(), today.getMonth() + 1, 0))

const fmtMin = (m?: number) => {
  if (!m) return '0 min'
  const h = Math.floor(m / 60); const mn = m % 60
  return h > 0 ? `${h}h ${mn}min` : `${mn} min`
}

const STATUS_COLOR: Record<string, string> = { planned: 'bg-brand-100 text-brand-700', in_progress: 'bg-orange-100 text-orange-700', done: 'bg-green-100 text-green-700', cancelled: 'bg-gray-100 text-gray-600' }

const PassagesPage: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const statusLabel = (s: string) => t(`passages.statuses.${s}`, s)
  const [dateFrom, setDateFrom] = useState(monthStart())
  const [dateTo, setDateTo] = useState(monthEnd())
  const [agent, setAgent] = useState('')
  const [statusF, setStatusF] = useState('')
  const [invoicedF, setInvoicedF] = useState('') // '' | 'false' | 'true'
  const [editPassage, setEditPassage] = useState<any>(null)
  const [validatePassage, setValidatePassage] = useState<any>(null)
  // Clôture en lot (équipes sans application mobile).
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [bulkSaving, setBulkSaving] = useState(false)

  const queryClient = useQueryClient()
  const { data: agents = [] } = useQuery<Agent[]>({ queryKey: ['agents'], queryFn: () => apiService.getAgents() })

  // Demandes de validation manuelle en attente (responsable absent côté terrain).
  const { data: pendingRequests = [] } = useQuery<PassageReq[]>({
    queryKey: ['passage-requests', 'pending'],
    queryFn: () => apiService.getPassageRequests({ status: 'pending' }),
    refetchInterval: 10000,
  })

  const resolveRequest = useMutation({
    mutationFn: ({ id, approve }: { id: number; approve: boolean }) =>
      approve ? apiService.approvePassageRequest(id) : apiService.rejectPassageRequest(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['passage-requests'] })
      queryClient.invalidateQueries({ queryKey: ['passages'] })
      queryClient.invalidateQueries({ queryKey: ['scheduling-stats'] })
    },
  })

  const params = { date_from: dateFrom, date_to: dateTo, agent: agent || undefined, status: statusF || undefined, invoiced: invoicedF || undefined }

  const { data: stats, isLoading } = useQuery({
    queryKey: ['scheduling-stats', params],
    queryFn: () => apiService.getSchedulingStats(params),
  })
  const { data: passages = [] } = useQuery<any[]>({
    queryKey: ['passages', params],
    queryFn: () => apiService.getAppointments(params),
  })

  const setQuickPeriod = (kind: 'month' | 'lastMonth' | 'week' | 'year') => {
    const t = new Date()
    if (kind === 'month') { setDateFrom(iso(new Date(t.getFullYear(), t.getMonth(), 1))); setDateTo(iso(new Date(t.getFullYear(), t.getMonth() + 1, 0))) }
    else if (kind === 'lastMonth') { setDateFrom(iso(new Date(t.getFullYear(), t.getMonth() - 1, 1))); setDateTo(iso(new Date(t.getFullYear(), t.getMonth(), 0))) }
    else if (kind === 'week') { const d = new Date(t); d.setDate(t.getDate() - ((t.getDay() + 6) % 7)); const e = new Date(d); e.setDate(d.getDate() + 6); setDateFrom(iso(d)); setDateTo(iso(e)) }
    else { setDateFrom(iso(new Date(t.getFullYear(), 0, 1))); setDateTo(iso(new Date(t.getFullYear(), 11, 31))) }
  }

  const totals = stats?.totals || {}
  const byStatus: Record<string, number> = stats?.by_status || {}

  // Tri client-side de chaque tableau (toutes colonnes triables).
  const agentSort = useSort<any>(stats?.by_agent || [])
  const productSort = useSort<any>(stats?.products || [])
  const clientSort = useSort<any>(stats?.by_client || [])
  const passageSort = useSort<any>(
    passages,
    { key: 'date', dir: 'desc' },
    (p, k) => (k === 'date' ? `${p.date}T${p.start_time}` : p[k]),
  )
  const sortedPassages = passageSort.sorted

  const refreshPassages = () => {
    queryClient.invalidateQueries({ queryKey: ['passages'] })
    queryClient.invalidateQueries({ queryKey: ['scheduling-stats'] })
    queryClient.invalidateQueries({ queryKey: ['appointments'] })
  }

  // Seuls les passages non terminés et encore affichés comptent dans la sélection.
  const finishable = useMemo(() => sortedPassages.filter((p: any) => p.status !== 'done'), [sortedPassages])
  const selectedIds = finishable.filter((p: any) => selected.has(p.id)).map((p: any) => p.id)
  const allSelected = finishable.length > 0 && selectedIds.length === finishable.length
  const toggleSelected = (id: number) => setSelected(prev => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })

  const finishSelected = async () => {
    if (!selectedIds.length || !window.confirm(t('passages.bulk.confirm', { count: selectedIds.length }))) return
    setBulkSaving(true)
    try {
      const r = await apiService.adminValidateAppointmentsBulk(selectedIds)
      toast.success(t('passages.bulk.done', { count: r.done }))
      if (r.errors?.length) toast.error(r.errors[0].error)
      setSelected(new Set())
      refreshPassages()
    } catch (e: any) {
      toast.error(e?.response?.data?.error || t('passages.validate.error'))
    } finally { setBulkSaving(false) }
  }

  // Annulation automatique des passages non pointés (réglage société).
  const { data: schedSettings } = useQuery<{ auto_cancel_overdue: boolean }>({
    queryKey: ['scheduling-settings'],
    queryFn: () => apiService.getSchedulingSettings(),
    retry: false,
  })
  const toggleAutoCancel = async (value: boolean) => {
    try {
      await apiService.updateSchedulingSettings({ auto_cancel_overdue: value })
      queryClient.invalidateQueries({ queryKey: ['scheduling-settings'] })
      toast.success(t(value ? 'passages.autoCancel.on' : 'passages.autoCancel.off'))
    } catch (e: any) {
      toast.error(e?.response?.data?.error || t('passages.autoCancel.error'))
    }
  }

  return (
    <div className="p-6 space-y-5">
      <div className="flex items-center gap-3">
        <CalendarRange className="w-7 h-7 text-brand-600" />
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{t('passages.title')}</h1>
          <p className="text-sm text-gray-500">{t('passages.subtitle')}</p>
        </div>
      </div>

      {/* Demandes de validation manuelle en attente */}
      {pendingRequests.length > 0 && (
        <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center gap-2 mb-3">
            <BellRing className="w-5 h-5 text-amber-600" />
            <h2 className="font-semibold text-amber-900">
              {t('passages.requestsTitle', { count: pendingRequests.length })}
            </h2>
          </div>
          <p className="text-xs text-amber-700 mb-3">
            {t('passages.requestsHint')}
          </p>
          <div className="space-y-2">
            {pendingRequests.map((r) => (
              <div key={r.id} className="bg-white border border-amber-200 rounded-lg p-3 flex items-center gap-3">
                <span className={`inline-flex items-center gap-1 px-2 py-1 rounded text-xs font-medium ${r.kind === 'check_in' ? 'bg-brand-100 text-brand-700' : 'bg-green-100 text-green-700'}`}>
                  {r.kind === 'check_in' ? <LogIn className="w-3.5 h-3.5" /> : <LogOut className="w-3.5 h-3.5" />}
                  {r.kind_display || (r.kind === 'check_in' ? t('passages.checkIn') : t('passages.checkOut'))}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="font-medium text-gray-900 truncate">{r.client_name}</p>
                  <p className="text-xs text-gray-500 truncate">
                    {t('passages.teamLabel')} {r.agent_name || '—'}{r.client_address ? ` · ${r.client_address}` : ''}
                  </p>
                </div>
                <button
                  onClick={() => resolveRequest.mutate({ id: r.id, approve: true })}
                  disabled={resolveRequest.isPending}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-green-600 text-white text-sm font-medium hover:bg-green-700 disabled:opacity-50"
                >
                  <Check className="w-4 h-4" /> {t('passages.accept')}
                </button>
                <button
                  onClick={() => resolveRequest.mutate({ id: r.id, approve: false })}
                  disabled={resolveRequest.isPending}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-gray-300 text-gray-700 text-sm font-medium hover:bg-gray-50 disabled:opacity-50"
                >
                  <X className="w-4 h-4" /> {t('passages.reject')}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Filtres */}
      <div className="bg-white border border-gray-200 rounded-xl p-4 flex flex-wrap items-end gap-3 shadow-sm">
        <div className="flex gap-1">
          {([['month', t('passages.period.month')], ['lastMonth', t('passages.period.lastMonth')], ['week', t('passages.period.week')], ['year', t('passages.period.year')]] as const).map(([k, l]) => (
            <button key={k} onClick={() => setQuickPeriod(k)} className="px-3 py-1.5 text-xs rounded-lg border border-gray-200 hover:bg-gray-50 text-gray-700">{l}</button>
          ))}
        </div>
        <Field label={t('passages.from')}><input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="input" /></Field>
        <Field label={t('passages.to')}><input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="input" /></Field>
        <Field label={t('passages.team')}>
          <select value={agent} onChange={(e) => setAgent(e.target.value)} className="input min-w-[10rem]">
            <option value="">{t('passages.allTeams')}</option>
            {agents.map(a => <option key={a.id} value={String(a.id)}>{a.name}</option>)}
          </select>
        </Field>
        <Field label={t('passages.statusFilter')}>
          <select value={statusF} onChange={(e) => setStatusF(e.target.value)} className="input">
            <option value="">{t('passages.all')}</option>
            <option value="planned">{t('passages.statuses.planned')}</option>
            <option value="in_progress">{t('passages.statuses.in_progress')}</option>
            <option value="done">{t('passages.statuses.done')}</option>
            <option value="cancelled">{t('passages.statuses.cancelled')}</option>
          </select>
        </Field>
        <Field label={t('passages.invoicing')}>
          <select value={invoicedF} onChange={(e) => setInvoicedF(e.target.value)} className="input">
            <option value="">{t('passages.all')}</option>
            <option value="false">{t('passages.notInvoicedFilter')}</option>
            <option value="true">{t('passages.invoicedFilter')}</option>
          </select>
        </Field>
      </div>

      {/* Agent sélectionné */}
      {agent && (
        <div className="flex items-center justify-between bg-brand-50 border border-brand-200 text-brand-800 px-4 py-2 rounded-lg text-sm">
          <span>{t('passages.filteredOnTeam')} <strong>{agents.find(a => String(a.id) === agent)?.name || agent}</strong></span>
          <button onClick={() => setAgent('')} className="underline hover:text-brand-800">{t('passages.viewAllTeams')}</button>
        </div>
      )}

      {/* Cartes de synthèse */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        <Stat icon={<ListChecks className="w-5 h-5" />} label={t('passages.stats.passages')} value={totals.visits ?? 0} color="text-brand-600" />
        <Stat icon={<CheckCircle2 className="w-5 h-5" />} label={t('passages.stats.completed')} value={totals.completed ?? 0} color="text-green-600" />
        <Stat icon={<Clock className="w-5 h-5" />} label={t('passages.stats.totalTime')} value={fmtMin(totals.total_minutes)} color="text-indigo-600" />
        <Stat icon={<Clock className="w-5 h-5" />} label={t('passages.stats.avgDuration')} value={fmtMin(totals.avg_minutes)} color="text-indigo-600" />
        <Stat icon={<CheckCircle2 className="w-5 h-5" />} label={t('passages.stats.completionRate')} value={`${totals.completion_rate ?? 0}%`} color="text-green-600" />
        <Stat icon={<AlertTriangle className="w-5 h-5" />} label={t('passages.stats.notClocked')} value={totals.not_pointed ?? 0} color="text-red-600" />
      </div>

      {/* Répartition par statut */}
      {Object.keys(byStatus).length > 0 && (
        <div className="flex flex-wrap gap-2">
          {Object.entries(byStatus).map(([s, n]) => (
            <span key={s} className={`px-3 py-1 rounded-full text-xs font-medium ${STATUS_COLOR[s] || 'bg-gray-100 text-gray-600'}`}>
              {statusLabel(s)} : {n}
            </span>
          ))}
        </div>
      )}

      {isLoading ? (
        <div className="text-center py-10 text-gray-400">{t('common.loading')}</div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {/* Par agent */}
          <Card title={t('passages.byTeam')} icon={<Users className="w-5 h-5 text-brand-600" />}>
            <p className="px-3 pt-2 text-[11px] text-gray-400">{t('passages.byTeamHint')}</p>
            <table className="w-full text-sm">
              <thead className="bg-gray-50"><tr>
                <SortTh k="agent_name" label={t('passages.cols.team')} sort={agentSort.sort} onSort={agentSort.toggle} />
                <SortTh k="visits" label={t('passages.cols.visits')} sort={agentSort.sort} onSort={agentSort.toggle} right />
                <SortTh k="completed" label={t('passages.cols.completed')} sort={agentSort.sort} onSort={agentSort.toggle} right />
                <SortTh k="total_minutes" label={t('passages.cols.totalTime')} sort={agentSort.sort} onSort={agentSort.toggle} right />
                <SortTh k="avg_minutes" label={t('passages.cols.avg')} sort={agentSort.sort} onSort={agentSort.toggle} right />
              </tr></thead>
              <tbody className="divide-y divide-gray-100">
                {agentSort.sorted.map((a: any) => (
                  <tr
                    key={a.agent_id}
                    onClick={() => navigate(`/passages/agent/${a.agent_id}`)}
                    className="cursor-pointer hover:bg-brand-50"
                  >
                    <Td><span className="text-brand-700 hover:underline font-medium">{a.agent_name} ›</span></Td>
                    <Td right>{a.visits}</Td><Td right>{a.completed}</Td><Td right bold>{fmtMin(a.total_minutes)}</Td><Td right>{fmtMin(a.avg_minutes)}</Td>
                  </tr>
                ))}
                {(stats?.by_agent || []).length === 0 && <tr><Td>—</Td><Td>—</Td><Td>—</Td><Td>—</Td><Td>—</Td></tr>}
              </tbody>
            </table>
          </Card>

          {/* Produits utilisés */}
          <Card title={t('passages.productsUsed')} icon={<Package className="w-5 h-5 text-brand-600" />}>
            <table className="w-full text-sm">
              <thead className="bg-gray-50"><tr>
                <SortTh k="article_name" label={t('passages.cols.product')} sort={productSort.sort} onSort={productSort.toggle} />
                <SortTh k="total_quantity" label={t('passages.cols.totalQty')} sort={productSort.sort} onSort={productSort.toggle} right />
                <SortTh k="occurrences" label={t('passages.cols.nbPassages')} sort={productSort.sort} onSort={productSort.toggle} right />
              </tr></thead>
              <tbody className="divide-y divide-gray-100">
                {productSort.sorted.map((p: any, i: number) => (
                  <tr key={i}><Td>{p.article_name}</Td><Td right bold>{p.total_quantity}</Td><Td right>{p.occurrences}</Td></tr>
                ))}
                {(stats?.products || []).length === 0 && <tr><td colSpan={3} className="px-3 py-4 text-center text-gray-400">{t('passages.noProducts')}</td></tr>}
              </tbody>
            </table>
          </Card>

          {/* Par client */}
          <Card title={t('passages.byClient')} icon={<Building2 className="w-5 h-5 text-brand-600" />}>
            <p className="px-3 pt-2 text-[11px] text-gray-400">{t('passages.byClientHint')}</p>
            <table className="w-full text-sm">
              <thead className="bg-gray-50"><tr>
                <SortTh k="client_name" label={t('passages.cols.client')} sort={clientSort.sort} onSort={clientSort.toggle} />
                <SortTh k="visits" label={t('passages.cols.visits')} sort={clientSort.sort} onSort={clientSort.toggle} right />
                <SortTh k="quota" label={t('passages.cols.convention')} sort={clientSort.sort} onSort={clientSort.toggle} right />
                <SortTh k="total_minutes" label={t('passages.cols.totalTime')} sort={clientSort.sort} onSort={clientSort.toggle} right />
              </tr></thead>
              <tbody className="divide-y divide-gray-100">
                {clientSort.sorted.slice(0, 15).map((c: any) => (
                  <tr key={c.client_id}>
                    <Td>{c.client_name}</Td>
                    <Td right>{c.visits}</Td>
                    <Td right>
                      {c.quota ? (
                        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium ${c.quota_reached ? 'bg-green-100 text-green-700' : 'bg-amber-100 text-amber-700'}`}>
                          {c.quota_reached ? <CheckCircle2 className="w-3.5 h-3.5" /> : <AlertTriangle className="w-3.5 h-3.5" />}
                          {c.visits}/{c.quota}
                        </span>
                      ) : <span className="text-gray-300">—</span>}
                    </Td>
                    <Td right bold>{fmtMin(c.total_minutes)}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>

          {/* Détail des passages */}
          <Card title={t('passages.detail', { count: sortedPassages.length })} icon={<ListChecks className="w-5 h-5 text-brand-600" />}>
            <div className="flex items-center justify-between gap-3 flex-wrap px-3 py-2 border-b border-gray-100 bg-gray-50/60">
              <button
                onClick={finishSelected}
                disabled={!selectedIds.length || bulkSaving}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-green-600 text-white text-xs font-medium hover:bg-green-700 disabled:opacity-40"
                title={t('passages.bulk.hint')}
              >
                <CheckCircle2 className="w-3.5 h-3.5" /> {t('passages.bulk.button', { count: selectedIds.length })}
              </button>
              {schedSettings && (
                <label className="inline-flex items-center gap-2 text-xs text-gray-600 cursor-pointer" title={t('passages.autoCancel.hint')}>
                  <input
                    type="checkbox" checked={schedSettings.auto_cancel_overdue}
                    onChange={(e) => toggleAutoCancel(e.target.checked)}
                  />
                  {t('passages.autoCancel.label')}
                </label>
              )}
            </div>
            <div className="max-h-96 overflow-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 sticky top-0"><tr>
                  <th className="px-3 py-2 w-8">
                    <input
                      type="checkbox" checked={allSelected} disabled={!finishable.length}
                      onChange={() => setSelected(allSelected ? new Set() : new Set(finishable.map((p: any) => p.id)))}
                      aria-label={t('passages.bulk.selectAll')}
                    />
                  </th>
                  <SortTh k="date" label={t('passages.cols.date')} sort={passageSort.sort} onSort={passageSort.toggle} />
                  <SortTh k="agent_name" label={t('passages.cols.team')} sort={passageSort.sort} onSort={passageSort.toggle} />
                  <SortTh k="client_name" label={t('passages.cols.client')} sort={passageSort.sort} onSort={passageSort.toggle} />
                  <SortTh k="site_name" label={t('passages.cols.site')} sort={passageSort.sort} onSort={passageSort.toggle} />
                  <SortTh k="actual_duration_minutes" label={t('passages.cols.duration')} sort={passageSort.sort} onSort={passageSort.toggle} right />
                  <SortTh k="status" label={t('passages.cols.status')} sort={passageSort.sort} onSort={passageSort.toggle} />
                  <SortTh k="invoice_number" label={t('passages.cols.invoice')} sort={passageSort.sort} onSort={passageSort.toggle} />
                  <Th right>{t('passages.cols.products')}</Th>
                </tr></thead>
                <tbody className="divide-y divide-gray-100">
                  {sortedPassages.map((p: any) => (
                    <tr key={p.id}>
                      <td className="px-3 py-2">
                        {p.status !== 'done' && (
                          <input type="checkbox" checked={selected.has(p.id)} onChange={() => toggleSelected(p.id)} />
                        )}
                      </td>
                      <Td>{formatDate(p.date)} {(p.start_time || '').slice(0, 5)}</Td>
                      <Td>{p.agent_name}</Td>
                      <Td>{p.client_name}</Td>
                      <Td>{p.site_name ? <span className="text-gray-700">🏢 {p.site_name}</span> : <span className="text-gray-300">{t('passages.headquarters')}</span>}</Td>
                      <Td right>{p.actual_duration_minutes != null ? fmtMin(p.actual_duration_minutes) : '—'}</Td>
                      <Td>
                        <div className="flex items-center gap-2">
                          <span className={`px-2 py-0.5 rounded-full text-xs ${STATUS_COLOR[p.status] || ''}`}>{statusLabel(p.status)}</span>
                          {p.status !== 'done' && (
                            <button
                              onClick={() => setValidatePassage(p)}
                              title={t('passages.validate.title')}
                              className="inline-flex items-center gap-1 text-green-600 hover:text-green-800 text-xs font-medium"
                            >
                              <CheckCircle2 className="w-3.5 h-3.5" />{t('passages.validate.button')}
                            </button>
                          )}
                        </div>
                      </Td>
                      <Td>
                        {p.invoice
                          ? <button onClick={() => navigate(`/billing/invoices/${p.invoice}`)} className="text-brand-600 hover:text-brand-800 text-xs font-medium">{p.invoice_number || t('passages.invoiced')}</button>
                          : <span className="text-gray-400 text-xs">{t('passages.notInvoiced')}</span>}
                      </Td>
                      <Td right>
                        {p.check_in_at ? (
                          <button
                            onClick={() => setEditPassage(p)}
                            className="inline-flex items-center gap-1 text-brand-600 hover:text-brand-800 text-xs font-medium"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                            {p.products_used?.length ? `${p.products_used.length} · ${t('passages.modify')}` : t('passages.add')}
                          </button>
                        ) : <span className="text-gray-300">—</span>}
                      </Td>
                    </tr>
                  ))}
                  {sortedPassages.length === 0 && <tr><td colSpan={9} className="px-3 py-4 text-center text-gray-400">{t('passages.noPassages')}</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {validatePassage && (
        <ValidatePassageModal
          passage={validatePassage}
          onClose={() => setValidatePassage(null)}
          onSaved={() => { setValidatePassage(null); refreshPassages() }}
        />
      )}

      {editPassage && (
        <ProductsEditModal
          passage={editPassage}
          onClose={() => setEditPassage(null)}
          onSaved={() => {
            setEditPassage(null)
            queryClient.invalidateQueries({ queryKey: ['passages'] })
            queryClient.invalidateQueries({ queryKey: ['scheduling-stats'] })
          }}
        />
      )}
    </div>
  )
}

const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <label className="flex flex-col text-xs text-gray-600 gap-1">{label}{children}</label>
)
const Stat: React.FC<{ icon: React.ReactNode; label: string; value: any; color?: string }> = ({ icon, label, value, color }) => (
  <div className="bg-white border border-gray-200 rounded-xl p-3 shadow-sm">
    <div className={`flex items-center gap-1.5 ${color || 'text-gray-500'}`}>{icon}<span className="text-xs text-gray-500">{label}</span></div>
    <div className="text-xl font-bold text-gray-900 mt-1">{value}</div>
  </div>
)
const Card: React.FC<{ title: string; icon?: React.ReactNode; children: React.ReactNode }> = ({ title, icon, children }) => (
  <div className="bg-white border border-gray-200 rounded-xl overflow-hidden shadow-sm">
    <div className="px-4 py-3 border-b border-gray-100 font-semibold text-gray-800 flex items-center gap-2">{icon}{title}</div>
    <div className="overflow-x-auto">{children}</div>
  </div>
)
const Th: React.FC<{ children: React.ReactNode; right?: boolean }> = ({ children, right }) => (
  <th className={`px-3 py-2 text-xs font-semibold text-gray-600 uppercase ${right ? 'text-right' : 'text-left'}`}>{children}</th>
)
const Td: React.FC<{ children: React.ReactNode; right?: boolean; bold?: boolean }> = ({ children, right, bold }) => (
  <td className={`px-3 py-2 ${right ? 'text-right tabular-nums' : ''} ${bold ? 'font-semibold' : ''}`}>{children}</td>
)

export default PassagesPage

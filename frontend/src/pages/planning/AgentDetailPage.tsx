import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Mail, Phone, Clock, CheckCircle2, AlertTriangle, ListChecks, Package, Building2, CalendarClock, Download, CalendarDays } from 'lucide-react'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts'

import { apiService } from '../../services/api'
import { formatDate } from '../../utils/date'

const today = new Date()
const iso = (d: Date) => d.toISOString().slice(0, 10)
const monthStart = () => iso(new Date(today.getFullYear(), today.getMonth(), 1))
const fmtMin = (m?: number) => { if (!m) return '0 min'; const h = Math.floor(m / 60); const mn = m % 60; return h > 0 ? `${h}h ${mn}min` : `${mn} min` }
const STATUS_COLOR: Record<string, string> = { planned: 'bg-brand-100 text-brand-700', in_progress: 'bg-orange-100 text-orange-700', done: 'bg-green-100 text-green-700', cancelled: 'bg-gray-100 text-gray-600' }
const initials = (name: string) => name.split(' ').map(s => s[0]).slice(0, 2).join('').toUpperCase()

const AgentDetailPage: React.FC = () => {
  const { t } = useTranslation()
  const statusLabel = (s: string) => t(`passages.statuses.${s}`, s)
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [dateFrom, setDateFrom] = useState(monthStart())
  const [dateTo, setDateTo] = useState(iso(today))

  const { data: agents = [] } = useQuery<any[]>({ queryKey: ['agents'], queryFn: () => apiService.getAgents() })
  const agent = agents.find(a => String(a.id) === id)

  const params = { agent: id, date_from: dateFrom, date_to: dateTo }
  const { data: stats } = useQuery({ queryKey: ['agent-stats', params], queryFn: () => apiService.getSchedulingStats(params) })
  const { data: passages = [] } = useQuery<any[]>({ queryKey: ['agent-passages', params], queryFn: () => apiService.getAppointments(params) })
  const { data: upcoming = [] } = useQuery<any[]>({
    queryKey: ['agent-upcoming', id],
    queryFn: () => apiService.getAppointments({ agent: id, date_from: iso(today), date_to: iso(new Date(today.getTime() + 60 * 864e5)) }),
  })

  const setQuick = (k: 'month' | 'lastMonth' | 'week' | 'year') => {
    const t = new Date()
    if (k === 'month') { setDateFrom(iso(new Date(t.getFullYear(), t.getMonth(), 1))); setDateTo(iso(t)) }
    else if (k === 'lastMonth') { setDateFrom(iso(new Date(t.getFullYear(), t.getMonth() - 1, 1))); setDateTo(iso(new Date(t.getFullYear(), t.getMonth(), 0))) }
    else if (k === 'week') { const d = new Date(t); d.setDate(t.getDate() - ((t.getDay() + 6) % 7)); setDateFrom(iso(d)); setDateTo(iso(t)) }
    else { setDateFrom(iso(new Date(t.getFullYear(), 0, 1))); setDateTo(iso(t)) }
  }

  // Graphique : temps (min) par jour sur la période.
  const chartData = useMemo(() => {
    const byDate: Record<string, number> = {}
    passages.forEach(p => { if (p.actual_duration_minutes) byDate[p.date] = (byDate[p.date] || 0) + p.actual_duration_minutes })
    return Object.keys(byDate).sort().map(d => ({ date: d.slice(5), minutes: byDate[d] }))
  }, [passages])

  const totals = stats?.totals || {}
  const futureSorted = [...upcoming].filter(p => p.status !== 'cancelled' && p.status !== 'done')
    .sort((a, b) => (a.date + a.start_time).localeCompare(b.date + b.start_time))
  const passSorted = [...passages].sort((a, b) => (b.date + b.start_time).localeCompare(a.date + a.start_time))

  return (
    <div className="p-6 space-y-5">
      <button onClick={() => navigate('/passages')} className="inline-flex items-center gap-1 text-sm text-brand-600 hover:underline">
        <ArrowLeft className="w-4 h-4" /> {t('agentDetail.backToPassages')}
      </button>

      {/* En-tête agent */}
      <div className="bg-white border border-gray-200 rounded-xl p-5 shadow-sm flex items-center gap-4">
        {agent?.avatar ? (
          <img src={agent.avatar} alt={agent.name} className="w-16 h-16 rounded-full object-cover" />
        ) : (
          <div className="w-16 h-16 rounded-full bg-brand-600 text-white flex items-center justify-center text-xl font-bold">
            {agent ? initials(agent.name) : '–'}
          </div>
        )}
        <div className="flex-1">
          <h1 className="text-2xl font-bold text-gray-900">{agent?.name || t('agentDetail.teamFallback')}</h1>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-gray-500 mt-1">
            {agent?.email && <span className="inline-flex items-center gap-1"><Mail className="w-4 h-4" /> {agent.email}</span>}
            {agent?.phone && <span className="inline-flex items-center gap-1"><Phone className="w-4 h-4" /> {agent.phone}</span>}
            <span className="inline-flex items-center gap-1 text-brand-600 font-medium">{t('agentDetail.teamWorker')}</span>
          </div>
        </div>
        <div className="flex flex-col gap-2">
          <button
            onClick={() => navigate(`/planning?agent=${id}`)}
            className="inline-flex items-center gap-2 px-3 py-2 text-sm border border-gray-300 rounded-lg hover:bg-gray-50 whitespace-nowrap"
          >
            <CalendarDays className="w-4 h-4" /> {t('agentDetail.viewSchedule')}
          </button>
          <button
            onClick={() => apiService.downloadAgentReport(agent?.name || 'agent', params)}
            className="inline-flex items-center gap-2 px-3 py-2 text-sm bg-red-600 text-white rounded-lg hover:bg-red-700 whitespace-nowrap"
          >
            <Download className="w-4 h-4" /> {t('agentDetail.exportPdf')}
          </button>
        </div>
      </div>

      {/* Période */}
      <div className="bg-white border border-gray-200 rounded-xl p-4 flex flex-wrap items-end gap-3 shadow-sm">
        <div className="flex gap-1">
          {([['month', t('passages.period.month')], ['lastMonth', t('passages.period.lastMonth')], ['week', t('passages.period.week')], ['year', t('passages.period.year')]] as const).map(([k, l]) => (
            <button key={k} onClick={() => setQuick(k)} className="px-3 py-1.5 text-xs rounded-lg border border-gray-200 hover:bg-gray-50 text-gray-700">{l}</button>
          ))}
        </div>
        <label className="flex flex-col text-xs text-gray-600 gap-1">{t('passages.from')}<input type="date" value={dateFrom} onChange={e => setDateFrom(e.target.value)} className="input" /></label>
        <label className="flex flex-col text-xs text-gray-600 gap-1">{t('passages.to')}<input type="date" value={dateTo} onChange={e => setDateTo(e.target.value)} className="input" /></label>
      </div>

      {/* Cartes */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        <Stat icon={<ListChecks className="w-5 h-5" />} label={t('passages.stats.passages')} value={totals.visits ?? 0} color="text-brand-600" />
        <Stat icon={<CheckCircle2 className="w-5 h-5" />} label={t('passages.stats.completed')} value={totals.completed ?? 0} color="text-green-600" />
        <Stat icon={<Clock className="w-5 h-5" />} label={t('passages.stats.totalTime')} value={fmtMin(totals.total_minutes)} color="text-indigo-600" />
        <Stat icon={<Clock className="w-5 h-5" />} label={t('passages.stats.avgDuration')} value={fmtMin(totals.avg_minutes)} color="text-indigo-600" />
        <Stat icon={<CheckCircle2 className="w-5 h-5" />} label={t('passages.stats.completionRate')} value={`${totals.completion_rate ?? 0}%`} color="text-green-600" />
        <Stat icon={<AlertTriangle className="w-5 h-5" />} label={t('passages.stats.notClocked')} value={totals.not_pointed ?? 0} color="text-red-600" />
      </div>

      {/* Graphique temps par jour */}
      <Card title={t('agentDetail.timeSpentPerDay')} icon={<Clock className="w-5 h-5 text-brand-600" />}>
        <div className="p-4" style={{ height: 260 }}>
          {chartData.length === 0 ? (
            <p className="text-center text-gray-400 py-16">{t('agentDetail.noDuration')}</p>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#eef0f3" />
                <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#6b7280' }} />
                <YAxis tick={{ fontSize: 11, fill: '#6b7280' }} tickFormatter={(v) => `${Math.round(v / 60)}h`} />
                <Tooltip formatter={(v: any) => [fmtMin(v as number), t('agentDetail.time')]} />
                <Bar dataKey="minutes" fill="#2563eb" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Prochaines visites */}
        <Card title={t('agentDetail.upcomingVisits', { count: futureSorted.length })} icon={<CalendarClock className="w-5 h-5 text-brand-600" />}>
          <div className="max-h-80 overflow-auto divide-y divide-gray-100">
            {futureSorted.length === 0 ? <p className="px-4 py-6 text-center text-gray-400 text-sm">{t('agentDetail.noUpcoming')}</p> :
              futureSorted.map(p => (
                <div key={p.id} className="px-4 py-2.5 flex items-center gap-3">
                  <div className="text-xs font-semibold text-brand-600 w-24">{formatDate(p.date)} {(p.start_time || '').slice(0, 5)}</div>
                  <div className="flex-1 text-sm text-gray-800 truncate">{p.client_name}</div>
                  <span className={`px-2 py-0.5 rounded-full text-xs ${STATUS_COLOR[p.status] || ''}`}>{statusLabel(p.status)}</span>
                </div>
              ))}
          </div>
        </Card>

        {/* Produits utilisés */}
        <Card title={t('passages.productsUsed')} icon={<Package className="w-5 h-5 text-brand-600" />}>
          <table className="w-full text-sm">
            <thead className="bg-gray-50"><tr><Th>{t('passages.cols.product')}</Th><Th right>{t('passages.cols.totalQty')}</Th><Th right>{t('passages.cols.nbPassages')}</Th></tr></thead>
            <tbody className="divide-y divide-gray-100">
              {(stats?.products || []).map((p: any, i: number) => (
                <tr key={i}><Td>{p.article_name}</Td><Td right bold>{p.total_quantity}</Td><Td right>{p.occurrences}</Td></tr>
              ))}
              {(stats?.products || []).length === 0 && <tr><td colSpan={3} className="px-3 py-4 text-center text-gray-400">{t('passages.noProducts')}</td></tr>}
            </tbody>
          </table>
        </Card>

        {/* Clients visités */}
        <Card title={t('agentDetail.clientsVisited')} icon={<Building2 className="w-5 h-5 text-brand-600" />}>
          <table className="w-full text-sm">
            <thead className="bg-gray-50"><tr><Th>{t('passages.cols.client')}</Th><Th right>{t('passages.cols.visits')}</Th><Th right>{t('agentDetail.time')}</Th></tr></thead>
            <tbody className="divide-y divide-gray-100">
              {(stats?.by_client || []).map((c: any) => (
                <tr key={c.client_id}><Td>{c.client_name}</Td><Td right>{c.visits}</Td><Td right bold>{fmtMin(c.total_minutes)}</Td></tr>
              ))}
              {(stats?.by_client || []).length === 0 && <tr><td colSpan={3} className="px-3 py-4 text-center text-gray-400">{t('agentDetail.noClient')}</td></tr>}
            </tbody>
          </table>
        </Card>

        {/* Détail des passages */}
        <Card title={t('passages.detail', { count: passSorted.length })} icon={<ListChecks className="w-5 h-5 text-brand-600" />}>
          <div className="max-h-80 overflow-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 sticky top-0"><tr><Th>{t('passages.cols.date')}</Th><Th>{t('passages.cols.client')}</Th><Th right>{t('passages.cols.duration')}</Th><Th>{t('passages.cols.status')}</Th></tr></thead>
              <tbody className="divide-y divide-gray-100">
                {passSorted.map((p: any) => (
                  <tr key={p.id}>
                    <Td>{formatDate(p.date)} {(p.start_time || '').slice(0, 5)}</Td>
                    <Td>{p.client_name}</Td>
                    <Td right>{p.actual_duration_minutes != null ? fmtMin(p.actual_duration_minutes) : '—'}</Td>
                    <Td><span className={`px-2 py-0.5 rounded-full text-xs ${STATUS_COLOR[p.status] || ''}`}>{statusLabel(p.status)}</span></Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  )
}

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

export default AgentDetailPage

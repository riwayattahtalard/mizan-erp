import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Receipt, FileText, Plus, CheckCircle2, AlertTriangle, X, Building2 } from 'lucide-react'

import { apiService } from '../../services/api'
import { formatDate } from '../../utils/date'
import PageTabs from '../../components/navigation/PageTabs'

const iso = (d: Date) => {
  const y = d.getFullYear(); const m = String(d.getMonth() + 1).padStart(2, '0'); const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}
const monthStart = () => { const t = new Date(); return iso(new Date(t.getFullYear(), t.getMonth(), 1)) }
// Premier et dernier jour du mois précédent.
const lastMonthRange = () => {
  const t = new Date()
  return { from: iso(new Date(t.getFullYear(), t.getMonth() - 1, 1)), to: iso(new Date(t.getFullYear(), t.getMonth(), 0)) }
}
const fmtMin = (m?: number) => { if (!m) return '—'; const h = Math.floor(m / 60); const mn = m % 60; return h ? `${h}h ${mn}min` : `${mn} min` }

interface ClientGroup {
  client_id: number
  client_name: string
  passages: any[]
  quota?: number
  quota_reached?: boolean
  done_count?: number
}

const ONGLETS = [{ label: 'Factures & devis', href: '/billing' }, { label: 'Passages à facturer', href: '/facturation' }]

const PassageBillingPage: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [dateFrom, setDateFrom] = useState(monthStart())
  const [dateTo, setDateTo] = useState(iso(new Date()))
  const [selected, setSelected] = useState<Record<number, boolean>>({})
  const [addModalClient, setAddModalClient] = useState<ClientGroup | null>(null)

  // Passages terminés, non facturés, sur la période.
  const { data: passages = [], isLoading } = useQuery<any[]>({
    queryKey: ['billing-passages', dateFrom, dateTo],
    queryFn: () => apiService.getAppointments({ date_from: dateFrom, date_to: dateTo, status: 'done', invoiced: 'false' }),
  })
  // Stats pour le quota de convention par client.
  const { data: stats } = useQuery({
    queryKey: ['billing-passages-stats', dateFrom, dateTo],
    queryFn: () => apiService.getSchedulingStats({ date_from: dateFrom, date_to: dateTo }),
  })

  const quotaByClient = useMemo(() => {
    const m: Record<number, any> = {}
    for (const c of (stats?.by_client || [])) m[c.client_id] = c
    return m
  }, [stats])

  const groups: ClientGroup[] = useMemo(() => {
    const byClient: Record<number, ClientGroup> = {}
    for (const p of passages) {
      const g = byClient[p.client] || (byClient[p.client] = { client_id: p.client, client_name: p.client_name, passages: [] })
      g.passages.push(p)
    }
    const list = Object.values(byClient)
    for (const g of list) {
      const q = quotaByClient[g.client_id]
      g.quota = q?.quota; g.quota_reached = q?.quota_reached; g.done_count = q?.visits
    }
    return list.sort((a, b) => a.client_name.localeCompare(b.client_name))
  }, [passages, quotaByClient])

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['billing-passages'] })
    qc.invalidateQueries({ queryKey: ['billing-passages-stats'] })
  }

  const selectedIdsFor = (g: ClientGroup) => g.passages.filter(p => selected[p.id]).map(p => p.id)
  const toggle = (id: number) => setSelected(s => ({ ...s, [id]: !s[id] }))
  const toggleAll = (g: ClientGroup, on: boolean) =>
    setSelected(s => { const n = { ...s }; g.passages.forEach(p => { n[p.id] = on }); return n })

  // 409 « convention_overlap » : le mois est déjà facturé au forfait de la
  // convention. On demande confirmation (dépassement de quota) puis on rejoue.
  const withOverlapConfirm = async <T,>(call: (allow: boolean) => Promise<T>): Promise<T> => {
    try {
      return await call(false)
    } catch (e: any) {
      const data = e?.response?.data
      if (e?.response?.status === 409 && data?.code === 'convention_overlap' && window.confirm(data.error)) {
        return call(true)
      }
      throw e
    }
  }

  const createInvoice = useMutation({
    mutationFn: (ids: number[]) => withOverlapConfirm((allow) => apiService.invoicePassages(ids, allow)),
    onSuccess: (r) => { setSelected({}); invalidate(); navigate(`/billing/invoices/${r.invoice_id}`) },
    onError: (e: any) => {
      if (e?.response?.data?.code === 'convention_overlap') return  // refus volontaire
      toast.error(e?.response?.data?.error || t('passageBilling.billingFailed'))
    },
  })

  const addToInvoice = useMutation({
    mutationFn: ({ ids, invoiceId }: { ids: number[]; invoiceId: number }) =>
      withOverlapConfirm((allow) => apiService.addPassagesToInvoice(ids, invoiceId, allow)),
    onSuccess: (r) => { setSelected({}); setAddModalClient(null); invalidate(); toast.success(t('passageBilling.added', { number: r.invoice_number })); navigate(`/billing/invoices/${r.invoice_id}`) },
    onError: (e: any) => {
      if (e?.response?.data?.code === 'convention_overlap') return
      toast.error(e?.response?.data?.error || t('passageBilling.addFailed'))
    },
  })

  return (
    <div className="p-6 space-y-5">
      <PageTabs tabs={ONGLETS} />
      <div className="flex items-center gap-3">
        <Receipt className="w-7 h-7 text-brand-600" />
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{t('passageBilling.title')}</h1>
          <p className="text-sm text-gray-500">{t('passageBilling.subtitle')}</p>
        </div>
      </div>

      {/* Période */}
      <div className="bg-white border border-gray-200 rounded-xl p-4 flex flex-wrap items-end gap-3 shadow-sm">
        <label className="flex flex-col text-xs text-gray-600 gap-1">{t('passages.from')}<input type="date" value={dateFrom} onChange={e => setDateFrom(e.target.value)} className="input" /></label>
        <label className="flex flex-col text-xs text-gray-600 gap-1">{t('passages.to')}<input type="date" value={dateTo} onChange={e => setDateTo(e.target.value)} className="input" /></label>
        <button onClick={() => { setDateFrom(monthStart()); setDateTo(iso(new Date())) }} className="px-3 py-2 text-xs rounded-lg border border-gray-200 hover:bg-gray-50 text-gray-700">{t('passages.period.month')}</button>
        <button onClick={() => { const r = lastMonthRange(); setDateFrom(r.from); setDateTo(r.to) }} className="px-3 py-2 text-xs rounded-lg border border-gray-200 hover:bg-gray-50 text-gray-700">{t('passageBilling.prevMonth')}</button>
      </div>

      {isLoading ? (
        <div className="text-center py-10 text-gray-400">{t('common.loading')}</div>
      ) : groups.length === 0 ? (
        <div className="bg-white border border-gray-200 rounded-xl p-10 text-center text-gray-400 shadow-sm">
          {t('passageBilling.noneToBill')}
        </div>
      ) : groups.map((g) => {
        const sel = selectedIdsFor(g)
        const allOn = g.passages.every(p => selected[p.id])
        return (
          <div key={g.client_id} className="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
            <div className="px-4 py-3 border-b border-gray-100 flex items-center justify-between gap-3 flex-wrap">
              <div className="flex items-center gap-2">
                <Building2 className="w-5 h-5 text-brand-600" />
                <span className="font-semibold text-gray-900">{g.client_name}</span>
                <span className="text-xs text-gray-400">· {t('passageBilling.passagesToBill', { count: g.passages.length })}</span>
                {g.quota ? (
                  <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium ${g.quota_reached ? 'bg-green-100 text-green-700' : 'bg-amber-100 text-amber-700'}`}>
                    {g.quota_reached ? <CheckCircle2 className="w-3.5 h-3.5" /> : <AlertTriangle className="w-3.5 h-3.5" />}
                    {t('passageBilling.convention')} {g.done_count}/{g.quota}{g.quota_reached ? ' ✓' : ''}
                  </span>
                ) : null}
              </div>
              <div className="flex items-center gap-2">
                <button onClick={() => toggleAll(g, !allOn)} className="text-xs text-gray-500 hover:text-gray-700">{allOn ? t('users.form.uncheckAll') : t('users.form.checkAll')}</button>
                <button
                  onClick={() => createInvoice.mutate(sel.length ? sel : g.passages.map(p => p.id))}
                  disabled={createInvoice.isPending}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-brand-600 text-white text-xs font-medium hover:bg-brand-700 disabled:opacity-50"
                >
                  <FileText className="w-3.5 h-3.5" /> {t('passageBilling.createInvoice')} {sel.length ? `(${sel.length})` : t('passageBilling.all')}
                </button>
                <button
                  onClick={() => setAddModalClient(g)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-gray-300 text-gray-700 text-xs font-medium hover:bg-gray-50"
                >
                  <Plus className="w-3.5 h-3.5" /> {t('passageBilling.addToInvoice')}
                </button>
              </div>
            </div>
            <table className="w-full text-sm">
              <thead className="bg-gray-50"><tr>
                <th className="px-3 py-2 w-8"></th>
                <th className="px-3 py-2 text-left text-xs font-semibold text-gray-600 uppercase">{t('passages.cols.date')}</th>
                <th className="px-3 py-2 text-left text-xs font-semibold text-gray-600 uppercase">{t('passages.cols.site')}</th>
                <th className="px-3 py-2 text-right text-xs font-semibold text-gray-600 uppercase">{t('passages.cols.duration')}</th>
                <th className="px-3 py-2 text-right text-xs font-semibold text-gray-600 uppercase">{t('passages.cols.products')}</th>
                <th className="px-3 py-2 text-right text-xs font-semibold text-gray-600 uppercase">{t('passageBilling.action')}</th>
              </tr></thead>
              <tbody className="divide-y divide-gray-100">
                {g.passages.map((p: any) => (
                  <tr key={p.id} className={selected[p.id] ? 'bg-brand-50/50' : ''}>
                    <td className="px-3 py-2"><input type="checkbox" checked={!!selected[p.id]} onChange={() => toggle(p.id)} /></td>
                    <td className="px-3 py-2">{formatDate(p.date)} {(p.start_time || '').slice(0, 5)}</td>
                    <td className="px-3 py-2">{p.site_name ? <span>🏢 {p.site_name}</span> : <span className="text-gray-300">{t('passages.headquarters')}</span>}</td>
                    <td className="px-3 py-2 text-right">{fmtMin(p.actual_duration_minutes)}</td>
                    <td className="px-3 py-2 text-right">{p.products_used?.length || 0}</td>
                    <td className="px-3 py-2 text-right">
                      <button onClick={() => createInvoice.mutate([p.id])} className="text-brand-600 hover:text-brand-800 text-xs font-medium">{t('passageBilling.billAlone')}</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      })}

      {addModalClient && (
        <AddToInvoiceModal
          group={addModalClient}
          onClose={() => setAddModalClient(null)}
          onConfirm={(invoiceId) => {
            const ids = selectedIdsFor(addModalClient)
            addToInvoice.mutate({ ids: ids.length ? ids : addModalClient.passages.map(p => p.id), invoiceId })
          }}
          pending={addToInvoice.isPending}
        />
      )}
    </div>
  )
}

const AddToInvoiceModal: React.FC<{ group: ClientGroup; onClose: () => void; onConfirm: (invoiceId: number) => void; pending: boolean }> = ({ group, onClose, onConfirm, pending }) => {
  const { t } = useTranslation()
  const [invoiceId, setInvoiceId] = useState<number | null>(null)
  const { data: invoices = [], isLoading } = useQuery<any[]>({
    queryKey: ['open-invoices', group.client_id],
    queryFn: () => apiService.getOpenInvoicesForContact(group.client_id),
  })
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-md" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-4 border-b border-gray-100">
          <h2 className="font-semibold text-gray-900">{t('passageBilling.modalTitle', { client: group.client_name })}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <div className="p-5 space-y-3 max-h-[60vh] overflow-auto">
          {isLoading ? (
            <p className="text-sm text-gray-400">{t('passageBilling.loadingInvoices')}</p>
          ) : invoices.length === 0 ? (
            <p className="text-sm text-gray-500">{t('passageBilling.noOpenInvoice')}</p>
          ) : invoices.map((inv) => (
            <label key={inv.id} className={`flex items-center justify-between gap-2 px-3 py-2 rounded-lg border cursor-pointer ${invoiceId === inv.id ? 'border-brand-400 bg-brand-50' : 'border-gray-200 hover:bg-gray-50'}`}>
              <span className="flex items-center gap-2">
                <input type="radio" checked={invoiceId === inv.id} onChange={() => setInvoiceId(inv.id)} />
                <span className="font-medium text-gray-900">{inv.invoice_number}</span>
                <span className="text-xs text-gray-500">{formatDate(inv.invoice_date)}</span>
              </span>
              <span className="text-sm text-gray-700">{inv.total_amount} DT</span>
            </label>
          ))}
        </div>
        <div className="px-5 py-4 border-t border-gray-100 flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border border-gray-300 text-gray-700 text-sm font-medium hover:bg-gray-50">{t('common.cancel')}</button>
          <button onClick={() => invoiceId && onConfirm(invoiceId)} disabled={!invoiceId || pending} className="px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700 disabled:opacity-50">
            {pending ? t('passageBilling.adding') : t('passageBilling.addToThisInvoice')}
          </button>
        </div>
      </div>
    </div>
  )
}

export default PassageBillingPage

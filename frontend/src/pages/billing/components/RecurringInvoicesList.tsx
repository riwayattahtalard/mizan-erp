import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Repeat, Plus, Play, Pencil, Trash2, X } from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import ContactSelect from '../../../components/ui/ContactSelect'
import { formatDT } from '../../../utils/currency'
import { formatDate } from '../../../utils/date'
import { PageHeader, EmptyState } from './ui'

const FREQ: Record<string, string> = {
  weekly: 'Hebdomadaire', monthly: 'Mensuelle', quarterly: 'Trimestrielle', yearly: 'Annuelle',
}
const TAX_RATES = [0, 0.07, 0.13, 0.19]

type Line = { description: string; quantity: number; unit_price: number; tax_rate: number }

const emptyForm = () => ({
  id: null as number | null,
  title: '',
  contact: null as number | null,
  frequency: 'monthly',
  interval: 1,
  next_run: new Date().toISOString().slice(0, 10),
  end_date: '',
  due_days: 30,
  auto_send: false,
  notes: '',
  line_items: [{ description: '', quantity: 1, unit_price: 0, tax_rate: 0.19 }] as Line[],
})

const RecurringInvoicesList: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [form, setForm] = useState<ReturnType<typeof emptyForm> | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['recurring-invoices'],
    queryFn: () => apiService.getRecurringInvoices(),
  })

  const invalidate = () => qc.invalidateQueries({ queryKey: ['recurring-invoices'] })

  const saveMutation = useMutation({
    mutationFn: (payload: any) =>
      payload.id ? apiService.updateRecurringInvoice(payload.id, payload)
                 : apiService.createRecurringInvoice(payload),
    onSuccess: () => { toast.success(t('billing.recurring.saved', 'Modèle enregistré.')); setForm(null); invalidate() },
    onError: (e: any) => toast.error(e?.response?.data?.detail || t('errors.generic')),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.deleteRecurringInvoice(id),
    onSuccess: () => { toast.success(t('common.deleted', 'Supprimé.')); invalidate() },
  })

  const generateMutation = useMutation({
    mutationFn: (id: number) => apiService.generateRecurringNow(id),
    onSuccess: (r: any) => { toast.success(r.message); invalidate() },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('errors.generic')),
  })

  const openEdit = async (row: any) => {
    const full = await apiService.getRecurringInvoice(row.id)
    setForm({
      id: full.id, title: full.title, contact: full.contact,
      frequency: full.frequency, interval: full.interval,
      next_run: full.next_run, end_date: full.end_date || '',
      due_days: full.due_days, auto_send: full.auto_send, notes: full.notes || '',
      line_items: (full.line_items || []).map((l: any) => ({
        description: l.description, quantity: Number(l.quantity),
        unit_price: Number(l.unit_price), tax_rate: Number(l.tax_rate),
      })),
    })
  }

  const submit = () => {
    if (!form) return
    if (!form.title.trim()) { toast.error(t('billing.recurring.titleRequired', 'Titre requis.')); return }
    if (!form.contact) { toast.error(t('billing.recurring.contactRequired', 'Client requis.')); return }
    const lines = form.line_items.filter((l) => l.description.trim())
    if (!lines.length) { toast.error(t('billing.recurring.lineRequired', 'Au moins une ligne.')); return }
    saveMutation.mutate({ ...form, end_date: form.end_date || null, line_items: lines })
  }

  const setLine = (i: number, patch: Partial<Line>) => {
    if (!form) return
    const line_items = form.line_items.map((l, idx) => (idx === i ? { ...l, ...patch } : l))
    setForm({ ...form, line_items })
  }

  if (isLoading) return <div className="flex justify-center py-16"><LoadingSpinner size="lg" /></div>

  // L'API est paginée : la liste est dans `results` (jamais un tableau nu).
  const rows = Array.isArray(data) ? data : (data?.results ?? [])

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Repeat}
        title={t('billing.recurring.title', 'Factures récurrentes')}
        subtitle={t('billing.recurring.subtitle', 'Abonnements générés automatiquement selon une périodicité.')}
        actions={
          <Button onClick={() => setForm(emptyForm())}>
            <Plus className="h-4 w-4 mr-2" />{t('billing.recurring.new', 'Nouveau modèle')}
          </Button>
        }
      />

      {rows.length === 0 ? (
        <EmptyState
          icon={Repeat}
          title={t('billing.recurring.emptyTitle', 'Aucun modèle récurrent')}
          description={t('billing.recurring.emptyDesc', 'Créez un modèle pour facturer automatiquement un abonnement (maintenance, retainer…).')}
        />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-700">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 dark:bg-gray-800 text-left text-xs uppercase text-gray-500">
              <tr>
                <th className="px-4 py-3">{t('billing.recurring.colTitle', 'Modèle')}</th>
                <th className="px-4 py-3">{t('billing.recurring.colClient', 'Client')}</th>
                <th className="px-4 py-3">{t('billing.recurring.colFreq', 'Fréquence')}</th>
                <th className="px-4 py-3">{t('billing.recurring.colNext', 'Prochaine')}</th>
                <th className="px-4 py-3 text-center">{t('billing.recurring.colAuto', 'Auto-envoi')}</th>
                <th className="px-4 py-3 text-center">{t('billing.recurring.colCount', 'Générées')}</th>
                <th className="px-4 py-3 text-center">{t('billing.recurring.colActive', 'Actif')}</th>
                <th className="px-4 py-3 text-right">{t('common.actions')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {rows.map((r: any) => (
                <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-gray-800/50">
                  <td className="px-4 py-3 font-medium text-gray-900 dark:text-white">{r.title}</td>
                  <td className="px-4 py-3">{r.contact_name}</td>
                  <td className="px-4 py-3">{FREQ[r.frequency]}{r.interval > 1 ? ` ×${r.interval}` : ''}</td>
                  <td className="px-4 py-3 whitespace-nowrap">{formatDate(r.next_run)}</td>
                  <td className="px-4 py-3 text-center">{r.auto_send ? '✓' : '—'}</td>
                  <td className="px-4 py-3 text-center">{r.generated_count}</td>
                  <td className="px-4 py-3 text-center">
                    <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${r.is_active ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-500'}`}>
                      {r.is_active ? t('common.active', 'Actif') : t('common.inactive', 'Inactif')}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center justify-end gap-2">
                      <Button variant="outline" size="sm" onClick={() => generateMutation.mutate(r.id)}
                        disabled={generateMutation.isPending} title={t('billing.recurring.generateNow', 'Générer maintenant')}
                        className="text-brand-600 hover:text-brand-700">
                        <Play className="h-4 w-4" />
                      </Button>
                      <Button variant="outline" size="sm" onClick={() => openEdit(r)} title={t('common.edit')}>
                        <Pencil className="h-4 w-4" />
                      </Button>
                      <Button variant="outline" size="sm"
                        onClick={() => { if (confirm(t('billing.recurring.confirmDelete', 'Supprimer ce modèle ?'))) deleteMutation.mutate(r.id) }}
                        title={t('common.delete')} className="text-red-600 hover:text-red-700">
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {form && (
        <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 p-4">
          <div className="my-8 w-full max-w-2xl rounded-xl bg-white dark:bg-gray-900 shadow-xl">
            <div className="flex items-center justify-between border-b border-gray-200 dark:border-gray-700 px-5 py-4">
              <h3 className="font-semibold text-gray-900 dark:text-white">
                {form.id ? t('billing.recurring.edit', 'Modifier le modèle') : t('billing.recurring.new', 'Nouveau modèle')}
              </h3>
              <button onClick={() => setForm(null)} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
            </div>

            <div className="space-y-4 px-5 py-4">
              <div>
                <label className="block text-sm font-medium mb-1">{t('billing.recurring.fTitle', 'Libellé du modèle')} *</label>
                <Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })}
                  placeholder="Maintenance mensuelle" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1">{t('billing.recurring.fContact', 'Client')} *</label>
                <ContactSelect value={form.contact} onChange={(id) => setForm({ ...form, contact: id })} />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-sm font-medium mb-1">{t('billing.recurring.fFreq', 'Fréquence')}</label>
                  <select value={form.frequency} onChange={(e) => setForm({ ...form, frequency: e.target.value })}
                    className="w-full rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm">
                    {Object.entries(FREQ).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1">{t('billing.recurring.fInterval', 'Tous les N cycles')}</label>
                  <Input type="number" min={1} value={form.interval}
                    onChange={(e) => setForm({ ...form, interval: Math.max(1, Number(e.target.value)) })} />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1">{t('billing.recurring.fNext', 'Prochaine émission')} *</label>
                  <Input type="date" value={form.next_run} onChange={(e) => setForm({ ...form, next_run: e.target.value })} />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1">{t('billing.recurring.fEnd', 'Fin (optionnel)')}</label>
                  <Input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1">{t('billing.recurring.fDue', 'Échéance (jours)')}</label>
                  <Input type="number" min={0} value={form.due_days}
                    onChange={(e) => setForm({ ...form, due_days: Math.max(0, Number(e.target.value)) })} />
                </div>
                <label className="flex items-center gap-2 mt-6 text-sm">
                  <input type="checkbox" checked={form.auto_send}
                    onChange={(e) => setForm({ ...form, auto_send: e.target.checked })} />
                  {t('billing.recurring.fAutoSend', 'Valider et envoyer par email')}
                </label>
              </div>

              {/* Lignes */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <label className="text-sm font-medium">{t('billing.recurring.lines', 'Lignes')}</label>
                  <button onClick={() => setForm({ ...form, line_items: [...form.line_items, { description: '', quantity: 1, unit_price: 0, tax_rate: 0.19 }] })}
                    className="text-sm text-brand-600 hover:text-brand-800 flex items-center gap-1">
                    <Plus className="h-3.5 w-3.5" />{t('billing.recurring.addLine', 'Ligne')}
                  </button>
                </div>
                <div className="space-y-2">
                  {form.line_items.map((l, i) => (
                    <div key={i} className="flex items-center gap-2">
                      <Input className="flex-1" placeholder={t('billing.recurring.lineDesc', 'Description')}
                        value={l.description} onChange={(e) => setLine(i, { description: e.target.value })} />
                      <Input type="number" className="w-16" title="Qté" value={l.quantity}
                        onChange={(e) => setLine(i, { quantity: Number(e.target.value) })} />
                      <Input type="number" className="w-24" title="P.U. HT" value={l.unit_price}
                        onChange={(e) => setLine(i, { unit_price: Number(e.target.value) })} />
                      <select value={l.tax_rate} onChange={(e) => setLine(i, { tax_rate: Number(e.target.value) })}
                        className="w-20 rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-2 py-2 text-sm">
                        {TAX_RATES.map((r) => <option key={r} value={r}>{(r * 100).toFixed(0)}%</option>)}
                      </select>
                      {form.line_items.length > 1 && (
                        <button onClick={() => setForm({ ...form, line_items: form.line_items.filter((_, idx) => idx !== i) })}
                          className="text-gray-400 hover:text-red-600"><X className="h-4 w-4" /></button>
                      )}
                    </div>
                  ))}
                </div>
                <p className="mt-2 text-right text-sm text-gray-500">
                  {t('billing.recurring.estimate', 'Total HT estimé')} :{' '}
                  <span className="font-medium text-gray-900 dark:text-white">
                    {formatDT(form.line_items.reduce((s, l) => s + l.quantity * l.unit_price, 0))}
                  </span>
                </p>
              </div>
            </div>

            <div className="flex justify-end gap-2 border-t border-gray-200 dark:border-gray-700 px-5 py-4">
              <Button variant="outline" onClick={() => setForm(null)}>{t('common.cancel')}</Button>
              <Button onClick={submit} disabled={saveMutation.isPending}>{t('common.save')}</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default RecurringInvoicesList

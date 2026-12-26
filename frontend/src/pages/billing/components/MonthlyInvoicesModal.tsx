import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { X, CalendarClock, Eye, CheckCircle } from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import { formatDT } from '../../../utils/currency'

// Facturation mensuelle des conventions : aperçu (dry-run) puis génération de
// brouillons — un par client, une ligne par convention. Idempotent côté serveur.
const MonthlyInvoicesModal: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const now = new Date()
  const [year, setYear] = useState(now.getFullYear())
  const [month, setMonth] = useState(now.getMonth() + 1)
  const [preview, setPreview] = useState<any>(null)

  const previewMutation = useMutation({
    mutationFn: () => apiService.generateMonthlyInvoices(year, month, true),
    onSuccess: (data: any) => setPreview(data),
    onError: (err: any) => toast.error(err?.response?.data?.error || t('errors.generic')),
  })

  const generateMutation = useMutation({
    mutationFn: () => apiService.generateMonthlyInvoices(year, month, false),
    onSuccess: (data: any) => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['billing-stats'] })
      toast.success(t('billing.monthly.created', { count: data.created_count }))
      onClose()
    },
    onError: (err: any) => toast.error(err?.response?.data?.error || t('errors.generic')),
  })

  const totalHT = preview?.to_invoice?.reduce((s: number, c: any) => s + parseFloat(c.total_ht), 0) || 0

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-2xl max-h-[90vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-4 border-b border-gray-100">
          <div className="flex items-center gap-2">
            <CalendarClock className="h-5 w-5 text-brand-600" />
            <h2 className="font-semibold text-gray-900">{t('billing.monthly.title')}</h2>
          </div>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
        </div>

        <div className="p-5 space-y-4 overflow-auto">
          <p className="text-sm text-gray-500">{t('billing.monthly.hint')}</p>

          <div className="flex items-end gap-3">
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">{t('accounting.fields.month')}</label>
              <select value={month} onChange={(e) => { setMonth(+e.target.value); setPreview(null) }}
                className="px-3 py-2 border border-gray-300 rounded-md text-sm">
                {Array.from({ length: 12 }, (_, i) => (
                  <option key={i + 1} value={i + 1}>{new Date(2000, i, 1).toLocaleDateString(undefined, { month: 'long' })}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-600 mb-1">{t('accounting.fields.year')}</label>
              <input type="number" value={year} min={2020} max={2100}
                onChange={(e) => { setYear(+e.target.value); setPreview(null) }}
                className="w-24 px-3 py-2 border border-gray-300 rounded-md text-sm" />
            </div>
            <Button variant="outline" onClick={() => previewMutation.mutate()} disabled={previewMutation.isPending}>
              <Eye className="h-4 w-4 mr-2" />
              {previewMutation.isPending ? t('common.loading') : t('billing.monthly.preview')}
            </Button>
          </div>

          {preview && (
            <div className="space-y-3">
              <div className="grid grid-cols-3 gap-3 text-center">
                <div className="rounded-lg bg-brand-50 p-3">
                  <div className="text-2xl font-bold text-brand-700">{preview.to_invoice.length}</div>
                  <div className="text-xs text-brand-700">{t('billing.monthly.clientsToInvoice')}</div>
                </div>
                <div className="rounded-lg bg-gray-50 p-3">
                  <div className="text-2xl font-bold text-gray-700">{formatDT(totalHT)}</div>
                  <div className="text-xs text-gray-600">{t('billing.monthly.totalHT')}</div>
                </div>
                <div className="rounded-lg bg-amber-50 p-3">
                  <div className="text-2xl font-bold text-amber-700">{preview.skipped_existing}</div>
                  <div className="text-xs text-amber-700">{t('billing.monthly.alreadyDone')}</div>
                </div>
              </div>

              {preview.skipped_no_price?.length > 0 && (
                <p className="text-xs text-amber-600">
                  {t('billing.monthly.noPrice', { count: preview.skipped_no_price.length })} : {preview.skipped_no_price.slice(0, 5).join(', ')}{preview.skipped_no_price.length > 5 ? '…' : ''}
                </p>
              )}

              {preview.skipped_passages_invoiced?.length > 0 && (
                <p className="text-xs text-amber-600">
                  Passages du mois déjà facturés un par un — convention non refacturée :{' '}
                  {preview.skipped_passages_invoiced.slice(0, 5).join(', ')}
                  {preview.skipped_passages_invoiced.length > 5 ? '…' : ''}
                </p>
              )}

              {preview.to_invoice.length > 0 && (
                <div className="max-h-64 overflow-auto rounded-lg border border-gray-200">
                  <table className="w-full text-sm">
                    <thead className="bg-gray-50 sticky top-0">
                      <tr>
                        <th className="px-3 py-2 text-left">{t('billing.payments.contact')}</th>
                        <th className="px-3 py-2 text-right">{t('billing.monthly.totalHT')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {preview.to_invoice.map((c: any) => (
                        <tr key={c.contact_id}>
                          <td className="px-3 py-1.5">{c.contact}</td>
                          <td className="px-3 py-1.5 text-right">{formatDT(c.total_ht)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 px-5 py-4 border-t border-gray-100">
          <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button
            variant="primary"
            disabled={!preview || preview.to_invoice.length === 0 || generateMutation.isPending}
            onClick={() => generateMutation.mutate()}
          >
            <CheckCircle className="h-4 w-4 mr-2" />
            {generateMutation.isPending
              ? t('common.loading')
              : t('billing.monthly.generate', { count: preview?.to_invoice?.length || 0 })}
          </Button>
        </div>
      </div>
    </div>
  )
}

export default MonthlyInvoicesModal

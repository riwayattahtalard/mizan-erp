import React from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { X, BellRing, Send, Settings2 } from 'lucide-react'
import { Link } from 'react-router-dom'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDT } from '../../../utils/currency'
import { formatDate } from '../../../utils/date'

// Relances d'impayés : aperçu de ce qui partirait maintenant + envoi manuel.
// L'envoi automatique quotidien (8h) ne concerne que les sociétés qui ont
// activé les relances dans Mes sociétés.
const RemindersModal: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()

  const { data, isLoading } = useQuery({
    queryKey: ['reminders-preview'],
    queryFn: () => apiService.get('/billing/reminders/preview/'),
  })

  const sendMutation = useMutation({
    mutationFn: () => apiService.post('/billing/reminders/send-now/'),
    onSuccess: (d: any) => {
      queryClient.invalidateQueries({ queryKey: ['reminders-preview'] })
      toast.success(d.message)
    },
    onError: (err: any) => toast.error(err?.response?.data?.error || t('errors.generic')),
  })

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-2xl max-h-[90vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-4 border-b border-gray-100">
          <div className="flex items-center gap-2">
            <BellRing className="h-5 w-5 text-amber-500" />
            <h2 className="font-semibold text-gray-900">{t('billing.reminders.title')}</h2>
          </div>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
        </div>

        <div className="p-5 space-y-4 overflow-auto">
          {isLoading ? (
            <div className="flex justify-center py-10"><LoadingSpinner size="lg" /></div>
          ) : !data?.enabled ? (
            <div className="text-center py-8 space-y-3">
              <p className="text-sm text-gray-600">{t('billing.reminders.disabled')}</p>
              <Link to="/companies" className="inline-flex items-center gap-1 text-sm text-brand-600 hover:underline">
                <Settings2 className="h-4 w-4" />{t('billing.reminders.configure')}
              </Link>
            </div>
          ) : (
            <>
              <p className="text-sm text-gray-500">
                {t('billing.reminders.hint', { days: (data.settings.days || []).join(', ') })}
              </p>
              {data.count === 0 ? (
                <p className="text-center py-6 text-sm text-gray-400">{t('billing.reminders.nothing')}</p>
              ) : (
                <div className="overflow-x-auto rounded-lg border border-gray-200">
                  <table className="w-full text-sm">
                    <thead className="bg-gray-50 text-left text-xs uppercase text-gray-500">
                      <tr>
                        <th className="px-3 py-2">{t('billing.payments.contact')}</th>
                        <th className="px-3 py-2">{t('billing.payments.invoice')}</th>
                        <th className="px-3 py-2">{t('accounting.cols.dueDate')}</th>
                        <th className="px-3 py-2 text-right">{t('billing.reminders.level')}</th>
                        <th className="px-3 py-2 text-right">{t('accounting.cols.remaining')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {data.items.map((it: any) => (
                        <tr key={it.invoice_id}>
                          <td className="px-3 py-2">
                            <div>{it.contact}</div>
                            <div className="text-xs text-gray-400">{it.email}</div>
                          </td>
                          <td className="px-3 py-2 font-medium">{it.invoice_number}</td>
                          <td className="px-3 py-2 whitespace-nowrap">
                            {formatDate(it.due_date)}
                            <span className="ml-1 text-xs text-red-600">(+{it.overdue_days}j)</span>
                          </td>
                          <td className="px-3 py-2 text-right">
                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-700">J+{it.level}</span>
                          </td>
                          <td className="px-3 py-2 text-right font-medium text-red-600">{formatDT(it.remaining)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>

        {data?.enabled && (
          <div className="flex items-center justify-between px-5 py-4 border-t border-gray-100">
            <p className="text-xs text-gray-400">{t('billing.reminders.autoNote')}</p>
            <Button variant="primary" disabled={!data?.count || sendMutation.isPending}
              onClick={() => sendMutation.mutate()}>
              <Send className="h-4 w-4 mr-2" />
              {sendMutation.isPending ? t('common.loading') : t('billing.reminders.sendNow', { count: data?.count || 0 })}
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}

export default RemindersModal

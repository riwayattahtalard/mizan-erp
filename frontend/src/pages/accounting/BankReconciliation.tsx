import React, { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Upload, Trash2, Wand2, Link2, Link2Off, EyeOff, ChevronLeft, FileDown } from 'lucide-react'

import { apiService } from '../../services/api'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

// Rapprochement bancaire : import de relevés (CSV/Excel) et lettrage des
// lignes avec les règlements. Le sens de la ligne choisit le gisement — un
// crédit se rapproche d'un encaissement client, un débit d'un règlement
// fournisseur. Le lettrage évident est automatique ; le reste se fait ici,
// ligne par ligne, via les suggestions.
const BankReconciliation: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const [label, setLabel] = useState('')
  const [selected, setSelected] = useState<number | null>(null)

  const { data: statements = [], isLoading } = useQuery({
    queryKey: ['bank-statements'],
    queryFn: () => apiService.getBankStatements(),
  })

  const { data: lines = [], isLoading: linesLoading } = useQuery({
    queryKey: ['bank-statement-lines', selected],
    queryFn: () => apiService.getBankStatementLines(selected!),
    enabled: selected !== null,
  })

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['bank-statements'] })
    queryClient.invalidateQueries({ queryKey: ['bank-statement-lines'] })
  }

  const uploadMutation = useMutation({
    mutationFn: (file: File) => apiService.uploadBankStatement(file, label),
    onSuccess: (data: any) => {
      invalidate()
      setLabel('')
      if (fileRef.current) fileRef.current.value = ''
      setSelected(data.id)
      toast.success(t('accounting.bank.imported', { total: data.total_lines, auto: data.auto_matched }))
    },
    onError: (err: any) => toast.error(err?.response?.data?.error || t('accounting.bank.importFailed')),
  })

  const lineAction = useMutation({
    mutationFn: ({ action, lineId, paymentId, kind }:
                 { action: string; lineId: number; paymentId?: number; kind?: string }) =>
      apiService.bankStatementLineAction(selected!, action, lineId, paymentId, kind),
    onSuccess: (data: any) => { invalidate(); toast.success(data.message) },
    onError: (err: any) => toast.error(err?.response?.data?.error || t('errors.generic')),
  })

  const autoMatchMutation = useMutation({
    mutationFn: () => apiService.autoMatchBankStatement(selected!),
    onSuccess: (data: any) => { invalidate(); toast.success(data.message) },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.deleteBankStatement(id),
    onSuccess: () => { invalidate(); setSelected(null); toast.success(t('accounting.bank.deleted')) },
  })

  // Modèle de relevé téléchargeable : exactement le format attendu par l'import
  // (CSV « ; », dates jj/mm/aaaa, virgule décimale, colonnes Débit/Crédit).
  // Le BOM UTF-8 permet à Excel d'afficher correctement les accents.
  const downloadTemplate = () => {
    const rows = [
      'Date;Libellé;Référence;Débit;Crédit',
      '05/07/2026;VIREMENT CLIENT EXEMPLE SARL;FACT 26/001234;;1250,500',
      '06/07/2026;FRAIS TENUE DE COMPTE;;12,500;',
      '10/07/2026;VIREMENT AUTRE CLIENT;PAY-26-000123;;300,000',
    ]
    const blob = new Blob(['\ufeff' + rows.join('\r\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'modele_releve_bancaire.csv'
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }

  const statusBadge = (status: string) => {
    const tones: Record<string, string> = {
      matched: 'bg-green-100 text-green-700',
      unmatched: 'bg-amber-100 text-amber-700',
      ignored: 'bg-gray-100 text-gray-500',
    }
    return (
      <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${tones[status] || ''}`}>
        {t(`accounting.bank.status.${status}`)}
      </span>
    )
  }

  if (isLoading) return <div className="flex justify-center py-16"><LoadingSpinner size="lg" /></div>

  // ------------------------------------------------ Vue détail d'un relevé
  if (selected !== null) {
    const st = statements.find((s: any) => s.id === selected)
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <button onClick={() => setSelected(null)} className="inline-flex items-center gap-1 text-sm text-brand-600 hover:underline">
            <ChevronLeft className="h-4 w-4" />{t('accounting.bank.backToList')}
          </button>
          <div className="flex items-center gap-2">
            <button
              onClick={() => autoMatchMutation.mutate()}
              disabled={autoMatchMutation.isPending}
              className="inline-flex items-center gap-1 px-3 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700 text-sm disabled:opacity-50"
            >
              <Wand2 className="h-4 w-4" />{t('accounting.bank.autoMatch')}
            </button>
          </div>
        </div>

        {st && (
          <div className="flex flex-wrap gap-4 text-sm bg-gray-50 dark:bg-gray-800 rounded-lg p-3">
            <span className="font-medium">{st.label}</span>
            <span className="text-green-700">{t('accounting.bank.matchedCount', { count: st.matched_lines })}</span>
            <span className="text-amber-700">{t('accounting.bank.unmatchedCount', { count: st.unmatched_lines })}</span>
            <span className="text-gray-500">{t('accounting.bank.totalCount', { count: st.total_lines })}</span>
          </div>
        )}

        {linesLoading ? (
          <div className="flex justify-center py-10"><LoadingSpinner size="lg" /></div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-700">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 dark:bg-gray-800 text-left">
                <tr>
                  <th className="px-3 py-2">{t('accounting.cols.date')}</th>
                  <th className="px-3 py-2">{t('accounting.bank.cols.label')}</th>
                  <th className="px-3 py-2 text-right">{t('accounting.bank.cols.amount')}</th>
                  <th className="px-3 py-2">{t('accounting.bank.cols.status')}</th>
                  <th className="px-3 py-2">{t('accounting.bank.cols.payment')}</th>
                  <th className="px-3 py-2 text-right">{t('common.actions')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {lines.map((line: any) => (
                  <tr key={line.id} className={line.status === 'ignored' ? 'opacity-50' : ''}>
                    <td className="px-3 py-2 whitespace-nowrap">{line.date ? formatDate(line.date) : '—'}</td>
                    <td className="px-3 py-2 max-w-[320px] truncate" title={line.label}>{line.label}</td>
                    <td className={`px-3 py-2 text-right font-medium ${parseFloat(line.amount) < 0 ? 'text-red-600' : ''}`}>
                      {formatDT(line.amount)}
                    </td>
                    <td className="px-3 py-2">{statusBadge(line.status)}</td>
                    <td className="px-3 py-2">
                      {line.status === 'matched' ? (
                        <span className="text-xs">
                          <span className="font-medium">
                            {line.payment_number || line.supplier_invoice || '—'}
                          </span>
                          {(line.payment_contact || line.supplier_name) && (
                            <span className="text-gray-500"> · {line.payment_contact || line.supplier_name}</span>
                          )}
                        </span>
                      ) : line.status === 'unmatched' && (line.suggestions || []).length > 0 ? (
                        <select
                          className="text-xs border border-gray-300 rounded px-2 py-1 max-w-[260px]"
                          defaultValue=""
                          onChange={(e) => {
                            if (e.target.value) {
                              const choix = line.suggestions.find(
                                (s: any) => String(s.id) === e.target.value)
                              lineAction.mutate({
                                action: 'match', lineId: line.id,
                                paymentId: Number(e.target.value),
                                kind: choix?.kind || 'customer',
                              })
                            }
                          }}
                        >
                          <option value="">{t('accounting.bank.chooseSuggestion', { count: line.suggestions.length })}</option>
                          {line.suggestions.map((s: any) => (
                            <option key={`${s.kind}-${s.id}`} value={s.id}>
                              {s.payment_number} · {s.contact} · {formatDate(s.payment_date)}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span className="text-xs text-gray-400">—</span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right whitespace-nowrap">
                      {line.status === 'matched' && (
                        <button title={t('accounting.bank.unmatch')} onClick={() => lineAction.mutate({ action: 'unmatch', lineId: line.id })}
                          className="p-1.5 text-gray-400 hover:text-red-600">
                          <Link2Off className="h-4 w-4" />
                        </button>
                      )}
                      {line.status === 'unmatched' && (
                        <button title={t('accounting.bank.ignore')} onClick={() => lineAction.mutate({ action: 'ignore', lineId: line.id })}
                          className="p-1.5 text-gray-400 hover:text-gray-700">
                          <EyeOff className="h-4 w-4" />
                        </button>
                      )}
                      {line.status === 'ignored' && (
                        <button title={t('accounting.bank.unmatch')} onClick={() => lineAction.mutate({ action: 'unmatch', lineId: line.id })}
                          className="p-1.5 text-gray-400 hover:text-brand-600">
                          <Link2 className="h-4 w-4" />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    )
  }

  // ------------------------------------------------- Liste + import
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3 bg-gray-50 dark:bg-gray-800 p-4 rounded-lg">
        <div>
          <label className="block text-xs font-medium text-gray-600 mb-1">{t('accounting.bank.uploadLabel')}</label>
          <input
            type="text" value={label} onChange={(e) => setLabel(e.target.value)}
            placeholder={t('accounting.bank.labelPlaceholder')}
            className="px-3 py-2 border border-gray-300 rounded-md text-sm w-64"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-gray-600 mb-1">{t('accounting.bank.file')}</label>
          <input ref={fileRef} type="file" accept=".csv,.xlsx,.xlsm" className="text-sm" />
        </div>
        <button
          onClick={() => {
            const file = fileRef.current?.files?.[0]
            if (!file) { toast.error(t('accounting.bank.noFile')); return }
            uploadMutation.mutate(file)
          }}
          disabled={uploadMutation.isPending}
          className="inline-flex items-center gap-2 px-4 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700 text-sm disabled:opacity-50"
        >
          <Upload className="h-4 w-4" />
          {uploadMutation.isPending ? t('common.loading') : t('accounting.bank.import')}
        </button>
        <button
          onClick={downloadTemplate}
          className="inline-flex items-center gap-2 px-4 py-2 border border-gray-300 text-gray-700 dark:text-gray-300 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 text-sm"
          title={t('accounting.bank.templateTooltip')}
        >
          <FileDown className="h-4 w-4" />
          {t('accounting.bank.template')}
        </button>
        <p className="w-full text-xs text-gray-500">{t('accounting.bank.formats')}</p>
      </div>

      {statements.length === 0 ? (
        <div className="text-center py-16 text-gray-400 text-sm">{t('accounting.bank.empty')}</div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-700">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 dark:bg-gray-800 text-left">
              <tr>
                <th className="px-3 py-2">{t('accounting.bank.cols.statement')}</th>
                <th className="px-3 py-2">{t('accounting.cols.date')}</th>
                <th className="px-3 py-2 text-right">{t('accounting.bank.cols.matched')}</th>
                <th className="px-3 py-2 text-right">{t('accounting.bank.cols.unmatched')}</th>
                <th className="px-3 py-2 text-right">{t('common.actions')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {statements.map((s: any) => (
                <tr key={s.id} className="hover:bg-gray-50 dark:hover:bg-gray-800 cursor-pointer" onClick={() => setSelected(s.id)}>
                  <td className="px-3 py-2 font-medium text-brand-600">{s.label}</td>
                  <td className="px-3 py-2">{s.statement_date ? formatDate(s.statement_date) : formatDate(s.created_at)}</td>
                  <td className="px-3 py-2 text-right text-green-700">{s.matched_lines}</td>
                  <td className="px-3 py-2 text-right text-amber-700">{s.unmatched_lines}</td>
                  <td className="px-3 py-2 text-right">
                    <button
                      title={t('common.delete')}
                      onClick={(e) => {
                        e.stopPropagation()
                        if (window.confirm(t('accounting.bank.confirmDelete', { label: s.label }))) deleteMutation.mutate(s.id)
                      }}
                      className="p-1.5 text-gray-400 hover:text-red-600"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

export default BankReconciliation

import React from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Boxes, FileSignature, Landmark, PencilLine } from 'lucide-react'

import apiService from '../../services/api'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

const isMoney = (note: any, field: string) => (note.money_columns || []).includes(field)

/**
 * Notes aux états financiers (NC 01) — le troisième document du dépôt, après le
 * bilan et l'état de résultat. Tout est calculé depuis le grand livre : les
 * notes ne peuvent pas contredire les états. Deux rubriques échappent au calcul
 * (engagements hors bilan, événements postérieurs) et sont signalées comme
 * telles plutôt qu'inventées.
 */
const FinancialNotes: React.FC<{ dateFrom: string; dateTo: string }> = ({ dateFrom, dateTo }) => {
  const { t } = useTranslation()
  const year = new Date(dateTo).getFullYear()

  const { data, isLoading } = useQuery<any>({
    queryKey: ['financial-notes', dateFrom, dateTo],
    queryFn: () => apiService.getFinancialNotes(dateFrom, dateTo),
  })

  if (isLoading) return <div className="py-12 text-center text-gray-400">{t('common.loading')}</div>
  if (!data) return null

  const cell = (note: any, row: any, field: string) => {
    const value = row[field]
    if (value === null || value === undefined || value === '') return '—'
    if (isMoney(note, field)) return formatDT(value)
    if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)) return formatDate(value)
    return String(value)
  }

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-gray-200 bg-white px-4 py-3 dark:border-gray-700 dark:bg-gray-800">
        <div className="font-semibold text-gray-800 dark:text-white">
          {t('accounting.notes.title', {
            from: formatDate(data.period?.start), to: formatDate(data.period?.end),
            company: data.company,
          })}
        </div>
        <p className="mt-1 text-xs text-gray-500">{t('accounting.notes.intro')}</p>
      </div>

      <StockVariationCard year={year} />

      {(data.notes || []).map((note: any) => (
        <div key={note.key} className="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <div className="border-b border-gray-100 px-4 py-3 font-semibold text-gray-800 dark:border-gray-700 dark:text-white">
            {note.title}
          </div>

          {note.kind === 'text' && (
            <div className="space-y-2 px-4 py-3 text-sm text-gray-700 dark:text-gray-300">
              {note.paragraphs.map((p: string, i: number) => <p key={i}>{p}</p>)}
            </div>
          )}

          {note.kind === 'manual' && (
            <div className="flex items-start gap-2 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
              <PencilLine className="mt-0.5 h-4 w-4 flex-shrink-0" />
              <div>
                {note.paragraphs.map((p: string, i: number) => <p key={i}>{p}</p>)}
                <p className="mt-1 text-xs italic text-gray-500">{t('accounting.notes.manualHint')}</p>
              </div>
            </div>
          )}

          {note.kind === 'table' && (
            note.rows.length === 0 ? (
              <div className="px-4 py-6 text-center text-sm text-gray-400">{note.empty_message}</div>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-gray-50 dark:bg-gray-900">
                      <tr>
                        {note.columns.map(([field, label]: [string, string]) => (
                          <th key={field}
                            className={`px-3 py-2 text-xs font-semibold uppercase text-gray-600 ${isMoney(note, field) ? 'text-right' : 'text-left'}`}>
                            {label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                      {note.rows.map((row: any, i: number) => (
                        <tr key={i}>
                          {note.columns.map(([field]: [string, string]) => (
                            <td key={field}
                              className={`px-3 py-2 ${isMoney(note, field) ? 'text-right tabular-nums' : ''}`}>
                              {cell(note, row, field)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                    {Object.keys(note.totals || {}).length > 0 && (
                      <tfoot className="bg-gray-50 font-semibold dark:bg-gray-900">
                        <tr>
                          {note.columns.map(([field]: [string, string], i: number) => (
                            <td key={field}
                              className={`px-3 py-2 ${isMoney(note, field) ? 'text-right tabular-nums' : ''}`}>
                              {i === 0 ? t('accounting.total')
                                : (note.totals[field] !== undefined ? formatDT(note.totals[field]) : '')}
                            </td>
                          ))}
                        </tr>
                      </tfoot>
                    )}
                  </table>
                </div>
                {note.comment && (
                  <p className="border-t border-gray-100 px-4 py-2 text-xs text-gray-500 dark:border-gray-700">
                    {note.comment}
                  </p>
                )}
              </>
            )
          )}
        </div>
      ))}

      <AnnualTaxCards year={year} />
    </div>
  )
}

/** Variation de stock : ce qui fait apparaître le stock au bilan. */
const StockVariationCard: React.FC<{ year: number }> = ({ year }) => {
  const { t } = useTranslation()
  const qc = useQueryClient()

  const { data } = useQuery<any>({
    queryKey: ['stock-variation', year], queryFn: () => apiService.getStockVariation(year),
  })
  const post = useMutation({
    mutationFn: () => apiService.postStockVariation(year),
    onSuccess: (r: any) => {
      qc.invalidateQueries({ queryKey: ['stock-variation'] })
      qc.invalidateQueries({ queryKey: ['financial-notes'] })
      qc.invalidateQueries({ queryKey: ['journal-entries'] })
      toast.success(t('accounting.notes.stockPosted', { number: r.entry_number }))
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('accounting.notes.stockFailed')),
  })

  if (!data) return null

  return (
    <div className="rounded-lg border border-gray-200 bg-white px-4 py-3 shadow-sm dark:border-gray-700 dark:bg-gray-800">
      <div className="mb-2 flex items-center gap-2 font-semibold text-gray-800 dark:text-white">
        <Boxes className="h-4 w-4 text-gray-400" /> {t('accounting.notes.stockTitle', { year })}
      </div>
      <p className="mb-3 text-xs text-gray-500">{t('accounting.notes.stockExplain')}</p>
      <div className="flex flex-wrap items-center gap-6 text-sm">
        <Stat label={t('accounting.notes.stockOpening')} value={formatDT(data.opening)} />
        <Stat label={t('accounting.notes.stockClosing')} value={formatDT(data.closing)} />
        <Stat label={t('accounting.notes.stockVariation')}
          value={`${formatDT(data.variation)} (${data.direction})`} strong />
        <div className="ml-auto">
          {data.already_posted ? (
            <span className="rounded-full bg-green-100 px-2 py-1 text-xs text-green-700">
              {t('accounting.notes.stockDone')}
            </span>
          ) : (
            <button onClick={() => post.mutate()} disabled={post.isPending}
              className="rounded-lg border border-gray-300 px-3 py-2 text-sm hover:bg-gray-50 disabled:opacity-60">
              {t('accounting.notes.stockPost')}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

/** Acomptes provisionnels et déclaration de l'employeur. */
const AnnualTaxCards: React.FC<{ year: number }> = ({ year }) => {
  const { t } = useTranslation()
  const { data: instalments } = useQuery<any>({
    queryKey: ['instalments', year + 1], queryFn: () => apiService.getProvisionalInstalments(year + 1),
  })
  const { data: employer } = useQuery<any>({
    queryKey: ['employer-declaration', year], queryFn: () => apiService.getEmployerDeclaration(year),
  })

  return (
    <>
      {instalments && (
        <div className="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <div className="flex items-center gap-2 border-b border-gray-100 px-4 py-3 font-semibold text-gray-800 dark:border-gray-700 dark:text-white">
            <Landmark className="h-4 w-4 text-gray-400" />
            {t('accounting.notes.instalmentsTitle', { year: instalments.year })}
          </div>
          <div className="space-y-2 px-4 py-3 text-sm">
            <div className="flex justify-between"><span className="text-gray-500">{t('accounting.notes.baseResult', { year: instalments.base_year })}</span><span>{formatDT(instalments.accounting_result)}</span></div>
            <div className="flex justify-between"><span className="text-gray-500">{t('accounting.notes.estimatedTax')}</span><span className="font-medium">{formatDT(instalments.estimated_tax)}</span></div>
            {instalments.instalments.map((i: any) => (
              <div key={i.rank} className="flex justify-between">
                <span className="text-gray-500">{t('accounting.notes.instalment', { rank: i.rank, date: formatDate(i.due_date) })}</span>
                <span>{formatDT(i.amount)}</span>
              </div>
            ))}
            <p className="mt-2 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800">{instalments.caveat}</p>
          </div>
        </div>
      )}

      {employer && (
        <div className="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <div className="flex items-center gap-2 border-b border-gray-100 px-4 py-3 font-semibold text-gray-800 dark:border-gray-700 dark:text-white">
            <FileSignature className="h-4 w-4 text-gray-400" />
            {t('accounting.notes.employerTitle', { year: employer.year })}
          </div>
          <div className="space-y-2 px-4 py-3 text-sm">
            <div className="flex justify-between">
              <span className="text-gray-500">{t('accounting.notes.employerSuppliers', { count: employer.suppliers.length })}</span>
              <span>{formatDT(employer.suppliers_total.withheld)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-500">{t('accounting.notes.employerSalaries', { count: employer.salaries.length })}</span>
              <span>{formatDT(employer.salaries_total.withheld)}</span>
            </div>
            <div className="flex justify-between border-t border-gray-100 pt-2 font-semibold dark:border-gray-700">
              <span>{t('accounting.notes.employerTotal')}</span>
              <span>{formatDT(employer.grand_total_withheld)}</span>
            </div>
            <p className="mt-2 text-xs text-gray-500">{employer.note}</p>
          </div>
        </div>
      )}
    </>
  )
}

const Stat: React.FC<{ label: string; value: string; strong?: boolean }> = ({ label, value, strong }) => (
  <div className="flex flex-col">
    <span className="text-xs text-gray-500">{label}</span>
    <span className={strong ? 'font-bold text-gray-900 dark:text-white' : 'text-gray-800 dark:text-gray-200'}>{value}</span>
  </div>
)

export default FinancialNotes

import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Copy, X } from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'

interface Agent { id: number; name: string }
interface MonthResult { month: string; label: string; created: number; skipped: number }
interface CopyResult { source_count: number; months: MonthResult[]; created: number; skipped: number }

type Target = 'next' | 'year' | 'custom'

const ym = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
const addMonths = (month: string, n: number) => {
  const [y, m] = month.split('-').map(Number)
  return ym(new Date(y, m - 1 + n, 1))
}
// « Toute l'année » : jusqu'à décembre ; depuis décembre, décembre suivant.
const yearEnd = (month: string) => {
  const [y, m] = month.split('-').map(Number)
  return `${m === 12 ? y + 1 : y}-12`
}

interface Props {
  agents: Agent[]
  defaultAgent?: string
  onClose: () => void
  onDone: () => void
}

/** Copie le planning d'un mois vers le mois suivant ou jusqu'à la fin de l'année. */
const CopyPlanningModal: React.FC<Props> = ({ agents, defaultAgent, onClose, onDone }) => {
  const { t, i18n } = useTranslation()
  const fmtMonth = (month: string) => {
    const [y, m] = month.split('-').map(Number)
    return new Date(y, m - 1, 1).toLocaleDateString(i18n.language, { month: 'long', year: 'numeric' })
  }
  const [source, setSource] = useState(() => ym(new Date()))
  const [agent, setAgent] = useState(defaultAgent || '')
  const [target, setTarget] = useState<Target>('next')
  const [customEnd, setCustomEnd] = useState(() => addMonths(ym(new Date()), 3))
  const [mode, setMode] = useState<'weekday' | 'date'>('weekday')
  const [saving, setSaving] = useState(false)

  const toMonth = target === 'next' ? addMonths(source, 1) : target === 'year' ? yearEnd(source) : customEnd
  const valid = /^\d{4}-\d{2}$/.test(source) && /^\d{4}-\d{2}$/.test(toMonth) && toMonth > source
  const payload = useMemo(() => ({
    source_month: source, to_month: toMonth, mode, ...(agent ? { agent: Number(agent) } : {}),
  }), [source, toMonth, mode, agent])

  // Aperçu recalculé à chaque changement : rien n'est écrit.
  const { data: preview, isFetching, error } = useQuery<CopyResult>({
    queryKey: ['copy-planning-preview', payload],
    queryFn: () => apiService.copyPlanning({ ...payload, dry_run: true }),
    enabled: valid,
    retry: false,
  })

  const apply = async () => {
    if (!preview?.created) return
    if (!window.confirm(t('copyPlanning.confirm', { count: preview.created, months: preview.months.length }))) return
    setSaving(true)
    try {
      const r: CopyResult = await apiService.copyPlanning(payload)
      toast.success(t('copyPlanning.done', { count: r.created }))
      onDone()
    } catch (e: any) {
      toast.error(e?.response?.data?.error || t('copyPlanning.failed'))
    } finally { setSaving(false) }
  }

  const radio = (value: Target, label: string, extra?: React.ReactNode) => (
    <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
      <input type="radio" name="copy-target" checked={target === value} onChange={() => setTarget(value)} />
      {label}{extra}
    </label>
  )

  return (
    <div className="fixed inset-0 bg-black/40 flex items-start justify-center z-50 p-4 overflow-y-auto">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-xl my-8">
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <h2 className="text-lg font-semibold flex items-center gap-2">
            <Copy className="w-5 h-5 text-brand-600" /> {t('copyPlanning.title')}
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700"><X className="w-5 h-5" /></button>
        </div>

        <div className="px-6 py-4 space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="text-sm">
              <span className="label">{t('copyPlanning.source')}</span>
              <input type="month" value={source} onChange={(e) => setSource(e.target.value)} className="input w-full" />
            </label>
            <label className="text-sm">
              <span className="label">{t('copyPlanning.team')}</span>
              <select value={agent} onChange={(e) => setAgent(e.target.value)} className="input w-full">
                <option value="">{t('passages.allTeams')}</option>
                {agents.map(a => <option key={a.id} value={String(a.id)}>{a.name}</option>)}
              </select>
            </label>
          </div>

          <div className="space-y-2">
            <span className="label">{t('copyPlanning.target')}</span>
            {radio('next', t('copyPlanning.nextMonth'))}
            {radio('year', t('copyPlanning.untilYearEnd', { month: fmtMonth(yearEnd(source)) }))}
            {radio('custom', t('copyPlanning.until'), (
              <input
                type="month" value={customEnd} onChange={(e) => { setCustomEnd(e.target.value); setTarget('custom') }}
                className="input w-40 py-1 ml-1"
              />
            ))}
          </div>

          <div className="space-y-2">
            <span className="label">{t('copyPlanning.placement')}</span>
            <label className="flex items-start gap-2 text-sm text-gray-700 cursor-pointer">
              <input type="radio" name="copy-mode" checked={mode === 'weekday'} onChange={() => setMode('weekday')} className="mt-1" />
              <span>{t('copyPlanning.modeWeekday')}<br /><span className="text-xs text-gray-500">{t('copyPlanning.modeWeekdayHint')}</span></span>
            </label>
            <label className="flex items-start gap-2 text-sm text-gray-700 cursor-pointer">
              <input type="radio" name="copy-mode" checked={mode === 'date'} onChange={() => setMode('date')} className="mt-1" />
              <span>{t('copyPlanning.modeDate')}<br /><span className="text-xs text-gray-500">{t('copyPlanning.modeDateHint')}</span></span>
            </label>
          </div>

          {/* Aperçu */}
          <div className="rounded-lg border border-gray-200 bg-gray-50 p-3 text-sm">
            {!valid ? (
              <span className="text-amber-700">{t('copyPlanning.invalidRange')}</span>
            ) : error ? (
              <span className="text-red-600">{(error as any)?.response?.data?.error || t('copyPlanning.failed')}</span>
            ) : !preview || isFetching ? (
              <span className="text-gray-500">{t('common.loading')}</span>
            ) : preview.source_count === 0 ? (
              <span className="text-gray-500">{t('copyPlanning.emptySource')}</span>
            ) : (
              <>
                <div className="font-medium text-gray-800 mb-2">
                  {t('copyPlanning.summary', { count: preview.source_count })}
                </div>
                <div className="max-h-48 overflow-y-auto divide-y divide-gray-200">
                  {preview.months.map(m => (
                    <div key={m.month} className="flex justify-between py-1">
                      <span>{m.label}</span>
                      <span className="text-gray-600">
                        {t('copyPlanning.toCreate', { count: m.created })}
                        {m.skipped > 0 && <span className="text-gray-400"> · {t('copyPlanning.alreadyThere', { count: m.skipped })}</span>}
                      </span>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
          <p className="text-xs text-gray-500">{t('copyPlanning.hint')}</p>
        </div>

        <div className="px-6 py-4 border-t flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" onClick={apply} disabled={saving || !preview?.created} className="flex items-center">
            <Copy className="w-4 h-4 mr-2" />
            {saving ? t('planning.saving') : t('copyPlanning.apply', { count: preview?.created || 0 })}
          </Button>
        </div>
      </div>
    </div>
  )
}

export default CopyPlanningModal

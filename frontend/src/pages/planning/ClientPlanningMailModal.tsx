import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Mail, Send, Save, X, RotateCcw, CalendarClock } from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'

interface PlanningClient {
  id: number
  name: string
  email: string
  passages: number
  updated_at: string | null
  last_sent_at: string | null
}

interface MailData {
  settings: { enabled: boolean; day: number; subject: string; body: string }
  defaults: { subject: string; body: string }
  placeholders: Record<string, string>
  month: string
  clients: PlanningClient[]
  next_auto_run: string | null
  next_auto_month: string
}

/** Mois suivant au format AAAA-MM (le planning qu'on envoie d'habitude). */
const nextMonth = () => {
  const d = new Date()
  d.setDate(1)
  d.setMonth(d.getMonth() + 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

const ClientPlanningMailModal: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const { t, i18n } = useTranslation()
  const [month, setMonth] = useState(nextMonth)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [autoEnabled, setAutoEnabled] = useState(false)
  const [autoDay, setAutoDay] = useState(29)
  const [sending, setSending] = useState(false)
  const [saving, setSaving] = useState(false)
  const initialized = useRef(false)
  const bodyRef = useRef<HTMLTextAreaElement>(null)

  const { data, isLoading, refetch } = useQuery<MailData>({
    queryKey: ['client-planning-mail', month],
    queryFn: () => apiService.getClientPlanningMail(month),
    enabled: /^\d{4}-\d{2}$/.test(month),
  })

  // Modèles et réglages chargés une seule fois : changer de mois ne doit pas
  // écraser un texte en cours de rédaction.
  useEffect(() => {
    if (!data || initialized.current) return
    initialized.current = true
    setSubject(data.settings.subject)
    setBody(data.settings.body)
    setAutoEnabled(data.settings.enabled)
    setAutoDay(data.settings.day)
  }, [data])

  // Nouveau mois → tous les clients joignables cochés par défaut.
  useEffect(() => {
    if (data) setSelected(new Set(data.clients.filter(c => c.email).map(c => c.id)))
  }, [data?.month, data?.clients.length]) // eslint-disable-line react-hooks/exhaustive-deps

  const clients = data?.clients || []
  const reachable = useMemo(() => clients.filter(c => c.email), [clients])
  const allChecked = reachable.length > 0 && reachable.every(c => selected.has(c.id))
  const fmtDate = (iso: string | null) => iso ? new Date(iso).toLocaleDateString(i18n.language) : '—'

  const toggle = (id: number) => setSelected(prev => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })

  const insertPlaceholder = (key: string) => {
    const el = bodyRef.current
    if (!el) { setBody(b => b + key); return }
    const start = el.selectionStart ?? body.length
    const end = el.selectionEnd ?? body.length
    setBody(body.slice(0, start) + key + body.slice(end))
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(start + key.length, start + key.length) })
  }

  const saveSettings = async () => {
    setSaving(true)
    try {
      await apiService.saveClientPlanningMail(month, { enabled: autoEnabled, day: autoDay, subject, body })
      toast.success(t('clientPlanningMail.toast.saved'))
      refetch()
    } catch (e: any) {
      toast.error(e?.response?.data?.error || t('clientPlanningMail.toast.saveFailed'))
    } finally { setSaving(false) }
  }

  const send = async () => {
    if (!selected.size) { toast.error(t('clientPlanningMail.toast.noClient')); return }
    if (!window.confirm(t('clientPlanningMail.confirmSend', { count: selected.size, month }))) return
    setSending(true)
    try {
      const r = await apiService.sendClientPlanningMail({ month, client_ids: [...selected], subject, body })
      if (r.sent) toast.success(t('clientPlanningMail.toast.sent', { count: r.sent }))
      if (r.failed) {
        toast.error(t('clientPlanningMail.toast.failed', { count: r.failed })
          + (r.errors?.[0]?.error ? ` — ${r.errors[0].error}` : ''), { duration: 8000 })
      }
      if (!r.sent && !r.failed) toast(t('clientPlanningMail.toast.nothing'))
      refetch()
    } catch (e: any) {
      toast.error(e?.response?.data?.error || t('clientPlanningMail.toast.sendFailed'))
    } finally { setSending(false) }
  }

  return (
    <div className="fixed inset-0 bg-black/40 flex items-start justify-center z-50 p-4 overflow-y-auto">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-3xl my-8">
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <h2 className="text-lg font-semibold flex items-center gap-2">
            <Mail className="w-5 h-5 text-brand-600" /> {t('clientPlanningMail.title')}
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700"><X className="w-5 h-5" /></button>
        </div>

        <div className="px-6 py-4 space-y-5">
          {/* Mois + clients */}
          <section className="space-y-2">
            <div className="flex items-center justify-between gap-3 flex-wrap">
              <label className="flex items-center gap-2 text-sm text-gray-700">
                {t('clientPlanningMail.month')}
                <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} className="input w-40" />
              </label>
              {reachable.length > 0 && (
                <label className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer">
                  <input
                    type="checkbox" checked={allChecked}
                    onChange={() => setSelected(allChecked ? new Set() : new Set(reachable.map(c => c.id)))}
                  />
                  {t('clientPlanningMail.selectAll', { count: reachable.length })}
                </label>
              )}
            </div>
            <div className="border border-gray-200 rounded-lg max-h-64 overflow-y-auto divide-y">
              {isLoading ? (
                <div className="p-4 text-sm text-gray-500">{t('common.loading', 'Chargement…')}</div>
              ) : clients.length === 0 ? (
                <div className="p-4 text-sm text-gray-500">{t('clientPlanningMail.noClients')}</div>
              ) : clients.map(c => (
                <label
                  key={c.id}
                  className={`flex items-center gap-3 px-3 py-2 text-sm ${c.email ? 'cursor-pointer hover:bg-gray-50' : 'opacity-60'}`}
                >
                  <input type="checkbox" disabled={!c.email} checked={selected.has(c.id)} onChange={() => toggle(c.id)} />
                  <div className="flex-1 min-w-0">
                    <div className="font-medium text-gray-900 truncate">{c.name}</div>
                    <div className="text-xs text-gray-500 truncate">
                      {c.email || <span className="text-amber-700">{t('clientPlanningMail.noEmail')}</span>}
                    </div>
                  </div>
                  <div className="text-xs text-gray-500 text-right whitespace-nowrap">
                    <div>{t('clientPlanningMail.passages', { count: c.passages })}</div>
                    <div>{t('clientPlanningMail.updatedOn', { date: fmtDate(c.updated_at) })}</div>
                    {c.last_sent_at && (
                      <div className="text-green-700">{t('clientPlanningMail.sentOn', { date: fmtDate(c.last_sent_at) })}</div>
                    )}
                  </div>
                </label>
              ))}
            </div>
          </section>

          {/* Objet + texte */}
          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <label className="label mb-0">{t('clientPlanningMail.subject')}</label>
              {data && (
                <button
                  type="button"
                  onClick={() => { setSubject(data.defaults.subject); setBody(data.defaults.body) }}
                  className="text-xs text-brand-600 hover:text-brand-800 inline-flex items-center gap-1"
                >
                  <RotateCcw className="w-3 h-3" /> {t('clientPlanningMail.resetText')}
                </button>
              )}
            </div>
            <input value={subject} onChange={(e) => setSubject(e.target.value)} className="input w-full" maxLength={255} />
            <label className="label">{t('clientPlanningMail.body')}</label>
            <textarea ref={bodyRef} value={body} onChange={(e) => setBody(e.target.value)} rows={10} className="input w-full font-mono text-sm" />
            {data && (
              <div className="flex flex-wrap gap-1.5 items-center">
                <span className="text-xs text-gray-500">{t('clientPlanningMail.variables')}</span>
                {Object.entries(data.placeholders).map(([key, label]) => (
                  <button
                    key={key} type="button" title={label} onClick={() => insertPlaceholder(key)}
                    className="text-xs font-mono px-2 py-0.5 rounded bg-gray-100 hover:bg-brand-50 text-gray-700"
                  >
                    {key}
                  </button>
                ))}
              </div>
            )}
          </section>

          {/* Envoi automatique */}
          <section className="rounded-lg border border-gray-200 bg-gray-50 p-4 space-y-2">
            <div className="flex items-center gap-2 font-medium text-gray-800 text-sm">
              <CalendarClock className="w-4 h-4 text-brand-600" /> {t('clientPlanningMail.autoTitle')}
            </div>
            <label className="flex items-center gap-2 text-sm text-gray-700 flex-wrap cursor-pointer">
              <input type="checkbox" checked={autoEnabled} onChange={(e) => setAutoEnabled(e.target.checked)} />
              {t('clientPlanningMail.autoLabelBefore')}
              <input
                type="number" min={1} max={31} value={autoDay}
                onChange={(e) => setAutoDay(Math.min(31, Math.max(1, Number(e.target.value) || 1)))}
                className="input w-20 py-1"
              />
              {t('clientPlanningMail.autoLabelAfter')}
            </label>
            <p className="text-xs text-gray-500">{t('clientPlanningMail.autoHint')}</p>
            {data?.next_auto_run && data.settings.enabled && (
              <p className="text-xs text-green-700">
                {t('clientPlanningMail.nextRun', { date: fmtDate(data.next_auto_run), month: data.next_auto_month })}
              </p>
            )}
            <div>
              <Button variant="outline" size="sm" onClick={saveSettings} disabled={saving}>
                <Save className="w-4 h-4 mr-1" /> {saving ? t('planning.saving') : t('clientPlanningMail.saveSettings')}
              </Button>
            </div>
          </section>
        </div>

        <div className="px-6 py-4 border-t flex items-center justify-end gap-2">
          <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" onClick={send} disabled={sending || !selected.size} className="flex items-center">
            <Send className="w-4 h-4 mr-2" />
            {sending ? t('clientPlanningMail.sending') : t('clientPlanningMail.send', { count: selected.size })}
          </Button>
        </div>
      </div>
    </div>
  )
}

export default ClientPlanningMailModal

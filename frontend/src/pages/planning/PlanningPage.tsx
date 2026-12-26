import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import FullCalendar from '@fullcalendar/react'
import dayGridPlugin from '@fullcalendar/daygrid'
import timeGridPlugin from '@fullcalendar/timegrid'
import listPlugin from '@fullcalendar/list'
import interactionPlugin from '@fullcalendar/interaction'
import frLocale from '@fullcalendar/core/locales/fr'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { CalendarDays, X, Trash2, Save, Plus, Users, Mail, CheckCircle2, Copy } from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import Input from '../../components/ui/Input'
import ContactSelect from '../../components/ui/ContactSelect'
import AssignmentView from './AssignmentView'
import TeamPlanningExport from './TeamPlanningExport'
import ClientPlanningMailModal from './ClientPlanningMailModal'
import ValidatePassageModal from './ValidatePassageModal'
import CopyPlanningModal from './CopyPlanningModal'
import { statusColor, STATUS_ORDER } from './status'
import './planning.css'

interface Agent { id: number; name: string; email?: string }

interface ApptForm {
  id?: number
  agent: string
  client: string
  date: string
  start_time: string
  end_time: string
  status: string
  notes: string
  site_name?: string
}

const emptyForm = (): ApptForm => ({
  id: undefined, agent: '', client: '', date: '', start_time: '09:00', end_time: '', status: 'planned', notes: '', site_name: '',
})

const PlanningPage: React.FC = () => {
  const { t, i18n } = useTranslation()
  const statusLabel = (s: string) => t(`passages.statuses.${s}`, s)
  const queryClient = useQueryClient()
  const [searchParams] = useSearchParams()
  const [mode, setMode] = useState<'calendar' | 'assign'>('calendar')
  // Pré-sélection de l'agent via ?agent=<id> (depuis la fiche agent).
  const [agentFilter, setAgentFilter] = useState<string>(searchParams.get('agent') || '')
  const [statusFilter, setStatusFilter] = useState<string>('')
  const [range, setRange] = useState<{ start: string; end: string }>({ start: '', end: '' })
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState<ApptForm>(emptyForm())
  const [saving, setSaving] = useState(false)
  const [showMail, setShowMail] = useState(false)
  const [showCopy, setShowCopy] = useState(false)
  // Passage ouvert dans le formulaire (tel que reçu) et passage à terminer.
  const [editedAppt, setEditedAppt] = useState<any>(null)
  const [finishAppt, setFinishAppt] = useState<any>(null)

  const { data: agents = [] } = useQuery<Agent[]>({
    queryKey: ['agents'],
    queryFn: () => apiService.getAgents(),
  })

  const { data: appointments = [] } = useQuery<any[]>({
    queryKey: ['appointments', range, agentFilter],
    queryFn: () => apiService.getAppointments({
      date_from: range.start, date_to: range.end, agent: agentFilter || undefined,
    }),
    enabled: Boolean(range.start),
  })

  const events = useMemo(() => appointments
    .filter((a: any) => !statusFilter || a.status === statusFilter)
    .map((a: any) => ({
    id: String(a.id),
    title: `${a.client_name || t('planning.clientFallback')}${a.agent_name ? ` — ${a.agent_name}` : ''}`,
    start: `${a.date}T${a.start_time}`,
    end: a.end_time ? `${a.date}T${a.end_time}` : undefined,
    backgroundColor: statusColor(a.status),
    borderColor: statusColor(a.status),
    extendedProps: { appt: a },
  })), [appointments, statusFilter, t])

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['appointments'] })

  // Contenu personnalisé d'un événement : heure + client + agent.
  const renderEvent = (arg: any) => {
    const a = arg.event.extendedProps?.appt
    return (
      <div className="mizan-evt">
        {arg.timeText ? <span className="mizan-evt-time">{arg.timeText}</span> : null}
        <span className="mizan-evt-title">{a?.client_name || arg.event.title}</span>
        {a?.site_name ? <span className="mizan-evt-sub">🏢 {a.site_name}</span> : null}
        {a?.agent_name ? <span className="mizan-evt-sub">{a.agent_name}</span> : null}
      </div>
    )
  }

  const openCreate = (date?: string, start?: string, end?: string) => {
    setForm({ ...emptyForm(), agent: agentFilter || '', date: date || new Date().toISOString().slice(0, 10), start_time: start || '09:00', end_time: end || '' })
    setShowForm(true)
  }

  const openEdit = (a: any) => {
    setEditedAppt(a)
    setForm({
      id: a.id, agent: String(a.agent), client: String(a.client), date: a.date,
      start_time: (a.start_time || '').slice(0, 5), end_time: (a.end_time || '').slice(0, 5),
      status: a.status, notes: a.notes || '', site_name: a.site_name || '',
    })
    setShowForm(true)
  }

  const save = async () => {
    if (!form.agent) { toast.error(t('planning.toast.chooseTeam')); return }
    if (!form.client) { toast.error(t('planning.toast.chooseClient')); return }
    if (!form.date || !form.start_time) { toast.error(t('planning.toast.dateTimeRequired')); return }
    setSaving(true)
    const payload = {
      agent: Number(form.agent), client: Number(form.client), date: form.date,
      start_time: form.start_time, end_time: form.end_time || null,
      status: form.status, notes: form.notes,
    }
    try {
      if (form.id) await apiService.updateAppointment(form.id, payload)
      else await apiService.createAppointment(payload)
      toast.success(form.id ? t('planning.toast.updated') : t('planning.toast.created'))
      setShowForm(false)
      invalidate()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || (e?.response?.data && Object.values(e.response.data)?.[0]) || t('planning.toast.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  const remove = async () => {
    if (!form.id || !window.confirm(t('planning.toast.confirmDelete'))) return
    try {
      await apiService.deleteAppointment(form.id)
      toast.success(t('planning.toast.deleted'))
      setShowForm(false)
      invalidate()
    } catch { toast.error(t('planning.toast.deleteFailed')) }
  }

  // Déplacement / redimensionnement d'un événement -> mise à jour de la date/heure.
  const onEventChange = async (info: any) => {
    const e = info.event
    try {
      await apiService.updateAppointment(Number(e.id), {
        date: e.startStr.slice(0, 10),
        start_time: e.startStr.slice(11, 16),
        end_time: e.end ? e.endStr.slice(11, 16) : null,
      })
      invalidate()
    } catch {
      toast.error(t('planning.toast.moveFailed'))
      info.revert()
    }
  }

  return (
    <div className="p-6 space-y-4">
      {/* Titre + actions (filtre agent + nouveau RDV) */}
      <div className="flex items-start justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <CalendarDays className="w-7 h-7 text-brand-600 flex-shrink-0" />
          <div>
            <h1 className="text-2xl font-bold text-gray-900">{t('planning.title')}</h1>
            <p className="text-sm text-gray-500">{t('planning.subtitle')}</p>
          </div>
        </div>
        {mode === 'calendar' && (
          <div className="flex items-center gap-2 flex-wrap">
            <select
              value={agentFilter}
              onChange={(e) => setAgentFilter(e.target.value)}
              className="input min-w-[11rem]"
            >
              <option value="">{t('passages.allTeams')}</option>
              {agents.map(a => <option key={a.id} value={String(a.id)}>{a.name}</option>)}
            </select>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="input min-w-[10rem]"
            >
              <option value="">{t('planning.allStatuses')}</option>
              {STATUS_ORDER.map(s => <option key={s} value={s}>{statusLabel(s)}</option>)}
            </select>
            <Button variant="primary" onClick={() => openCreate()} className="whitespace-nowrap">
              <Plus className="h-4 w-4 mr-1" /> {t('planning.appointment')}
            </Button>
          </div>
        )}
      </div>

      {/* Bascule Calendrier / Affectation + export équipe + envoi aux clients */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="inline-flex rounded-lg border border-gray-200 overflow-hidden bg-white shadow-sm">
          <button
            onClick={() => setMode('calendar')}
            className={`flex items-center gap-1.5 px-4 py-2 text-sm font-medium whitespace-nowrap transition-colors ${mode === 'calendar' ? 'bg-brand-600 text-white' : 'bg-white text-gray-600 hover:bg-gray-50'}`}
          >
            <CalendarDays className="h-4 w-4" /> {t('planning.calendar')}
          </button>
          <button
            onClick={() => setMode('assign')}
            className={`flex items-center gap-1.5 px-4 py-2 text-sm font-medium whitespace-nowrap border-l border-gray-200 transition-colors ${mode === 'assign' ? 'bg-brand-600 text-white' : 'bg-white text-gray-600 hover:bg-gray-50'}`}
          >
            <Users className="h-4 w-4" /> {t('planning.assignment')}
          </button>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {mode === 'calendar' && agentFilter && (
            <TeamPlanningExport agentId={agentFilter} agentName={agents.find(a => String(a.id) === agentFilter)?.name || ''} />
          )}
          <Button variant="outline" size="sm" onClick={() => setShowCopy(true)} className="whitespace-nowrap">
            <Copy className="h-4 w-4 mr-1" /> {t('copyPlanning.open')}
          </Button>
          <Button variant="outline" size="sm" onClick={() => setShowMail(true)} className="whitespace-nowrap">
            <Mail className="h-4 w-4 mr-1" /> {t('clientPlanningMail.open')}
          </Button>
        </div>
      </div>

      {showMail && <ClientPlanningMailModal onClose={() => setShowMail(false)} />}

      {showCopy && (
        <CopyPlanningModal
          agents={agents}
          defaultAgent={agentFilter}
          onClose={() => setShowCopy(false)}
          onDone={() => { setShowCopy(false); invalidate() }}
        />
      )}

      {finishAppt && (
        <ValidatePassageModal
          passage={finishAppt}
          onClose={() => setFinishAppt(null)}
          onSaved={() => { setFinishAppt(null); invalidate() }}
        />
      )}

      {agents.length === 0 && (
        <div className="bg-amber-50 text-amber-800 px-4 py-3 rounded-lg text-sm border border-amber-200">
          {t('planning.noTeams')}
        </div>
      )}

      {/* Légende des statuts (couleurs) */}
      {mode === 'calendar' && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-1">
          {STATUS_ORDER.map(s => (
            <div key={s} className="flex items-center gap-1.5 text-xs text-gray-600">
              <span className="w-3 h-3 rounded-full" style={{ backgroundColor: statusColor(s) }} />
              {statusLabel(s)}
            </div>
          ))}
        </div>
      )}

      {mode === 'assign' ? (
        <AssignmentView />
      ) : (
      <div className="mizan-calendar bg-white border border-gray-200 rounded-xl p-4 shadow-sm">
        <FullCalendar
          plugins={[dayGridPlugin, timeGridPlugin, listPlugin, interactionPlugin]}
          initialView="timeGridWeek"
          locale={i18n.language.startsWith('fr') ? frLocale : 'en'}
          headerToolbar={{
            left: 'prev,next today',
            center: 'title',
            right: 'dayGridMonth,timeGridWeek,timeGridDay,listWeek',
          }}
          buttonText={{ today: t('planning.cal.today'), month: t('planning.cal.month'), week: t('planning.cal.week'), day: t('planning.cal.day'), list: t('planning.cal.list') }}
          slotMinTime="06:00:00"
          slotMaxTime="21:00:00"
          slotDuration="00:30:00"
          expandRows
          allDaySlot={false}
          nowIndicator
          height="auto"
          firstDay={1}
          dayMaxEvents={3}
          eventDisplay="block"
          events={events}
          eventContent={renderEvent}
          selectable
          selectMirror
          editable
          eventResizableFromStart
          select={(info) => openCreate(info.startStr.slice(0, 10), info.startStr.slice(11, 16), info.end ? info.endStr.slice(11, 16) : '')}
          eventClick={(info) => openEdit(info.event.extendedProps.appt)}
          eventDrop={onEventChange}
          eventResize={onEventChange}
          datesSet={(info) => setRange({ start: info.startStr.slice(0, 10), end: info.endStr.slice(0, 10) })}
        />
      </div>
      )}

      {showForm && (
        <div className="fixed inset-0 bg-black/40 flex items-start justify-center z-50 p-4 overflow-y-auto">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg my-8">
            <div className="flex items-center justify-between px-6 py-4 border-b">
              <h2 className="text-lg font-semibold">{form.id ? t('planning.editAppointment') : t('planning.newAppointment')}</h2>
              <button onClick={() => setShowForm(false)} className="text-gray-400 hover:text-gray-700"><X className="w-5 h-5" /></button>
            </div>
            <div className="px-6 py-4 space-y-4">
              <div>
                <label className="label">{t('planning.teamRequired')}</label>
                <select value={form.agent} onChange={(e) => setForm(f => ({ ...f, agent: e.target.value }))} className="input w-full">
                  <option value="">{t('planning.chooseTeam')}</option>
                  {agents.map(a => <option key={a.id} value={String(a.id)}>{a.name}</option>)}
                </select>
              </div>
              <div>
                <label className="label">{t('planning.clientRequired')}</label>
                <ContactSelect
                  value={form.client}
                  onChange={(id) => setForm(f => ({ ...f, client: id ? String(id) : '' }))}
                  placeholder={t('planning.chooseClient')}
                />
              </div>
              <div className="grid grid-cols-3 gap-3">
                <Input label={t('planning.dayRequired')} type="date" value={form.date} onChange={(e) => setForm(f => ({ ...f, date: e.target.value }))} />
                <Input label={t('planning.arrivalRequired')} type="time" value={form.start_time} onChange={(e) => setForm(f => ({ ...f, start_time: e.target.value }))} />
                <Input label={t('planning.departure')} type="time" value={form.end_time} onChange={(e) => setForm(f => ({ ...f, end_time: e.target.value }))} />
              </div>
              {form.site_name ? (
                <div className="text-sm bg-gray-50 border border-gray-200 rounded-lg px-3 py-2 text-gray-700">
                  🏢 {t('planning.siteLabel')} <span className="font-medium">{form.site_name}</span>
                </div>
              ) : null}
              <div>
                <div className="flex items-center justify-between">
                  <label className="label">{t('planning.status')}</label>
                  {form.status === 'cancelled' && (
                    <button
                      type="button"
                      onClick={() => setForm(f => ({ ...f, status: 'planned' }))}
                      className="text-xs font-medium text-brand-600 hover:text-brand-800"
                    >
                      {t('planning.reschedule')}
                    </button>
                  )}
                </div>
                <select value={form.status} onChange={(e) => setForm(f => ({ ...f, status: e.target.value }))} className="input w-full">
                  <option value="planned">{t('passages.statuses.planned')}</option>
                  <option value="in_progress">{t('passages.statuses.in_progress')}</option>
                  <option value="done">{t('passages.statuses.done')}</option>
                  <option value="cancelled">{t('passages.statuses.cancelled')}</option>
                </select>
              </div>
              <div>
                <label className="label">
                  {form.status === 'cancelled' ? t('planning.cancelReason') : t('planning.notes')}
                </label>
                <textarea
                  value={form.notes}
                  onChange={(e) => setForm(f => ({ ...f, notes: e.target.value }))}
                  rows={2}
                  className="input w-full"
                  placeholder={form.status === 'cancelled' ? t('planning.cancelReasonPlaceholder') : ''}
                />
              </div>
            </div>
            <div className="px-6 py-4 border-t flex items-center justify-between">
              <div className="flex items-center gap-4">
                {form.id && (
                  <button onClick={remove} className="inline-flex items-center gap-1 text-red-600 hover:text-red-700 text-sm">
                    <Trash2 className="w-4 h-4" /> {t('planning.delete')}
                  </button>
                )}
                {form.id && editedAppt?.status !== 'done' && (
                  <button
                    onClick={() => { setShowForm(false); setFinishAppt(editedAppt) }}
                    className="inline-flex items-center gap-1 text-green-700 hover:text-green-800 text-sm font-medium"
                  >
                    <CheckCircle2 className="w-4 h-4" /> {t('passages.validate.finish')}
                  </button>
                )}
              </div>
              <div className="flex gap-2">
                <Button variant="outline" onClick={() => setShowForm(false)}>{t('common.cancel')}</Button>
                <Button variant="primary" onClick={save} disabled={saving} className="flex items-center">
                  <Save className="w-4 h-4 mr-2" /> {saving ? t('planning.saving') : t('planning.save')}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default PlanningPage

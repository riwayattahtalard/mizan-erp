import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import FullCalendar from '@fullcalendar/react'
import timeGridPlugin from '@fullcalendar/timegrid'
import dayGridPlugin from '@fullcalendar/daygrid'
import interactionPlugin, { Draggable } from '@fullcalendar/interaction'
import frLocale from '@fullcalendar/core/locales/fr'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Search, GripVertical, ChevronRight, ChevronDown, Building2, X, Save, Trash2, CheckCircle2 } from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import { statusColor, STATUS_ORDER } from './status'
import TeamPlanningExport from './TeamPlanningExport'
import ValidatePassageModal from './ValidatePassageModal'
import './planning.css'

interface Agent { id: number; name: string }

const AssignmentView: React.FC = () => {
  const { t, i18n } = useTranslation()
  const statusLabel = (s: string) => t(`passages.statuses.${s}`, s)
  const queryClient = useQueryClient()
  const [agent, setAgent] = useState<string>('')
  const [search, setSearch] = useState('')
  const [debounced, setDebounced] = useState('')
  const [range, setRange] = useState<{ start: string; end: string }>({ start: '', end: '' })
  const listRef = useRef<HTMLDivElement>(null)

  // Arbre clients -> sites (sous-sites).
  const [expanded, setExpanded] = useState<Record<number, boolean>>({})
  const [sitesByClient, setSitesByClient] = useState<Record<number, any[]>>({})
  const [loadingSites, setLoadingSites] = useState<Record<number, boolean>>({})

  // Passage sélectionné (modal d'édition / annulation).
  const [editAppt, setEditAppt] = useState<any>(null)
  const [finishAppt, setFinishAppt] = useState<any>(null)

  useEffect(() => {
    const h = setTimeout(() => setDebounced(search.trim()), 300)
    return () => clearTimeout(h)
  }, [search])

  const { data: agents = [] } = useQuery<Agent[]>({ queryKey: ['agents'], queryFn: () => apiService.getAgents() })

  const { data: clientsData } = useQuery({
    queryKey: ['contacts', 'assign', debounced],
    queryFn: () => apiService.getContacts({ search: debounced || undefined, page_size: 200 }),
  })
  const clients: any[] = clientsData?.results || clientsData || []
  const clientTotal: number = clientsData?.count ?? clients.length

  const { data: appointments = [] } = useQuery<any[]>({
    queryKey: ['appointments', range, agent],
    queryFn: () => apiService.getAppointments({ date_from: range.start, date_to: range.end, agent: agent || undefined }),
    enabled: Boolean(range.start && agent),
  })

  const events = useMemo(() => appointments.map((a: any) => ({
    id: String(a.id),
    title: a.site_name ? `${a.client_name} · ${a.site_name}` : (a.client_name || t('planning.clientFallback')),
    start: `${a.date}T${a.start_time}`,
    end: a.end_time ? `${a.date}T${a.end_time}` : undefined,
    backgroundColor: statusColor(a.status),
    borderColor: statusColor(a.status),
    extendedProps: { appt: a },
  })), [appointments, t])

  const toggleExpand = async (clientId: number) => {
    const isOpen = !!expanded[clientId]
    setExpanded(prev => ({ ...prev, [clientId]: !isOpen }))
    if (!isOpen && !sitesByClient[clientId]) {
      setLoadingSites(prev => ({ ...prev, [clientId]: true }))
      try {
        const res = await apiService.getSites({ contact: clientId, page_size: 200 })
        const list = res?.results || res || []
        setSitesByClient(prev => ({ ...prev, [clientId]: list }))
      } catch {
        setSitesByClient(prev => ({ ...prev, [clientId]: [] }))
      } finally {
        setLoadingSites(prev => ({ ...prev, [clientId]: false }))
      }
    }
  }

  // Rend chaque ligne (client = siège, ou site) glissable vers le calendrier.
  useEffect(() => {
    if (!listRef.current) return
    const draggable = new Draggable(listRef.current, {
      itemSelector: '.fc-drag-item',
      eventData: (el) => ({ title: el.getAttribute('data-name') || t('planning.clientFallback'), create: false }),
    })
    return () => draggable.destroy()
  }, [agent, clients, expanded, sitesByClient, t])

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['appointments'] })

  const handleDrop = async (info: any) => {
    if (!agent) { toast.error(t('assignment.toast.chooseTeamFirst')); return }
    const el = info.draggedEl
    const clientId = el.getAttribute('data-client')
    const siteId = el.getAttribute('data-site')
    if (!clientId) return
    const dateStr: string = info.dateStr || ''
    const date = dateStr.slice(0, 10)
    const start_time = info.allDay ? '09:00' : dateStr.slice(11, 16)
    try {
      await apiService.createAppointment({
        agent: Number(agent), client: Number(clientId),
        site: siteId ? Number(siteId) : null,
        date, start_time, end_time: null, status: 'planned',
      })
      toast.success(siteId ? t('assignment.toast.siteAssigned') : t('assignment.toast.clientAssigned'))
      invalidate()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || t('assignment.toast.assignFailed'))
    }
  }

  const onEventChange = async (info: any) => {
    const e = info.event
    try {
      await apiService.updateAppointment(Number(e.id), {
        date: e.startStr.slice(0, 10),
        start_time: e.startStr.slice(11, 16),
        end_time: e.end ? e.endStr.slice(11, 16) : null,
      })
      invalidate()
    } catch { toast.error(t('planning.toast.moveFailed')); info.revert() }
  }

  const saveEdit = async () => {
    if (!editAppt) return
    try {
      await apiService.updateAppointment(editAppt.id, { status: editAppt.status, notes: editAppt.notes || '', date: editAppt.date })
      toast.success(t('assignment.toast.updated'))
      setEditAppt(null)
      invalidate()
    } catch { toast.error(t('assignment.toast.saveFailed')) }
  }

  const deleteEdit = async () => {
    if (!editAppt || !window.confirm(t('assignment.toast.confirmRemove'))) return
    try {
      await apiService.deleteAppointment(editAppt.id)
      toast.success(t('assignment.toast.removed'))
      setEditAppt(null)
      invalidate()
    } catch { toast.error(t('planning.toast.deleteFailed')) }
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-sm text-gray-600">{t('assignment.teamToPlan')}</span>
        <select value={agent} onChange={(e) => setAgent(e.target.value)} className="input max-w-xs">
          <option value="">{t('planning.chooseTeam')}</option>
          {agents.map(a => <option key={a.id} value={String(a.id)}>{a.name}</option>)}
        </select>
        {agent && <span className="text-xs text-gray-400">{t('assignment.dragHint')}</span>}
        {agent && (
          <div className="ml-auto">
            <TeamPlanningExport agentId={agent} agentName={agents.find(a => String(a.id) === agent)?.name || ''} />
          </div>
        )}
      </div>

      {/* Légende des statuts */}
      {agent && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-1">
          {STATUS_ORDER.map(s => (
            <div key={s} className="flex items-center gap-1.5 text-xs text-gray-600">
              <span className="w-3 h-3 rounded-full" style={{ backgroundColor: statusColor(s) }} />
              {statusLabel(s)}
            </div>
          ))}
        </div>
      )}

      {!agent ? (
        <div className="bg-brand-50 text-brand-800 px-4 py-3 rounded-lg text-sm">
          {t('assignment.selectTeamHint')}
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
          {/* Liste clients + sites (gauche) */}
          <div className="lg:col-span-1 bg-white border border-gray-200 rounded-lg p-3">
            <div className="relative mb-1">
              <Search className="w-4 h-4 absolute left-3 top-2.5 text-gray-400" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={t('assignment.searchClient')}
                className="input pl-9 w-full text-sm"
              />
            </div>
            <p className="text-[11px] text-gray-400 mb-2">
              {t('assignment.shown', { count: clients.length })}{clientTotal > clients.length ? t('assignment.shownOfSuffix', { total: clientTotal }) : ''}
            </p>
            <div ref={listRef} className="space-y-1 max-h-[60vh] overflow-auto">
              {clients.length === 0 ? (
                <p className="text-sm text-gray-400 text-center py-6">{t('agentDetail.noClient')}</p>
              ) : clients.map((c: any) => {
                const name = c.display_name || c.name
                const isOpen = !!expanded[c.id]
                const sites = sitesByClient[c.id] || []
                return (
                  <div key={c.id}>
                    {/* Ligne client (= siège, glissable) */}
                    <div className="flex items-center gap-1">
                      <button
                        onClick={() => toggleExpand(c.id)}
                        className="p-1 text-gray-400 hover:text-gray-700 flex-shrink-0"
                        title={t('assignment.viewSites')}
                      >
                        {isOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
                      </button>
                      <div
                        className="fc-drag-item flex items-center gap-2 px-2 py-2 rounded border border-gray-200 bg-gray-50 cursor-grab hover:bg-brand-50 hover:border-brand-200 text-sm flex-1 min-w-0"
                        data-client={c.id}
                        data-name={name}
                        title={t('assignment.dragToCalendarHq')}
                      >
                        <GripVertical className="w-4 h-4 text-gray-400 flex-shrink-0" />
                        <span className="truncate">{name}</span>
                      </div>
                    </div>

                    {/* Sous-sites */}
                    {isOpen && (
                      <div className="ml-6 mt-1 space-y-1">
                        {loadingSites[c.id] ? (
                          <p className="text-xs text-gray-400 py-1">{t('assignment.loadingSites')}</p>
                        ) : sites.length === 0 ? (
                          <p className="text-xs text-gray-400 py-1 italic">{t('assignment.noSite')}</p>
                        ) : sites.map((s: any) => (
                          <div
                            key={s.id}
                            className="fc-drag-item flex items-center gap-2 px-2 py-1.5 rounded border border-emerald-100 bg-emerald-50 cursor-grab hover:bg-emerald-100 text-xs"
                            data-client={c.id}
                            data-site={s.id}
                            data-name={`${name} · ${s.designation}`}
                            title={t('assignment.dragToCalendarSite')}
                          >
                            <Building2 className="w-3.5 h-3.5 text-emerald-600 flex-shrink-0" />
                            <span className="truncate">{s.designation}{s.code ? ` (${s.code})` : ''}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>

          {/* Calendrier (droite) */}
          <div className="mizan-calendar lg:col-span-3 bg-white border border-gray-200 rounded-xl p-4 shadow-sm">
            <FullCalendar
              plugins={[timeGridPlugin, dayGridPlugin, interactionPlugin]}
              initialView="timeGridWeek"
              locale={i18n.language.startsWith('fr') ? frLocale : 'en'}
              headerToolbar={{ left: 'prev,next today', center: 'title', right: 'dayGridMonth,timeGridWeek,timeGridDay' }}
              buttonText={{ today: t('planning.cal.today'), month: t('planning.cal.month'), week: t('planning.cal.week'), day: t('planning.cal.day') }}
              slotMinTime="06:00:00"
              slotMaxTime="21:00:00"
              slotDuration="00:30:00"
              expandRows
              allDaySlot={false}
              nowIndicator
              height="auto"
              firstDay={1}
              droppable
              editable
              eventResizableFromStart
              events={events}
              drop={handleDrop}
              eventDrop={onEventChange}
              eventResize={onEventChange}
              eventClick={(info) => setEditAppt({ ...info.event.extendedProps.appt, _saved_status: info.event.extendedProps.appt.status })}
              datesSet={(info) => setRange({ start: info.startStr.slice(0, 10), end: info.endStr.slice(0, 10) })}
            />
          </div>
        </div>
      )}

      {/* Modal édition / annulation d'un passage */}
      {editAppt && (
        <div className="fixed inset-0 bg-black/40 flex items-start justify-center z-50 p-4 overflow-y-auto" onClick={() => setEditAppt(null)}>
          <div className="bg-white rounded-xl shadow-xl w-full max-w-md my-8" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between px-6 py-4 border-b">
              <h2 className="text-lg font-semibold">{t('assignment.passage')}</h2>
              <button onClick={() => setEditAppt(null)} className="text-gray-400 hover:text-gray-700"><X className="w-5 h-5" /></button>
            </div>
            <div className="px-6 py-4 space-y-4">
              <div className="text-sm text-gray-700">
                <div className="font-medium">{editAppt.client_name}</div>
                {editAppt.site_name && <div className="text-gray-500">🏢 {editAppt.site_name}</div>}
                <div className="text-gray-500">{editAppt.date} · {(editAppt.start_time || '').slice(0, 5)}</div>
              </div>
              <div>
                <label className="label">{t('passages.cols.date')}</label>
                <input
                  type="date"
                  value={editAppt.date || ''}
                  onChange={(e) => setEditAppt((a: any) => ({ ...a, date: e.target.value }))}
                  className="input w-full"
                />
              </div>
              <div>
                <div className="flex items-center justify-between">
                  <label className="label">{t('planning.status')}</label>
                  {editAppt.status === 'cancelled' && (
                    <button
                      type="button"
                      onClick={() => setEditAppt((a: any) => ({ ...a, status: 'planned' }))}
                      className="text-xs font-medium text-brand-600 hover:text-brand-800"
                    >
                      {t('assignment.reschedule')}
                    </button>
                  )}
                </div>
                <select
                  value={editAppt.status}
                  onChange={(e) => setEditAppt((a: any) => ({ ...a, status: e.target.value }))}
                  className="input w-full"
                >
                  <option value="planned">{t('passages.statuses.planned')}</option>
                  <option value="in_progress">{t('passages.statuses.in_progress')}</option>
                  <option value="done">{t('passages.statuses.done')}</option>
                  <option value="cancelled">{t('passages.statuses.cancelled')}</option>
                </select>
              </div>
              <div>
                <label className="label">
                  {editAppt.status === 'cancelled' ? t('planning.cancelReason') : t('planning.notes')}
                </label>
                <textarea
                  value={editAppt.notes || ''}
                  onChange={(e) => setEditAppt((a: any) => ({ ...a, notes: e.target.value }))}
                  rows={2}
                  className="input w-full"
                  placeholder={editAppt.status === 'cancelled' ? t('planning.cancelReasonPlaceholder') : ''}
                />
              </div>
            </div>
            <div className="px-6 py-4 border-t flex items-center justify-between">
              <div className="flex items-center gap-4">
                <button onClick={deleteEdit} className="inline-flex items-center gap-1 text-red-600 hover:text-red-700 text-sm">
                  <Trash2 className="w-4 h-4" /> {t('assignment.remove')}
                </button>
                {editAppt._saved_status !== 'done' && (
                  <button
                    onClick={() => { setFinishAppt(editAppt); setEditAppt(null) }}
                    className="inline-flex items-center gap-1 text-green-700 hover:text-green-800 text-sm font-medium"
                  >
                    <CheckCircle2 className="w-4 h-4" /> {t('passages.validate.finish')}
                  </button>
                )}
              </div>
              <div className="flex gap-2">
                <Button variant="outline" onClick={() => setEditAppt(null)}>{t('common.cancel')}</Button>
                <Button variant="primary" onClick={saveEdit} className="flex items-center">
                  <Save className="w-4 h-4 mr-2" /> {t('planning.save')}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {finishAppt && (
        <ValidatePassageModal
          passage={finishAppt}
          onClose={() => setFinishAppt(null)}
          onSaved={() => { setFinishAppt(null); invalidate() }}
        />
      )}
    </div>
  )
}

export default AssignmentView

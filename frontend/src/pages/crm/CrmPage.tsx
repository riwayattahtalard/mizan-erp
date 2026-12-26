import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  Target, Plus, TrendingUp, CheckCircle2, XCircle, Clock, BellRing, Trash2,
  CalendarDays, FileText, ListTodo, X, Percent, BarChart3, Phone, Mail,
  MessageCircle, Users as UsersIcon, StickyNote, Send, Settings2, ArrowUp, ArrowDown,
} from 'lucide-react'

import { apiService } from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

// Les étapes ouvertes sont personnalisables par société (API /crm/stages/) ;
// « won » et « lost » restent structurels.
type Stage = string
const isClosed = (s: Stage) => s === 'won' || s === 'lost'

interface StageConfig { id: number; key: string; label: string; position: number; default_probability: number; is_active: boolean }
interface FieldConfig { id: number; key: string; label: string; field_type: string; choices: string[]; position: number; is_active: boolean }

// Couleurs des colonnes : palette cyclique pour les étapes ouvertes, fixes pour won/lost.
const OPEN_PALETTE = [
  { dot: 'bg-gray-400', head: 'border-gray-300 dark:border-gray-600' },
  { dot: 'bg-brand-500', head: 'border-brand-300 dark:border-brand-800' },
  { dot: 'bg-indigo-500', head: 'border-indigo-300 dark:border-indigo-800' },
  { dot: 'bg-amber-500', head: 'border-amber-300 dark:border-amber-800' },
  { dot: 'bg-teal-500', head: 'border-teal-300 dark:border-teal-800' },
  { dot: 'bg-purple-500', head: 'border-purple-300 dark:border-purple-800' },
]
const CLOSED_STYLE: Record<string, { dot: string; head: string }> = {
  won: { dot: 'bg-green-500', head: 'border-green-300 dark:border-green-800' },
  lost: { dot: 'bg-red-400', head: 'border-red-300 dark:border-red-800' },
}

interface Opportunity {
  id: number; contact: number; contact_name: string; title: string; stage: Stage
  amount: string; probability: number; expected_close: string | null; notes: string
  sales_order: number | null; sales_order_number?: string | null
  weighted_amount: number; open_tasks: number; lost_reason: string
  assigned_to: number | null; assigned_to_name?: string | null
  custom_data: Record<string, any>
  score: number | null
}

// Icônes de la timeline d'activité, par type d'échange.
const ACTIVITY_ICON: Record<string, any> = {
  call: Phone, email: Mail, whatsapp: MessageCircle, meeting: UsersIcon, note: StickyNote,
}
interface CrmTask {
  id: number; title: string; due_date: string; done: boolean
  contact: number | null; contact_name: string | null
  opportunity: number | null; opportunity_title: string | null
}

const emptyForm = { contact: '', title: '', amount: '', probability: '', expected_close: '', notes: '', stage: 'prospect' as Stage, lost_reason: '', assigned_to: '', custom_data: {} as Record<string, any> }

const CrmPage: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [tab, setTab] = useState<'pipeline' | 'reports'>('pipeline')
  const [modal, setModal] = useState<null | { id?: number; form: typeof emptyForm }>(null)
  const [dragId, setDragId] = useState<number | null>(null)
  const [overStage, setOverStage] = useState<Stage | null>(null)
  const [taskTitle, setTaskTitle] = useState('')
  const [taskDate, setTaskDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [sellerFilter, setSellerFilter] = useState('')

  const { data: allOpportunities = [], isLoading } = useQuery<Opportunity[]>({
    queryKey: ['crm-opportunities'], queryFn: () => apiService.getOpportunities(),
  })
  // Multi-commercial : filtre du pipeline par vendeur.
  const opportunities = useMemo(
    () => (sellerFilter ? allOpportunities.filter((o) => String(o.assigned_to ?? '') === sellerFilter) : allOpportunities),
    [allOpportunities, sellerFilter],
  )
  const { data: usersData } = useQuery({ queryKey: ['crm-users'], queryFn: () => apiService.getUserDirectory() })
  const users: any[] = usersData?.results ?? usersData ?? []
  const { data: stats } = useQuery({ queryKey: ['crm-stats'], queryFn: () => apiService.getCrmStats() })
  const { data: tasks = [] } = useQuery<CrmTask[]>({
    queryKey: ['crm-tasks'], queryFn: () => apiService.getCrmTasks({ done: 'false' }),
  })
  const { data: contactsData } = useQuery({
    queryKey: ['crm-contacts'],
    queryFn: () => apiService.getContacts({ is_customer: true, page_size: 1000 }),
  })
  const contacts: any[] = contactsData?.results ?? contactsData ?? []

  // Config par société : étapes du pipeline + champs personnalisés.
  const { data: stageConfigs = [] } = useQuery<StageConfig[]>({
    queryKey: ['crm-stages'], queryFn: () => apiService.getCrmStages(),
  })
  const { data: fieldConfigs = [] } = useQuery<FieldConfig[]>({
    queryKey: ['crm-fields'], queryFn: () => apiService.getCrmFields(),
  })
  const activeStages = useMemo(
    () => [...stageConfigs].filter((s) => s.is_active).sort((a, b) => a.position - b.position || a.id - b.id),
    [stageConfigs],
  )
  const activeFields = useMemo(
    () => [...fieldConfigs].filter((f) => f.is_active).sort((a, b) => a.position - b.position || a.id - b.id),
    [fieldConfigs],
  )
  const [showConfig, setShowConfig] = useState(false)

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['crm-opportunities'] })
    qc.invalidateQueries({ queryKey: ['crm-stats'] })
    qc.invalidateQueries({ queryKey: ['crm-tasks'] })
  }

  const saveOpp = useMutation({
    mutationFn: (p: { id?: number; data: any }) =>
      p.id ? apiService.updateOpportunity(p.id, p.data) : apiService.createOpportunity(p.data),
    onSuccess: () => { invalidate(); setModal(null) },
    onError: (e: any) => toast.error(e?.response?.data?.detail || t('errors.generic')),
  })
  const moveOpp = useMutation({
    mutationFn: (p: { id: number; stage: Stage }) => apiService.updateOpportunity(p.id, { stage: p.stage }),
    onSuccess: invalidate,
  })
  const removeOpp = useMutation({
    mutationFn: (id: number) => apiService.deleteOpportunity(id),
    onSuccess: () => { invalidate(); setModal(null) },
  })
  const toggleTask = useMutation({
    mutationFn: (task: CrmTask) => apiService.updateCrmTask(task.id, { done: !task.done }),
    onSuccess: invalidate,
  })
  const addTask = useMutation({
    mutationFn: () => apiService.createCrmTask({ title: taskTitle, due_date: taskDate }),
    onSuccess: () => { setTaskTitle(''); invalidate() },
  })
  const removeTask = useMutation({ mutationFn: (id: number) => apiService.deleteCrmTask(id), onSuccess: invalidate })

  // Colonnes du kanban : étapes de la config + won/lost, plus les étapes
  // désactivées encore portées par des opportunités (rien ne disparaît).
  const stageKeys = useMemo(() => {
    const keys = [...activeStages.map((s) => s.key)]
    for (const o of opportunities) {
      if (!isClosed(o.stage) && !keys.includes(o.stage)) keys.push(o.stage)
    }
    return [...keys, 'won', 'lost']
  }, [activeStages, opportunities])

  const byStage = useMemo(() => {
    const map: Record<string, Opportunity[]> = {}
    for (const k of stageKeys) map[k] = []
    for (const o of opportunities) (map[o.stage] ?? (map[o.stage] = [])).push(o)
    return map
  }, [opportunities, stageKeys])

  const stageStyle = (s: Stage) =>
    CLOSED_STYLE[s] || OPEN_PALETTE[Math.max(0, stageKeys.indexOf(s)) % OPEN_PALETTE.length]

  const stageLabel = (s: Stage) => {
    const cfg = stageConfigs.find((c) => c.key === s)
    return cfg?.label || t(`crm.stages.${s}`, s)
  }
  const today = new Date().toISOString().slice(0, 10)

  const openModal = (o?: Opportunity) => setModal(o ? {
    id: o.id,
    form: {
      contact: String(o.contact), title: o.title, amount: String(o.amount ?? ''),
      probability: String(o.probability ?? ''), expected_close: o.expected_close || '',
      notes: o.notes || '', stage: o.stage, lost_reason: o.lost_reason || '',
      assigned_to: o.assigned_to != null ? String(o.assigned_to) : '',
      custom_data: o.custom_data || {},
    },
  } : { form: { ...emptyForm, stage: activeStages[0]?.key || 'prospect' } })

  const submitModal = () => {
    if (!modal) return
    const f = modal.form
    if (!f.contact || !f.title.trim()) { toast.error(t('crm.form.required')); return }
    const data: any = {
      contact: Number(f.contact), title: f.title.trim(), stage: f.stage,
      amount: f.amount || '0', expected_close: f.expected_close || null,
      notes: f.notes, lost_reason: f.stage === 'lost' ? f.lost_reason : '',
      assigned_to: f.assigned_to ? Number(f.assigned_to) : null,
      custom_data: f.custom_data || {},
    }
    if (f.probability !== '') data.probability = Number(f.probability)
    saveOpp.mutate({ id: modal.id, data })
  }

  const onDrop = (stage: Stage) => {
    setOverStage(null)
    if (dragId == null) return
    const opp = opportunities.find((o) => o.id === dragId)
    setDragId(null)
    if (opp && opp.stage !== stage) moveOpp.mutate({ id: opp.id, stage })
  }

  const quotes = stats?.quotes

  return (
    <div className="p-6 space-y-5">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-3">
          <Target className="w-7 h-7 text-brand-600" />
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t('crm.title')}</h1>
            <p className="text-sm text-gray-500">{t('crm.subtitle')}</p>
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex rounded-lg border border-gray-200 dark:border-gray-700 overflow-hidden">
            <button onClick={() => setTab('pipeline')}
              className={`px-3 py-2 text-sm inline-flex items-center gap-1 ${tab === 'pipeline' ? 'bg-brand-600 text-white' : 'text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-800'}`}>
              <Target className="w-4 h-4" /> {t('crm.tabs.pipeline')}
            </button>
            <button onClick={() => setTab('reports')}
              className={`px-3 py-2 text-sm inline-flex items-center gap-1 ${tab === 'reports' ? 'bg-brand-600 text-white' : 'text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-800'}`}>
              <BarChart3 className="w-4 h-4" /> {t('crm.tabs.reports')}
            </button>
          </div>
          {tab === 'pipeline' && users.length > 1 && (
            <select value={sellerFilter} onChange={(e) => setSellerFilter(e.target.value)}
              className="rounded-lg border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm">
              <option value="">{t('crm.allSellers')}</option>
              {users.map((u: any) => (
                <option key={u.id} value={String(u.id)}>{u.first_name || u.last_name ? `${u.first_name || ''} ${u.last_name || ''}`.trim() : u.username}</option>
              ))}
            </select>
          )}
          <button onClick={() => setShowConfig(true)} title={t('crm.config.title')}
            className="inline-flex items-center rounded-lg border border-gray-200 dark:border-gray-700 px-2.5 py-2 text-gray-500 hover:bg-gray-50 dark:hover:bg-gray-800">
            <Settings2 className="w-4 h-4" />
          </button>
          <button onClick={() => openModal()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700">
            <Plus className="w-4 h-4" /> {t('crm.newOpportunity')}
          </button>
        </div>
      </div>

      {showConfig && (
        <PipelineConfigModal stages={stageConfigs} fields={fieldConfigs} onClose={() => setShowConfig(false)} />
      )}

      {tab === 'reports' ? <ReportsView /> : (<>

      {/* Cartes de synthèse */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Stat icon={<TrendingUp className="w-5 h-5" />} color="text-brand-600"
          label={t('crm.stats.openWeighted')} value={formatDT(stats?.open_weighted ?? 0)}
          hint={t('crm.stats.openTotal', { total: formatDT(stats?.open_total ?? 0) })} />
        <Stat icon={<CheckCircle2 className="w-5 h-5" />} color="text-green-600"
          label={t('crm.stats.winRate')} value={stats?.win_rate != null ? `${stats.win_rate}%` : '—'} />
        <Stat icon={<FileText className="w-5 h-5" />} color="text-indigo-600"
          label={t('crm.stats.quoteConversion')}
          value={quotes?.conversion_rate != null ? `${quotes.conversion_rate}%` : '—'}
          hint={quotes?.avg_days_to_sign != null ? t('crm.stats.avgSignDays', { days: quotes.avg_days_to_sign }) : undefined} />
        <Stat icon={<BellRing className="w-5 h-5" />} color={stats?.tasks?.overdue ? 'text-red-600' : 'text-amber-600'}
          label={t('crm.stats.reminders')}
          value={`${stats?.tasks?.today ?? 0}`}
          hint={stats?.tasks?.overdue ? t('crm.stats.overdue', { count: stats.tasks.overdue }) : undefined} />
      </div>

      {/* Prévision pondérée par mois */}
      {(stats?.forecast?.length > 0 || stats?.forecast_no_date > 0) && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-gray-500 font-medium">{t('crm.forecastTitle')} :</span>
          {stats.forecast.map((f: any) => (
            <span key={f.month} className="rounded-full bg-brand-50 dark:bg-brand-800/40 text-brand-700 dark:text-brand-300 px-2.5 py-1">
              {f.month} · {formatDT(f.weighted)}
            </span>
          ))}
          {stats.forecast_no_date > 0 && (
            <span className="rounded-full bg-gray-100 dark:bg-gray-800 text-gray-500 px-2.5 py-1">
              {t('crm.noDate')} · {formatDT(stats.forecast_no_date)}
            </span>
          )}
        </div>
      )}

      {/* Kanban */}
      {isLoading ? (
        <div className="py-16 flex justify-center"><LoadingSpinner size="lg" /></div>
      ) : (
        <div className="overflow-x-auto pb-2">
          <div className="flex gap-3" style={{ minWidth: `${stageKeys.length * 12}rem` }}>
            {stageKeys.map((stage) => (
              <div key={stage}
                onDragOver={(e) => { e.preventDefault(); setOverStage(stage) }}
                onDragLeave={() => setOverStage((s) => (s === stage ? null : s))}
                onDrop={() => onDrop(stage)}
                className={`flex-1 min-w-[12rem] rounded-xl border bg-gray-50 dark:bg-gray-900/40 transition-colors ${
                  overStage === stage ? 'border-brand-400 bg-brand-50 dark:bg-brand-800/30' : 'border-gray-200 dark:border-gray-700'}`}>
                <div className={`px-3 py-2 border-b ${stageStyle(stage).head} flex items-center justify-between`}>
                  <span className="flex items-center gap-1.5 text-sm font-semibold text-gray-700 dark:text-gray-200">
                    <span className={`w-2.5 h-2.5 rounded-full ${stageStyle(stage).dot}`} />
                    {stageLabel(stage)}
                  </span>
                  <span className="text-xs text-gray-400">{byStage[stage].length}</span>
                </div>
                <div className="px-2 py-1 text-[11px] text-gray-400 text-right">
                  {formatDT(byStage[stage].reduce((s, o) => s + Number(o.amount || 0), 0))}
                </div>
                <div className="p-2 pt-0 space-y-2 min-h-[8rem]">
                  {byStage[stage].map((o) => (
                    <div key={o.id} draggable
                      onDragStart={() => setDragId(o.id)}
                      onClick={() => openModal(o)}
                      className="cursor-pointer rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-2.5 shadow-sm hover:shadow hover:border-brand-300 dark:hover:border-brand-700">
                      <p className="text-sm font-medium text-gray-900 dark:text-white leading-snug">{o.title}</p>
                      <p className="text-xs text-gray-500 truncate">{o.contact_name}</p>
                      <div className="mt-1.5 flex items-center justify-between text-xs">
                        <span className="font-semibold text-gray-800 dark:text-gray-100">{formatDT(o.amount)}</span>
                        {!isClosed(o.stage) && (
                          <span className="inline-flex items-center gap-1">
                            {/* Score de chaleur : 🔥 chaud, 🌡 tiède, ❄ froid. */}
                            {o.score != null && (
                              <span title={`Score ${o.score}/100`}>{o.score >= 70 ? '🔥' : o.score >= 40 ? '🌡️' : '❄️'}</span>
                            )}
                            <span className="inline-flex items-center gap-0.5 text-gray-400"><Percent className="w-3 h-3" />{o.probability}</span>
                          </span>
                        )}
                      </div>
                      <div className="mt-1 flex items-center gap-2 text-[11px] text-gray-400">
                        {o.expected_close && (
                          <span className={`inline-flex items-center gap-0.5 ${o.expected_close < today && !isClosed(o.stage) ? 'text-red-500' : ''}`}>
                            <CalendarDays className="w-3 h-3" />{formatDate(o.expected_close)}
                          </span>
                        )}
                        {o.sales_order_number && (
                          <span className="inline-flex items-center gap-0.5 text-indigo-500"><FileText className="w-3 h-3" />{o.sales_order_number}</span>
                        )}
                        {o.open_tasks > 0 && (
                          <span className="inline-flex items-center gap-0.5 text-amber-500"><ListTodo className="w-3 h-3" />{o.open_tasks}</span>
                        )}
                      </div>
                      {o.stage === 'lost' && o.lost_reason && (
                        <p className="mt-1 text-[11px] text-red-400 italic truncate">{o.lost_reason}</p>
                      )}
                    </div>
                  ))}
                  {byStage[stage].length === 0 && (
                    <p className="text-center text-xs text-gray-300 dark:text-gray-600 py-4">—</p>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Tâches / rappels de relance */}
      <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl shadow-sm">
        <div className="px-4 py-3 border-b border-gray-100 dark:border-gray-700 font-semibold text-gray-800 dark:text-gray-100 flex items-center gap-2">
          <ListTodo className="w-5 h-5 text-brand-600" /> {t('crm.tasksTitle')}
        </div>
        <div className="p-4 space-y-2">
          <div className="flex flex-wrap gap-2">
            <input value={taskTitle} onChange={(e) => setTaskTitle(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && taskTitle.trim()) addTask.mutate() }}
              placeholder={t('crm.taskPlaceholder')}
              className="flex-1 min-w-[14rem] rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-900 px-3 py-2 text-sm" />
            <input type="date" value={taskDate} onChange={(e) => setTaskDate(e.target.value)}
              className="rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-900 px-3 py-2 text-sm" />
            <button onClick={() => taskTitle.trim() && addTask.mutate()} disabled={addTask.isPending || !taskTitle.trim()}
              className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-3 py-2 text-sm text-white hover:bg-brand-700 disabled:opacity-50">
              <Plus className="w-4 h-4" /> {t('crm.addTask')}
            </button>
          </div>
          {tasks.length === 0 && <p className="text-sm text-gray-400 text-center py-3">{t('crm.noTasks')}</p>}
          {tasks.map((task) => (
            <div key={task.id} className="flex items-center gap-3 rounded-lg border border-gray-100 dark:border-gray-700 px-3 py-2">
              <input type="checkbox" checked={task.done} onChange={() => toggleTask.mutate(task)}
                className="w-4 h-4 rounded border-gray-300 text-brand-600" />
              <div className="min-w-0 flex-1">
                <p className="text-sm text-gray-800 dark:text-gray-100 truncate">{task.title}</p>
                <p className="text-xs text-gray-400 truncate">
                  {task.contact_name || task.opportunity_title || ''}
                </p>
              </div>
              <span className={`inline-flex items-center gap-1 text-xs ${task.due_date < today ? 'text-red-500 font-medium' : task.due_date === today ? 'text-amber-600' : 'text-gray-400'}`}>
                <Clock className="w-3.5 h-3.5" />{formatDate(task.due_date)}
              </span>
              <button onClick={() => removeTask.mutate(task.id)} className="text-gray-300 hover:text-red-500">
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          ))}
        </div>
      </div>

      </>)}

      {/* Modal opportunité */}
      {modal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={() => setModal(null)}>
          <div className="w-full max-w-lg rounded-xl bg-white dark:bg-gray-800 shadow-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between px-5 py-3 border-b border-gray-100 dark:border-gray-700">
              <h2 className="font-semibold text-gray-900 dark:text-white">
                {modal.id ? t('crm.editOpportunity') : t('crm.newOpportunity')}
              </h2>
              <button onClick={() => setModal(null)} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
            </div>
            <div className="p-5 grid grid-cols-2 gap-3">
              <Field label={t('crm.form.client')} full>
                <select value={modal.form.contact} onChange={(e) => setModal({ ...modal, form: { ...modal.form, contact: e.target.value } })} className="input w-full">
                  <option value="">—</option>
                  {contacts.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </Field>
              <Field label={t('crm.form.title')} full>
                <input value={modal.form.title} onChange={(e) => setModal({ ...modal, form: { ...modal.form, title: e.target.value } })}
                  placeholder={t('crm.form.titlePlaceholder')} className="input w-full" />
              </Field>
              <Field label={t('crm.form.amount')}>
                <input type="number" step="0.001" min="0" value={modal.form.amount}
                  onChange={(e) => setModal({ ...modal, form: { ...modal.form, amount: e.target.value } })} className="input w-full" />
              </Field>
              <Field label={t('crm.form.probability')}>
                <input type="number" min="0" max="100" value={modal.form.probability}
                  placeholder={t('crm.form.auto')}
                  onChange={(e) => setModal({ ...modal, form: { ...modal.form, probability: e.target.value } })} className="input w-full" />
              </Field>
              <Field label={t('crm.form.stage')}>
                <select value={modal.form.stage} onChange={(e) => setModal({ ...modal, form: { ...modal.form, stage: e.target.value as Stage } })} className="input w-full">
                  {stageKeys.map((s) => <option key={s} value={s}>{stageLabel(s)}</option>)}
                </select>
              </Field>
              <Field label={t('crm.form.expectedClose')}>
                <input type="date" value={modal.form.expected_close}
                  onChange={(e) => setModal({ ...modal, form: { ...modal.form, expected_close: e.target.value } })} className="input w-full" />
              </Field>
              <Field label={t('crm.form.assignedTo')} full>
                <select value={modal.form.assigned_to}
                  onChange={(e) => setModal({ ...modal, form: { ...modal.form, assigned_to: e.target.value } })} className="input w-full">
                  <option value="">—</option>
                  {users.map((u: any) => (
                    <option key={u.id} value={String(u.id)}>{u.first_name || u.last_name ? `${u.first_name || ''} ${u.last_name || ''}`.trim() : u.username}</option>
                  ))}
                </select>
              </Field>
              {modal.form.stage === 'lost' && (
                <Field label={t('crm.form.lostReason')} full>
                  <input value={modal.form.lost_reason}
                    onChange={(e) => setModal({ ...modal, form: { ...modal.form, lost_reason: e.target.value } })}
                    placeholder={t('crm.form.lostReasonPlaceholder')} className="input w-full" />
                </Field>
              )}
              {/* Champs personnalisés (définis par société via ⚙️). */}
              {activeFields.map((fc) => (
                <Field key={fc.key} label={fc.label}>
                  {fc.field_type === 'choice' ? (
                    <select value={modal.form.custom_data[fc.key] ?? ''}
                      onChange={(e) => setModal({ ...modal, form: { ...modal.form, custom_data: { ...modal.form.custom_data, [fc.key]: e.target.value } } })}
                      className="input w-full">
                      <option value="">—</option>
                      {(fc.choices || []).map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  ) : (
                    <input type={fc.field_type === 'number' ? 'number' : fc.field_type === 'date' ? 'date' : 'text'}
                      value={modal.form.custom_data[fc.key] ?? ''}
                      onChange={(e) => setModal({ ...modal, form: { ...modal.form, custom_data: { ...modal.form.custom_data, [fc.key]: e.target.value } } })}
                      className="input w-full" />
                  )}
                </Field>
              ))}
              <Field label={t('crm.form.notes')} full>
                <textarea rows={3} value={modal.form.notes}
                  onChange={(e) => setModal({ ...modal, form: { ...modal.form, notes: e.target.value } })} className="input w-full" />
              </Field>
            </div>
            {modal.id && (
              <OpportunityTimeline
                opportunityId={modal.id}
                contact={contacts.find((c: any) => String(c.id) === modal.form.contact)}
                title={modal.form.title}
              />
            )}
            <div className="flex items-center justify-between px-5 py-3 border-t border-gray-100 dark:border-gray-700">
              {modal.id ? (
                <button onClick={() => window.confirm(t('crm.confirmDelete')) && removeOpp.mutate(modal.id!)}
                  className="inline-flex items-center gap-1 text-sm text-red-500 hover:text-red-700">
                  <XCircle className="w-4 h-4" /> {t('common.delete')}
                </button>
              ) : <span />}
              <div className="flex gap-2">
                <button onClick={() => setModal(null)} className="rounded-lg border border-gray-300 dark:border-gray-600 px-4 py-2 text-sm">
                  {t('common.cancel')}
                </button>
                <button onClick={submitModal} disabled={saveOpp.isPending}
                  className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50">
                  {t('common.save')}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

const Stat: React.FC<{ icon: React.ReactNode; label: string; value: string; hint?: string; color?: string }> =
  ({ icon, label, value, hint, color }) => (
    <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-3 shadow-sm">
      <div className={`flex items-center gap-1.5 ${color || 'text-gray-500'}`}>{icon}<span className="text-xs text-gray-500">{label}</span></div>
      <div className="text-xl font-bold text-gray-900 dark:text-white mt-1">{value}</div>
      {hint && <div className="text-[11px] text-gray-400 mt-0.5">{hint}</div>}
    </div>
  )

const Field: React.FC<{ label: string; children: React.ReactNode; full?: boolean }> = ({ label, children, full }) => (
  <label className={`flex flex-col gap-1 text-xs text-gray-600 dark:text-gray-300 ${full ? 'col-span-2' : ''}`}>
    {label}{children}
  </label>
)

/* ---------------- Timeline d'activité d'une opportunité ---------------- */

const OpportunityTimeline: React.FC<{ opportunityId: number; contact?: any; title: string }> =
  ({ opportunityId, contact, title }) => {
    const { t } = useTranslation()
    const qc = useQueryClient()
    const [kind, setKind] = useState('call')
    const [summary, setSummary] = useState('')
    const [showEmail, setShowEmail] = useState(false)

    const { data: activities = [] } = useQuery<any[]>({
      queryKey: ['crm-activities', opportunityId],
      queryFn: () => apiService.getCrmActivities({ opportunity: opportunityId }),
    })

    const add = useMutation({
      mutationFn: (payload: any) => apiService.createCrmActivity({ opportunity: opportunityId, ...payload }),
      onSuccess: () => {
        setSummary('')
        qc.invalidateQueries({ queryKey: ['crm-activities', opportunityId] })
      },
      onError: () => toast.error(t('errors.generic')),
    })

    // Relance WhatsApp depuis l'opportunité : ouvre wa.me ET trace l'échange.
    const openWhatsApp = () => {
      const phone = (contact?.mobile || contact?.phone || '').replace(/\D/g, '')
      const intl = phone.length === 8 ? `216${phone}` : phone // n° tunisien local -> international
      const text = encodeURIComponent(t('crm.timeline.waText', { name: contact?.name || '', title }))
      const url = intl ? `https://wa.me/${intl}?text=${text}` : `https://api.whatsapp.com/send?text=${text}`
      window.open(url, '_blank')
      add.mutate({ kind: 'whatsapp', summary: t('crm.timeline.waLogged', { title }) })
    }

    return (
      <div className="px-5 pb-2 border-t border-gray-100 dark:border-gray-700">
        <div className="flex items-center justify-between pt-3 mb-2">
          <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100">{t('crm.timeline.title')}</h3>
          <div className="flex gap-2">
            <button onClick={() => setShowEmail((v) => !v)}
              className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-brand-700">
              <Mail className="w-3.5 h-3.5" /> {t('crm.email.button')}
            </button>
            <button onClick={openWhatsApp}
              className="inline-flex items-center gap-1 rounded-lg bg-green-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-green-700">
              <MessageCircle className="w-3.5 h-3.5" /> {t('crm.timeline.whatsapp')}
            </button>
          </div>
        </div>
        {showEmail && (
          <EmailComposer opportunityId={opportunityId} contactEmail={contact?.email}
            onSent={() => { setShowEmail(false); qc.invalidateQueries({ queryKey: ['crm-activities', opportunityId] }) }} />
        )}
        <SequenceEnroller opportunityId={opportunityId} />
        <div className="flex gap-2 mb-2">
          <select value={kind} onChange={(e) => setKind(e.target.value)} className="input text-xs">
            {Object.keys(ACTIVITY_ICON).map((k) => <option key={k} value={k}>{t(`crm.timeline.kinds.${k}`)}</option>)}
          </select>
          <input value={summary} onChange={(e) => setSummary(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && summary.trim()) add.mutate({ kind, summary: summary.trim() }) }}
            placeholder={t('crm.timeline.placeholder')} className="input flex-1 text-xs" />
          <button onClick={() => summary.trim() && add.mutate({ kind, summary: summary.trim() })}
            disabled={add.isPending || !summary.trim()}
            className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs text-white disabled:opacity-50">
            <Send className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="max-h-40 overflow-auto space-y-1.5 pb-2">
          {activities.map((a) => {
            const Icon = ACTIVITY_ICON[a.kind] || StickyNote
            return (
              <div key={a.id} className="flex items-start gap-2 text-xs">
                <Icon className="w-3.5 h-3.5 mt-0.5 shrink-0 text-brand-500" />
                <div className="min-w-0 flex-1">
                  <p className="text-gray-800 dark:text-gray-200">{a.summary}
                    {a.kind === 'email' && a.opened_at && (
                      <span className="ml-1.5 rounded-full bg-green-100 dark:bg-green-950/40 text-green-700 dark:text-green-400 px-1.5 py-0.5 text-[10px] font-medium">
                        ✓ {t('crm.timeline.opened')} {formatDate((a.opened_at || '').slice(0, 10))}
                      </span>
                    )}
                  </p>
                  <p className="text-gray-400">
                    {formatDate((a.happened_at || '').slice(0, 10))} · {a.created_by_name || '—'}
                  </p>
                </div>
              </div>
            )
          })}
          {activities.length === 0 && <p className="text-xs text-gray-300 dark:text-gray-600">{t('crm.timeline.empty')}</p>}
        </div>
      </div>
    )
  }

/* ---------------- Inscription à une séquence de relance ---------------- */

const SequenceEnroller: React.FC<{ opportunityId: number }> = ({ opportunityId }) => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const { data: sequences = [] } = useQuery<any[]>({
    queryKey: ['crm-sequences'], queryFn: () => apiService.getCrmSequences(),
  })
  const { data: enrollments = [] } = useQuery<any[]>({
    queryKey: ['crm-enrollments', opportunityId],
    queryFn: () => apiService.getOpportunityEnrollments(opportunityId),
  })
  const active = enrollments.filter((e) => !e.is_done)
  const refresh = () => qc.invalidateQueries({ queryKey: ['crm-enrollments', opportunityId] })

  const enroll = useMutation({
    mutationFn: (seqId: number) => apiService.enrollOpportunity(opportunityId, seqId),
    onSuccess: () => { toast.success(t('crm.sequences.enrolled')); refresh() },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('errors.generic')),
  })
  const stop = useMutation({
    mutationFn: () => apiService.unenrollOpportunity(opportunityId),
    onSuccess: refresh,
  })

  if (sequences.length === 0) return null
  return (
    <div className="flex flex-wrap items-center gap-2 py-2 text-xs border-t border-gray-50 dark:border-gray-700/50">
      <Clock className="w-3.5 h-3.5 text-brand-500" />
      {active.length > 0 ? (
        <>
          <span className="text-gray-600 dark:text-gray-300">
            {t('crm.sequences.active', { name: active.map((e) => e.sequence_name).join(', ') })}
          </span>
          <button onClick={() => stop.mutate()} disabled={stop.isPending}
            className="text-red-500 hover:text-red-700 underline">{t('crm.sequences.stop')}</button>
        </>
      ) : (
        <select defaultValue="" onChange={(e) => e.target.value && enroll.mutate(Number(e.target.value))}
          className="input text-xs">
          <option value="">{t('crm.sequences.enrollPlaceholder')}</option>
          {sequences.filter((s) => s.is_active).map((s) => (
            <option key={s.id} value={s.id}>{s.name} ({s.steps.length} {t('crm.sequences.steps')})</option>
          ))}
        </select>
      )}
    </div>
  )
}

/* ---------------- Envoi d'email (modèles + variables) ---------------- */

const EmailComposer: React.FC<{ opportunityId: number; contactEmail?: string; onSent: () => void }> =
  ({ opportunityId, contactEmail, onSent }) => {
    const { t } = useTranslation()
    const qc = useQueryClient()
    const [subject, setSubject] = useState('')
    const [body, setBody] = useState('')

    const { data: templates = [] } = useQuery<any[]>({
      queryKey: ['crm-email-templates'], queryFn: () => apiService.getCrmEmailTemplates(),
    })

    const send = useMutation({
      mutationFn: () => apiService.sendOpportunityEmail(opportunityId, { subject, body }),
      onSuccess: (r) => { toast.success(r.message || t('crm.email.sent')); onSent() },
      onError: (e: any) => toast.error(e?.response?.data?.error || t('errors.generic')),
    })

    const saveTemplate = useMutation({
      mutationFn: (name: string) => apiService.createCrmEmailTemplate({ name, subject, body }),
      onSuccess: () => { toast.success(t('crm.email.templateSaved')); qc.invalidateQueries({ queryKey: ['crm-email-templates'] }) },
    })

    return (
      <div className="mb-3 rounded-lg border border-brand-200 dark:border-brand-800 bg-brand-50/50 dark:bg-brand-800/30 p-3 space-y-2">
        <div className="flex items-center gap-2">
          <select onChange={(e) => {
            const tpl = templates.find((x) => String(x.id) === e.target.value)
            if (tpl) { setSubject(tpl.subject); setBody(tpl.body) }
          }} className="input text-xs flex-1" defaultValue="">
            <option value="">{t('crm.email.pickTemplate')}</option>
            {templates.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
          <span className="text-[11px] text-gray-400">{contactEmail || t('crm.email.noEmail')}</span>
        </div>
        <input value={subject} onChange={(e) => setSubject(e.target.value)}
          placeholder={t('crm.email.subject')} className="input w-full text-xs" />
        <textarea rows={4} value={body} onChange={(e) => setBody(e.target.value)}
          placeholder={t('crm.email.body')} className="input w-full text-xs" />
        <p className="text-[11px] text-gray-400">{t('crm.email.variablesHint')}</p>
        <div className="flex justify-between">
          <button onClick={() => { const name = window.prompt(t('crm.email.templateName')); if (name) saveTemplate.mutate(name) }}
            disabled={!subject.trim() || !body.trim()}
            className="text-xs text-brand-600 hover:text-brand-800 disabled:opacity-40">
            {t('crm.email.saveAsTemplate')}
          </button>
          <button onClick={() => send.mutate()} disabled={send.isPending || !subject.trim() || !body.trim()}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-brand-700 disabled:opacity-50">
            <Send className="w-3.5 h-3.5" /> {send.isPending ? t('crm.email.sending') : t('crm.email.send')}
          </button>
        </div>
      </div>
    )
  }

/* ---------------- Configuration du pipeline (étapes + champs) ---------------- */

// Slug stable depuis un libellé : « Essai pilote » -> « essai-pilote ».
const slugify = (s: string) => s.normalize('NFKD').replace(/[̀-ͯ]/g, '')
  .toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)

const PipelineConfigModal: React.FC<{ stages: StageConfig[]; fields: FieldConfig[]; onClose: () => void }> =
  ({ stages, fields, onClose }) => {
    const { t } = useTranslation()
    const qc = useQueryClient()
    const [newStage, setNewStage] = useState({ label: '', probability: '50' })
    const [newField, setNewField] = useState({ label: '', type: 'text', choices: '' })

    const refresh = () => {
      qc.invalidateQueries({ queryKey: ['crm-stages'] })
      qc.invalidateQueries({ queryKey: ['crm-fields'] })
      qc.invalidateQueries({ queryKey: ['crm-stats'] })
      qc.invalidateQueries({ queryKey: ['crm-reports'] })
    }
    const err = (e: any) => toast.error(e?.response?.data?.key?.[0] || e?.response?.data?.detail || t('errors.generic'))

    const patchStage = useMutation({ mutationFn: (p: { id: number; data: any }) => apiService.updateCrmStage(p.id, p.data), onSuccess: refresh, onError: err })
    const addStage = useMutation({
      mutationFn: () => apiService.createCrmStage({
        key: slugify(newStage.label), label: newStage.label.trim(),
        position: stages.length, default_probability: Number(newStage.probability) || 50,
      }),
      onSuccess: () => { setNewStage({ label: '', probability: '50' }); refresh() },
      onError: err,
    })
    const delStage = useMutation({ mutationFn: (id: number) => apiService.deleteCrmStage(id), onSuccess: refresh, onError: err })
    const addField = useMutation({
      mutationFn: () => apiService.createCrmField({
        key: slugify(newField.label), label: newField.label.trim(), field_type: newField.type,
        choices: newField.type === 'choice' ? newField.choices.split(',').map((c) => c.trim()).filter(Boolean) : [],
        position: fields.length,
      }),
      onSuccess: () => { setNewField({ label: '', type: 'text', choices: '' }); refresh() },
      onError: err,
    })
    const delField = useMutation({ mutationFn: (id: number) => apiService.deleteCrmField(id), onSuccess: refresh, onError: err })

    const ordered = [...stages].sort((a, b) => a.position - b.position || a.id - b.id)
    const move = (i: number, dir: -1 | 1) => {
      const a = ordered[i], b = ordered[i + dir]
      if (!a || !b) return
      patchStage.mutate({ id: a.id, data: { position: b.position } })
      patchStage.mutate({ id: b.id, data: { position: a.position } })
    }

    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
        <div className="w-full max-w-2xl max-h-[85vh] overflow-auto rounded-xl bg-white dark:bg-gray-800 shadow-xl" onClick={(e) => e.stopPropagation()}>
          <div className="flex items-center justify-between px-5 py-3 border-b border-gray-100 dark:border-gray-700">
            <h2 className="font-semibold text-gray-900 dark:text-white flex items-center gap-2">
              <Settings2 className="w-4 h-4 text-brand-600" /> {t('crm.config.title')}
            </h2>
            <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
          </div>

          <div className="p-5 space-y-6">
            {/* Étapes */}
            <section>
              <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-1">{t('crm.config.stages')}</h3>
              <p className="text-xs text-gray-400 mb-3">{t('crm.config.stagesHint')}</p>
              <div className="space-y-2">
                {ordered.map((s, i) => (
                  <div key={s.id} className={`flex items-center gap-2 ${!s.is_active ? 'opacity-50' : ''}`}>
                    <div className="flex flex-col">
                      <button onClick={() => move(i, -1)} disabled={i === 0} className="text-gray-300 hover:text-gray-600 disabled:opacity-30"><ArrowUp className="w-3 h-3" /></button>
                      <button onClick={() => move(i, 1)} disabled={i === ordered.length - 1} className="text-gray-300 hover:text-gray-600 disabled:opacity-30"><ArrowDown className="w-3 h-3" /></button>
                    </div>
                    <input defaultValue={s.label}
                      onBlur={(e) => e.target.value.trim() && e.target.value !== s.label && patchStage.mutate({ id: s.id, data: { label: e.target.value.trim() } })}
                      className="input flex-1 text-sm" />
                    <span className="inline-flex items-center gap-1 text-xs text-gray-400"><Percent className="w-3 h-3" />
                      <input type="number" min="0" max="100" defaultValue={s.default_probability}
                        onBlur={(e) => Number(e.target.value) !== s.default_probability && patchStage.mutate({ id: s.id, data: { default_probability: Number(e.target.value) || 0 } })}
                        className="input w-16 text-right text-sm" />
                    </span>
                    {s.is_active ? (
                      <button onClick={() => delStage.mutate(s.id)} className="text-gray-300 hover:text-red-500" title={t('common.delete')}>
                        <Trash2 className="w-4 h-4" />
                      </button>
                    ) : (
                      <button onClick={() => patchStage.mutate({ id: s.id, data: { is_active: true } })}
                        className="text-xs text-brand-600 hover:underline">{t('crm.config.reactivate')}</button>
                    )}
                  </div>
                ))}
                <div className="flex items-center gap-2 pt-1">
                  <input value={newStage.label} onChange={(e) => setNewStage({ ...newStage, label: e.target.value })}
                    placeholder={t('crm.config.newStagePlaceholder')} className="input flex-1 text-sm" />
                  <input type="number" min="0" max="100" value={newStage.probability}
                    onChange={(e) => setNewStage({ ...newStage, probability: e.target.value })} className="input w-16 text-right text-sm" />
                  <button onClick={() => newStage.label.trim() && addStage.mutate()} disabled={addStage.isPending || !newStage.label.trim()}
                    className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-3 py-1.5 text-xs text-white disabled:opacity-50">
                    <Plus className="w-3.5 h-3.5" /> {t('crm.config.addStage')}
                  </button>
                </div>
              </div>
            </section>

            {/* Champs personnalisés */}
            <section>
              <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-1">{t('crm.config.fields')}</h3>
              <p className="text-xs text-gray-400 mb-3">{t('crm.config.fieldsHint')}</p>
              <div className="space-y-2">
                {fields.filter((f) => f.is_active).map((f) => (
                  <div key={f.id} className="flex items-center gap-2 text-sm">
                    <span className="flex-1 text-gray-800 dark:text-gray-200">{f.label}</span>
                    <span className="text-xs text-gray-400">{t(`crm.config.types.${f.field_type}`, f.field_type)}
                      {f.field_type === 'choice' && f.choices?.length > 0 && ` (${f.choices.join(', ')})`}</span>
                    <button onClick={() => delField.mutate(f.id)} className="text-gray-300 hover:text-red-500"><Trash2 className="w-4 h-4" /></button>
                  </div>
                ))}
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <input value={newField.label} onChange={(e) => setNewField({ ...newField, label: e.target.value })}
                    placeholder={t('crm.config.newFieldPlaceholder')} className="input flex-1 min-w-[10rem] text-sm" />
                  <select value={newField.type} onChange={(e) => setNewField({ ...newField, type: e.target.value })} className="input text-sm">
                    {['text', 'number', 'date', 'choice'].map((k) => <option key={k} value={k}>{t(`crm.config.types.${k}`)}</option>)}
                  </select>
                  {newField.type === 'choice' && (
                    <input value={newField.choices} onChange={(e) => setNewField({ ...newField, choices: e.target.value })}
                      placeholder={t('crm.config.choicesPlaceholder')} className="input flex-1 min-w-[10rem] text-sm" />
                  )}
                  <button onClick={() => newField.label.trim() && addField.mutate()} disabled={addField.isPending || !newField.label.trim()}
                    className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-3 py-1.5 text-xs text-white disabled:opacity-50">
                    <Plus className="w-3.5 h-3.5" /> {t('crm.config.addField')}
                  </button>
                </div>
              </div>
            </section>

            <LeadFormsSection />
            <SequencesSection />
          </div>
        </div>
      </div>
    )
  }

/* ---------------- Formulaires publics de capture de leads ---------------- */

const LeadFormsSection: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const { data: forms = [] } = useQuery<any[]>({
    queryKey: ['crm-lead-forms'], queryFn: () => apiService.getCrmLeadForms(),
  })
  const refresh = () => qc.invalidateQueries({ queryKey: ['crm-lead-forms'] })
  const add = useMutation({
    mutationFn: () => apiService.createCrmLeadForm({ name: name.trim() }),
    onSuccess: () => { setName(''); refresh() },
  })
  const toggle = useMutation({
    mutationFn: (f: any) => apiService.updateCrmLeadForm(f.id, { is_active: !f.is_active }),
    onSuccess: refresh,
  })
  const remove = useMutation({ mutationFn: (id: number) => apiService.deleteCrmLeadForm(id), onSuccess: refresh })

  const copyLink = (token: string) => {
    navigator.clipboard.writeText(`${window.location.origin}/lead/${token}`)
    toast.success(t('crm.leadForms.copied'))
  }

  return (
    <section>
      <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-1">{t('crm.leadForms.title')}</h3>
      <p className="text-xs text-gray-400 mb-3">{t('crm.leadForms.hint')}</p>
      <div className="space-y-2">
        {forms.map((f) => (
          <div key={f.id} className={`flex items-center gap-2 text-sm ${!f.is_active ? 'opacity-50' : ''}`}>
            <span className="flex-1 text-gray-800 dark:text-gray-200">{f.name}</span>
            <span className="text-xs text-gray-400">{t('crm.leadForms.leads', { count: f.leads_count })}</span>
            <button onClick={() => copyLink(f.token)} className="text-xs text-brand-600 hover:underline">{t('crm.leadForms.copyLink')}</button>
            <button onClick={() => toggle.mutate(f)} className="text-xs text-gray-500 hover:underline">
              {f.is_active ? t('crm.leadForms.deactivate') : t('crm.config.reactivate')}
            </button>
            <button onClick={() => remove.mutate(f.id)} className="text-gray-300 hover:text-red-500"><Trash2 className="w-4 h-4" /></button>
          </div>
        ))}
        <div className="flex items-center gap-2 pt-1">
          <input value={name} onChange={(e) => setName(e.target.value)}
            placeholder={t('crm.leadForms.newPlaceholder')} className="input flex-1 text-sm" />
          <button onClick={() => name.trim() && add.mutate()} disabled={add.isPending || !name.trim()}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-3 py-1.5 text-xs text-white disabled:opacity-50">
            <Plus className="w-3.5 h-3.5" /> {t('crm.leadForms.add')}
          </button>
        </div>
      </div>
    </section>
  )
}

/* ---------------- Séquences de relance (cadences) ---------------- */

const emptyStep = () => ({ day_offset: 0, kind: 'email', email_template: '', task_title: '' })

const SequencesSection: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [editor, setEditor] = useState<null | { id?: number; name: string; steps: any[] }>(null)

  const { data: sequences = [] } = useQuery<any[]>({
    queryKey: ['crm-sequences'], queryFn: () => apiService.getCrmSequences(),
  })
  const { data: templates = [] } = useQuery<any[]>({
    queryKey: ['crm-email-templates'], queryFn: () => apiService.getCrmEmailTemplates(),
  })
  const refresh = () => qc.invalidateQueries({ queryKey: ['crm-sequences'] })

  const save = useMutation({
    mutationFn: () => {
      const payload = {
        name: editor!.name.trim(),
        steps: editor!.steps.map((s) => ({
          day_offset: Number(s.day_offset) || 0, kind: s.kind,
          email_template: s.kind === 'email' ? Number(s.email_template) || null : null,
          task_title: s.kind === 'task' ? s.task_title : '',
        })),
      }
      return editor!.id ? apiService.updateCrmSequence(editor!.id, payload) : apiService.createCrmSequence(payload)
    },
    onSuccess: () => { setEditor(null); refresh() },
    onError: (e: any) => toast.error(JSON.stringify(e?.response?.data || '') || t('errors.generic')),
  })
  const remove = useMutation({ mutationFn: (id: number) => apiService.deleteCrmSequence(id), onSuccess: refresh })

  const setStep = (i: number, k: string, v: any) =>
    setEditor((ed) => ed && ({ ...ed, steps: ed.steps.map((s, j) => (j === i ? { ...s, [k]: v } : s)) }))

  return (
    <section>
      <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-1">{t('crm.sequences.title')}</h3>
      <p className="text-xs text-gray-400 mb-3">{t('crm.sequences.hint')}</p>
      <div className="space-y-2">
        {sequences.map((s) => (
          <div key={s.id} className="flex items-center gap-2 text-sm">
            <span className="flex-1 text-gray-800 dark:text-gray-200">{s.name}</span>
            <span className="text-xs text-gray-400">
              {s.steps.map((st: any) => `J+${st.day_offset} ${st.kind === 'email' ? '✉' : '☎'}`).join(' · ')}
              {s.enrolled_count > 0 && ` — ${t('crm.sequences.enrolledCount', { count: s.enrolled_count })}`}
            </span>
            <button onClick={() => setEditor({ id: s.id, name: s.name, steps: s.steps.map((st: any) => ({ ...st, email_template: st.email_template || '' })) })}
              className="text-xs text-brand-600 hover:underline">{t('common.edit', 'Modifier')}</button>
            <button onClick={() => remove.mutate(s.id)} className="text-gray-300 hover:text-red-500"><Trash2 className="w-4 h-4" /></button>
          </div>
        ))}
        {!editor ? (
          <button onClick={() => setEditor({ name: '', steps: [emptyStep()] })}
            className="inline-flex items-center gap-1 rounded-lg border border-brand-600 text-brand-700 px-3 py-1.5 text-xs hover:bg-brand-50 dark:hover:bg-brand-800/40">
            <Plus className="w-3.5 h-3.5" /> {t('crm.sequences.new')}
          </button>
        ) : (
          <div className="rounded-lg border border-brand-200 dark:border-brand-800 p-3 space-y-2">
            <input value={editor.name} onChange={(e) => setEditor({ ...editor, name: e.target.value })}
              placeholder={t('crm.sequences.namePlaceholder')} className="input w-full text-sm" />
            {templates.length === 0 && (
              <p className="text-[11px] text-amber-600">{t('crm.sequences.noTemplates')}</p>
            )}
            {editor.steps.map((s, i) => (
              <div key={i} className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-gray-500">J+</span>
                <input type="number" min="0" value={s.day_offset}
                  onChange={(e) => setStep(i, 'day_offset', e.target.value)} className="input w-14 text-right" />
                <select value={s.kind} onChange={(e) => setStep(i, 'kind', e.target.value)} className="input">
                  <option value="email">{t('crm.sequences.kindEmail')}</option>
                  <option value="task">{t('crm.sequences.kindTask')}</option>
                </select>
                {s.kind === 'email' ? (
                  <select value={s.email_template} onChange={(e) => setStep(i, 'email_template', e.target.value)} className="input flex-1 min-w-[8rem]">
                    <option value="">{t('crm.email.pickTemplate')}</option>
                    {templates.map((tp) => <option key={tp.id} value={tp.id}>{tp.name}</option>)}
                  </select>
                ) : (
                  <input value={s.task_title} onChange={(e) => setStep(i, 'task_title', e.target.value)}
                    placeholder={t('crm.sequences.taskPlaceholder')} className="input flex-1 min-w-[8rem]" />
                )}
                <button onClick={() => setEditor({ ...editor, steps: editor.steps.filter((_, j) => j !== i) })}
                  className="text-gray-300 hover:text-red-500"><Trash2 className="w-3.5 h-3.5" /></button>
              </div>
            ))}
            <div className="flex justify-between pt-1">
              <button onClick={() => setEditor({ ...editor, steps: [...editor.steps, emptyStep()] })}
                className="text-xs text-brand-600 hover:underline">+ {t('crm.sequences.addStep')}</button>
              <div className="flex gap-2">
                <button onClick={() => setEditor(null)} className="rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-1.5 text-xs">{t('common.cancel')}</button>
                <button onClick={() => save.mutate()}
                  disabled={save.isPending || !editor.name.trim() || editor.steps.length === 0
                    || editor.steps.some((s) => (s.kind === 'email' && !s.email_template) || (s.kind === 'task' && !s.task_title.trim()))}
                  className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs text-white disabled:opacity-50">
                  {t('common.save')}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  )
}

/* ---------------- Rapports commerciaux ---------------- */

const ReportsView: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const iso = (d: Date) => d.toISOString().slice(0, 10)
  const [dateFrom, setDateFrom] = useState(() => { const d = new Date(); d.setDate(d.getDate() - 90); return iso(d) })
  const [dateTo, setDateTo] = useState(() => iso(new Date()))
  const [editTargets, setEditTargets] = useState<Record<number, string>>({})

  const { data: reports } = useQuery({
    queryKey: ['crm-reports', dateFrom, dateTo],
    queryFn: () => apiService.getCrmReports({ date_from: dateFrom, date_to: dateTo }),
  })

  const saveTarget = useMutation({
    mutationFn: (p: { user: number; amount: string }) =>
      apiService.saveCrmTarget({ user: p.user, year: reports.month.year, month: reports.month.month, amount: p.amount }),
    onSuccess: () => { toast.success(t('crm.reports.targetSaved')); qc.invalidateQueries({ queryKey: ['crm-reports'] }) },
    onError: () => toast.error(t('errors.generic')),
  })

  if (!reports) return <div className="py-16 flex justify-center"><LoadingSpinner size="lg" /></div>

  const maxFunnel = Math.max(1, ...reports.funnel.map((f: any) => f.count))
  // Libellés servis par l'API (config société) ; repli i18n pour won/lost.
  const rowLabel = (f: any) => (isClosed(f.stage) ? t(`crm.stages.${f.stage}`, f.label) : (f.label || f.stage))

  return (
    <div className="space-y-5">
      {/* Période */}
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t('passages.from')}><input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="input" /></Field>
        <Field label={t('passages.to')}><input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="input" /></Field>
        <div className="flex flex-wrap gap-3 text-sm text-gray-600 dark:text-gray-300 pb-1">
          <span>{t('crm.reports.created', { count: reports.created_count })}</span>
          <span>·</span>
          <span>{t('crm.reports.wonPeriod', { count: reports.won_period.count, amount: formatDT(reports.won_period.amount) })}</span>
          {reports.avg_cycle_days != null && (<><span>·</span><span>{t('crm.reports.avgCycle', { days: reports.avg_cycle_days })}</span></>)}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Entonnoir */}
        <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-4 shadow-sm">
          <h3 className="font-semibold text-gray-800 dark:text-gray-100 mb-3">{t('crm.reports.funnel')}</h3>
          <div className="space-y-2">
            {reports.funnel.map((f: any) => (
              <div key={f.stage} className="flex items-center gap-2 text-sm">
                <span className="w-28 shrink-0 text-gray-600 dark:text-gray-300">{rowLabel(f)}</span>
                <div className="flex-1 h-5 rounded bg-gray-100 dark:bg-gray-700 overflow-hidden">
                  <div className={`h-full ${f.stage === 'won' ? 'bg-green-500' : f.stage === 'lost' ? 'bg-red-400' : 'bg-brand-500'}`}
                    style={{ width: `${(f.count / maxFunnel) * 100}%` }} />
                </div>
                <span className="w-8 text-right tabular-nums text-gray-700 dark:text-gray-200">{f.count}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Raisons de perte */}
        <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-4 shadow-sm">
          <h3 className="font-semibold text-gray-800 dark:text-gray-100 mb-3">{t('crm.reports.lostReasons')}</h3>
          {reports.lost_reasons.length === 0 ? (
            <p className="text-sm text-gray-400">{t('crm.reports.noLost')}</p>
          ) : (
            <ul className="space-y-2">
              {reports.lost_reasons.map((r: any) => (
                <li key={r.reason} className="flex items-center justify-between text-sm">
                  <span className="text-gray-700 dark:text-gray-300">{r.reason}</span>
                  <span className="rounded-full bg-red-50 dark:bg-red-950/40 text-red-600 dark:text-red-400 px-2 py-0.5 text-xs font-medium">{r.count}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Par commercial + objectifs */}
      <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl overflow-hidden shadow-sm">
        <div className="px-4 py-3 border-b border-gray-100 dark:border-gray-700 font-semibold text-gray-800 dark:text-gray-100 flex items-center gap-2">
          <UsersIcon className="w-5 h-5 text-brand-600" /> {t('crm.reports.bySeller')}
          <span className="text-xs font-normal text-gray-400">
            {t('crm.reports.targetMonth', { month: `${String(reports.month.month).padStart(2, '0')}/${reports.month.year}` })}
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 dark:bg-gray-900/40"><tr>
              {[t('crm.reports.cols.seller'), t('crm.reports.cols.open'), t('crm.reports.cols.weighted'), t('crm.reports.cols.wonPeriod'), t('crm.reports.cols.winRate'), t('crm.reports.cols.target'), t('crm.reports.cols.attainment')].map((h, i) => (
                <th key={i} className={`px-3 py-2 text-xs font-semibold text-gray-600 dark:text-gray-300 uppercase ${i > 0 ? 'text-right' : 'text-left'}`}>{h}</th>
              ))}
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {reports.by_seller.map((s: any) => {
                const uid = s.user_id ?? 0
                return (
                  <tr key={uid}>
                    <td className="px-3 py-2 text-gray-800 dark:text-gray-200">{s.user_name}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{s.open_count} · {formatDT(s.open_amount)}</td>
                    <td className="px-3 py-2 text-right tabular-nums font-medium">{formatDT(s.open_weighted)}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-green-700 dark:text-green-400">{s.won_period_count} · {formatDT(s.won_period_amount)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{s.win_rate != null ? `${s.win_rate}%` : '—'}</td>
                    <td className="px-3 py-2 text-right">
                      {s.user_id ? (
                        <span className="inline-flex items-center gap-1 justify-end">
                          <input type="number" min="0" step="100"
                            value={editTargets[uid] ?? (s.target_month != null ? String(s.target_month) : '')}
                            onChange={(e) => setEditTargets({ ...editTargets, [uid]: e.target.value })}
                            placeholder="—" className="input w-24 text-right text-xs" />
                          <button onClick={() => editTargets[uid] != null && saveTarget.mutate({ user: s.user_id, amount: editTargets[uid] })}
                            disabled={saveTarget.isPending || editTargets[uid] == null}
                            className="text-brand-600 hover:text-brand-800 disabled:opacity-30"><CheckCircle2 className="w-4 h-4" /></button>
                        </span>
                      ) : <span className="text-gray-300">—</span>}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {s.target_pct != null ? (
                        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium ${s.target_pct >= 100 ? 'bg-green-100 text-green-700' : 'bg-amber-100 text-amber-700'}`}>
                          {formatDT(s.won_month_amount)} · {s.target_pct}%
                        </span>
                      ) : <span className="text-gray-300">—</span>}
                    </td>
                  </tr>
                )
              })}
              {reports.by_seller.length === 0 && (
                <tr><td colSpan={7} className="px-3 py-6 text-center text-gray-400">{t('crm.reports.noSellers')}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

export default CrmPage

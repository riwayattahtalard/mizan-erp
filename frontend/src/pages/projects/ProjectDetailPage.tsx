import React, { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  AlertCircle, AlertTriangle, ArrowLeft, CheckCircle2, ChevronRight, Clock,
  Info, Play, Plus, Receipt, Square, Trash2,
} from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import FeatureGate from '../../components/common/FeatureGate'
import { FEATURES } from '../../config/features'
import { useFeature } from '../../hooks/useFeature'
import { formatDT } from '../../utils/currency'
import MarginBar from './components/MarginBar'
import ExpenseForm from './components/ExpenseForm'
import { formatDate } from '../../utils/date'

const ALERT_STYLES: Record<string, { box: string; icon: any }> = {
  danger: { box: 'border-red-200 bg-red-50 text-red-800 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300', icon: AlertTriangle },
  warning: { box: 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300', icon: AlertCircle },
  info: { box: 'border-brand-200 bg-brand-50 text-brand-800 dark:border-brand-500/30 dark:bg-brand-500/10 dark:text-brand-300', icon: Info },
}

const TASK_STATUSES = [
  { value: 'todo', label: 'À faire' },
  { value: 'doing', label: 'En cours' },
  { value: 'blocked', label: 'Bloquée' },
  { value: 'done', label: 'Terminée' },
]

const SOURCE_LABELS: Record<string, string> = {
  manual: 'Saisie', timer: 'Chrono', passage: 'Passage terrain',
}

/**
 * Fiche projet : la rentabilité en haut, la matière (tâches, temps) en dessous.
 *
 * L'ordre n'est pas neutre. Ce qu'on vient chercher ici, c'est « est-ce que ce
 * chantier gagne de l'argent » — le détail vient ensuite l'expliquer.
 */
const ProjectDetailPage: React.FC = () => {
  const { id } = useParams<{ id: string }>()
  const projectId = Number(id)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const canSeeMargins = useFeature(FEATURES.projects.profitability)

  const { data: project, isLoading } = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => apiService.getProject(projectId),
    enabled: Number.isFinite(projectId),
  })

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['project', projectId] })
    queryClient.invalidateQueries({ queryKey: ['project-time', projectId] })
    queryClient.invalidateQueries({ queryKey: ['project-portfolio'] })
  }

  const close = useMutation({
    mutationFn: (force: boolean) => apiService.closeProject(projectId, force),
    onSuccess: () => { invalidate(); toast.success('Projet clôturé') },
    onError: (error: any) => {
      const data = error?.response?.data
      if (data?.error === 'unbilled_time') {
        // Le refus n'est pas un blocage : on explique et on laisse trancher.
        if (window.confirm(`${data.detail}\n\nClôturer quand même ?`)) close.mutate(true)
        return
      }
      toast.error('Clôture impossible')
    },
  })

  if (isLoading) {
    return <div className="flex justify-center py-16"><LoadingSpinner /></div>
  }
  if (!project) {
    return <p className="py-16 text-center text-sm text-gray-500">Projet introuvable.</p>
  }

  const financials = project.financials

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <button
            onClick={() => navigate('/projects')}
            className="mb-1 flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700 dark:text-gray-400"
          >
            <ArrowLeft className="h-4 w-4" /> Projets
          </button>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{project.name}</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {project.code}
            {project.client_name && <> · <Link to="/contacts" className="hover:underline">{project.client_name}</Link></>}
            {project.end_date && <> · échéance {formatDate(project.end_date)}</>}
          </p>
        </div>
        {project.status !== 'done' && (
          <Button variant="outline" onClick={() => close.mutate(false)}>
            <CheckCircle2 className="mr-1.5 h-4 w-4" /> Clôturer
          </Button>
        )}
      </div>

      {financials?.alerts?.length > 0 && (
        <div className="space-y-2">
          {financials.alerts.map((alert: any) => {
            const style = ALERT_STYLES[alert.level] ?? ALERT_STYLES.info
            const Icon = style.icon
            return (
              <div key={alert.code} className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-sm ${style.box}`}>
                <Icon className="mt-0.5 h-4 w-4 flex-shrink-0" />
                <span>{alert.message}</span>
              </div>
            )
          })}
        </div>
      )}

      <FeatureGate feature={FEATURES.projects.profitability}>
        <FinancialsPanel financials={financials} />
      </FeatureGate>

      <div className="grid gap-6 lg:grid-cols-2">
        <TasksPanel project={project} onChanged={invalidate} />
        <TimePanel project={project} onChanged={invalidate} showAmounts={canSeeMargins} />
      </div>

      <ExpensesPanel project={project} onChanged={invalidate} />
    </div>
  )
}

const Row: React.FC<{ label: string; value: React.ReactNode; muted?: boolean }> = ({
  label, value, muted,
}) => (
  <div className="flex items-baseline justify-between py-1.5">
    <span className={`text-sm ${muted ? 'text-gray-400' : 'text-gray-600 dark:text-gray-300'}`}>
      {label}
    </span>
    <span className="text-sm font-medium tabular-nums text-gray-900 dark:text-gray-100">{value}</span>
  </div>
)

const FinancialsPanel: React.FC<{ financials: any }> = ({ financials }) => {
  if (!financials) return null
  const pending = financials.pending_billing

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="card">
        <div className="card-header"><h3 className="font-medium">Revenu</h3></div>
        <div className="card-content divide-y divide-gray-100 dark:divide-gray-700">
          <Row label="Facturé" value={formatDT(financials.revenue.invoiced)} />
          {Number(financials.revenue.credited) > 0 && (
            <Row label="dont avoirs" value={`- ${formatDT(financials.revenue.credited)}`} muted />
          )}
          <Row label="Devisé" value={formatDT(financials.revenue.quoted)} muted />
          <Row
            label={pending.basis === 'unbilled_time' ? 'Temps à facturer' : 'Reste à facturer'}
            value={formatDT(pending.amount)}
          />
        </div>
      </div>

      <div className="card">
        <div className="card-header"><h3 className="font-medium">Coût réel</h3></div>
        <div className="card-content divide-y divide-gray-100 dark:divide-gray-700">
          <Row label="Main-d'œuvre" value={formatDT(financials.cost.labour)} />
          <Row label="Matériel posé" value={formatDT(financials.cost.materials)} />
          <Row label="Total" value={formatDT(financials.cost.total)} />
          <Row
            label="Heures passées"
            value={`${financials.labour.hours_total} h${
              financials.labour.hours_non_billable
                ? ` (dont ${financials.labour.hours_non_billable} h non facturables)` : ''
            }`}
          />
        </div>
      </div>

      <div className="card">
        <div className="card-header"><h3 className="font-medium">Marge</h3></div>
        <div className="card-content space-y-3">
          <div>
            <p className="text-2xl font-semibold tabular-nums text-gray-900 dark:text-gray-100">
              {formatDT(financials.margin)}
            </p>
            <div className="mt-2"><MarginBar pct={financials.margin_pct} /></div>
          </div>
          <div className="divide-y divide-gray-100 dark:divide-gray-700">
            {financials.budget.amount > 0 && (
              <Row
                label="Budget consommé"
                value={financials.budget_consumed_pct !== null
                  ? `${financials.budget_consumed_pct} %` : '—'}
              />
            )}
            {financials.budget.hours > 0 && (
              <Row
                label="Heures consommées"
                value={financials.hours_consumed_pct !== null
                  ? `${financials.hours_consumed_pct} %` : '—'}
              />
            )}
            <Row label="Coût horaire moyen" value={formatDT(financials.effective_hourly_cost)} muted />
          </div>
        </div>
      </div>
    </div>
  )
}

const TasksPanel: React.FC<{ project: any; onChanged: () => void }> = ({ project, onChanged }) => {
  const [name, setName] = useState('')

  const create = useMutation({
    mutationFn: () => apiService.createProjectTask({ project: project.id, name }),
    onSuccess: () => { setName(''); onChanged() },
  })
  const update = useMutation({
    mutationFn: ({ id, data }: any) => apiService.updateProjectTask(id, data),
    onSuccess: onChanged,
  })
  const remove = useMutation({
    mutationFn: (id: number) => apiService.deleteProjectTask(id),
    onSuccess: onChanged,
  })

  const tasks = project.tasks ?? []

  return (
    <FeatureGate feature={FEATURES.projects.tasks}>
      <div className="card">
        <div className="card-header flex items-center justify-between">
          <h3 className="font-medium">Tâches</h3>
          <span className="text-xs text-gray-400">
            {project.task_counts?.done ?? 0} / {project.task_counts?.total ?? 0} terminées
          </span>
        </div>
        <div className="card-content space-y-2">
          {tasks.length === 0 && (
            <p className="py-4 text-center text-sm text-gray-400">Aucune tâche.</p>
          )}
          {tasks.map((task: any) => (
            <div
              key={task.id}
              className={`flex items-center gap-2 rounded-md border px-3 py-2 ${
                task.is_overdue
                  ? 'border-red-200 bg-red-50 dark:border-red-500/30 dark:bg-red-500/10'
                  : 'border-gray-200 dark:border-gray-700'
              }`}
            >
              <select
                value={task.status}
                onChange={(e) => update.mutate({ id: task.id, data: { status: e.target.value } })}
                className="rounded border border-gray-200 bg-transparent px-1.5 py-0.5 text-xs dark:border-gray-600"
              >
                {TASK_STATUSES.map((s) => (
                  <option key={s.value} value={s.value}>{s.label}</option>
                ))}
              </select>
              <span className={`flex-1 text-sm ${task.status === 'done' ? 'text-gray-400 line-through' : ''}`}>
                {task.name}
              </span>
              {task.spent_hours > 0 && (
                <span className="text-xs tabular-nums text-gray-400">{task.spent_hours} h</span>
              )}
              {!task.is_billable && (
                <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-500 dark:bg-gray-700">
                  non facturable
                </span>
              )}
              <button
                onClick={() => remove.mutate(task.id)}
                className="text-gray-300 hover:text-red-500"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}

          <form
            onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate() }}
            className="flex gap-2 pt-1"
          >
            <input
              value={name} onChange={(e) => setName(e.target.value)}
              placeholder="Ajouter une tâche"
              className="flex-1 rounded-md border border-gray-300 px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-900"
            />
            <Button type="submit" variant="outline" disabled={!name.trim()}>
              <Plus className="h-4 w-4" />
            </Button>
          </form>
        </div>
      </div>
    </FeatureGate>
  )
}

const TimePanel: React.FC<{ project: any; onChanged: () => void; showAmounts: boolean }> = ({
  project, onChanged, showAmounts,
}) => {
  const queryClient = useQueryClient()
  const [minutes, setMinutes] = useState('')
  const [note, setNote] = useState('')

  const { data: entriesData, isLoading } = useQuery({
    queryKey: ['project-time', project.id],
    queryFn: () => apiService.getTimeEntries({ project: project.id }),
  })
  const entries = entriesData?.results ?? entriesData ?? []

  const { data: running } = useQuery({
    queryKey: ['running-timer'],
    queryFn: () => apiService.getRunningTimer(),
    refetchInterval: 60_000,
  })

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['running-timer'] })
    onChanged()
  }

  const start = useMutation({
    mutationFn: () => apiService.startTimer({ project: project.id }),
    onSuccess: (data: any) => {
      refresh()
      toast.success(data.stopped
        ? 'Chrono démarré — le précédent a été arrêté'
        : 'Chrono démarré')
    },
  })
  const stop = useMutation({
    mutationFn: (id: number) => apiService.stopTimer(id),
    onSuccess: () => { refresh(); toast.success('Chrono arrêté') },
  })
  const add = useMutation({
    mutationFn: () => apiService.createTimeEntry({
      project: project.id, date: new Date().toISOString().slice(0, 10),
      minutes: Number(minutes), note,
    }),
    onSuccess: () => { setMinutes(''); setNote(''); refresh() },
    onError: () => toast.error('Saisie refusée'),
  })
  const remove = useMutation({
    mutationFn: (id: number) => apiService.deleteTimeEntry(id),
    onSuccess: refresh,
    onError: () => toast.error('Ce temps est facturé : il ne peut plus être supprimé.'),
  })

  const runningHere = running && running.project === project.id

  return (
    <FeatureGate feature={FEATURES.projects.time}>
      <div className="card">
        <div className="card-header flex items-center justify-between">
          <h3 className="flex items-center gap-2 font-medium">
            <Clock className="h-4 w-4 text-brand-600" /> Temps passé
          </h3>
          {runningHere ? (
            <button
              onClick={() => stop.mutate(running.id)}
              className="inline-flex items-center gap-1.5 rounded-md bg-red-500 px-2.5 py-1 text-xs font-medium text-white hover:bg-red-600"
            >
              <Square className="h-3 w-3" />
              En cours · {running.elapsed_minutes} min
            </button>
          ) : (
            <button
              onClick={() => start.mutate()}
              className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 px-2.5 py-1 text-xs font-medium hover:bg-gray-50 dark:border-gray-600 dark:hover:bg-gray-700"
            >
              <Play className="h-3 w-3" /> Démarrer
            </button>
          )}
        </div>

        <div className="card-content space-y-2">
          {running && !runningHere && (
            <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              Un chrono tourne sur « {running.project_name} ». Le démarrer ici l'arrêtera.
            </p>
          )}

          {isLoading ? (
            <div className="flex justify-center py-6"><LoadingSpinner /></div>
          ) : entries.length === 0 ? (
            <p className="py-4 text-center text-sm text-gray-400">Aucun temps saisi.</p>
          ) : (
            <div className="max-h-72 space-y-1 overflow-y-auto">
              {entries.map((entry: any) => (
                <div key={entry.id} className="flex items-center gap-2 border-b border-gray-100 py-1.5 text-sm last:border-0 dark:border-gray-700">
                  <span className="w-20 text-xs text-gray-400">{formatDate(entry.date)}</span>
                  <span className="w-14 font-medium tabular-nums">{entry.hours} h</span>
                  <span className="flex-1 truncate text-gray-600 dark:text-gray-300">
                    {entry.note || entry.user_name}
                  </span>
                  <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-500 dark:bg-gray-700">
                    {SOURCE_LABELS[entry.source]}
                  </span>
                  {showAmounts && (
                    <span className="w-24 text-right text-xs tabular-nums text-gray-500">
                      {formatDT(entry.cost)}
                    </span>
                  )}
                  {entry.invoice ? (
                    <span title="Temps facturé" className="text-emerald-500"><CheckCircle2 className="h-3.5 w-3.5" /></span>
                  ) : (
                    <button onClick={() => remove.mutate(entry.id)} className="text-gray-300 hover:text-red-500">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}

          <form
            onSubmit={(e) => { e.preventDefault(); if (Number(minutes) > 0) add.mutate() }}
            className="flex gap-2 pt-1"
          >
            <input
              type="number" min={1} value={minutes}
              onChange={(e) => setMinutes(e.target.value)}
              placeholder="minutes"
              className="w-24 rounded-md border border-gray-300 px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-900"
            />
            <input
              value={note} onChange={(e) => setNote(e.target.value)}
              placeholder="Note (facultatif)"
              className="flex-1 rounded-md border border-gray-300 px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-900"
            />
            <Button type="submit" variant="outline" disabled={!Number(minutes)}>
              <ChevronRight className="h-4 w-4" />
            </Button>
          </form>
        </div>
      </div>
    </FeatureGate>
  )
}

const EXPENSE_STATUS_STYLES: Record<string, string> = {
  draft: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300',
  submitted: 'bg-amber-100 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300',
  approved: 'bg-brand-100 text-brand-700 dark:bg-brand-500/20 dark:text-brand-300',
  rejected: 'bg-red-100 text-red-700 dark:bg-red-500/20 dark:text-red-300',
  reimbursed: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300',
}

const EXPENSE_STATUS_LABELS: Record<string, string> = {
  draft: 'Brouillon', submitted: 'À valider', approved: 'Validée',
  rejected: 'Refusée', reimbursed: 'Remboursée',
}

const ExpensesPanel: React.FC<{ project: any; onChanged: () => void }> = ({
  project, onChanged,
}) => {
  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)

  const { data: listData, isLoading } = useQuery({
    queryKey: ['project-expenses', project.id],
    queryFn: () => apiService.getExpenses({ project: project.id }),
  })
  const expenses = listData?.results ?? listData ?? []

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['project-expenses', project.id] })
    onChanged()
  }

  return (
    <FeatureGate feature={FEATURES.projects.expenses}>
      <div className="card">
        <div className="card-header flex items-center justify-between">
          <h3 className="flex items-center gap-2 font-medium">
            <Receipt className="h-4 w-4 text-brand-600" /> Notes de frais
          </h3>
          <button
            onClick={() => setShowForm(true)}
            className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 px-2.5 py-1 text-xs font-medium hover:bg-gray-50 dark:border-gray-600 dark:hover:bg-gray-700"
          >
            <Plus className="h-3 w-3" /> Ajouter
          </button>
        </div>
        <div className="card-content">
          {isLoading ? (
            <div className="flex justify-center py-6"><LoadingSpinner /></div>
          ) : expenses.length === 0 ? (
            <p className="py-4 text-center text-sm text-gray-400">
              Aucun frais rattaché. Carburant et péages comptent dans la marge.
            </p>
          ) : (
            <div className="space-y-1">
              {expenses.map((expense: any) => (
                <div key={expense.id} className="flex items-center gap-2 border-b border-gray-100 py-1.5 text-sm last:border-0 dark:border-gray-700">
                  <span className="w-20 text-xs text-gray-400">{formatDate(expense.date)}</span>
                  <span className="flex-1 truncate text-gray-600 dark:text-gray-300">
                    {expense.category_name}
                    {expense.merchant && <span className="text-gray-400"> · {expense.merchant}</span>}
                  </span>
                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${EXPENSE_STATUS_STYLES[expense.status]}`}>
                    {EXPENSE_STATUS_LABELS[expense.status]}
                  </span>
                  <span className="w-24 text-right font-medium tabular-nums">
                    {formatDT(expense.amount_ttc)}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {showForm && (
        <ExpenseForm
          projectId={project.id}
          onClose={() => setShowForm(false)}
          onSaved={refresh}
        />
      )}
    </FeatureGate>
  )
}

export default ProjectDetailPage

import React, { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  AlertTriangle, Clock, FolderKanban, Plus, TrendingDown, TrendingUp, Wallet, X,
} from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import ContactSelect from '../../components/ui/ContactSelect'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import FeatureGate from '../../components/common/FeatureGate'
import { FEATURES } from '../../config/features'
import { useFeature } from '../../hooks/useFeature'
import { formatDT } from '../../utils/currency'
import MarginBar from './components/MarginBar'

const BILLING_MODES = [
  { value: 'fixed', label: 'Forfait', hint: "Prix fixé d'avance. Le risque, c'est le dépassement." },
  { value: 'time_materials', label: 'Régie', hint: 'Chaque heure facturable devient du revenu.' },
  { value: 'retainer', label: 'Abonnement', hint: 'Revenu périodique, indépendant du temps passé.' },
  { value: 'internal', label: 'Interne', hint: 'Aucun revenu attendu, seul le coût compte.' },
]

const STATUS_LABELS: Record<string, string> = {
  draft: 'Brouillon', active: 'En cours', on_hold: 'En pause',
  done: 'Terminé', cancelled: 'Annulé',
}

const STATUS_STYLES: Record<string, string> = {
  active: 'bg-brand-100 text-brand-700 dark:bg-brand-500/20 dark:text-brand-300',
  on_hold: 'bg-amber-100 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300',
  done: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300',
  draft: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300',
  cancelled: 'bg-gray-100 text-gray-500 dark:bg-gray-700 dark:text-gray-400',
}

type Tile = {
  label: string
  value: string
  hint?: string
  icon: any
  tone?: 'default' | 'warning' | 'danger'
}

const StatTile: React.FC<Tile> = ({ label, value, hint, icon: Icon, tone = 'default' }) => {
  const toneClass = {
    default: 'text-gray-900 dark:text-gray-100',
    warning: 'text-amber-600 dark:text-amber-400',
    danger: 'text-red-600 dark:text-red-400',
  }[tone]
  return (
    <div className="card">
      <div className="card-content">
        <div className="flex items-start justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-gray-400">
              {label}
            </p>
            <p className={`mt-1 text-xl font-semibold tabular-nums ${toneClass}`}>{value}</p>
            {hint && <p className="mt-0.5 text-xs text-gray-400">{hint}</p>}
          </div>
          <Icon className="h-4 w-4 flex-shrink-0 text-gray-300 dark:text-gray-600" />
        </div>
      </div>
    </div>
  )
}

/**
 * Portefeuille de projets : ce que chaque chantier rapporte réellement.
 *
 * Les projets sont classés du plus fragile au plus sain — l'inverse d'un
 * classement par date. Ce qu'on veut voir en ouvrant cette page, c'est ce qui
 * dérape, pas ce qui vient d'être créé.
 */
const ProjectsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const canSeeMargins = useFeature(FEATURES.projects.profitability)
  const [showForm, setShowForm] = useState(false)
  const [statusFilter, setStatusFilter] = useState<string>('open')

  const statuses = statusFilter === 'open' ? ['active', 'on_hold'] : [statusFilter]

  const { data: portfolio, isLoading: portfolioLoading } = useQuery({
    queryKey: ['project-portfolio', statuses],
    queryFn: () => apiService.getProjectPortfolio({ status: statuses }),
    enabled: canSeeMargins,
  })

  const { data: listData, isLoading: listLoading } = useQuery({
    queryKey: ['projects', statuses],
    queryFn: () => apiService.getProjects({ status__in: statuses.join(',') }),
  })
  const projects = listData?.results ?? listData ?? []

  const create = useMutation({
    mutationFn: (payload: any) => apiService.createProject(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects'] })
      queryClient.invalidateQueries({ queryKey: ['project-portfolio'] })
      setShowForm(false)
      toast.success('Projet créé')
    },
    onError: (error: any) => {
      const detail = error?.response?.data
      toast.error(typeof detail === 'string' ? detail : 'Création impossible')
    },
  })

  // La rentabilité vit dans le portefeuille ; la liste, elle, reste accessible
  // même sans l'option marges (un chef de chantier suit ses tâches sans voir
  // les chiffres).
  const financialsById = new Map<number, any>(
    (portfolio?.projects ?? []).map((row: any) => [row.id, row]),
  )
  const totals = portfolio?.totals

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-gray-900 dark:text-white">
            <FolderKanban className="h-6 w-6 text-brand-600" />
            Projets
          </h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Chantiers, missions et contrats — avec ce qu'ils coûtent vraiment.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800"
          >
            <option value="open">Ouverts</option>
            <option value="active">En cours</option>
            <option value="on_hold">En pause</option>
            <option value="done">Terminés</option>
            <option value="draft">Brouillons</option>
          </select>
          <Button onClick={() => setShowForm(true)}>
            <Plus className="mr-1.5 h-4 w-4" />
            Nouveau projet
          </Button>
        </div>
      </div>

      <FeatureGate feature={FEATURES.projects.profitability}>
        {portfolioLoading ? (
          <div className="flex justify-center py-8"><LoadingSpinner /></div>
        ) : (
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatTile
              label="Chiffre d'affaires" icon={Wallet}
              value={formatDT(totals?.revenue)}
              hint="Facturé + acquis non facturé"
            />
            <StatTile
              label="Coût réel" icon={TrendingDown}
              value={formatDT(totals?.cost)}
              hint="Main-d'œuvre + matériel"
            />
            <StatTile
              label="Marge" icon={TrendingUp}
              value={formatDT(totals?.margin)}
              hint={totals?.margin_pct !== null && totals?.margin_pct !== undefined
                ? `${totals.margin_pct} % du CA` : undefined}
              tone={Number(totals?.margin ?? 0) < 0 ? 'danger' : 'default'}
            />
            <StatTile
              label="Temps non facturé" icon={Clock}
              value={formatDT(totals?.unbilled_time)}
              hint="Heures passées jamais envoyées au client"
              tone={Number(totals?.unbilled_time ?? 0) > 0 ? 'warning' : 'default'}
            />
          </div>
        )}
      </FeatureGate>

      <div className="card">
        <div className="card-content p-0">
          {listLoading ? (
            <div className="flex justify-center py-10"><LoadingSpinner /></div>
          ) : projects.length === 0 ? (
            <div className="px-6 py-12 text-center">
              <FolderKanban className="mx-auto h-8 w-8 text-gray-300" />
              <p className="mt-2 text-sm text-gray-500">Aucun projet dans ce filtre.</p>
              <p className="mt-1 text-xs text-gray-400">
                Rattachez ensuite vos passages et vos factures au projet : la marge se calcule seule.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="border-b border-gray-200 text-left text-xs uppercase tracking-wide text-gray-500 dark:border-gray-700">
                  <tr>
                    <th className="px-4 py-3 font-medium">Projet</th>
                    <th className="px-4 py-3 font-medium">Client</th>
                    <th className="px-4 py-3 font-medium">Mode</th>
                    <th className="px-4 py-3 font-medium">Statut</th>
                    {canSeeMargins && <th className="px-4 py-3 font-medium">Heures</th>}
                    {canSeeMargins && <th className="px-4 py-3 font-medium">Marge</th>}
                    <th className="px-4 py-3" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {projects.map((project: any) => {
                    const row = financialsById.get(project.id)
                    const danger = row?.alerts?.length > 0
                    return (
                      <tr key={project.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                        <td className="px-4 py-3">
                          <Link
                            to={`/projects/${project.id}`}
                            className="font-medium text-gray-900 hover:text-brand-600 dark:text-gray-100"
                          >
                            {project.name}
                          </Link>
                          <p className="text-xs text-gray-400">{project.code}</p>
                        </td>
                        <td className="px-4 py-3 text-gray-600 dark:text-gray-300">
                          {project.client_name || <span className="text-gray-400">Interne</span>}
                        </td>
                        <td className="px-4 py-3 text-gray-600 dark:text-gray-300">
                          {BILLING_MODES.find((m) => m.value === project.billing_mode)?.label}
                        </td>
                        <td className="px-4 py-3">
                          <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLES[project.status]}`}>
                            {STATUS_LABELS[project.status]}
                          </span>
                        </td>
                        {canSeeMargins && (
                          <td className="px-4 py-3 tabular-nums text-gray-600 dark:text-gray-300">
                            {row ? `${row.hours} h` : '—'}
                          </td>
                        )}
                        {canSeeMargins && (
                          <td className="px-4 py-3">
                            <MarginBar pct={row?.margin_pct ?? null} compact />
                          </td>
                        )}
                        <td className="px-4 py-3 text-right">
                          {danger && (
                            <span
                              className="inline-flex items-center gap-1 text-xs text-red-600 dark:text-red-400"
                              title={row.alerts.map((a: any) => a.message).join('\n')}
                            >
                              <AlertTriangle className="h-3.5 w-3.5" />
                              {row.alerts.length}
                            </span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {showForm && (
        <ProjectFormModal
          onClose={() => setShowForm(false)}
          onSubmit={(payload) => create.mutate(payload)}
          isSaving={create.isPending}
        />
      )}
    </div>
  )
}

const ProjectFormModal: React.FC<{
  onClose: () => void
  onSubmit: (payload: any) => void
  isSaving: boolean
}> = ({ onClose, onSubmit, isSaving }) => {
  const [form, setForm] = useState<any>({
    name: '', client: null, billing_mode: 'fixed',
    budget_amount: '', budget_hours: '', start_date: '', end_date: '', hourly_rate: '',
  })

  const mode = BILLING_MODES.find((m) => m.value === form.billing_mode)
  const isInternal = form.billing_mode === 'internal'
  const isRegie = form.billing_mode === 'time_materials'

  const submit = (event: React.FormEvent) => {
    event.preventDefault()
    onSubmit({
      name: form.name,
      client: isInternal ? null : form.client,
      billing_mode: form.billing_mode,
      budget_amount: form.budget_amount || 0,
      budget_hours: form.budget_hours || 0,
      hourly_rate: isRegie && form.hourly_rate ? form.hourly_rate : null,
      start_date: form.start_date || null,
      end_date: form.end_date || null,
    })
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-lg rounded-lg bg-white shadow-xl dark:bg-gray-800">
        <div className="flex items-center justify-between border-b border-gray-200 px-5 py-3 dark:border-gray-700">
          <h2 className="font-semibold text-gray-900 dark:text-white">Nouveau projet</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={submit} className="space-y-4 px-5 py-4">
          <div>
            <label className="mb-1 block text-sm font-medium">Nom</label>
            <input
              required value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              placeholder="Entretien trimestriel — Siège Tunis"
            />
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium">Mode de facturation</label>
            <div className="grid grid-cols-2 gap-2">
              {BILLING_MODES.map((option) => (
                <button
                  key={option.value} type="button"
                  onClick={() => setForm({ ...form, billing_mode: option.value })}
                  className={`rounded-md border px-3 py-2 text-left text-sm transition-colors ${
                    form.billing_mode === option.value
                      ? 'border-brand-500 bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300'
                      : 'border-gray-200 hover:bg-gray-50 dark:border-gray-600 dark:hover:bg-gray-700'
                  }`}
                >
                  {option.label}
                </button>
              ))}
            </div>
            {mode && <p className="mt-1.5 text-xs text-gray-500">{mode.hint}</p>}
          </div>

          {!isInternal && (
            <div>
              <label className="mb-1 block text-sm font-medium">Client</label>
              <ContactSelect
                value={form.client}
                onChange={(id: any) => setForm({ ...form, client: id })}
              />
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-sm font-medium">
                {isRegie ? 'Enveloppe max (HT)' : 'Montant vendu (HT)'}
              </label>
              <input
                type="number" step="0.001" value={form.budget_amount}
                onChange={(e) => setForm({ ...form, budget_amount: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              />
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">Heures prévues</label>
              <input
                type="number" step="0.25" value={form.budget_hours}
                onChange={(e) => setForm({ ...form, budget_hours: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              />
            </div>
          </div>

          {isRegie && (
            <div>
              <label className="mb-1 block text-sm font-medium">Taux horaire facturé</label>
              <input
                type="number" step="0.001" value={form.hourly_rate}
                onChange={(e) => setForm({ ...form, hourly_rate: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
                placeholder="Vide : on prend le taux de l'agent"
              />
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-sm font-medium">Début</label>
              <input
                type="date" value={form.start_date}
                onChange={(e) => setForm({ ...form, start_date: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              />
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">Échéance</label>
              <input
                type="date" value={form.end_date}
                onChange={(e) => setForm({ ...form, end_date: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={onClose}>Annuler</Button>
            <Button type="submit" disabled={isSaving}>
              {isSaving ? 'Création…' : 'Créer le projet'}
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}

export default ProjectsPage

import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Briefcase, Link2, Plus, Star, UserPlus } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import CommentThread from '../../components/comments/CommentThread'
import { formatDate } from '../../utils/date'

/**
 * Recrutement et intégration.
 *
 * Le pipeline se lit en colonnes parce qu'un recrutement est un flux : ce qu'on
 * veut voir, c'est où ça coince. Le vivier est une colonne comme une autre — il
 * ne se remplit que si on l'a sous les yeux, et c'est pourtant lui qui rend le
 * prochain recrutement rapide.
 */

const ETAPES = [
  { cle: 'new', label: 'Reçues' },
  { cle: 'screening', label: 'Présélection' },
  { cle: 'interview', label: 'Entretien' },
  { cle: 'offer', label: 'Proposition' },
  { cle: 'hired', label: 'Recrutés' },
  { cle: 'pool', label: 'Vivier' },
  { cle: 'rejected', label: 'Écartés' },
]

const RecruitmentPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [onglet, setOnglet] = useState<'pipeline' | 'postes' | 'integration'>('pipeline')
  const [detail, setDetail] = useState<number | null>(null)
  const [creationPoste, setCreationPoste] = useState(false)
  const [poste, setPoste] = useState({
    title: '', department: '', contract_type: 'cdi', location: '',
    positions: '1', description: '', status: 'open', is_public: true,
  })
  const [embauche, setEmbauche] = useState({
    hire_date: new Date().toISOString().slice(0, 10), base_salary: '', matricule: '',
  })

  const actif = Boolean(currentCompany)

  const candidaturesQuery = useQuery<any[]>({
    queryKey: ['applications', currentCompany?.id],
    queryFn: () => apiService.getApplications(),
    enabled: actif,
  })
  const postesQuery = useQuery<any[]>({
    queryKey: ['job-postings', currentCompany?.id],
    queryFn: () => apiService.getJobPostings(),
    enabled: actif,
  })
  const statsQuery = useQuery({
    queryKey: ['recruitment-stats', currentCompany?.id],
    queryFn: () => apiService.getRecruitmentStats(),
    enabled: actif,
  })
  const tachesQuery = useQuery<any[]>({
    queryKey: ['onboarding-tasks', currentCompany?.id],
    queryFn: () => apiService.getOnboardingTasks({ done: false }),
    enabled: actif && onglet === 'integration',
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['applications'] })
    queryClient.invalidateQueries({ queryKey: ['job-postings'] })
    queryClient.invalidateQueries({ queryKey: ['recruitment-stats'] })
    queryClient.invalidateQueries({ queryKey: ['onboarding-tasks'] })
  }
  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const deplacer = useMutation({
    mutationFn: ({ id, stage }: { id: number; stage: string }) =>
      apiService.saveApplication({ stage }, id),
    onSuccess: rafraichir,
    onError: echec,
  })
  const noter = useMutation({
    mutationFn: ({ id, rating }: { id: number; rating: number }) =>
      apiService.saveApplication({ rating }, id),
    onSuccess: rafraichir,
    onError: echec,
  })
  const recruter = useMutation({
    mutationFn: (id: number) => apiService.hireApplication(id, {
      hire_date: embauche.hire_date,
      base_salary: embauche.base_salary || null,
      matricule: embauche.matricule || null,
    }),
    onSuccess: (data: any) => {
      toast.success(
        `Fiche employé ${data.employee_matricule} créée, `
        + `${data.onboarding_tasks} tâche(s) d'intégration.`)
      setDetail(null)
      rafraichir()
    },
    onError: echec,
  })
  const creerPoste = useMutation({
    mutationFn: () => apiService.saveJobPosting({
      ...poste, positions: Number(poste.positions) || 1,
    }),
    onSuccess: () => {
      toast.success('Poste ouvert.')
      setCreationPoste(false)
      rafraichir()
    },
    onError: echec,
  })
  const cocher = useMutation({
    mutationFn: ({ id, done }: { id: number; done: boolean }) =>
      apiService.updateOnboardingTask(id, { done }),
    onSuccess: rafraichir,
    onError: echec,
  })

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société.
      </div>
    )
  }

  const candidatures = candidaturesQuery.data || []
  const postes = postesQuery.data || []
  const stats: any = statsQuery.data || {}
  const taches = tachesQuery.data || []

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Recrutement</h1>
        <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
          Les candidatures, leur suivi, et l'intégration qui démarre à l'embauche.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        {[
          { label: 'Candidatures ouvertes', valeur: stats.open ?? '—' },
          { label: 'Recrutés', valeur: stats.hired ?? '—' },
          { label: 'Vivier', valeur: stats.pool ?? '—' },
          {
            label: 'Délai moyen de décision',
            valeur: stats.avg_days_to_decide != null ? `${stats.avg_days_to_decide} j` : '—',
          },
        ].map((c) => (
          <div key={c.label} className="card">
            <div className="card-content py-4">
              <p className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">
                {c.label}
              </p>
              <p className="text-2xl font-semibold tabular-nums text-gray-900 dark:text-white">
                {c.valeur}
              </p>
            </div>
          </div>
        ))}
      </div>

      <nav className="flex gap-1 border-b border-gray-200 dark:border-ink-700 overflow-x-auto">
        {[
          { cle: 'pipeline' as const, label: 'Candidatures' },
          { cle: 'postes' as const, label: 'Postes ouverts' },
          { cle: 'integration' as const, label: 'Intégration' },
        ].map((o) => (
          <button key={o.cle} onClick={() => setOnglet(o.cle)}
                  className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px whitespace-nowrap ${
                    onglet === o.cle
                      ? 'border-brand-600 text-brand-700 dark:text-brand-400'
                      : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
                  }`}>
            {o.label}
          </button>
        ))}
      </nav>

      {onglet === 'pipeline' && (
        candidaturesQuery.isLoading ? <LoadingSpinner /> : (
          <div className="grid gap-3 lg:grid-cols-3 xl:grid-cols-4">
            {ETAPES.map((etape) => {
              const lot = candidatures.filter((c) => c.stage === etape.cle)
              if (lot.length === 0 && ['rejected'].includes(etape.cle)) return null
              return (
                <div key={etape.cle} className="card">
                  <div className="card-content p-0">
                    <p className="border-b border-mist-200 dark:border-ink-700 px-4 py-2 text-xs font-semibold uppercase tracking-wide text-gray-500">
                      {etape.label} <span className="ml-1 text-gray-400">{lot.length}</span>
                    </p>
                    <ul className="divide-y divide-mist-200 dark:divide-ink-700">
                      {lot.map((c) => (
                        <li key={c.id} className="p-3">
                          <button onClick={() => setDetail(detail === c.id ? null : c.id)}
                                  className="w-full text-left">
                            <span className="font-medium text-gray-900 dark:text-white">
                              {c.full_name}
                            </span>
                            <span className="block text-xs text-gray-500">
                              {c.posting_title || 'Candidature spontanée'}
                              {c.days_open != null && ` · ${c.days_open} j`}
                            </span>
                          </button>

                          {detail === c.id && (
                            <div className="mt-3 space-y-3 border-t border-mist-200 dark:border-ink-700 pt-3">
                              <p className="text-xs text-gray-500">
                                {c.email} {c.phone && `· ${c.phone}`}
                              </p>
                              {c.resume && (
                                <a href={c.resume} target="_blank" rel="noreferrer"
                                   className="text-sm text-brand-700 hover:underline">
                                  Voir le CV
                                </a>
                              )}

                              <div className="flex gap-1">
                                {[1, 2, 3, 4, 5].map((n) => (
                                  <button key={n} aria-label={`Noter ${n} sur 5`}
                                          onClick={() => noter.mutate({ id: c.id, rating: n })}>
                                    <Star className={`h-4 w-4 ${
                                      (c.rating || 0) >= n
                                        ? 'fill-amber-400 text-amber-400' : 'text-gray-300'}`} />
                                  </button>
                                ))}
                              </div>

                              <select className="input h-8 py-0 text-xs" value={c.stage}
                                      onChange={(e) => deplacer.mutate({ id: c.id, stage: e.target.value })}>
                                {ETAPES.map((e) => (
                                  <option key={e.cle} value={e.cle}>{e.label}</option>
                                ))}
                              </select>

                              {!c.employee && c.stage !== 'rejected' && (
                                <div className="space-y-2 rounded-lg bg-mist-50 dark:bg-ink-800 p-3">
                                  <p className="text-xs text-gray-500">
                                    L'embauche crée la fiche employé et lance l'intégration.
                                  </p>
                                  <div className="flex flex-wrap gap-2">
                                    <input className="input h-8 w-36 py-0 text-xs" type="date"
                                           value={embauche.hire_date}
                                           onChange={(e) => setEmbauche({ ...embauche, hire_date: e.target.value })} />
                                    <input className="input h-8 w-28 py-0 text-xs" type="number"
                                           placeholder="Salaire" value={embauche.base_salary}
                                           onChange={(e) => setEmbauche({ ...embauche, base_salary: e.target.value })} />
                                  </div>
                                  <Button size="sm" loading={recruter.isPending}
                                          onClick={() => recruter.mutate(c.id)}>
                                    <UserPlus className="h-3.5 w-3.5 mr-1" /> Recruter
                                  </Button>
                                </div>
                              )}
                              {c.employee && (
                                <p className="text-xs text-green-700 dark:text-green-400">
                                  Fiche employé créée.
                                </p>
                              )}

                              <CommentThread target="recruitment.application"
                                             objectId={c.id} title="Entretiens" />
                            </div>
                          )}
                        </li>
                      ))}
                      {lot.length === 0 && (
                        <li className="p-3 text-xs text-gray-400">Aucune</li>
                      )}
                    </ul>
                  </div>
                </div>
              )
            })}
          </div>
        )
      )}

      {onglet === 'postes' && (
        <div className="space-y-4">
          <Button onClick={() => setCreationPoste((v) => !v)}>
            <Plus className="h-4 w-4 mr-1" /> Ouvrir un poste
          </Button>

          {creationPoste && (
            <div className="card">
              <div className="card-content space-y-3">
                <div className="grid gap-3 sm:grid-cols-3">
                  <label className="block sm:col-span-2">
                    <span className="text-sm text-gray-600 dark:text-gray-300">Intitulé</span>
                    <input className="input mt-1" placeholder="Technicien de maintenance"
                           value={poste.title}
                           onChange={(e) => setPoste({ ...poste, title: e.target.value })} />
                  </label>
                  <label className="block">
                    <span className="text-sm text-gray-600 dark:text-gray-300">Postes</span>
                    <input className="input mt-1" type="number" min={1} value={poste.positions}
                           onChange={(e) => setPoste({ ...poste, positions: e.target.value })} />
                  </label>
                </div>
                <div className="grid gap-3 sm:grid-cols-3">
                  <label className="block">
                    <span className="text-sm text-gray-600 dark:text-gray-300">Service</span>
                    <input className="input mt-1" value={poste.department}
                           onChange={(e) => setPoste({ ...poste, department: e.target.value })} />
                  </label>
                  <label className="block">
                    <span className="text-sm text-gray-600 dark:text-gray-300">Contrat</span>
                    <select className="input mt-1" value={poste.contract_type}
                            onChange={(e) => setPoste({ ...poste, contract_type: e.target.value })}>
                      <option value="cdi">CDI</option>
                      <option value="cdd">CDD</option>
                      <option value="sivp">SIVP</option>
                      <option value="stage">Stage</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-sm text-gray-600 dark:text-gray-300">Lieu</span>
                    <input className="input mt-1" value={poste.location}
                           onChange={(e) => setPoste({ ...poste, location: e.target.value })} />
                  </label>
                </div>
                <label className="block">
                  <span className="text-sm text-gray-600 dark:text-gray-300">Description</span>
                  <textarea className="input mt-1" rows={3} value={poste.description}
                            onChange={(e) => setPoste({ ...poste, description: e.target.value })} />
                </label>
                <label className="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
                  <input type="checkbox" className="h-4 w-4 rounded border-gray-300"
                         checked={poste.is_public}
                         onChange={(e) => setPoste({ ...poste, is_public: e.target.checked })} />
                  Publier un lien de candidature (sans compte à créer)
                </label>
                <div className="flex gap-2">
                  <Button loading={creerPoste.isPending} disabled={!poste.title.trim()}
                          onClick={() => creerPoste.mutate()}>Ouvrir</Button>
                  <Button variant="outline" onClick={() => setCreationPoste(false)}>Annuler</Button>
                </div>
              </div>
            </div>
          )}

          {postesQuery.isLoading ? <LoadingSpinner /> : postes.length === 0 ? (
            <div className="card">
              <div className="card-content text-center py-12">
                <Briefcase className="h-10 w-10 mx-auto text-gray-400 mb-3" />
                <p className="text-sm text-gray-500 dark:text-gray-400">
                  Aucun poste ouvert.
                </p>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              {postes.map((p) => (
                <div key={p.id} className="card">
                  <div className="card-content flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h3 className="font-semibold text-gray-900 dark:text-white">
                        {p.title}
                        <span className="ml-2 text-xs font-normal text-gray-500">
                          {p.status_display}
                        </span>
                      </h3>
                      <p className="text-sm text-gray-500 dark:text-gray-400">
                        {p.department && `${p.department} · `}
                        {p.contract_type}
                        {p.location && ` · ${p.location}`}
                        {` · ${p.application_count} candidature(s)`}
                        {` · ${p.hired_count}/${p.positions} pourvu(s)`}
                      </p>
                    </div>
                    {p.public_path && (
                      <Button variant="outline" size="sm"
                              onClick={() => {
                                navigator.clipboard?.writeText(
                                  `${window.location.origin}${p.public_path}`)
                                toast.success('Lien copié.')
                              }}>
                        <Link2 className="h-4 w-4 mr-1" /> Copier le lien
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {onglet === 'integration' && (
        tachesQuery.isLoading ? <LoadingSpinner /> : taches.length === 0 ? (
          <div className="card">
            <div className="card-content text-center py-12 text-gray-500 dark:text-gray-400">
              Aucune tâche d'intégration en cours. Elles naissent d'une embauche.
            </div>
          </div>
        ) : (
          <div className="card">
            <div className="card-content p-0 divide-y divide-mist-200 dark:divide-ink-700">
              {taches.map((t) => (
                <label key={t.id} className="flex cursor-pointer items-center gap-3 p-3">
                  <input type="checkbox" className="h-4 w-4 rounded border-gray-300"
                         checked={t.done}
                         onChange={(e) => cocher.mutate({ id: t.id, done: e.target.checked })} />
                  <span className="min-w-0 flex-1">
                    <span className="text-gray-900 dark:text-white">{t.label}</span>
                    <span className="block text-xs text-gray-500">
                      {t.employee_name}
                      {t.due_date && ` · pour le ${formatDate(t.due_date)}`}
                      {t.owner_role && ` · ${t.owner_role}`}
                    </span>
                  </span>
                  {t.is_overdue && (
                    <span className="shrink-0 rounded-full bg-red-100 dark:bg-red-900/30 px-2 py-0.5 text-xs text-red-800 dark:text-red-300">
                      en retard
                    </span>
                  )}
                </label>
              ))}
            </div>
          </div>
        )
      )}
    </div>
  )
}

export default RecruitmentPage

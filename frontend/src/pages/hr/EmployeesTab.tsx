import React from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Search, Users2, X } from 'lucide-react'

import apiService from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'
import CustomFieldInputs from '../../components/customfields/CustomFieldInputs'

/**
 * Dossiers du personnel.
 *
 * Le lien vers un compte applicatif reste facultatif : beaucoup d'employés —
 * gardien, agent d'entretien — sont payés sans jamais ouvrir l'application.
 */

type Employee = {
  id: number
  matricule: string
  first_name: string
  last_name: string
  full_name: string
  cin?: string
  cnss_number?: string
  job_title?: string
  contract_type: string
  hire_date: string
  base_salary: string
  pay_mode: string
  is_active: boolean
  seniority_months: number
  schedule_name?: string | null
  marital_status: string
  is_head_of_family: boolean
  dependent_children: number
  phone?: string
  user?: number | null
  email?: string
}

const CONTRACTS: Record<string, string> = {
  cdi: 'CDI', cdd: 'CDD', sivp: 'SIVP', karama: 'Karama',
  stage: 'Stage', interim: 'Intérim',
}

const vide = {
  matricule: '', first_name: '', last_name: '', cin: '', cnss_number: '',
  job_title: '', contract_type: 'cdi', hire_date: '', base_salary: '',
  pay_mode: 'monthly', marital_status: 'single', is_head_of_family: false,
  dependent_children: 0, dependent_parents: 0, phone: '', email: '',
  address: '', bank_rib: '', is_active: true,
}

const anciennete = (mois: number) => {
  const a = Math.floor(mois / 12)
  const m = mois % 12
  if (!a) return `${m} mois`
  return m ? `${a} an${a > 1 ? 's' : ''} ${m} m` : `${a} an${a > 1 ? 's' : ''}`
}

const EmployeesTab: React.FC = () => {
  const queryClient = useQueryClient()
  const [recherche, setRecherche] = React.useState('')
  const [actifsSeuls, setActifsSeuls] = React.useState(true)
  const [edite, setEdite] = React.useState<Partial<Employee> | null>(null)
  const [erreur, setErreur] = React.useState<string | null>(null)
  const [info, setInfo] = React.useState<string | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['hr-employees', recherche, actifsSeuls],
    queryFn: () => apiService.hrList('employees', {
      search: recherche || undefined,
      is_active: actifsSeuls ? true : undefined,
      page_size: 200,
    }),
  })

  const enregistre = useMutation({
    mutationFn: (payload: any) => payload.id
      ? apiService.hrUpdate('employees', payload.id, payload)
      : apiService.hrCreate('employees', payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['hr-employees'] })
      setEdite(null)
      setErreur(null)
    },
    onError: (err: any) => {
      const d = err?.response?.data
      setErreur(typeof d === 'string' ? d : JSON.stringify(d))
    },
  })

  const accede = useMutation({
    mutationFn: ({ id, email }: { id: number; email: string }) =>
      apiService.hrGrantAccess(id, { email }),
    onSuccess: (res: any) => {
      queryClient.invalidateQueries({ queryKey: ['hr-employees'] })
      setErreur(null)
      setInfo(res?.message || 'Accès ouvert.')
    },
    onError: (err: any) => setErreur(err?.response?.data?.error || "L'accès n'a pas pu être ouvert."),
  })

  // L'email est demandé ici plutôt que dans le formulaire employé : c'est
  // l'identifiant de connexion, pas une donnée de la fiche, et beaucoup
  // d'employés n'en ont pas dans leur dossier.
  const ouvrirAcces = (e: Employee) => {
    const email = window.prompt(
      `Adresse email de connexion pour ${e.first_name} ${e.last_name} :\n\n`
      + "Un compte sera créé sans mot de passe : l'employé le définira lui-même "
      + 'via « mot de passe oublié ». Il n\'accédera qu\'à son espace personnel.',
      e.email || '')
    if (email && email.trim()) accede.mutate({ id: e.id!, email: email.trim() })
  }

  const employes: Employee[] = data?.results ?? data ?? []

  return (
    <div className="space-y-4">
      {info && (
        <div className="flex items-start gap-2 rounded-lg bg-green-50 p-2.5 text-sm text-green-800">
          <span className="flex-1">{info}</span>
          <button onClick={() => setInfo(null)} className="text-green-600 hover:text-green-800">×</button>
        </div>
      )}
      {erreur && !edite && (
        <div className="rounded-lg bg-red-50 p-2.5 text-sm text-red-700">{erreur}</div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-gray-400" />
          <input
            value={recherche}
            onChange={(e) => setRecherche(e.target.value)}
            placeholder="Nom, matricule, CIN, CNSS…"
            className="w-full rounded-lg border border-gray-300 py-2 pl-9 pr-3 text-sm dark:border-gray-600 dark:bg-gray-900"
          />
        </div>
        <label className="flex items-center gap-2 text-sm text-gray-600 dark:text-gray-300">
          <input type="checkbox" checked={actifsSeuls}
                 onChange={(e) => setActifsSeuls(e.target.checked)}
                 className="rounded border-gray-300" />
          Actifs seulement
        </label>
        <button onClick={() => { setEdite({ ...vide } as any); setErreur(null) }}
                className="btn btn-primary inline-flex items-center gap-1.5 text-sm">
          <Plus className="h-4 w-4" /> Nouvel employé
        </button>
      </div>

      {isLoading ? (
        <div className="flex justify-center py-10"><LoadingSpinner /></div>
      ) : employes.length === 0 ? (
        <div className="py-12 text-center">
          <Users2 className="mx-auto mb-3 h-10 w-10 text-gray-300" />
          <p className="text-sm text-gray-500">Aucun employé enregistré.</p>
        </div>
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-gray-200 dark:border-gray-700">
              <tr className="text-left text-xs uppercase tracking-wide text-gray-500">
                <th className="px-3 py-2">Matricule</th>
                <th className="px-3 py-2">Nom</th>
                <th className="px-3 py-2">Poste</th>
                <th className="px-3 py-2">Contrat</th>
                <th className="px-3 py-2">Ancienneté</th>
                <th className="px-3 py-2 text-right">Salaire de base</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {employes.map((e) => (
                <tr key={e.id} className="border-b border-gray-100 last:border-0 dark:border-gray-800">
                  <td className="px-3 py-2 font-mono text-xs">{e.matricule}</td>
                  <td className="px-3 py-2">
                    <span className="font-medium text-gray-900 dark:text-white">{e.full_name}</span>
                    {!e.is_active && (
                      <span className="ml-2 rounded bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-500">
                        sorti
                      </span>
                    )}
                    {!e.user ? (
                      <button
                        onClick={() => ouvrirAcces(e)}
                        title="Créer un accès à l'application : l'employé pourra pointer, demander un congé et consulter ses bulletins depuis son téléphone"
                        className="ml-2 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700 hover:bg-amber-100"
                      >
                        sans compte — ouvrir l'accès
                      </button>
                    ) : (
                      <span className="ml-2 rounded bg-green-50 px-1.5 py-0.5 text-[10px] text-green-700"
                            title="Accès à l'application ouvert">
                        compte actif
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-gray-600 dark:text-gray-300">{e.job_title || '—'}</td>
                  <td className="px-3 py-2">{CONTRACTS[e.contract_type] || e.contract_type}</td>
                  <td className="px-3 py-2 text-gray-600 dark:text-gray-300">
                    {anciennete(e.seniority_months)}
                  </td>
                  <td className="px-3 py-2 text-right font-medium tabular-nums">
                    {formatDT(Number(e.base_salary))}
                  </td>
                  <td className="px-3 py-2 text-right">
                    <button onClick={() => { setEdite(e); setErreur(null) }}
                            className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700">
                      <Pencil className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {edite && (
        <EmployeeForm
          valeur={edite}
          erreur={erreur}
          enCours={enregistre.isPending}
          onFermer={() => setEdite(null)}
          onEnregistrer={(payload) => enregistre.mutate(payload)}
        />
      )}
    </div>
  )
}

const Champ: React.FC<{ label: string; children: React.ReactNode; aide?: string }> =
  ({ label, children, aide }) => (
    <div>
      <label className="mb-1 block text-xs font-medium text-gray-600 dark:text-gray-300">
        {label}
      </label>
      {children}
      {aide && <p className="mt-0.5 text-[11px] text-gray-400">{aide}</p>}
    </div>
  )

const EmployeeForm: React.FC<{
  valeur: any
  erreur: string | null
  enCours: boolean
  onFermer: () => void
  onEnregistrer: (payload: any) => void
}> = ({ valeur, erreur, enCours, onFermer, onEnregistrer }) => {
  const [form, setForm] = React.useState<any>({ ...vide, ...valeur })
  const set = (k: string, v: any) => setForm((f: any) => ({ ...f, [k]: v }))
  const input = 'w-full rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900'

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
      <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-xl bg-white p-5 shadow-xl dark:bg-gray-800">
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-medium">
            {form.id ? `Employé ${form.matricule}` : 'Nouvel employé'}
          </h3>
          <button onClick={onFermer} className="rounded p-1 text-gray-400 hover:bg-gray-100">
            <X className="h-4 w-4" />
          </button>
        </div>

        {erreur && (
          <div className="mb-3 rounded-lg bg-red-50 p-2.5 text-sm text-red-700">{erreur}</div>
        )}

        <div className="space-y-4">
          <section>
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">Identité</h4>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <Champ label="Matricule *">
                <input className={input} value={form.matricule}
                       onChange={(e) => set('matricule', e.target.value)} />
              </Champ>
              <Champ label="Prénom *">
                <input className={input} value={form.first_name}
                       onChange={(e) => set('first_name', e.target.value)} />
              </Champ>
              <Champ label="Nom *">
                <input className={input} value={form.last_name}
                       onChange={(e) => set('last_name', e.target.value)} />
              </Champ>
              <Champ label="CIN">
                <input className={input} value={form.cin || ''}
                       onChange={(e) => set('cin', e.target.value)} />
              </Champ>
              <Champ label="N° CNSS" aide="Requis pour les déclarations sociales">
                <input className={input} value={form.cnss_number || ''}
                       onChange={(e) => set('cnss_number', e.target.value)} />
              </Champ>
              <Champ label="Téléphone">
                <input className={input} value={form.phone || ''}
                       onChange={(e) => set('phone', e.target.value)} />
              </Champ>
            </div>
          </section>

          <section>
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">Contrat</h4>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <Champ label="Type de contrat">
                <select className={input} value={form.contract_type}
                        onChange={(e) => set('contract_type', e.target.value)}>
                  {Object.entries(CONTRACTS).map(([k, v]) => (
                    <option key={k} value={k}>{v}</option>
                  ))}
                </select>
              </Champ>
              <Champ label="Poste">
                <input className={input} value={form.job_title || ''}
                       onChange={(e) => set('job_title', e.target.value)} />
              </Champ>
              <Champ label="Date d'embauche *" aide="Base du calcul d'ancienneté">
                <input type="date" className={input} value={form.hire_date || ''}
                       onChange={(e) => set('hire_date', e.target.value)} />
              </Champ>
            </div>
          </section>

          <section>
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">Rémunération</h4>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <Champ label="Mode de paie">
                <select className={input} value={form.pay_mode}
                        onChange={(e) => set('pay_mode', e.target.value)}>
                  <option value="monthly">Mensuel</option>
                  <option value="daily">Journalier</option>
                  <option value="hourly">Horaire</option>
                </select>
              </Champ>
              <Champ label="Salaire de base brut">
                <input type="number" step="0.001" className={input} value={form.base_salary}
                       onChange={(e) => set('base_salary', e.target.value)} />
              </Champ>
              <Champ label="RIB">
                <input className={input} value={form.bank_rib || ''}
                       onChange={(e) => set('bank_rib', e.target.value)} />
              </Champ>
            </div>
          </section>

          <section>
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
              Situation de famille
            </h4>
            <p className="mb-2 text-[11px] text-gray-400">
              Sert uniquement au calcul de l'IRPP : chef de famille et enfants à charge
              ouvrent droit à des déductions.
            </p>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <Champ label="Situation">
                <select className={input} value={form.marital_status}
                        onChange={(e) => set('marital_status', e.target.value)}>
                  <option value="single">Célibataire</option>
                  <option value="married">Marié(e)</option>
                  <option value="divorced">Divorcé(e)</option>
                  <option value="widowed">Veuf(ve)</option>
                </select>
              </Champ>
              <Champ label="Enfants à charge">
                <input type="number" min={0} className={input} value={form.dependent_children}
                       onChange={(e) => set('dependent_children', Number(e.target.value))} />
              </Champ>
              <div className="flex items-end pb-2">
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={form.is_head_of_family}
                         onChange={(e) => set('is_head_of_family', e.target.checked)}
                         className="rounded border-gray-300" />
                  Chef de famille
                </label>
              </div>
            </div>
          </section>
          <CustomFieldInputs
            target="hr.employee"
            value={form.custom_data || {}}
            onChange={(valeurs) => set('custom_data', valeurs)}
            disabled={enCours}
            title="Informations complémentaires"
          />
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <button onClick={onFermer} className="btn btn-outline text-sm">Annuler</button>
          <button
            onClick={() => onEnregistrer(form)}
            disabled={enCours || !form.matricule || !form.last_name || !form.hire_date}
            className="btn btn-primary text-sm disabled:opacity-50"
          >
            {enCours ? 'Enregistrement…' : 'Enregistrer'}
          </button>
        </div>
      </div>
    </div>
  )
}

export default EmployeesTab

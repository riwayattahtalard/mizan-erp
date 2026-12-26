import React, { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  AlertCircle, CheckCircle2, Play, Plus, Trash2, Workflow, Zap,
} from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDateTime } from '../../utils/date'

/**
 * Règles « si ceci, alors cela ».
 *
 * L'écran assume une contrainte : les conditions ne se combinent qu'en ET. Un
 * éditeur booléen complet produit des règles que leur auteur ne sait plus
 * relire six mois après ; deux règles séparées font le même travail et se
 * lisent. Le prix à payer est une phrase de plus dans l'aide, pas un support
 * client permanent.
 *
 * Le journal des déclenchements est au même niveau que les règles, pas caché :
 * une automatisation silencieuse qui part de travers est indétectable
 * autrement, et c'est la première chose qu'on cherche quand « ça envoie trop ».
 */

type Kind = 'text' | 'number' | 'date' | 'boolean' | 'choice'

interface Champ {
  name: string
  label: string
  kind: Kind
  choices: string[]
  writable: boolean
}

interface Cible {
  key: string
  label: string
  fields: Champ[]
}

interface Condition { field: string; op: string; value: string }

interface Action {
  id?: number
  order: number
  action_type: 'notify' | 'set_field'
  recipient_type: 'role' | 'user' | 'owner'
  recipient_role: string
  recipient_user: number | null
  message: string
  field_name: string
  field_value: string
}

interface Regle {
  id: number
  name: string
  target: string
  target_label: string
  trigger: string
  trigger_display: string
  watched_field: string
  date_field: string
  date_offset_days: number
  conditions: Condition[]
  is_active: boolean
  run_once: boolean
  actions: Action[]
  run_count: number
  last_run: { ran_at: string; status: string; object_label: string; detail: string } | null
}

interface Declenchement {
  id: number
  rule_name: string
  object_label: string
  status: 'success' | 'failed'
  detail: string
  ran_at: string
}

const DECLENCHEURS = [
  { value: 'created', label: 'À la création' },
  { value: 'updated', label: 'À chaque modification' },
  { value: 'field_changed', label: "Quand un champ change" },
  { value: 'date_reached', label: 'Quand une date approche ou est dépassée' },
]

const ROLES = [
  { value: 'company_admin', label: "Administrateur de la société" },
  { value: 'manager', label: 'Responsable' },
  { value: 'user', label: 'Utilisateur' },
]

// Opérateurs proposés selon la nature du champ : offrir « contient » sur une
// date ou « supérieur à » sur un booléen produit des règles qui ne se
// déclenchent jamais, sans que rien ne le signale.
const OPS_PAR_NATURE: Record<Kind, { value: string; label: string }[]> = {
  text: [
    { value: 'eq', label: 'est égal à' }, { value: 'ne', label: 'est différent de' },
    { value: 'contains', label: 'contient' },
    { value: 'empty', label: 'est vide' }, { value: 'not_empty', label: "n'est pas vide" },
  ],
  choice: [
    { value: 'eq', label: 'est' }, { value: 'ne', label: "n'est pas" },
    { value: 'in', label: 'fait partie de' },
  ],
  number: [
    { value: 'eq', label: 'est égal à' }, { value: 'ne', label: 'est différent de' },
    { value: 'gt', label: 'est supérieur à' }, { value: 'gte', label: 'est au moins' },
    { value: 'lt', label: 'est inférieur à' }, { value: 'lte', label: 'est au plus' },
  ],
  date: [
    { value: 'eq', label: 'est le' },
    { value: 'lt', label: 'est avant' }, { value: 'gt', label: 'est après' },
    { value: 'empty', label: 'est vide' }, { value: 'not_empty', label: "n'est pas vide" },
  ],
  boolean: [{ value: 'eq', label: 'est' }],
}

const SANS_VALEUR = new Set(['empty', 'not_empty'])

const actionVierge = (ordre: number): Action => ({
  order: ordre, action_type: 'notify', recipient_type: 'role',
  recipient_role: 'company_admin', recipient_user: null,
  message: '{objet} demande votre attention', field_name: '', field_value: '',
})

// --------------------------------------------------------------------------
// Éditeur
// --------------------------------------------------------------------------
const EditeurRegle: React.FC<{
  cibles: Cible[]
  initial?: Regle
  onCancel: () => void
  onSave: (data: any) => void
  enCours: boolean
}> = ({ cibles, initial, onCancel, onSave, enCours }) => {
  const [nom, setNom] = useState(initial?.name || '')
  const [cibleKey, setCibleKey] = useState(initial?.target || cibles[0]?.key || '')
  const [declencheur, setDeclencheur] = useState(initial?.trigger || 'created')
  const [champSurveille, setChampSurveille] = useState(initial?.watched_field || '')
  const [champDate, setChampDate] = useState(initial?.date_field || '')
  const [decalage, setDecalage] = useState(String(initial?.date_offset_days ?? -30))
  const [conditions, setConditions] = useState<Condition[]>(initial?.conditions || [])
  const [actions, setActions] = useState<Action[]>(initial?.actions?.length
    ? initial.actions : [actionVierge(1)])
  const [uneSeuleFois, setUneSeuleFois] = useState(initial?.run_once ?? true)

  const cible = cibles.find((c) => c.key === cibleKey)
  const champs = cible?.fields || []
  const champsDate = champs.filter((f) => f.kind === 'date')
  const champsModifiables = champs.filter((f) => f.writable)

  const changerCible = (cle: string) => {
    // Les champs appartiennent à la cible : les garder produirait des règles
    // référençant des champs inexistants, refusées par le serveur sans que
    // l'utilisateur comprenne pourquoi.
    setCibleKey(cle)
    setChampSurveille('')
    setChampDate('')
    setConditions([])
    setActions((liste) => liste.map((a) => ({ ...a, field_name: '', field_value: '' })))
  }

  const majCondition = (index: number, patch: Partial<Condition>) =>
    setConditions((l) => l.map((c, i) => (i === index ? { ...c, ...patch } : c)))

  const majAction = (index: number, patch: Partial<Action>) =>
    setActions((l) => l.map((a, i) => (i === index ? { ...a, ...patch } : a)))

  const soumettre = () => onSave({
    name: nom.trim(),
    target: cibleKey,
    trigger: declencheur,
    watched_field: declencheur === 'field_changed' ? champSurveille : '',
    date_field: declencheur === 'date_reached' ? champDate : '',
    date_offset_days: declencheur === 'date_reached' ? Number(decalage) || 0 : 0,
    conditions: conditions.filter((c) => c.field),
    run_once: uneSeuleFois,
    actions: actions.map((a, i) => ({ ...a, order: i + 1 })),
  })

  const valide = Boolean(nom.trim() && cibleKey)
    && (declencheur !== 'field_changed' || Boolean(champSurveille))
    && (declencheur !== 'date_reached' || Boolean(champDate))
    && actions.every((a) => a.action_type === 'notify'
      ? Boolean(a.message.trim())
      : Boolean(a.field_name))

  return (
    <div className="card">
      <div className="card-content space-y-5">
        <h3 className="font-semibold text-gray-900 dark:text-white">
          {initial ? 'Modifier la règle' : 'Nouvelle règle'}
        </h3>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Libellé</span>
            <input
              className="input mt-1" placeholder="Alerter sur un contrat qui expire"
              value={nom} onChange={(e) => setNom(e.target.value)}
            />
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Sur quoi</span>
            <select className="input mt-1" value={cibleKey}
                    onChange={(e) => changerCible(e.target.value)}>
              {cibles.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
            </select>
          </label>
        </div>

        {/* Quand */}
        <section className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-gray-400">Quand</h4>
          <div className="grid gap-3 sm:grid-cols-3">
            <select className="input" value={declencheur}
                    onChange={(e) => setDeclencheur(e.target.value)}>
              {DECLENCHEURS.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
            </select>

            {declencheur === 'field_changed' && (
              <select className="input" value={champSurveille}
                      onChange={(e) => setChampSurveille(e.target.value)}>
                <option value="">Choisir le champ…</option>
                {champs.map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
              </select>
            )}

            {declencheur === 'date_reached' && (
              <>
                <select className="input" value={champDate}
                        onChange={(e) => setChampDate(e.target.value)}>
                  <option value="">Choisir la date…</option>
                  {champsDate.map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
                </select>
                <label className="block">
                  <input className="input" type="number" value={decalage}
                         onChange={(e) => setDecalage(e.target.value)} />
                  <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">
                    Jours : négatif = avant (rappel), positif = après (relance)
                  </span>
                </label>
              </>
            )}
          </div>
        </section>

        {/* Si */}
        <section className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
            Si — toutes ces conditions
          </h4>
          {conditions.map((condition, index) => {
            const champ = champs.find((f) => f.name === condition.field)
            const ops = champ ? OPS_PAR_NATURE[champ.kind] : OPS_PAR_NATURE.text
            return (
              <div key={index} className="flex flex-wrap items-center gap-2">
                <select
                  className="input flex-1 min-w-[150px]" value={condition.field}
                  onChange={(e) => majCondition(index, { field: e.target.value, op: 'eq', value: '' })}
                >
                  <option value="">Champ…</option>
                  {champs.map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
                </select>
                <select
                  className="input flex-1 min-w-[130px]" value={condition.op}
                  onChange={(e) => majCondition(index, { op: e.target.value })}
                >
                  {ops.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
                {!SANS_VALEUR.has(condition.op) && (
                  champ?.choices?.length ? (
                    <select
                      className="input flex-1 min-w-[130px]" value={condition.value}
                      onChange={(e) => majCondition(index, { value: e.target.value })}
                    >
                      <option value="">Valeur…</option>
                      {champ.choices.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  ) : (
                    <input
                      className="input flex-1 min-w-[130px]"
                      type={champ?.kind === 'date' ? 'date' : champ?.kind === 'number' ? 'number' : 'text'}
                      value={condition.value}
                      onChange={(e) => majCondition(index, { value: e.target.value })}
                    />
                  )
                )}
                <Button variant="ghost" size="sm"
                        aria-label={`Retirer la condition ${index + 1}`}
                        onClick={() => setConditions((l) => l.filter((_, i) => i !== index))}>
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            )
          })}
          <Button variant="outline" size="sm"
                  onClick={() => setConditions((l) => [...l, { field: '', op: 'eq', value: '' }])}>
            <Plus className="h-4 w-4 mr-1" /> Ajouter une condition
          </Button>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Sans condition, la règle s'applique à tous les enregistrements.
            Pour un « ou », créez deux règles : elles restent lisibles.
          </p>
        </section>

        {/* Alors */}
        <section className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-gray-400">Alors</h4>
          {actions.map((action, index) => (
            <div key={index}
                 className="space-y-2 rounded-lg border border-mist-200 dark:border-ink-700 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  className="input flex-1 min-w-[160px]" value={action.action_type}
                  onChange={(e) => majAction(index, {
                    action_type: e.target.value as Action['action_type'],
                  })}
                >
                  <option value="notify">Prévenir quelqu'un</option>
                  <option value="set_field" disabled={champsModifiables.length === 0}>
                    Modifier un champ
                    {champsModifiables.length === 0 ? ' (aucun champ modifiable)' : ''}
                  </option>
                </select>

                {action.action_type === 'notify' ? (
                  <>
                    <select
                      className="input flex-1 min-w-[160px]" value={action.recipient_type}
                      onChange={(e) => majAction(index, {
                        recipient_type: e.target.value as Action['recipient_type'],
                      })}
                    >
                      <option value="role">Les titulaires d'un rôle</option>
                      <option value="owner">Le responsable de l'enregistrement</option>
                    </select>
                    {action.recipient_type === 'role' && (
                      <select
                        className="input flex-1 min-w-[150px]" value={action.recipient_role}
                        onChange={(e) => majAction(index, { recipient_role: e.target.value })}
                      >
                        {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                      </select>
                    )}
                  </>
                ) : (
                  <>
                    <select
                      className="input flex-1 min-w-[150px]" value={action.field_name}
                      onChange={(e) => majAction(index, { field_name: e.target.value })}
                    >
                      <option value="">Champ…</option>
                      {champsModifiables.map((f) => (
                        <option key={f.name} value={f.name}>{f.label}</option>
                      ))}
                    </select>
                    <input
                      className="input flex-1 min-w-[130px]" placeholder="Nouvelle valeur"
                      value={action.field_value}
                      onChange={(e) => majAction(index, { field_value: e.target.value })}
                    />
                  </>
                )}

                {actions.length > 1 && (
                  <Button variant="ghost" size="sm"
                          aria-label={`Retirer l'action ${index + 1}`}
                          onClick={() => setActions((l) => l.filter((_, i) => i !== index))}>
                    <Trash2 className="h-4 w-4" />
                  </Button>
                )}
              </div>

              {action.action_type === 'notify' && (
                <input
                  className="input" placeholder="Message — {objet} sera remplacé"
                  value={action.message}
                  onChange={(e) => majAction(index, { message: e.target.value })}
                />
              )}
            </div>
          ))}
          <Button variant="outline" size="sm"
                  onClick={() => setActions((l) => [...l, actionVierge(l.length + 1)])}>
            <Plus className="h-4 w-4 mr-1" /> Ajouter une action
          </Button>
        </section>

        <label className="inline-flex items-start gap-2 text-sm text-gray-700 dark:text-gray-200">
          <input
            type="checkbox" className="mt-0.5 h-4 w-4 rounded border-gray-300"
            checked={uneSeuleFois}
            onChange={(e) => setUneSeuleFois(e.target.checked)}
          />
          <span>
            Une seule fois par enregistrement
            <span className="block text-xs text-gray-500 dark:text-gray-400">
              À décocher avec prudence sur un déclencheur de date : la règle
              repasse chaque matin et enverra la même alerte tous les jours.
            </span>
          </span>
        </label>

        <div className="flex gap-2">
          <Button onClick={soumettre} loading={enCours} disabled={!valide}>Enregistrer</Button>
          <Button variant="outline" onClick={onCancel}>Annuler</Button>
        </div>
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------
// Page
// --------------------------------------------------------------------------
const AutomationsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [onglet, setOnglet] = useState<'regles' | 'journal'>('regles')
  const [edition, setEdition] = useState<Regle | 'nouveau' | null>(null)

  const actif = Boolean(currentCompany)

  const ciblesQuery = useQuery<Cible[]>({
    queryKey: ['automation-targets'],
    queryFn: () => apiService.getAutomationTargets(),
    enabled: actif,
  })
  const reglesQuery = useQuery<Regle[]>({
    queryKey: ['automation-rules', currentCompany?.id],
    queryFn: () => apiService.getAutomationRules(),
    enabled: actif,
  })
  const journalQuery = useQuery<Declenchement[]>({
    queryKey: ['automation-runs', currentCompany?.id],
    queryFn: () => apiService.getAutomationRuns(),
    enabled: actif && onglet === 'journal',
  })

  const rafraichir = () => queryClient.invalidateQueries({ queryKey: ['automation'] })
  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const enregistrer = useMutation({
    mutationFn: (data: any) => edition && edition !== 'nouveau'
      ? apiService.updateAutomationRule(edition.id, data)
      : apiService.createAutomationRule(data),
    onSuccess: () => {
      toast.success('Règle enregistrée.')
      setEdition(null)
      queryClient.invalidateQueries({ queryKey: ['automation-rules'] })
    },
    onError: echec,
  })

  const basculer = useMutation({
    mutationFn: ({ id, actif: a }: { id: number; actif: boolean }) =>
      apiService.updateAutomationRule(id, { is_active: a }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['automation-rules'] }),
    onError: echec,
  })

  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteAutomationRule(id),
    onSuccess: () => { toast.success('Règle supprimée.'); rafraichir() },
    onError: echec,
  })

  const passerMaintenant = useMutation({
    mutationFn: (id: number) => apiService.runAutomationNow(id),
    onSuccess: (data: any) => {
      toast.success(`${data.triggered} déclenchement(s).`)
      rafraichir()
    },
    onError: echec,
  })

  const regles = useMemo(() => reglesQuery.data || [], [reglesQuery.data])

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour gérer ses automatisations.
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Automatisations</h1>
        <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
          Faites travailler Mizan à votre place : prévenir avant une échéance,
          alerter au-delà d'un montant, marquer un dossier sans y penser.
        </p>
      </div>

      <nav className="flex gap-1 border-b border-gray-200 dark:border-ink-700">
        {[
          { cle: 'regles' as const, label: 'Règles', n: regles.length },
          { cle: 'journal' as const, label: 'Journal' },
        ].map((o) => (
          <button
            key={o.cle}
            onClick={() => setOnglet(o.cle)}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${
              onglet === o.cle
                ? 'border-brand-600 text-brand-700 dark:text-brand-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            {o.label}
            {o.n ? (
              <span className="ml-2 rounded-full bg-gray-100 dark:bg-ink-800 px-2 py-0.5 text-xs">
                {o.n}
              </span>
            ) : null}
          </button>
        ))}
      </nav>

      {onglet === 'regles' && (
        <div className="space-y-4">
          {edition ? (
            <EditeurRegle
              cibles={ciblesQuery.data || []}
              initial={edition === 'nouveau' ? undefined : edition}
              onCancel={() => setEdition(null)}
              onSave={(data) => enregistrer.mutate(data)}
              enCours={enregistrer.isPending}
            />
          ) : (
            <Button onClick={() => setEdition('nouveau')}>
              <Plus className="h-4 w-4 mr-1" /> Nouvelle règle
            </Button>
          )}

          {reglesQuery.isLoading ? <LoadingSpinner /> : regles.length === 0 && !edition ? (
            <div className="card">
              <div className="card-content text-center py-12">
                <Workflow className="h-10 w-10 mx-auto text-gray-400 mb-3" />
                <h3 className="font-medium text-gray-900 dark:text-white">Aucune règle</h3>
                <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
                  Rien ne se déclenche tant que vous n'avez rien défini. Les règles
                  les plus utiles sont les rappels : prévenir trente jours avant
                  la fin d'un contrat, ou alerter sur une livraison en retard.
                </p>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              {regles.map((regle) => (
                <div key={regle.id} className="card">
                  <div className="card-content flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">
                        {regle.target_label}
                      </p>
                      <h3 className="font-semibold text-gray-900 dark:text-white">
                        {regle.name}
                        {!regle.is_active && (
                          <span className="ml-2 text-xs font-normal text-gray-500">suspendue</span>
                        )}
                      </h3>
                      <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                        {regle.trigger_display}
                        {regle.conditions.length > 0
                          && ` · ${regle.conditions.length} condition${regle.conditions.length > 1 ? 's' : ''}`}
                        {` · ${regle.actions.length} action${regle.actions.length > 1 ? 's' : ''}`}
                        {` · ${regle.run_count} déclenchement${regle.run_count > 1 ? 's' : ''}`}
                      </p>
                      {regle.last_run && (
                        <p className="mt-1 flex items-center gap-1.5 text-sm">
                          {regle.last_run.status === 'success'
                            ? <CheckCircle2 className="h-4 w-4 text-green-600 shrink-0" />
                            : <AlertCircle className="h-4 w-4 text-red-600 shrink-0" />}
                          <span className="text-gray-600 dark:text-gray-300">
                            Dernier : {regle.last_run.object_label} — {formatDateTime(regle.last_run.ran_at)}
                            {regle.last_run.status === 'failed' && ` (${regle.last_run.detail})`}
                          </span>
                        </p>
                      )}
                    </div>
                    <div className="flex gap-2 shrink-0">
                      {regle.trigger === 'date_reached' && (
                        <Button
                          variant="outline" size="sm"
                          loading={passerMaintenant.isPending}
                          title="Passer la règle maintenant, sans attendre demain"
                          onClick={() => passerMaintenant.mutate(regle.id)}
                        >
                          <Play className="h-4 w-4 mr-1" /> Tester
                        </Button>
                      )}
                      <Button
                        variant="outline" size="sm"
                        onClick={() => basculer.mutate({ id: regle.id, actif: !regle.is_active })}
                      >
                        {regle.is_active ? 'Suspendre' : 'Activer'}
                      </Button>
                      <Button variant="outline" size="sm" onClick={() => setEdition(regle)}>
                        Modifier
                      </Button>
                      <Button
                        variant="ghost" size="sm"
                        aria-label={`Supprimer la règle ${regle.name}`}
                        onClick={() => {
                          if (window.confirm(`Supprimer « ${regle.name} » ?`)) {
                            supprimer.mutate(regle.id)
                          }
                        }}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {onglet === 'journal' && (
        journalQuery.isLoading ? <LoadingSpinner /> : (journalQuery.data || []).length === 0 ? (
          <div className="card">
            <div className="card-content text-center py-12 text-gray-500 dark:text-gray-400">
              <Zap className="h-10 w-10 mx-auto text-gray-400 mb-3" />
              Aucune règle ne s'est encore déclenchée.
            </div>
          </div>
        ) : (
          <div className="card">
            <div className="card-content p-0 divide-y divide-mist-200 dark:divide-ink-700">
              {(journalQuery.data || []).map((ligne) => (
                <div key={ligne.id} className="flex items-start gap-3 p-4">
                  {ligne.status === 'success'
                    ? <CheckCircle2 className="h-4 w-4 text-green-600 shrink-0 mt-1" />
                    : <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-1" />}
                  <div className="min-w-0 flex-1">
                    <p className="font-medium text-gray-900 dark:text-white">{ligne.rule_name}</p>
                    <p className="text-sm text-gray-500 dark:text-gray-400">
                      {ligne.object_label} · {ligne.detail}
                    </p>
                  </div>
                  <span className="text-sm text-gray-400 shrink-0 tabular-nums">
                    {formatDateTime(ligne.ran_at)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )
      )}
    </div>
  )
}

export default AutomationsPage

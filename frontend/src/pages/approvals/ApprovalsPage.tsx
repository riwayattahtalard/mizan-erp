import React, { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  AlertTriangle, CheckCircle2, ClipboardCheck, Inbox, Plus, ShieldCheck,
  Trash2, XCircle,
} from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDateTime } from '../../utils/date'

/**
 * Validations : la file de travail personnelle et la configuration des circuits.
 *
 * L'écran s'ouvre sur « À valider » — ce qui attend une décision *maintenant*.
 * C'est la seule raison quotidienne d'y venir ; le suivi de ses propres demandes
 * et le paramétrage des circuits sont des visites occasionnelles, reléguées en
 * onglets.
 *
 * Une société qui n'a défini aucun circuit voit un écran vide expliquant à quoi
 * il sert : c'est voulu. La validation ne s'impose à personne, elle s'active le
 * jour où l'entreprise en a besoin.
 */

type Etat = 'pending' | 'approved' | 'rejected' | 'cancelled'

interface Decision {
  id: number
  step_order: number
  approver_name: string
  decision: 'approved' | 'rejected'
  decision_display: string
  comment: string
  decided_at: string
}

interface DemandeValidation {
  id: number
  document_type: string
  document_type_label: string
  label: string
  amount: string | null
  state: Etat
  state_display: string
  current_order: number
  current_step_name: string
  steps_total: number
  requested_by_name: string
  created_at: string
  decided_at: string | null
  decisions: Decision[]
  can_decide: boolean
  is_stalled: boolean
}

interface EtapeCircuit {
  id?: number
  order: number
  name: string
  approver_type: 'role' | 'user' | 'manager'
  approver_role: string
  approver_user: number | null
  manager_level: number
  fallback_role: string
  allow_self_approval: boolean
}

interface Circuit {
  id: number
  document_type: string
  document_type_label: string
  name: string
  is_active: boolean
  min_amount: string | null
  max_amount: string | null
  priority: number
  steps: EtapeCircuit[]
}

const ROLES: { value: string; label: string }[] = [
  { value: 'company_admin', label: "Administrateur de la société" },
  { value: 'manager', label: 'Responsable' },
  { value: 'user', label: 'Utilisateur' },
]

const COULEURS_ETAT: Record<Etat, string> = {
  pending: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300',
  approved: 'bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300',
  rejected: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300',
  cancelled: 'bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300',
}

const montant = (valeur: string | null) =>
  valeur == null ? null : `${Number(valeur).toLocaleString('fr-TN', {
    minimumFractionDigits: 3, maximumFractionDigits: 3,
  })} DT`

const EtatBadge: React.FC<{ demande: DemandeValidation }> = ({ demande }) => (
  <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${COULEURS_ETAT[demande.state]}`}>
    {demande.state_display}
  </span>
)

// --------------------------------------------------------------------------
// Une demande
// --------------------------------------------------------------------------
const CarteDemande: React.FC<{
  demande: DemandeValidation
  onDecision?: (id: number, decision: 'approve' | 'reject', comment: string) => void
  enCours?: boolean
}> = ({ demande, onDecision, enCours }) => {
  const [commentaire, setCommentaire] = useState('')
  const somme = montant(demande.amount)

  return (
    <div className="card">
      <div className="card-content space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">
              {demande.document_type_label}
            </p>
            <h3 className="font-semibold text-gray-900 dark:text-white break-words">
              {demande.label}
            </h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
              Demandé par {demande.requested_by_name || 'un utilisateur'} le{' '}
              {formatDateTime(demande.created_at)}
            </p>
          </div>
          <div className="text-right shrink-0">
            {somme && (
              <p className="text-lg font-semibold tabular-nums text-gray-900 dark:text-white">
                {somme}
              </p>
            )}
            <EtatBadge demande={demande} />
          </div>
        </div>

        {demande.state === 'pending' && demande.steps_total > 0 && (
          <p className="text-sm text-gray-600 dark:text-gray-300">
            Étape {demande.current_order} sur {demande.steps_total}
            {demande.current_step_name && ` — ${demande.current_step_name}`}
          </p>
        )}

        {demande.is_stalled && (
          /* Sans ce signal, une demande dont l'étape ne désigne personne reste
             en attente indéfiniment et personne ne la réclame. */
          <p className="flex items-start gap-2 text-sm rounded-lg bg-amber-50 dark:bg-amber-900/20 text-amber-800 dark:text-amber-300 p-3">
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
            <span>
              Personne ne peut valider cette étape. Rattachez le demandeur à un
              responsable, ou donnez un approbateur de secours au circuit.
            </span>
          </p>
        )}

        {demande.decisions.length > 0 && (
          <ul className="space-y-1 border-t border-mist-200 dark:border-ink-700 pt-3">
            {demande.decisions.map((d) => (
              <li key={d.id} className="text-sm flex flex-wrap gap-x-2 text-gray-600 dark:text-gray-300">
                {d.decision === 'approved'
                  ? <CheckCircle2 className="h-4 w-4 text-green-600 shrink-0 mt-0.5" />
                  : <XCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />}
                <span>
                  Rang {d.step_order} — {d.decision_display} par {d.approver_name || 'un approbateur'}
                  {d.comment && <span className="italic"> « {d.comment} »</span>}
                </span>
              </li>
            ))}
          </ul>
        )}

        {onDecision && demande.can_decide && demande.state === 'pending' && (
          <div className="flex flex-col sm:flex-row gap-2 pt-1">
            <input
              className="input flex-1"
              placeholder="Commentaire (obligatoire en cas de refus, pour que le demandeur sache quoi corriger)"
              value={commentaire}
              onChange={(e) => setCommentaire(e.target.value)}
            />
            <div className="flex gap-2">
              <Button
                size="sm"
                loading={enCours}
                onClick={() => onDecision(demande.id, 'approve', commentaire)}
              >
                Approuver
              </Button>
              <Button
                size="sm"
                variant="danger"
                loading={enCours}
                disabled={!commentaire.trim()}
                title={!commentaire.trim() ? 'Indiquez le motif du refus' : undefined}
                onClick={() => onDecision(demande.id, 'reject', commentaire)}
              >
                Refuser
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------
// Éditeur de circuit
// --------------------------------------------------------------------------
const etapeVierge = (order: number): EtapeCircuit => ({
  order, name: '', approver_type: 'role', approver_role: 'company_admin',
  approver_user: null, manager_level: 1, fallback_role: '',
  allow_self_approval: false,
})

// Libellé d'une étape dans le résumé d'un circuit.
const decrireEtape = (e: EtapeCircuit): string => {
  if (e.name) return e.name
  if (e.approver_type === 'manager') {
    return e.manager_level > 1 ? `Responsable N+${e.manager_level}` : 'Responsable direct'
  }
  return ROLES.find((r) => r.value === e.approver_role)?.label || e.approver_role
}

const EditeurCircuit: React.FC<{
  types: { key: string; label: string; has_amount: boolean }[]
  initial?: Circuit
  onCancel: () => void
  onSave: (data: any) => void
  enCours: boolean
}> = ({ types, initial, onCancel, onSave, enCours }) => {
  const [documentType, setDocumentType] = useState(initial?.document_type || types[0]?.key || '')
  const [nom, setNom] = useState(initial?.name || '')
  const [minAmount, setMinAmount] = useState(initial?.min_amount || '')
  const [maxAmount, setMaxAmount] = useState(initial?.max_amount || '')
  const [priorite, setPriorite] = useState(String(initial?.priority ?? 0))
  const [etapes, setEtapes] = useState<EtapeCircuit[]>(
    initial?.steps?.length ? initial.steps : [etapeVierge(1)])

  const typeCourant = types.find((t) => t.key === documentType)

  const majEtape = (index: number, champ: Partial<EtapeCircuit>) =>
    setEtapes((liste) => liste.map((e, i) => (i === index ? { ...e, ...champ } : e)))

  const soumettre = () => {
    onSave({
      document_type: documentType,
      name: nom,
      priority: Number(priorite) || 0,
      // Champs vides = pas de borne. Envoyer une chaîne vide ferait échouer la
      // conversion en décimal côté serveur.
      min_amount: minAmount === '' ? null : minAmount,
      max_amount: maxAmount === '' ? null : maxAmount,
      steps: etapes.map((e, i) => ({
        order: i + 1,
        name: e.name,
        approver_type: e.approver_type,
        approver_role: e.approver_type === 'role' ? e.approver_role : '',
        approver_user: e.approver_type === 'user' ? e.approver_user : null,
        manager_level: e.manager_level,
        fallback_role: e.approver_type === 'manager' ? e.fallback_role : '',
        allow_self_approval: e.allow_self_approval,
      })),
    })
  }

  return (
    <div className="card">
      <div className="card-content space-y-4">
        <h3 className="font-semibold text-gray-900 dark:text-white">
          {initial ? 'Modifier le circuit' : 'Nouveau circuit'}
        </h3>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Document concerné</span>
            <select
              className="input mt-1"
              value={documentType}
              onChange={(e) => setDocumentType(e.target.value)}
            >
              {types.map((t) => (
                <option key={t.key} value={t.key}>{t.label}</option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Libellé</span>
            <input
              className="input mt-1"
              placeholder="Achats au-delà de 10 000 DT"
              value={nom}
              onChange={(e) => setNom(e.target.value)}
            />
          </label>
        </div>

        {typeCourant?.has_amount ? (
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block">
              <span className="text-sm text-gray-600 dark:text-gray-300">À partir de (DT)</span>
              <input
                className="input mt-1" type="number" step="0.001" placeholder="Aucun seuil"
                value={minAmount} onChange={(e) => setMinAmount(e.target.value)}
              />
            </label>
            <label className="block">
              <span className="text-sm text-gray-600 dark:text-gray-300">Jusqu'à (DT)</span>
              <input
                className="input mt-1" type="number" step="0.001" placeholder="Sans plafond"
                value={maxAmount} onChange={(e) => setMaxAmount(e.target.value)}
              />
            </label>
            <label className="block">
              <span className="text-sm text-gray-600 dark:text-gray-300">Priorité</span>
              <input
                className="input mt-1" type="number"
                value={priorite} onChange={(e) => setPriorite(e.target.value)}
              />
            </label>
          </div>
        ) : (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Ce document n'a pas de montant : le circuit s'applique à toutes les demandes.
          </p>
        )}

        <div className="space-y-2">
          <span className="text-sm font-medium text-gray-700 dark:text-gray-200">
            Étapes, dans l'ordre
          </span>
          {etapes.map((etape, index) => (
            <div key={index} className="flex flex-wrap items-end gap-2 rounded-lg border border-mist-200 dark:border-ink-700 p-3">
              <span className="text-sm text-gray-500 w-6 pb-2">{index + 1}.</span>
              <label className="block flex-1 min-w-[140px]">
                <span className="text-xs text-gray-500 dark:text-gray-400">Nom de l'étape</span>
                <input
                  className="input mt-1" placeholder="Direction"
                  value={etape.name}
                  onChange={(e) => majEtape(index, { name: e.target.value })}
                />
              </label>
              <label className="block flex-1 min-w-[190px]">
                <span className="text-xs text-gray-500 dark:text-gray-400">Qui valide</span>
                <select
                  className="input mt-1"
                  value={etape.approver_type === 'manager'
                    ? `manager:${etape.manager_level}`
                    : `role:${etape.approver_role}`}
                  onChange={(e) => {
                    const [mode, valeur] = e.target.value.split(':')
                    majEtape(index, mode === 'manager'
                      ? { approver_type: 'manager', manager_level: Number(valeur), approver_role: '' }
                      : { approver_type: 'role', approver_role: valeur })
                  }}
                >
                  <optgroup label="Par rôle">
                    {ROLES.map((r) => (
                      <option key={r.value} value={`role:${r.value}`}>{r.label}</option>
                    ))}
                  </optgroup>
                  <optgroup label="Par la hiérarchie">
                    <option value="manager:1">Responsable du demandeur</option>
                    <option value="manager:2">Responsable du responsable (N+2)</option>
                  </optgroup>
                </select>
              </label>
              {etape.approver_type === 'manager' && (
                <label className="block flex-1 min-w-[190px]">
                  <span className="text-xs text-gray-500 dark:text-gray-400">
                    À défaut de responsable
                  </span>
                  <select
                    className="input mt-1"
                    value={etape.fallback_role}
                    onChange={(e) => majEtape(index, { fallback_role: e.target.value })}
                  >
                    <option value="">Personne — la demande reste en attente</option>
                    {ROLES.map((r) => (
                      <option key={r.value} value={r.value}>{r.label}</option>
                    ))}
                  </select>
                </label>
              )}
              {etapes.length > 1 && (
                <Button
                  variant="ghost" size="sm"
                  onClick={() => setEtapes((l) => l.filter((_, i) => i !== index))}
                  aria-label={`Supprimer l'étape ${index + 1}`}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              )}
            </div>
          ))}
          <Button
            variant="outline" size="sm"
            onClick={() => setEtapes((l) => [...l, etapeVierge(l.length + 1)])}
          >
            <Plus className="h-4 w-4 mr-1" /> Ajouter une étape
          </Button>
        </div>

        <div className="flex gap-2">
          <Button onClick={soumettre} loading={enCours} disabled={!nom.trim()}>
            Enregistrer
          </Button>
          <Button variant="outline" onClick={onCancel}>Annuler</Button>
        </div>
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------
// Page
// --------------------------------------------------------------------------
const ApprovalsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const user = useAppSelector((s) => s.auth.user) as any
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const estAdmin = Boolean(user?.is_module_admin ?? user?.is_superuser)

  const [onglet, setOnglet] = useState<'file' | 'miennes' | 'circuits'>('file')
  const [edition, setEdition] = useState<Circuit | 'nouveau' | null>(null)

  const actif = Boolean(currentCompany)

  const fileQuery = useQuery({
    queryKey: ['approvals', 'pending', currentCompany?.id],
    queryFn: () => apiService.getPendingApprovals(),
    enabled: actif,
  })

  const miennesQuery = useQuery({
    queryKey: ['approvals', 'mine', currentCompany?.id],
    queryFn: () => apiService.getApprovalRequests(),
    enabled: actif && onglet === 'miennes',
  })

  const circuitsQuery = useQuery({
    queryKey: ['approvals', 'policies', currentCompany?.id],
    queryFn: () => apiService.getApprovalPolicies(),
    enabled: actif && estAdmin && onglet === 'circuits',
  })

  const typesQuery = useQuery({
    queryKey: ['approvals', 'document-types'],
    queryFn: () => apiService.getApprovalDocumentTypes(),
    enabled: actif && estAdmin && onglet === 'circuits',
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['approvals'] })
    // La décision change l'état du document lui-même (commande envoyée, congé
    // approuvé) : les écrans métier doivent le refléter sans rechargement.
    queryClient.invalidateQueries({ queryKey: ['purchase-orders'] })
    queryClient.invalidateQueries({ queryKey: ['leave-requests'] })
  }

  const decision = useMutation({
    mutationFn: ({ id, sens, comment }: { id: number; sens: 'approve' | 'reject'; comment: string }) =>
      sens === 'approve'
        ? apiService.approveRequest(id, comment)
        : apiService.rejectRequest(id, comment),
    onSuccess: (_data, variables) => {
      toast.success(variables.sens === 'approve' ? 'Demande approuvée.' : 'Demande refusée.')
      rafraichir()
    },
    onError: (e: any) =>
      toast.error(e?.response?.data?.error || "La décision n'a pas pu être enregistrée."),
  })

  const enregistrerCircuit = useMutation({
    mutationFn: (data: any) =>
      edition && edition !== 'nouveau'
        ? apiService.updateApprovalPolicy(edition.id, data)
        : apiService.createApprovalPolicy(data),
    onSuccess: () => {
      toast.success('Circuit enregistré.')
      setEdition(null)
      rafraichir()
    },
    onError: (e: any) => {
      const data = e?.response?.data
      const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
      toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Enregistrement refusé.'))
    },
  })

  const supprimerCircuit = useMutation({
    mutationFn: (id: number) => apiService.deleteApprovalPolicy(id),
    onSuccess: () => { toast.success('Circuit supprimé.'); rafraichir() },
    onError: () => toast.error('Suppression impossible.'),
  })

  const file: DemandeValidation[] = fileQuery.data || []
  const miennes: DemandeValidation[] = useMemo(
    () => (miennesQuery.data || []).filter((d: DemandeValidation) => !d.can_decide),
    [miennesQuery.data])
  const circuits: Circuit[] = circuitsQuery.data || []

  const onglets = [
    { cle: 'file' as const, label: 'À valider', compteur: file.length },
    { cle: 'miennes' as const, label: 'Mes demandes' },
    ...(estAdmin ? [{ cle: 'circuits' as const, label: 'Circuits' }] : []),
  ]

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour voir vos validations.
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Validations</h1>
        <p className="text-gray-500 dark:text-gray-400">
          Les demandes qui attendent votre décision, et les circuits qui les déclenchent.
        </p>
      </div>

      <nav className="flex gap-1 border-b border-gray-200 dark:border-ink-700 overflow-x-auto">
        {onglets.map((o) => (
          <button
            key={o.cle}
            onClick={() => setOnglet(o.cle)}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px whitespace-nowrap ${
              onglet === o.cle
                ? 'border-brand-600 text-brand-700 dark:text-brand-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            {o.label}
            {o.compteur ? (
              <span className="ml-2 rounded-full bg-brand-100 dark:bg-brand-900/40 px-2 py-0.5 text-xs text-brand-700 dark:text-brand-300">
                {o.compteur}
              </span>
            ) : null}
          </button>
        ))}
      </nav>

      {onglet === 'file' && (
        fileQuery.isLoading ? <LoadingSpinner /> : file.length === 0 ? (
          <div className="card">
            <div className="card-content text-center py-12">
              <Inbox className="h-10 w-10 mx-auto text-gray-400 mb-3" />
              <h3 className="font-medium text-gray-900 dark:text-white">Rien à valider</h3>
              <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-md mx-auto">
                Aucune demande n'attend votre décision. Les validations apparaissent ici
                dès qu'un circuit est déclenché — par exemple un bon de commande
                au-dessus d'un seuil que vous avez fixé.
              </p>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            {file.map((d) => (
              <CarteDemande
                key={d.id}
                demande={d}
                enCours={decision.isPending}
                onDecision={(id, sens, comment) => decision.mutate({ id, sens, comment })}
              />
            ))}
          </div>
        )
      )}

      {onglet === 'miennes' && (
        miennesQuery.isLoading ? <LoadingSpinner /> : miennes.length === 0 ? (
          <div className="card">
            <div className="card-content text-center py-12 text-gray-500 dark:text-gray-400">
              <ClipboardCheck className="h-10 w-10 mx-auto text-gray-400 mb-3" />
              Aucune de vos demandes n'est passée par un circuit de validation.
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            {miennes.map((d) => <CarteDemande key={d.id} demande={d} />)}
          </div>
        )
      )}

      {onglet === 'circuits' && estAdmin && (
        <div className="space-y-4">
          {edition ? (
            <EditeurCircuit
              types={typesQuery.data || []}
              initial={edition === 'nouveau' ? undefined : edition}
              onCancel={() => setEdition(null)}
              onSave={(data) => enregistrerCircuit.mutate(data)}
              enCours={enregistrerCircuit.isPending}
            />
          ) : (
            <Button onClick={() => setEdition('nouveau')}>
              <Plus className="h-4 w-4 mr-1" /> Nouveau circuit
            </Button>
          )}

          {circuitsQuery.isLoading ? <LoadingSpinner /> : circuits.length === 0 && !edition ? (
            <div className="card">
              <div className="card-content text-center py-12">
                <ShieldCheck className="h-10 w-10 mx-auto text-gray-400 mb-3" />
                <h3 className="font-medium text-gray-900 dark:text-white">Aucun circuit défini</h3>
                <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
                  Tant qu'aucun circuit n'existe, rien ne change : les commandes partent
                  et les congés s'approuvent comme aujourd'hui. Créez-en un le jour où une
                  dépense doit passer devant quelqu'un avant d'engager la société.
                </p>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              {circuits.map((c) => (
                <div key={c.id} className="card">
                  <div className="card-content flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">
                        {c.document_type_label}
                      </p>
                      <h3 className="font-semibold text-gray-900 dark:text-white">{c.name}</h3>
                      <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                        {c.min_amount || c.max_amount
                          ? `${montant(c.min_amount) || 'dès le premier dinar'} → ${montant(c.max_amount) || 'sans plafond'}`
                          : 'Toutes les demandes'}
                        {' · '}
                        {c.steps.length} étape{c.steps.length > 1 ? 's' : ''}
                        {!c.is_active && ' · inactive'}
                      </p>
                      <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
                        {c.steps.map((e, i) => (
                          <span key={e.id ?? i}>
                            {i > 0 && ' → '}
                            {decrireEtape(e)}
                          </span>
                        ))}
                      </p>
                    </div>
                    <div className="flex gap-2 shrink-0">
                      <Button variant="outline" size="sm" onClick={() => setEdition(c)}>
                        Modifier
                      </Button>
                      <Button
                        variant="ghost" size="sm"
                        onClick={() => supprimerCircuit.mutate(c.id)}
                        aria-label={`Supprimer le circuit ${c.name}`}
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
    </div>
  )
}

export default ApprovalsPage

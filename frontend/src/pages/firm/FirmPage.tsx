import React, { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  AlertTriangle, Briefcase, CheckCircle2, FileArchive,
  FileQuestion, Plus, Trash2, Upload,
} from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDate } from '../../utils/date'

/**
 * Espace expert-comptable.
 *
 * Inverse la logique habituelle : au lieu d'entrer dans une société puis de
 * chercher ce qui manque, on voit d'un coup ce qui manque dans tous les
 * dossiers. Les indicateurs répondent à « par quoi je commence ce matin », pas
 * à « comment va l'entreprise » — ce dernier tableau est celui du dirigeant.
 */

interface Dossier {
  company_id: number
  company_name: string
  plan: string
  accounting_lock_date: string | null
  pending_documents: number
  overdue_documents: number
  unreconciled_lines: number | null
  draft_entries: number | null
  unpaid_invoices: number
  unposted_purchases: number | null
}

interface Demande {
  id: number
  label: string
  note: string
  period: string
  due_date: string | null
  status: string
  status_display: string
  requested_by_name: string
  is_overdue: boolean
  created_at: string
}

/** Montant en dinars, aligné sur les colonnes chiffrées. */
const fr = (valeur: any) =>
  `${Number(valeur || 0).toLocaleString('fr-TN', {
    minimumFractionDigits: 3, maximumFractionDigits: 3,
  })} DT`

const FirmPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [form, setForm] = useState({ label: '', period: '', due_date: '' })
  const [onglet, setOnglet] = useState<
    'dossiers' | 'calendrier' | 'controles' | 'rentabilite'>('dossiers')
  const [enCours, setEnCours] = useState(false)
  const [reprise, setReprise] = useState<any>(null)
  const [ouverture, setOuverture] = useState(`${new Date().getFullYear()}-01-01`)
  const fichierRef = useRef<HTMLInputElement>(null)

  const dossiersQuery = useQuery<Dossier[]>({
    queryKey: ['firm-dossiers'],
    queryFn: () => apiService.getFirmDossiers(),
    retry: false,
  })
  const calendrierQuery = useQuery<any[]>({
    queryKey: ['firm-calendar'],
    queryFn: () => apiService.getFirmCalendar(),
    enabled: onglet === 'calendrier',
    retry: false,
  })
  const controlesQuery = useQuery<any[]>({
    queryKey: ['firm-checks'],
    queryFn: () => apiService.getFirmChecks(),
    enabled: onglet === 'controles',
    retry: false,
  })
  const rentabiliteQuery = useQuery<any>({
    queryKey: ['client-profitability', currentCompany?.id],
    queryFn: () => apiService.getClientProfitability(),
    enabled: onglet === 'rentabilite' && Boolean(currentCompany),
    retry: false,
  })
  const demandesQuery = useQuery<Demande[]>({
    queryKey: ['document-requests', currentCompany?.id],
    queryFn: () => apiService.getDocumentRequests(),
    enabled: Boolean(currentCompany),
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['document-requests'] })
    queryClient.invalidateQueries({ queryKey: ['firm-dossiers'] })
  }
  const echec = (e: any) =>
    toast.error(e?.response?.data?.error || 'Opération refusée.')

  const demander = useMutation({
    mutationFn: () => apiService.createDocumentRequest({
      label: form.label.trim(), period: form.period,
      due_date: form.due_date || null,
    }),
    onSuccess: () => {
      toast.success('Pièce demandée.')
      setForm({ label: '', period: '', due_date: '' })
      rafraichir()
    },
    onError: echec,
  })

  const trancher = useMutation({
    mutationFn: ({ id, action }: { id: number; action: 'provide' | 'waive' }) =>
      apiService.resolveDocumentRequest(id, action),
    onSuccess: rafraichir,
    onError: echec,
  })

  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteDocumentRequest(id),
    onSuccess: rafraichir,
    onError: echec,
  })

  const exporter = async () => {
    setEnCours(true)
    try {
      await apiService.downloadFirmBatchExport({ fec: 1 })
    } catch (e) {
      echec(e)
    } finally {
      setEnCours(false)
    }
  }

  const choisirFichier = async (fichier: File, confirmer = false) => {
    setEnCours(true)
    try {
      const r = await apiService.importBalance(
        fichier, confirmer ? { confirm: true, opening_date: ouverture } : {})
      setReprise({ ...r, file: fichier })
      if (r.applied) {
        toast.success(`Reprise passée : ${r.result.lines} ligne(s).`)
        setReprise(null)
        rafraichir()
      }
    } catch (e: any) {
      const details = e?.response?.data?.details
      toast.error(Array.isArray(details) ? details[0]
        : e?.response?.data?.error || 'Reprise refusée.')
    } finally {
      setEnCours(false)
    }
  }

  if (dossiersQuery.isError) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Cet écran est réservé aux comptes ayant accès à la comptabilité.
      </div>
    )
  }

  const dossiers = dossiersQuery.data || []
  const demandes = demandesQuery.data || []
  const enAttente = demandes.filter((d) => d.status === 'pending')

  const Cellule: React.FC<{ valeur: number | null; alerte?: boolean }> = ({ valeur, alerte }) => (
    <td className={`px-3 py-2 text-right tabular-nums ${
      valeur && alerte ? 'font-semibold text-red-600' : 'text-gray-600 dark:text-gray-300'}`}>
      {valeur == null ? '—' : valeur}
    </td>
  )

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Espace cabinet</h1>
        <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
          L'état de tous vos dossiers d'un seul écran : ce qui bloque une
          déclaration, ce qui attend une pièce, ce qui n'est pas rapproché.
        </p>
      </div>

      <nav className="flex gap-1 border-b border-gray-200 dark:border-ink-700 overflow-x-auto">
        {[
          { cle: 'dossiers' as const, label: 'Dossiers' },
          { cle: 'calendrier' as const, label: 'Calendrier fiscal' },
          { cle: 'controles' as const, label: 'Contrôles de clôture' },
          { cle: 'rentabilite' as const, label: 'Rentabilité par dossier' },
        ].map((o) => (
          <button
            key={o.cle} onClick={() => setOnglet(o.cle)}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px whitespace-nowrap ${
              onglet === o.cle
                ? 'border-brand-600 text-brand-700 dark:text-brand-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            {o.label}
          </button>
        ))}
      </nav>

      {onglet === 'calendrier' && (
        calendrierQuery.isLoading ? <LoadingSpinner /> : (
          <div className="card">
            <div className="card-content p-0 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-mist-50 dark:bg-ink-800 text-left text-xs uppercase text-gray-500">
                  <tr>
                    <th className="px-3 py-2">Échéance</th>
                    <th className="px-3 py-2">Dossier</th>
                    <th className="px-3 py-2">Obligation</th>
                    <th className="px-3 py-2">Période</th>
                    <th className="px-3 py-2 text-right">Reste</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-mist-200 dark:divide-ink-700">
                  {(calendrierQuery.data || []).map((l, i) => (
                    <tr key={i} className={l.filed ? 'opacity-50' : ''}>
                      <td className="px-3 py-2 tabular-nums">{formatDate(l.due_date)}</td>
                      <td className="px-3 py-2 font-medium text-gray-900 dark:text-white">
                        {l.company_name}
                      </td>
                      <td className="px-3 py-2">{l.label}</td>
                      <td className="px-3 py-2 text-gray-500">{l.period}</td>
                      <td className={`px-3 py-2 text-right tabular-nums ${
                        l.overdue ? 'font-semibold text-red-600'
                          : l.filed ? 'text-green-700' : ''}`}>
                        {l.filed ? 'déposée'
                          : l.overdue ? 'en retard'
                          : `${l.days_left} j`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {(calendrierQuery.data || []).length === 0 && (
                <p className="p-5 text-sm text-gray-500">
                  Aucune échéance dans la fenêtre.
                </p>
              )}
            </div>
          </div>
        )
      )}

      {onglet === 'rentabilite' && (
        rentabiliteQuery.isLoading ? <LoadingSpinner /> : (() => {
          const d: any = rentabiliteQuery.data || {}
          const lignes: any[] = d.rows || []
          const totaux: any = d.totals || {}
          return (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-4">
                {[
                  { label: 'Honoraires facturés', valeur: fr(totaux.invoiced) },
                  { label: 'Coût du temps passé', valeur: fr(totaux.labour_cost) },
                  { label: 'Marge', valeur: fr(totaux.margin),
                    alerte: parseFloat(totaux.margin || '0') < 0 },
                  { label: 'Taux horaire moyen',
                    valeur: totaux.effective_hourly_rate
                      ? `${fr(totaux.effective_hourly_rate)} / h` : '—' },
                ].map((c) => (
                  <div key={c.label} className="card">
                    <div className="card-content py-4">
                      <p className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">
                        {c.label}
                      </p>
                      <p className={`text-2xl font-semibold tabular-nums ${
                        c.alerte ? 'text-red-600' : 'text-gray-900 dark:text-white'}`}>
                        {c.valeur}
                      </p>
                    </div>
                  </div>
                ))}
              </div>

              {d.losing_clients > 0 && (
                <div className="flex items-start gap-2 rounded-lg bg-amber-50 p-4 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-300">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    <strong>{d.losing_clients} dossier(s) en perte.</strong> Ils
                    apparaissent en tête du tableau : le temps qu'ils consomment
                    dépasse ce qu'ils rapportent.
                  </span>
                </div>
              )}

              <div className="card">
                <div className="card-content p-0 overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-mist-50 dark:bg-ink-800 text-left text-xs uppercase text-gray-500">
                      <tr>
                        <th className="px-3 py-2">Dossier</th>
                        <th className="px-3 py-2 text-right">Honoraires</th>
                        <th className="px-3 py-2 text-right">Heures</th>
                        <th className="px-3 py-2 text-right">Coût</th>
                        <th className="px-3 py-2 text-right">Marge</th>
                        <th className="px-3 py-2 text-right">Taux / h</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-mist-200 dark:divide-ink-700">
                      {lignes.map((l, i) => (
                        <tr key={l.contact_id ?? `x${i}`}
                            className={l.contact_id ? '' : 'italic text-gray-500'}>
                          <td className="px-3 py-2 font-medium text-gray-900 dark:text-white">
                            {l.contact_name}
                            {l.projects > 0 && (
                              <span className="ml-2 text-xs font-normal text-gray-400">
                                {l.projects} projet(s)
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">{fr(l.invoiced)}</td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {l.hours_total}
                            {l.hours_billable < l.hours_total && (
                              <span className="ml-1 text-xs text-gray-400">
                                dont {l.hours_billable} fact.
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">{fr(l.labour_cost)}</td>
                          <td className={`px-3 py-2 text-right tabular-nums font-medium ${
                            parseFloat(l.margin) < 0 ? 'text-red-600' : 'text-green-700'}`}>
                            {fr(l.margin)}
                            {l.margin_pct != null && (
                              <span className="ml-1 text-xs font-normal text-gray-400">
                                {l.margin_pct} %
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {l.effective_hourly_rate ? fr(l.effective_hourly_rate) : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {lignes.length === 0 && (
                    <p className="p-5 text-sm text-gray-500">
                      Aucun honoraire ni temps saisi sur la période.
                    </p>
                  )}
                </div>
              </div>

              <p className="text-xs text-gray-500 dark:text-gray-400 max-w-2xl">
                Le temps remonte au dossier par le projet auquel il est rattaché.
                Celui qui n'est rattaché à aucun client apparaît sur une ligne à
                part plutôt que d'être réparti : une clé de répartition inventée
                donnerait un chiffre faux à chaque ligne.
              </p>
            </div>
          )
        })()
      )}

      {onglet === 'controles' && (
        controlesQuery.isLoading ? <LoadingSpinner /> : (
          <div className="space-y-3">
            {(controlesQuery.data || []).map((d) => (
              <div key={d.company_id} className="card">
                <div className="card-content">
                  <h3 className="flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
                    {d.ready_to_close
                      ? <CheckCircle2 className="h-4 w-4 text-green-600" />
                      : <AlertTriangle className="h-4 w-4 text-amber-600" />}
                    {d.company_name}
                    <span className="text-xs font-normal text-gray-500">
                      {d.ready_to_close ? 'rien ne bloque la clôture'
                        : `${d.blocking} point(s) bloquant(s)`}
                    </span>
                  </h3>
                  {(d.checks || []).length > 0 && (
                    <ul className="mt-2 space-y-1 text-sm">
                      {d.checks.map((c: any) => (
                        <li key={c.key} className="flex flex-wrap items-baseline gap-2">
                          <span className={c.severity === 'error'
                            ? 'font-medium text-red-600' : 'text-amber-700 dark:text-amber-400'}>
                            {c.count}
                          </span>
                          <span className="text-gray-700 dark:text-gray-200">{c.label}</span>
                          <span className="text-xs text-gray-500">— {c.action}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            ))}
          </div>
        )
      )}

      {onglet === 'dossiers' && (dossiersQuery.isLoading ? <LoadingSpinner /> : dossiers.length === 0 ? (
        <div className="card">
          <div className="card-content text-center py-12">
            <Briefcase className="h-10 w-10 mx-auto text-gray-400 mb-3" />
            <p className="text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
              Aucun dossier accessible. Un dossier apparaît ici dès qu'un rôle
              vous y donne accès aux données financières.
            </p>
          </div>
        </div>
      ) : (
        <div className="card">
          <div className="card-content p-0 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-mist-50 dark:bg-ink-800 text-left text-xs uppercase text-gray-500">
                <tr>
                  <th className="px-3 py-2">Dossier</th>
                  <th className="px-3 py-2">Période figée au</th>
                  <th className="px-3 py-2 text-right">Pièces attendues</th>
                  <th className="px-3 py-2 text-right">En retard</th>
                  <th className="px-3 py-2 text-right">Non rapproché</th>
                  <th className="px-3 py-2 text-right">Écritures brouillon</th>
                  <th className="px-3 py-2 text-right">Factures impayées</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-mist-200 dark:divide-ink-700">
                {dossiers.map((d) => (
                  <tr key={d.company_id}>
                    <td className="px-3 py-2 font-medium text-gray-900 dark:text-white">
                      {d.company_name}
                    </td>
                    <td className="px-3 py-2 text-gray-500">
                      {d.accounting_lock_date || <span className="text-amber-600">aucun verrou</span>}
                    </td>
                    <Cellule valeur={d.pending_documents} />
                    <Cellule valeur={d.overdue_documents} alerte />
                    <Cellule valeur={d.unreconciled_lines} alerte />
                    <Cellule valeur={d.draft_entries} />
                    <Cellule valeur={d.unpaid_invoices} />
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}

      {onglet === 'dossiers' && (
      <div className="card">
        <div className="card-content space-y-4">
          <div>
            <h2 className="flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
              <FileQuestion className="h-4 w-4 text-brand-600" />
              Pièces demandées
              {enAttente.length > 0 && (
                <span className="rounded-full bg-amber-100 dark:bg-amber-900/30 px-2 py-0.5 text-xs text-amber-800 dark:text-amber-300">
                  {enAttente.length} en attente
                </span>
              )}
            </h2>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Sur le dossier {currentCompany?.name}. Remplace les allers-retours
              par e-mail dont personne ne retrouve le fil en fin d'exercice.
            </p>
          </div>

          <div className="flex flex-wrap items-end gap-2">
            <label className="block flex-1 min-w-[200px]">
              <span className="text-xs text-gray-500 dark:text-gray-400">Pièce</span>
              <input className="input mt-1" placeholder="Relevé bancaire BIAT de juillet"
                     value={form.label}
                     onChange={(e) => setForm({ ...form, label: e.target.value })} />
            </label>
            <label className="block w-40">
              <span className="text-xs text-gray-500 dark:text-gray-400">Période</span>
              <input className="input mt-1" placeholder="juillet 2026"
                     value={form.period}
                     onChange={(e) => setForm({ ...form, period: e.target.value })} />
            </label>
            <label className="block w-44">
              <span className="text-xs text-gray-500 dark:text-gray-400">Attendue pour</span>
              <input className="input mt-1" type="date" value={form.due_date}
                     onChange={(e) => setForm({ ...form, due_date: e.target.value })} />
            </label>
            <Button loading={demander.isPending} disabled={!form.label.trim()}
                    onClick={() => demander.mutate()}>
              <Plus className="h-4 w-4 mr-1" /> Demander
            </Button>
          </div>

          {demandes.length === 0 ? (
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Aucune pièce demandée sur ce dossier.
            </p>
          ) : (
            <ul className="divide-y divide-mist-200 dark:divide-ink-700">
              {demandes.map((d) => (
                <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                  <span className="min-w-0">
                    <span className="font-medium text-gray-900 dark:text-white">{d.label}</span>
                    {d.is_overdue && (
                      <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-red-100 dark:bg-red-900/30 px-2 py-0.5 text-xs text-red-800 dark:text-red-300">
                        <AlertTriangle className="h-3 w-3" /> en retard
                      </span>
                    )}
                    <span className="block text-xs text-gray-500">
                      {d.period && `${d.period} · `}
                      {d.status_display}
                      {d.due_date && ` · attendue pour le ${formatDate(d.due_date)}`}
                      {d.requested_by_name && ` · demandée par ${d.requested_by_name}`}
                    </span>
                  </span>
                  <span className="flex shrink-0 gap-1">
                    {d.status === 'pending' && (
                      <>
                        <Button variant="outline" size="sm"
                                onClick={() => trancher.mutate({ id: d.id, action: 'provide' })}>
                          Reçue
                        </Button>
                        <Button variant="ghost" size="sm"
                                title="La pièce n'existera pas — le dire évite qu'on la redemande"
                                onClick={() => trancher.mutate({ id: d.id, action: 'waive' })}>
                          Sans objet
                        </Button>
                      </>
                    )}
                    <Button variant="ghost" size="sm" aria-label={`Supprimer ${d.label}`}
                            onClick={() => supprimer.mutate(d.id)}>
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      )}

      {onglet === 'dossiers' && (
        <div className="card">
          <div className="card-content space-y-4">
            <div>
              <h2 className="flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
                <Upload className="h-4 w-4 text-brand-600" />
                Reprendre un dossier
              </h2>
              <p className="text-sm text-gray-500 dark:text-gray-400">
                Importez la balance de sortie de l'ancien logiciel. On ne reprend
                pas l'historique des écritures, seulement les soldes : une écriture
                d'à-nouveaux qui pose le dossier là où il en était.
              </p>
            </div>

            <div className="flex flex-wrap items-end gap-2">
              <label className="block w-52">
                <span className="text-xs text-gray-500 dark:text-gray-400">
                  Date d'ouverture
                </span>
                <input className="input mt-1" type="date" value={ouverture}
                       onChange={(e) => setOuverture(e.target.value)} />
              </label>
              <Button variant="outline" loading={enCours}
                      onClick={() => fichierRef.current?.click()}>
                Choisir la balance (CSV ou Excel)
              </Button>
              <Button variant="outline" loading={enCours} onClick={exporter}>
                <FileArchive className="h-4 w-4 mr-1" /> Exporter tous les dossiers
              </Button>
            </div>

            {reprise?.preview && (
              <div className={`rounded-lg p-4 text-sm ${
                reprise.preview.balanced
                  ? 'bg-mist-50 dark:bg-ink-800'
                  : 'bg-red-50 text-red-800 dark:bg-red-900/20 dark:text-red-300'}`}>
                <p className="font-medium">
                  {reprise.preview.lines} ligne(s) — débit {reprise.preview.total_debit},
                  crédit {reprise.preview.total_credit}
                </p>
                {!reprise.preview.balanced ? (
                  <p className="mt-1">
                    Balance déséquilibrée de {reprise.preview.difference}. L'importer
                    donnerait un bilan faux dès le premier jour.
                  </p>
                ) : (
                  <>
                    {reprise.preview.unknown_accounts.length > 0 && (
                      <p className="mt-1 text-gray-600 dark:text-gray-300">
                        {reprise.preview.unknown_accounts.length} compte(s) absent(s)
                        du plan comptable seront créés :{' '}
                        {reprise.preview.unknown_accounts.slice(0, 8).join(', ')}
                        {reprise.preview.unknown_accounts.length > 8 && '…'}
                      </p>
                    )}
                    <div className="mt-3 flex gap-2">
                      <Button size="sm" loading={enCours}
                              onClick={() => choisirFichier(reprise.file, true)}>
                        Passer la reprise au {ouverture}
                      </Button>
                      <Button variant="outline" size="sm" onClick={() => setReprise(null)}>
                        Annuler
                      </Button>
                    </div>
                  </>
                )}
              </div>
            )}

            <input
              ref={fichierRef} type="file" className="hidden"
              accept=".csv,.xlsx,.xls"
              onChange={(e) => {
                const fichier = e.target.files?.[0]
                if (fichier) choisirFichier(fichier)
                e.target.value = ''
              }}
            />
          </div>
        </div>
      )}
    </div>
  )
}

export default FirmPage

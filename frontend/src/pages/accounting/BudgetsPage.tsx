import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { AlertTriangle, Plus, Target, Trash2 } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

/**
 * Budgets.
 *
 * La colonne qui compte est **Engagé** : les commandes envoyées et pas encore
 * facturées n'apparaissent dans aucun état financier, et c'est pourtant de
 * l'argent déjà dû. Une entreprise qui ne suit que le consommé découvre son
 * dépassement un mois après l'avoir commis.
 */

const ligneVierge = () => ({
  account_prefix: '', label: '', amount: '',
  alert_threshold_pct: 80, is_blocking: false,
})

const COULEUR_ETAT: Record<string, string> = {
  over: 'text-red-600',
  warning: 'text-amber-600',
  ok: 'text-green-700 dark:text-green-400',
}

const BudgetsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [edition, setEdition] = useState<any | 'nouveau' | null>(null)
  const [ouvert, setOuvert] = useState<number | null>(null)

  const annee = new Date().getFullYear()
  const budgetsQuery = useQuery<any[]>({
    queryKey: ['budgets', currentCompany?.id],
    queryFn: () => apiService.getBudgets(),
    enabled: Boolean(currentCompany),
  })
  const suiviQuery = useQuery({
    queryKey: ['budget-tracking', ouvert],
    queryFn: () => apiService.getBudgetTracking(ouvert as number),
    enabled: Boolean(ouvert),
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['budgets'] })
    queryClient.invalidateQueries({ queryKey: ['budget-tracking'] })
  }
  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const enregistrer = useMutation({
    mutationFn: (data: any) => apiService.saveBudget(
      data, edition && edition !== 'nouveau' ? edition.id : undefined),
    onSuccess: () => { toast.success('Budget enregistré.'); setEdition(null); rafraichir() },
    onError: echec,
  })
  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteBudget(id),
    onSuccess: () => { toast.success('Budget supprimé.'); setOuvert(null); rafraichir() },
    onError: echec,
  })

  if (!currentCompany) return null

  const budgets = budgetsQuery.data || []
  const suivi: any = suiviQuery.data || {}

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">Budgets</h2>
          <p className="text-sm text-gray-500 dark:text-gray-400 max-w-2xl">
            Consommé, engagé, disponible. L'engagé — les commandes envoyées et pas
            encore facturées — n'apparaît dans aucun état financier.
          </p>
        </div>
        <Button onClick={() => setEdition('nouveau')}>
          <Plus className="h-4 w-4 mr-1" /> Nouveau budget
        </Button>
      </div>

      {edition && (
        <EditeurBudget
          initial={edition === 'nouveau' ? null : edition}
          annee={annee}
          enCours={enregistrer.isPending}
          onCancel={() => setEdition(null)}
          onSave={(d) => enregistrer.mutate(d)}
        />
      )}

      {budgetsQuery.isLoading ? <LoadingSpinner /> : budgets.length === 0 && !edition ? (
        <div className="card">
          <div className="card-content text-center py-12">
            <Target className="h-10 w-10 mx-auto text-gray-400 mb-3" />
            <h3 className="font-medium text-gray-900 dark:text-white">Aucun budget</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
              Un budget se pose par poste de dépense — « les achats », « les
              déplacements » — et non par compte précis : un budget ligne à
              compte ne survit pas à la première création de sous-compte.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {budgets.map((b) => (
            <div key={b.id} className="card">
              <div className="card-content space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h3 className="font-semibold text-gray-900 dark:text-white">
                      {b.name}
                      <span className="ml-2 text-xs font-normal text-gray-500">
                        {b.fiscal_year}
                        {!b.is_active && ' · inactif'}
                      </span>
                    </h3>
                    <p className="text-sm text-gray-500 dark:text-gray-400">
                      Du {formatDate(b.start_date)} au {formatDate(b.end_date)} · {b.line_count} poste(s)
                    </p>
                  </div>
                  <div className="flex shrink-0 gap-2">
                    <Button variant="outline" size="sm"
                            onClick={() => setOuvert(ouvert === b.id ? null : b.id)}>
                      {ouvert === b.id ? 'Masquer' : 'Suivi'}
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => setEdition(b)}>
                      Modifier
                    </Button>
                    <Button variant="ghost" size="sm" aria-label={`Supprimer ${b.name}`}
                            onClick={() => supprimer.mutate(b.id)}>
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                </div>

                {ouvert === b.id && (
                  suiviQuery.isLoading ? <LoadingSpinner /> : (
                    <div className="space-y-3">
                      {(suivi.over_budget > 0 || suivi.warning > 0) && (
                        <p className="flex items-start gap-2 rounded-lg bg-amber-50 dark:bg-amber-900/20 p-3 text-sm text-amber-800 dark:text-amber-300">
                          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                          <span>
                            {suivi.over_budget > 0 && (
                              <strong>{suivi.over_budget} poste(s) dépassé(s). </strong>
                            )}
                            {suivi.warning > 0 && `${suivi.warning} poste(s) proche(s) du seuil.`}
                          </span>
                        </p>
                      )}

                      <div className="overflow-x-auto rounded-lg border border-mist-200 dark:border-ink-700">
                        <table className="w-full text-sm">
                          <thead className="bg-mist-50 dark:bg-ink-800 text-left text-xs uppercase text-gray-500">
                            <tr>
                              <th className="px-3 py-2">Poste</th>
                              <th className="px-3 py-2 text-right">Prévu</th>
                              <th className="px-3 py-2 text-right">Consommé</th>
                              <th className="px-3 py-2 text-right">Engagé</th>
                              <th className="px-3 py-2 text-right">Disponible</th>
                              <th className="px-3 py-2 text-right">Utilisé</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-mist-200 dark:divide-ink-700">
                            {(suivi.lines || []).map((l: any) => (
                              <tr key={l.id}>
                                <td className="px-3 py-2">
                                  <code className="text-xs">{l.account_prefix}</code> {l.label}
                                  {l.blocking && (
                                    <span className="ml-2 text-xs text-gray-400">bloquant</span>
                                  )}
                                </td>
                                <td className="px-3 py-2 text-right tabular-nums">{formatDT(l.planned)}</td>
                                <td className="px-3 py-2 text-right tabular-nums">{formatDT(l.consumed)}</td>
                                <td className="px-3 py-2 text-right tabular-nums text-gray-500">
                                  {parseFloat(l.committed) ? formatDT(l.committed) : '—'}
                                </td>
                                <td className={`px-3 py-2 text-right tabular-nums font-medium ${
                                  COULEUR_ETAT[l.status]}`}>
                                  {formatDT(l.available)}
                                </td>
                                <td className={`px-3 py-2 text-right tabular-nums ${
                                  COULEUR_ETAT[l.status]}`}>
                                  {l.usage_pct} %
                                </td>
                              </tr>
                            ))}
                          </tbody>
                          {suivi.totals && (
                            <tfoot className="border-t-2 border-mist-200 dark:border-ink-700 font-medium">
                              <tr>
                                <td className="px-3 py-2">Total</td>
                                <td className="px-3 py-2 text-right tabular-nums">{formatDT(suivi.totals.planned)}</td>
                                <td className="px-3 py-2 text-right tabular-nums">{formatDT(suivi.totals.consumed)}</td>
                                <td className="px-3 py-2 text-right tabular-nums">{formatDT(suivi.totals.committed)}</td>
                                <td className="px-3 py-2 text-right tabular-nums">{formatDT(suivi.totals.available)}</td>
                                <td className="px-3 py-2 text-right tabular-nums">{suivi.totals.usage_pct} %</td>
                              </tr>
                            </tfoot>
                          )}
                        </table>
                      </div>
                    </div>
                  )
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// --------------------------------------------------------------------------
const EditeurBudget: React.FC<{
  initial: any | null
  annee: number
  enCours: boolean
  onCancel: () => void
  onSave: (data: any) => void
}> = ({ initial, annee, enCours, onCancel, onSave }) => {
  const [nom, setNom] = useState(initial?.name || `Budget ${annee}`)
  const [exercice, setExercice] = useState(initial?.fiscal_year || String(annee))
  const [debut, setDebut] = useState(initial?.start_date || `${annee}-01-01`)
  const [fin, setFin] = useState(initial?.end_date || `${annee}-12-31`)
  const [lignes, setLignes] = useState<any[]>(
    initial?.lines?.length ? initial.lines : [ligneVierge()])

  const maj = (i: number, patch: any) =>
    setLignes((l) => l.map((x, j) => (j === i ? { ...x, ...patch } : x)))

  return (
    <div className="card">
      <div className="card-content space-y-4">
        <h3 className="font-semibold text-gray-900 dark:text-white">
          {initial ? 'Modifier le budget' : 'Nouveau budget'}
        </h3>

        <div className="grid gap-3 sm:grid-cols-4">
          <label className="block sm:col-span-2">
            <span className="text-sm text-gray-600 dark:text-gray-300">Libellé</span>
            <input className="input mt-1" value={nom} onChange={(e) => setNom(e.target.value)} />
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Exercice</span>
            <input className="input mt-1" value={exercice}
                   onChange={(e) => setExercice(e.target.value)} />
          </label>
          <div className="grid grid-cols-2 gap-2">
            <label className="block">
              <span className="text-sm text-gray-600 dark:text-gray-300">Du</span>
              <input className="input mt-1" type="date" value={debut}
                     onChange={(e) => setDebut(e.target.value)} />
            </label>
            <label className="block">
              <span className="text-sm text-gray-600 dark:text-gray-300">Au</span>
              <input className="input mt-1" type="date" value={fin}
                     onChange={(e) => setFin(e.target.value)} />
            </label>
          </div>
        </div>

        <div className="space-y-2">
          <span className="text-sm font-medium text-gray-700 dark:text-gray-200">Postes</span>
          {lignes.map((l, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2 rounded-lg border border-mist-200 dark:border-ink-700 p-3">
              <label className="block w-28">
                <span className="text-xs text-gray-500 dark:text-gray-400">Compte</span>
                <input className="input mt-1" placeholder="60" value={l.account_prefix}
                       onChange={(e) => maj(i, { account_prefix: e.target.value })} />
              </label>
              <label className="block flex-1 min-w-[160px]">
                <span className="text-xs text-gray-500 dark:text-gray-400">Libellé</span>
                <input className="input mt-1" placeholder="Achats" value={l.label}
                       onChange={(e) => maj(i, { label: e.target.value })} />
              </label>
              <label className="block w-32">
                <span className="text-xs text-gray-500 dark:text-gray-400">Enveloppe</span>
                <input className="input mt-1" type="number" step="0.001" value={l.amount}
                       onChange={(e) => maj(i, { amount: e.target.value })} />
              </label>
              <label className="block w-24">
                <span className="text-xs text-gray-500 dark:text-gray-400">Alerte %</span>
                <input className="input mt-1" type="number" value={l.alert_threshold_pct}
                       onChange={(e) => maj(i, { alert_threshold_pct: Number(e.target.value) })} />
              </label>
              <label className="mb-2 inline-flex items-center gap-2 text-xs text-gray-700 dark:text-gray-200">
                <input type="checkbox" className="h-4 w-4 rounded border-gray-300"
                       checked={l.is_blocking}
                       onChange={(e) => maj(i, { is_blocking: e.target.checked })} />
                Bloquant
              </label>
              {lignes.length > 1 && (
                <Button variant="ghost" size="sm" aria-label={`Retirer le poste ${i + 1}`}
                        onClick={() => setLignes((x) => x.filter((_, j) => j !== i))}>
                  <Trash2 className="h-4 w-4" />
                </Button>
              )}
            </div>
          ))}
          <Button variant="outline" size="sm" onClick={() => setLignes((l) => [...l, ligneVierge()])}>
            <Plus className="h-4 w-4 mr-1" /> Ajouter un poste
          </Button>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Le poste est un <strong>préfixe de compte</strong> : « 60 » couvre tous les
            achats, « 625 » les déplacements. Cocher « bloquant » refuse un engagement
            qui dépasserait — à réserver aux postes où c'est vraiment souhaité, un mur
            qu'on ne peut pas lever produit des contournements.
          </p>
        </div>

        <div className="flex gap-2">
          <Button loading={enCours} disabled={!nom.trim()}
                  onClick={() => onSave({
                    name: nom.trim(), fiscal_year: exercice,
                    start_date: debut, end_date: fin,
                    lines: lignes.filter((l) => l.account_prefix && l.label).map((l) => ({
                      account_prefix: String(l.account_prefix).trim(),
                      label: l.label, amount: l.amount || '0',
                      alert_threshold_pct: l.alert_threshold_pct || 80,
                      is_blocking: Boolean(l.is_blocking),
                    })),
                  })}>
            Enregistrer
          </Button>
          <Button variant="outline" onClick={onCancel}>Annuler</Button>
        </div>
      </div>
    </div>
  )
}

export default BudgetsPage

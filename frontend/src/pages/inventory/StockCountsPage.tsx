import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { CheckCircle2, ClipboardList, Eye, EyeOff, Plus, Trash2 } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDate } from '../../utils/date'

/**
 * Inventaires physiques.
 *
 * Le comptage se fait à l'aveugle par défaut : la quantité théorique reste
 * masquée tant que l'inventaire est en cours. La voir, c'est la recopier — et
 * un inventaire recopié ne mesure rien.
 */

interface Ligne {
  id: number
  article: number
  article_name: string
  expected_quantity: string | null
  counted_quantity: string | null
  variance: string | null
  note: string
}

interface Inventaire {
  id: number
  reference: string
  warehouse: number | null
  warehouse_name: string
  date: string
  status: string
  status_display: string
  blind: boolean
  line_count: number
  counted_count: number
  variance_count: number | null
}

const StockCountsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [ouvert, setOuvert] = useState<number | null>(null)
  const [creation, setCreation] = useState(false)
  const [form, setForm] = useState({ warehouse: '', date: new Date().toISOString().slice(0, 10), blind: true })

  const actif = Boolean(currentCompany)

  const listeQuery = useQuery<Inventaire[]>({
    queryKey: ['stock-counts', currentCompany?.id],
    queryFn: () => apiService.getStockCounts(),
    enabled: actif,
  })
  const depotsQuery = useQuery({
    queryKey: ['warehouses', currentCompany?.id],
    queryFn: () => apiService.get('/inventory/warehouses/'),
    enabled: actif,
  })
  const lignesQuery = useQuery<Ligne[]>({
    queryKey: ['stock-count-lines', ouvert],
    queryFn: () => apiService.getStockCountLines(ouvert as number),
    enabled: Boolean(ouvert),
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['stock-counts'] })
    queryClient.invalidateQueries({ queryKey: ['stock-count-lines'] })
  }
  const echec = (e: any) =>
    toast.error(e?.response?.data?.error || 'Opération refusée.')

  const creer = useMutation({
    mutationFn: async () => {
      const cree = await apiService.createStockCount({
        warehouse: form.warehouse ? Number(form.warehouse) : null,
        date: form.date, blind: form.blind,
      })
      return apiService.openStockCount(cree.id)
    },
    onSuccess: (data: any) => {
      toast.success('Inventaire ouvert : les quantités théoriques sont figées.')
      setCreation(false)
      setOuvert(data.id)
      rafraichir()
    },
    onError: echec,
  })

  const compter = useMutation({
    mutationFn: ({ line, quantity }: { line: number; quantity: string }) =>
      apiService.countStockLine(ouvert as number, line, quantity),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['stock-count-lines'] }),
    onError: echec,
  })

  const valider = useMutation({
    mutationFn: (id: number) => apiService.validateStockCount(id),
    onSuccess: (data: any) => {
      toast.success(`${data.adjustments} ajustement(s) passé(s) en stock.`)
      rafraichir()
    },
    onError: echec,
  })

  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteStockCount(id),
    onSuccess: () => { toast.success('Inventaire supprimé.'); setOuvert(null); rafraichir() },
    onError: echec,
  })

  const depots = (depotsQuery.data as any)?.results ?? depotsQuery.data ?? []
  const inventaires = listeQuery.data || []
  const courant = inventaires.find((i) => i.id === ouvert)

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour gérer ses inventaires.
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Inventaires</h1>
          <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
            Confronter le stock théorique à ce qu'il y a en rayon. Rien n'est
            écrit tant que l'inventaire n'est pas validé.
          </p>
        </div>
        <Button onClick={() => setCreation((v) => !v)}>
          <Plus className="h-4 w-4 mr-1" /> Nouvel inventaire
        </Button>
      </div>

      {creation && (
        <div className="card">
          <div className="card-content space-y-3">
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Dépôt</span>
                <select className="input mt-1" value={form.warehouse}
                        onChange={(e) => setForm({ ...form, warehouse: e.target.value })}>
                  <option value="">Tous les dépôts</option>
                  {depots.map((d: any) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select>
              </label>
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Date</span>
                <input className="input mt-1" type="date" value={form.date}
                       onChange={(e) => setForm({ ...form, date: e.target.value })} />
              </label>
              <label className="mt-6 inline-flex items-start gap-2 text-sm text-gray-700 dark:text-gray-200">
                <input type="checkbox" className="mt-0.5 h-4 w-4 rounded border-gray-300"
                       checked={form.blind}
                       onChange={(e) => setForm({ ...form, blind: e.target.checked })} />
                <span>
                  Comptage à l'aveugle
                  <span className="block text-xs text-gray-500 dark:text-gray-400">
                    La quantité théorique reste masquée. La voir, c'est la recopier.
                  </span>
                </span>
              </label>
            </div>
            <div className="flex gap-2">
              <Button loading={creer.isPending} onClick={() => creer.mutate()}>
                Ouvrir le comptage
              </Button>
              <Button variant="outline" onClick={() => setCreation(false)}>Annuler</Button>
            </div>
          </div>
        </div>
      )}

      {listeQuery.isLoading ? <LoadingSpinner /> : inventaires.length === 0 ? (
        <div className="card">
          <div className="card-content text-center py-12">
            <ClipboardList className="h-10 w-10 mx-auto text-gray-400 mb-3" />
            <h3 className="font-medium text-gray-900 dark:text-white">Aucun inventaire</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
              Le stock théorique dérive toujours — casse non saisie, prélèvement
              non déclaré. L'inventaire est le seul moment où l'on remet les deux
              chiffres face à face.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {inventaires.map((inv) => (
            <div key={inv.id} className="card">
              <div className="card-content space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h3 className="font-semibold text-gray-900 dark:text-white">
                      {inv.reference}
                      <span className="ml-2 text-xs font-normal text-gray-500">
                        {inv.status_display}
                      </span>
                      {inv.blind && inv.status === 'counting' && (
                        <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-gray-100 dark:bg-ink-800 px-2 py-0.5 text-xs">
                          <EyeOff className="h-3 w-3" /> à l'aveugle
                        </span>
                      )}
                    </h3>
                    <p className="text-sm text-gray-500 dark:text-gray-400">
                      {inv.warehouse_name} · {formatDate(inv.date)}
                      {` · ${inv.counted_count}/${inv.line_count} article(s) comptés`}
                      {inv.variance_count != null && ` · ${inv.variance_count} écart(s)`}
                    </p>
                  </div>
                  <div className="flex shrink-0 gap-2">
                    <Button variant="outline" size="sm"
                            onClick={() => setOuvert(ouvert === inv.id ? null : inv.id)}>
                      {ouvert === inv.id ? 'Masquer' : 'Compter'}
                    </Button>
                    {inv.status === 'counting' && (
                      <Button size="sm" loading={valider.isPending}
                              disabled={inv.counted_count === 0}
                              onClick={() => {
                                if (window.confirm(
                                  'Valider ?\n\nLes écarts des lignes comptées passeront en '
                                  + "stock. Les lignes non comptées restent intactes.")) {
                                  valider.mutate(inv.id)
                                }
                              }}>
                        <CheckCircle2 className="h-4 w-4 mr-1" /> Valider
                      </Button>
                    )}
                    {inv.status !== 'validated' && (
                      <Button variant="ghost" size="sm"
                              aria-label={`Supprimer ${inv.reference}`}
                              onClick={() => supprimer.mutate(inv.id)}>
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </div>

                {ouvert === inv.id && (
                  lignesQuery.isLoading ? <LoadingSpinner /> : (
                    <div className="overflow-x-auto rounded-lg border border-mist-200 dark:border-ink-700">
                      <table className="w-full text-sm">
                        <thead className="bg-mist-50 dark:bg-ink-800 text-left text-xs uppercase text-gray-500">
                          <tr>
                            <th className="px-3 py-2">Article</th>
                            <th className="px-3 py-2 text-right">Théorique</th>
                            <th className="px-3 py-2 text-right">Compté</th>
                            <th className="px-3 py-2 text-right">Écart</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-mist-200 dark:divide-ink-700">
                          {(lignesQuery.data || []).map((ligne) => (
                            <tr key={ligne.id}>
                              <td className="px-3 py-2">{ligne.article_name}</td>
                              <td className="px-3 py-2 text-right tabular-nums text-gray-500">
                                {ligne.expected_quantity ?? (
                                  <span className="inline-flex items-center gap-1 text-xs">
                                    <Eye className="h-3 w-3" /> masqué
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-2 text-right">
                                {courant?.status === 'counting' ? (
                                  <input
                                    className="input h-8 w-24 py-0 text-right"
                                    type="number" step="0.001"
                                    defaultValue={ligne.counted_quantity ?? ''}
                                    onBlur={(e) => {
                                      const v = e.target.value
                                      if (v !== '' && v !== ligne.counted_quantity) {
                                        compter.mutate({ line: ligne.id, quantity: v })
                                      }
                                    }}
                                  />
                                ) : (
                                  <span className="tabular-nums">{ligne.counted_quantity ?? '—'}</span>
                                )}
                              </td>
                              <td className={`px-3 py-2 text-right tabular-nums font-medium ${
                                ligne.variance && parseFloat(ligne.variance) !== 0
                                  ? parseFloat(ligne.variance) > 0 ? 'text-green-600' : 'text-red-600'
                                  : 'text-gray-400'}`}>
                                {ligne.variance ?? '—'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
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

export default StockCountsPage

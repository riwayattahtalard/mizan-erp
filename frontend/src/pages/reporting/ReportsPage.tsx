import React, { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { BarChart3, Download, Play, Plus, Trash2 } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

/**
 * Rapports paramétrables.
 *
 * L'écran ne propose que ce que le serveur déclare : jeux de données et
 * colonnes viennent du registre, et un utilisateur ne voit que les sections
 * auxquelles il a droit. Ce n'est pas de la courtoisie d'interface — c'est ce
 * qui empêche un constructeur de rapports de devenir une porte de sortie.
 */

interface Colonne {
  key: string
  label: string
  kind: string
  choices: string[]
  aggregatable: boolean
}

interface Dataset {
  key: string
  label: string
  module: string
  date_field: string
  default_columns: string[]
  columns: Colonne[]
}

const OPS_PAR_NATURE: Record<string, { value: string; label: string }[]> = {
  text: [
    { value: 'contains', label: 'contient' }, { value: 'eq', label: 'est' },
    { value: 'ne', label: "n'est pas" }, { value: 'empty', label: 'est vide' },
    { value: 'not_empty', label: "n'est pas vide" },
  ],
  choice: [
    { value: 'eq', label: 'est' }, { value: 'ne', label: "n'est pas" },
    { value: 'in', label: 'fait partie de' },
  ],
  number: [
    { value: 'eq', label: 'égal à' }, { value: 'gt', label: 'supérieur à' },
    { value: 'gte', label: 'au moins' }, { value: 'lt', label: 'inférieur à' },
    { value: 'lte', label: 'au plus' },
  ],
  date: [
    { value: 'gte', label: 'à partir du' }, { value: 'lte', label: "jusqu'au" },
    { value: 'eq', label: 'le' },
  ],
  boolean: [{ value: 'eq', label: 'est' }],
}
const SANS_VALEUR = new Set(['empty', 'not_empty'])

const ReportsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [edition, setEdition] = useState<any | 'nouveau' | null>(null)
  const [resultat, setResultat] = useState<any>(null)
  const [enCours, setEnCours] = useState(false)
  const [actif, setActif] = useState<number | null>(null)

  const datasetsQuery = useQuery<Dataset[]>({
    queryKey: ['report-datasets', currentCompany?.id],
    queryFn: () => apiService.getReportDatasets(),
    enabled: Boolean(currentCompany),
  })
  const rapportsQuery = useQuery<any[]>({
    queryKey: ['reports', currentCompany?.id],
    queryFn: () => apiService.getReports(),
    enabled: Boolean(currentCompany),
  })

  const datasets = datasetsQuery.data || []
  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const enregistrer = useMutation({
    mutationFn: (data: any) =>
      apiService.saveReport(data, edition && edition !== 'nouveau' ? edition.id : undefined),
    onSuccess: () => {
      toast.success('Rapport enregistré.')
      setEdition(null)
      queryClient.invalidateQueries({ queryKey: ['reports'] })
    },
    onError: echec,
  })
  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteReport(id),
    onSuccess: () => {
      toast.success('Rapport supprimé.')
      setResultat(null)
      queryClient.invalidateQueries({ queryKey: ['reports'] })
    },
    onError: echec,
  })

  const executer = async (id: number) => {
    setEnCours(true); setActif(id)
    try {
      setResultat(await apiService.runReport(id))
    } catch (e) {
      echec(e); setResultat(null)
    } finally { setEnCours(false) }
  }

  const exporter = async (id: number) => {
    setEnCours(true)
    try { await apiService.downloadReport(id) } catch (e) { echec(e) }
    finally { setEnCours(false) }
  }

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société.
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Rapports</h1>
          <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
            Construisez la question qui vous manque, enregistrez-la, exportez-la.
          </p>
        </div>
        <Button onClick={() => setEdition('nouveau')}>
          <Plus className="h-4 w-4 mr-1" /> Nouveau rapport
        </Button>
      </div>

      {edition && (
        <Editeur
          datasets={datasets}
          initial={edition === 'nouveau' ? null : edition}
          enCours={enregistrer.isPending}
          onCancel={() => setEdition(null)}
          onSave={(d) => enregistrer.mutate(d)}
        />
      )}

      {rapportsQuery.isLoading ? <LoadingSpinner /> : (rapportsQuery.data || []).length === 0 && !edition ? (
        <div className="card">
          <div className="card-content text-center py-12">
            <BarChart3 className="h-10 w-10 mx-auto text-gray-400 mb-3" />
            <h3 className="font-medium text-gray-900 dark:text-white">Aucun rapport</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
              Les rapports figés répondent aux questions prévues. Celui-ci répond à
              la vôtre : vos ventes par commercial et par mois, sur les clients
              d'une ville seulement.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {(rapportsQuery.data || []).map((r) => (
            <div key={r.id} className="card">
              <div className="card-content flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="font-semibold text-gray-900 dark:text-white">
                    {r.name}
                    {r.is_shared && (
                      <span className="ml-2 text-xs font-normal text-gray-500">partagé</span>
                    )}
                  </h3>
                  <p className="text-sm text-gray-500 dark:text-gray-400">
                    {r.dataset_label}
                    {r.group_by && ` · groupé par ${r.group_by}`}
                    {r.filters?.length > 0 && ` · ${r.filters.length} filtre(s)`}
                    {r.description && ` — ${r.description}`}
                  </p>
                </div>
                <div className="flex shrink-0 gap-2">
                  <Button size="sm" loading={enCours && actif === r.id}
                          onClick={() => executer(r.id)}>
                    <Play className="h-4 w-4 mr-1" /> Exécuter
                  </Button>
                  <Button variant="outline" size="sm" onClick={() => exporter(r.id)}>
                    <Download className="h-4 w-4" />
                  </Button>
                  <Button variant="outline" size="sm" onClick={() => setEdition(r)}>
                    Modifier
                  </Button>
                  <Button variant="ghost" size="sm" aria-label={`Supprimer ${r.name}`}
                          onClick={() => supprimer.mutate(r.id)}>
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {resultat && (
        <div className="card">
          <div className="card-content p-0">
            {resultat.truncated && (
              <p className="border-b border-mist-200 dark:border-ink-700 bg-amber-50 dark:bg-amber-900/20 px-4 py-2 text-sm text-amber-800 dark:text-amber-300">
                {resultat.row_count} lignes affichées sur {resultat.total_rows}.
                Les totaux portent sur l'ensemble — exportez pour tout voir.
              </p>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-mist-50 dark:bg-ink-800 text-left text-xs uppercase text-gray-500">
                  <tr>
                    {resultat.columns.map((c: any) => (
                      <th key={c.key}
                          className={`px-3 py-2 ${c.aggregatable ? 'text-right' : ''}`}>
                        {c.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-mist-200 dark:divide-ink-700">
                  {resultat.rows.map((ligne: any, i: number) => (
                    <tr key={i}>
                      {resultat.columns.map((c: any) => (
                        <td key={c.key}
                            className={`px-3 py-2 ${c.aggregatable ? 'text-right tabular-nums' : ''}`}>
                          {ligne[c.key] === null || ligne[c.key] === undefined
                            ? '—'
                            : typeof ligne[c.key] === 'boolean'
                              ? (ligne[c.key] ? 'oui' : 'non')
                              : String(ligne[c.key])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
                {Object.keys(resultat.totals || {}).length > 0 && (
                  <tfoot className="border-t-2 border-mist-200 dark:border-ink-700 font-medium">
                    <tr>
                      {resultat.columns.map((c: any, i: number) => (
                        <td key={c.key}
                            className={`px-3 py-2 ${c.aggregatable ? 'text-right tabular-nums' : ''}`}>
                          {i === 0 ? 'Total' : (resultat.totals[c.key] ?? '')}
                        </td>
                      ))}
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
            {resultat.rows.length === 0 && (
              <p className="p-5 text-sm text-gray-500">Aucune ligne ne correspond.</p>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

// --------------------------------------------------------------------------
const Editeur: React.FC<{
  datasets: Dataset[]
  initial: any | null
  enCours: boolean
  onCancel: () => void
  onSave: (data: any) => void
}> = ({ datasets, initial, enCours, onCancel, onSave }) => {
  const [nom, setNom] = useState(initial?.name || '')
  const [datasetKey, setDatasetKey] = useState(initial?.dataset || datasets[0]?.key || '')
  const [colonnes, setColonnes] = useState<string[]>(initial?.columns || [])
  const [filtres, setFiltres] = useState<any[]>(initial?.filters || [])
  const [groupe, setGroupe] = useState(initial?.group_by || '')
  const [agregats, setAgregats] = useState<any[]>(initial?.aggregates || [])
  const [partage, setPartage] = useState(initial?.is_shared ?? false)

  const dataset = useMemo(
    () => datasets.find((d) => d.key === datasetKey), [datasets, datasetKey])
  const dispo = dataset?.columns || []
  const agregeables = dispo.filter((c) => c.aggregatable)

  const changerDataset = (cle: string) => {
    // Les colonnes appartiennent au jeu de données : les garder produirait un
    // rapport que le serveur refuse, sans que l'utilisateur comprenne pourquoi.
    setDatasetKey(cle)
    setColonnes([])
    setFiltres([])
    setGroupe('')
    setAgregats([])
  }

  const basculer = (cle: string) =>
    setColonnes((l) => (l.includes(cle) ? l.filter((c) => c !== cle) : [...l, cle]))

  const majFiltre = (i: number, patch: any) =>
    setFiltres((l) => l.map((f, j) => (j === i ? { ...f, ...patch } : f)))

  return (
    <div className="card">
      <div className="card-content space-y-5">
        <h3 className="font-semibold text-gray-900 dark:text-white">
          {initial ? 'Modifier le rapport' : 'Nouveau rapport'}
        </h3>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Libellé</span>
            <input className="input mt-1" placeholder="Ventes par client"
                   value={nom} onChange={(e) => setNom(e.target.value)} />
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Données</span>
            <select className="input mt-1" value={datasetKey}
                    onChange={(e) => changerDataset(e.target.value)}>
              {datasets.map((d) => <option key={d.key} value={d.key}>{d.label}</option>)}
            </select>
          </label>
        </div>

        <section>
          <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
            Colonnes
          </h4>
          <div className="flex flex-wrap gap-2">
            {dispo.map((c) => {
              const choisi = colonnes.includes(c.key)
              return (
                <button key={c.key} type="button" onClick={() => basculer(c.key)}
                        className={`rounded-full border px-3 py-1 text-sm ${
                          choisi
                            ? 'border-brand-600 bg-brand-50 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300'
                            : 'border-gray-300 dark:border-ink-600 text-gray-600 dark:text-gray-300'}`}>
                  {c.label}
                </button>
              )
            })}
          </div>
          {colonnes.length === 0 && (
            <p className="mt-2 text-xs text-gray-500">
              Aucune sélection : les colonnes par défaut du jeu de données seront utilisées.
            </p>
          )}
        </section>

        <section className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
            Filtres — tous appliqués
          </h4>
          {filtres.map((f, i) => {
            const colonne = dispo.find((c) => c.key === f.field)
            const ops = OPS_PAR_NATURE[colonne?.kind || 'text'] || OPS_PAR_NATURE.text
            return (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <select className="input flex-1 min-w-[150px]" value={f.field || ''}
                        onChange={(e) => majFiltre(i, { field: e.target.value, op: 'eq', value: '' })}>
                  <option value="">Colonne…</option>
                  {dispo.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
                </select>
                <select className="input flex-1 min-w-[130px]" value={f.op || 'eq'}
                        onChange={(e) => majFiltre(i, { op: e.target.value })}>
                  {ops.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
                {!SANS_VALEUR.has(f.op) && (
                  colonne?.choices?.length ? (
                    <select className="input flex-1 min-w-[130px]" value={f.value || ''}
                            onChange={(e) => majFiltre(i, { value: e.target.value })}>
                      <option value="">Valeur…</option>
                      {colonne.choices.map((v) => <option key={v} value={v}>{v}</option>)}
                    </select>
                  ) : (
                    <input className="input flex-1 min-w-[130px]"
                           type={colonne?.kind === 'date' ? 'date'
                             : colonne?.kind === 'number' ? 'number' : 'text'}
                           value={f.value || ''}
                           onChange={(e) => majFiltre(i, { value: e.target.value })} />
                  )
                )}
                <Button variant="ghost" size="sm" aria-label={`Retirer le filtre ${i + 1}`}
                        onClick={() => setFiltres((l) => l.filter((_, j) => j !== i))}>
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            )
          })}
          <Button variant="outline" size="sm"
                  onClick={() => setFiltres((l) => [...l, { field: '', op: 'eq', value: '' }])}>
            <Plus className="h-4 w-4 mr-1" /> Ajouter un filtre
          </Button>
        </section>

        <section className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Regrouper par</span>
            <select className="input mt-1" value={groupe}
                    onChange={(e) => setGroupe(e.target.value)}>
              <option value="">Pas de regroupement (détail)</option>
              {dispo.filter((c) => !c.aggregatable).map((c) => (
                <option key={c.key} value={c.key}>{c.label}</option>
              ))}
            </select>
          </label>
          {groupe && (
            <label className="block">
              <span className="text-sm text-gray-600 dark:text-gray-300">Somme de</span>
              <select className="input mt-1"
                      value={agregats[0]?.field || ''}
                      onChange={(e) => setAgregats(
                        e.target.value ? [{ field: e.target.value, function: 'sum' }] : [])}>
                <option value="">Compter seulement</option>
                {agregeables.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
              </select>
              <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">
                Seules les colonnes qui se somment sans perdre leur sens sont proposées.
              </span>
            </label>
          )}
        </section>

        <label className="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
          <input type="checkbox" className="h-4 w-4 rounded border-gray-300"
                 checked={partage} onChange={(e) => setPartage(e.target.checked)} />
          Partagé avec les collègues qui ont accès à ces données
        </label>

        <div className="flex gap-2">
          <Button loading={enCours} disabled={!nom.trim() || !datasetKey}
                  onClick={() => onSave({
                    name: nom.trim(), dataset: datasetKey, columns: colonnes,
                    filters: filtres.filter((f) => f.field),
                    group_by: groupe, aggregates: agregats, is_shared: partage,
                  })}>
            Enregistrer
          </Button>
          <Button variant="outline" onClick={onCancel}>Annuler</Button>
        </div>
      </div>
    </div>
  )
}

export default ReportsPage

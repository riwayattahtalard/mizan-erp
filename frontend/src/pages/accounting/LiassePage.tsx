import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { AlertTriangle, Download, FileArchive, Plus, Trash2 } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'

/**
 * Liasse fiscale : les six fichiers XML à déposer sur TEJ.
 *
 * L'écran montre d'abord les anomalies, ensuite les fichiers. Un dossier qui se
 * télécharge sans avertissement laisse croire qu'il est bon ; les anomalies
 * listées ici sont celles qu'un contrôle relèverait après le dépôt.
 *
 * Le passage du résultat comptable au résultat fiscal n'est pas calculé : la
 * déductibilité d'une charge relève d'une appréciation, pas d'un numéro de
 * compte. L'écran propose les comptes usuellement réintégrés, le professionnel
 * tranche.
 */

const LiassePage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [form, setForm] = useState({ kind: 'reintegration', label: '', amount: '', note: '' })
  const [enCours, setEnCours] = useState(false)

  const actif = Boolean(currentCompany)

  const liasseQuery = useQuery({
    queryKey: ['liasse', currentCompany?.id],
    queryFn: () => apiService.getLiassePreview(),
    enabled: actif,
  })
  const fiscalQuery = useQuery({
    queryKey: ['tax-result', currentCompany?.id],
    queryFn: () => apiService.getTaxResult(),
    enabled: actif,
  })
  const fluxQuery = useQuery({
    queryKey: ['cash-flow-statement', currentCompany?.id],
    queryFn: () => apiService.getCashFlowStatement(),
    enabled: actif,
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['liasse'] })
    queryClient.invalidateQueries({ queryKey: ['tax-result'] })
  }
  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const fiscal: any = fiscalQuery.data || {}
  const flux: any = fluxQuery.data || {}
  const liasse: any = liasseQuery.data || {}

  const ajouter = useMutation({
    mutationFn: () => apiService.saveTaxAdjustment({
      fiscal_year: fiscal.fiscal_year,
      kind: form.kind, label: form.label.trim(),
      amount: form.amount, note: form.note,
    }),
    onSuccess: () => {
      toast.success('Retraitement enregistré.')
      setForm({ kind: 'reintegration', label: '', amount: '', note: '' })
      rafraichir()
    },
    onError: echec,
  })

  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteTaxAdjustment(id),
    onSuccess: rafraichir,
    onError: echec,
  })

  const telecharger = async (quoi: 'liasse' | 'fec' | 'dossier') => {
    setEnCours(true)
    try {
      if (quoi === 'liasse') await apiService.downloadLiasse()
      else if (quoi === 'fec') await apiService.downloadFec()
      else await apiService.downloadBatchExport({ fec: 1 })
    } catch (e) {
      echec(e)
    } finally {
      setEnCours(false)
    }
  }

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société.
      </div>
    )
  }
  if (liasseQuery.isLoading) return <LoadingSpinner />

  const anomalies: string[] = liasse.warnings || []
  const propositions: any[] = fiscal.suggested_reintegrations || []
  const retraitements = [
    ...(fiscal.reintegrations || []).map((r: any) => ({ ...r, kind: 'reintegration' })),
    ...(fiscal.deductions || []).map((r: any) => ({ ...r, kind: 'deduction' })),
  ]

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
            Liasse fiscale — exercice {fiscal.fiscal_year || liasse.fiscal_year}
          </h2>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Les six fichiers XML à déposer sur TEJ, au plus tard trois mois après
            la clôture.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" loading={enCours} onClick={() => telecharger('fec')}>
            <Download className="h-4 w-4 mr-1" /> FEC
          </Button>
          <Button variant="outline" loading={enCours} onClick={() => telecharger('dossier')}>
            <FileArchive className="h-4 w-4 mr-1" /> Dossier complet
          </Button>
          <Button loading={enCours} onClick={() => telecharger('liasse')}>
            <Download className="h-4 w-4 mr-1" /> Liasse XML
          </Button>
        </div>
      </div>

      {liasse.schema_validated === false && (
        <div className="flex items-start gap-2 rounded-lg bg-amber-50 p-4 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            <strong>Structure XML non confrontée au schéma officiel.</strong> Les
            fichiers se produisent et se lisent, mais les noms de balises restent
            à valider contre le XSD de la DGI avant un premier dépôt réel.
          </span>
        </div>
      )}

      {anomalies.length > 0 && (
        <div className="card">
          <div className="card-content">
            <h3 className="mb-2 flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              À vérifier avant le dépôt
            </h3>
            <ul className="space-y-2 text-sm text-gray-600 dark:text-gray-300">
              {anomalies.map((a, i) => (
                <li key={i} className="flex gap-2">
                  <span className="text-amber-600">•</span>{a}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card">
          <div className="card-content">
            <h3 className="mb-3 font-semibold text-gray-900 dark:text-white">
              Du résultat comptable au résultat fiscal
            </h3>
            <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
              {[
                ['Résultat comptable', fiscal.accounting_result],
                ['+ Réintégrations', fiscal.total_reintegrations],
                ['− Déductions', fiscal.total_deductions],
                ['Résultat fiscal', fiscal.tax_result],
                [`Impôt (${fiscal.tax_rate} %)`, fiscal.tax_due],
              ].map(([libelle, valeur]: any, i) => (
                <li key={i} className={`flex justify-between py-2 ${
                  i >= 3 ? 'font-semibold text-gray-900 dark:text-white' : ''}`}>
                  <span>{libelle}</span>
                  <span className="tabular-nums">{formatDT(valeur || 0)}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="card">
          <div className="card-content">
            <h3 className="mb-3 font-semibold text-gray-900 dark:text-white">
              Flux de trésorerie
            </h3>
            <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
              {(flux.sections || []).map((s: any) => (
                <li key={s.key} className="flex justify-between py-2">
                  <span>{s.label}</span>
                  <span className="tabular-nums">{formatDT(s.subtotal)}</span>
                </li>
              ))}
              <li className="flex justify-between py-2 font-semibold text-gray-900 dark:text-white">
                <span>Trésorerie de clôture</span>
                <span className="tabular-nums">{formatDT(flux.closing_cash || 0)}</span>
              </li>
            </ul>
            {flux.closing_cash !== flux.ledger_closing_cash && (
              <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">
                L'état ne boucle pas sur le solde des comptes : une écriture est
                mal construite.
              </p>
            )}
          </div>
        </div>
      </div>

      {propositions.length > 0 && (
        <div className="card">
          <div className="card-content">
            <h3 className="mb-1 font-semibold text-gray-900 dark:text-white">
              Comptes usuellement réintégrés
            </h3>
            <p className="mb-3 text-sm text-gray-500 dark:text-gray-400">
              Proposés, jamais appliqués : la déductibilité d'une charge relève de
              votre appréciation, pas d'un numéro de compte.
            </p>
            <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
              {propositions.map((p) => (
                <li key={p.account_code} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span>
                    <code className="text-xs">{p.account_code}</code> — {p.label}
                  </span>
                  <span className="flex items-center gap-3">
                    <span className="tabular-nums">{formatDT(p.amount)}</span>
                    <Button
                      variant="outline" size="sm"
                      onClick={() => setForm({
                        kind: 'reintegration', label: p.label,
                        amount: p.amount, note: `Compte ${p.account_code}`,
                      })}
                    >
                      Reprendre
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-content space-y-3">
          <h3 className="font-semibold text-gray-900 dark:text-white">
            Retraitements saisis
          </h3>

          <div className="flex flex-wrap items-end gap-2">
            <label className="block w-44">
              <span className="text-xs text-gray-500 dark:text-gray-400">Nature</span>
              <select className="input mt-1" value={form.kind}
                      onChange={(e) => setForm({ ...form, kind: e.target.value })}>
                <option value="reintegration">Réintégration</option>
                <option value="deduction">Déduction</option>
              </select>
            </label>
            <label className="block flex-1 min-w-[180px]">
              <span className="text-xs text-gray-500 dark:text-gray-400">Libellé</span>
              <input className="input mt-1" value={form.label}
                     onChange={(e) => setForm({ ...form, label: e.target.value })} />
            </label>
            <label className="block w-36">
              <span className="text-xs text-gray-500 dark:text-gray-400">Montant</span>
              <input className="input mt-1" type="number" step="0.001" value={form.amount}
                     onChange={(e) => setForm({ ...form, amount: e.target.value })} />
            </label>
            <Button loading={ajouter.isPending}
                    disabled={!form.label.trim() || !form.amount}
                    onClick={() => ajouter.mutate()}>
              <Plus className="h-4 w-4 mr-1" /> Ajouter
            </Button>
          </div>

          {retraitements.length === 0 ? (
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Aucun retraitement saisi — le résultat fiscal est donc identique au
              résultat comptable, ce qui est rarement exact.
            </p>
          ) : (
            <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
              {retraitements.map((r: any) => (
                <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span>
                    <span className={`mr-2 rounded-full px-2 py-0.5 text-xs ${
                      r.kind === 'reintegration'
                        ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300'
                        : 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300'}`}>
                      {r.kind === 'reintegration' ? '+' : '−'}
                    </span>
                    {r.label}
                    {r.note && <span className="ml-2 text-xs text-gray-400">{r.note}</span>}
                  </span>
                  <span className="flex items-center gap-3">
                    <span className="tabular-nums">{formatDT(r.amount)}</span>
                    <Button variant="ghost" size="sm" aria-label={`Supprimer ${r.label}`}
                            onClick={() => supprimer.mutate(r.id)}>
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  )
}

export default LiassePage

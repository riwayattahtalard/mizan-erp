import React from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Calculator, Download, Lock, Plus, Receipt } from 'lucide-react'

import apiService from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'

/**
 * Périodes de paie et bulletins.
 *
 * La clôture verrouille les bulletins : un document remis au salarié et
 * déclaré à la CNSS ne se recalcule pas. Une correction passe par un rappel
 * sur le mois suivant, comme en comptabilité — d'où la confirmation explicite.
 */

type Period = {
  id: number
  year: number
  month: number
  status: string
  payslip_count: number
  is_closed: boolean
}

type Payslip = {
  id: number
  employee_detail: { matricule: string; full_name: string }
  worked_days: string
  paid_days: string
  absence_days: string
  gross_salary: string
  employee_contributions: string
  income_tax: string
  net_salary: string
  total_cost: string
  is_locked: boolean
}

const MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet',
  'août', 'septembre', 'octobre', 'novembre', 'décembre']

const PayrollTab: React.FC = () => {
  const queryClient = useQueryClient()
  const [periodeId, setPeriodeId] = React.useState<number | null>(null)
  const [erreurs, setErreurs] = React.useState<{ employee: string; error: string }[]>([])
  const [message, setMessage] = React.useState<string | null>(null)

  const { data: periodesData, isLoading } = useQuery({
    queryKey: ['hr-periods'],
    queryFn: () => apiService.hrList('periods', { page_size: 50 }),
  })
  const periodes: Period[] = periodesData?.results ?? periodesData ?? []
  const periode = periodes.find((p) => p.id === periodeId) || periodes[0]

  const { data: bulletinsData } = useQuery({
    queryKey: ['hr-payslips', periode?.id],
    queryFn: () => apiService.hrList('payslips', { period: periode!.id, page_size: 300 }),
    enabled: !!periode,
  })
  const bulletins: Payslip[] = bulletinsData?.results ?? bulletinsData ?? []

  const { data: totaux } = useQuery({
    queryKey: ['hr-payslip-totals', periode?.id],
    queryFn: () => apiService.hrPayslipTotals(periode!.id),
    enabled: !!periode,
  })

  const creerPeriode = useMutation({
    mutationFn: () => {
      const d = new Date()
      return apiService.hrCreate('periods', { year: d.getFullYear(), month: d.getMonth() + 1 })
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['hr-periods'] }),
    onError: (err: any) => setMessage(
      err?.response?.data?.non_field_errors?.[0] || 'Cette période existe déjà.'),
  })

  const calculer = useMutation({
    mutationFn: () => apiService.hrAction('periods', periode!.id, 'calculate'),
    onSuccess: (res) => {
      setErreurs(res.errors || [])
      setMessage(`${res.computed} bulletin(s) calculé(s).`)
      queryClient.invalidateQueries({ queryKey: ['hr-payslips'] })
      queryClient.invalidateQueries({ queryKey: ['hr-payslip-totals'] })
      queryClient.invalidateQueries({ queryKey: ['hr-periods'] })
    },
    onError: (err: any) => setMessage(err?.response?.data?.error || 'Calcul impossible.'),
  })

  const cloturer = useMutation({
    mutationFn: () => apiService.hrAction('periods', periode!.id, 'close'),
    onSuccess: () => {
      setMessage('Période clôturée : les bulletins sont verrouillés.')
      queryClient.invalidateQueries({ queryKey: ['hr-periods'] })
      queryClient.invalidateQueries({ queryKey: ['hr-payslips'] })
    },
    onError: (err: any) => setMessage(err?.response?.data?.error || 'Clôture impossible.'),
  })

  if (isLoading) return <div className="flex justify-center py-10"><LoadingSpinner /></div>

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <select
          value={periode?.id ?? ''}
          onChange={(e) => { setPeriodeId(Number(e.target.value)); setErreurs([]); setMessage(null) }}
          className="rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
        >
          {periodes.map((p) => (
            <option key={p.id} value={p.id}>
              {MOIS[p.month - 1]} {p.year} — {p.payslip_count} bulletin(s)
              {p.is_closed ? ' · clôturée' : ''}
            </option>
          ))}
        </select>

        <button onClick={() => creerPeriode.mutate()}
                className="btn btn-outline inline-flex items-center gap-1.5 text-sm">
          <Plus className="h-4 w-4" /> Ouvrir le mois courant
        </button>

        {periode && !periode.is_closed && (
          <>
            <button
              onClick={() => calculer.mutate()}
              disabled={calculer.isPending}
              className="btn btn-primary inline-flex items-center gap-1.5 text-sm disabled:opacity-50"
            >
              <Calculator className="h-4 w-4" />
              {calculer.isPending ? 'Calcul en cours…' : 'Calculer les bulletins'}
            </button>
            {periode.payslip_count > 0 && (
              <button
                onClick={() => {
                  if (window.confirm(
                    'Clôturer verrouille définitivement les bulletins de cette période.\n\n' +
                    'Une correction devra passer par un rappel sur le mois suivant. Continuer ?')) {
                    cloturer.mutate()
                  }
                }}
                className="btn btn-outline inline-flex items-center gap-1.5 text-sm"
              >
                <Lock className="h-4 w-4" /> Clôturer
              </button>
            )}
          </>
        )}
      </div>

      {message && (
        <div className="rounded-lg bg-blue-50 p-3 text-sm text-blue-700 dark:bg-blue-500/10 dark:text-blue-300">
          {message}
        </div>
      )}

      {erreurs.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-500/20 dark:bg-amber-500/10">
          <p className="mb-1 flex items-center gap-1.5 text-sm font-medium text-amber-800 dark:text-amber-300">
            <AlertTriangle className="h-4 w-4" />
            {erreurs.length} fiche(s) à corriger — les autres bulletins ont bien été calculés
          </p>
          <ul className="ml-6 list-disc text-xs text-amber-700 dark:text-amber-400">
            {erreurs.map((e, i) => <li key={i}>{e.employee} : {e.error}</li>)}
          </ul>
        </div>
      )}

      {totaux && totaux.payslips > 0 && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {[
            ['Masse salariale brute', totaux.gross],
            ['Cotisations salariales', totaux.employee_contributions],
            ['Net à payer', totaux.net],
            ['Coût employeur', totaux.total_cost],
          ].map(([label, valeur]) => (
            <div key={label as string} className="card">
              <div className="card-content">
                <p className="text-[11px] uppercase tracking-wide text-gray-500">{label}</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-gray-900 dark:text-white">
                  {formatDT(Number(valeur))}
                </p>
              </div>
            </div>
          ))}
        </div>
      )}

      {bulletins.length === 0 ? (
        <div className="py-12 text-center">
          <Receipt className="mx-auto mb-3 h-10 w-10 text-gray-300" />
          <p className="text-sm text-gray-500">
            Aucun bulletin. Lancez le calcul pour cette période.
          </p>
        </div>
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-gray-200 dark:border-gray-700">
              <tr className="text-left text-xs uppercase tracking-wide text-gray-500">
                <th className="px-3 py-2">Employé</th>
                <th className="px-3 py-2 text-right">Jours payés</th>
                <th className="px-3 py-2 text-right">Absences</th>
                <th className="px-3 py-2 text-right">Brut</th>
                <th className="px-3 py-2 text-right">Cotisations</th>
                <th className="px-3 py-2 text-right">IRPP</th>
                <th className="px-3 py-2 text-right">Net à payer</th>
                <th className="px-3 py-2 text-right">Coût employeur</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {bulletins.map((b) => (
                <tr key={b.id} className="border-b border-gray-100 last:border-0 dark:border-gray-800">
                  <td className="px-3 py-2">
                    <span className="font-medium text-gray-900 dark:text-white">
                      {b.employee_detail.full_name}
                    </span>
                    <span className="ml-2 font-mono text-[11px] text-gray-400">
                      {b.employee_detail.matricule}
                    </span>
                    {b.is_locked && <Lock className="ml-1.5 inline h-3 w-3 text-gray-400" />}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{Number(b.paid_days)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {Number(b.absence_days) > 0 ? (
                      <span className="text-red-600">{Number(b.absence_days)}</span>
                    ) : '—'}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {formatDT(Number(b.gross_salary))}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-gray-500">
                    −{formatDT(Number(b.employee_contributions))}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-gray-500">
                    −{formatDT(Number(b.income_tax))}
                  </td>
                  <td className="px-3 py-2 text-right font-semibold tabular-nums">
                    {formatDT(Number(b.net_salary))}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-gray-500">
                    {formatDT(Number(b.total_cost))}
                  </td>
                  <td className="px-3 py-2 text-right">
                    <button
                      onClick={() => apiService.hrDownloadPayslip(
                        b.id,
                        `bulletin_${b.employee_detail.matricule}_${periode!.year}-${String(periode!.month).padStart(2, '0')}.pdf`,
                      ).catch(() => setMessage(
                        "Le PDF n'a pas pu être généré sur cette instance."))}
                      title="Télécharger le bulletin"
                      className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700"
                    >
                      <Download className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

export default PayrollTab

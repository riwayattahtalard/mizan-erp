import React from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Clock, MapPin } from 'lucide-react'

import apiService from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

/**
 * Pointage et temps de travail.
 *
 * Les heures affichées viennent des pointages, jamais des passages : un agent
 * qui a fait deux courtes interventions mais pointé sa journée a travaillé sa
 * journée.
 */

type Day = {
  id: number
  employee: number
  employee_name: string
  date: string
  status: string
  first_in: string | null
  last_out: string | null
  worked_hours: string
  late_minutes: number
  overtime_minutes: number
  is_paid: boolean
  is_validated: boolean
  comment?: string
}

const STATUTS: Record<string, { label: string; classe: string }> = {
  present: { label: 'Présent', classe: 'bg-green-100 text-green-700' },
  absent: { label: 'Absent', classe: 'bg-red-100 text-red-700' },
  leave: { label: 'Congé', classe: 'bg-blue-100 text-blue-700' },
  sick: { label: 'Maladie', classe: 'bg-purple-100 text-purple-700' },
  holiday: { label: 'Férié', classe: 'bg-gray-100 text-gray-600' },
  rest: { label: 'Repos', classe: 'bg-gray-100 text-gray-600' },
}

const heure = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) : '—'

const AttendanceTab: React.FC = () => {
  const queryClient = useQueryClient()
  const aujourdhui = new Date().toISOString().slice(0, 10)
  const [debut, setDebut] = React.useState(aujourdhui)
  const [fin, setFin] = React.useState(aujourdhui)

  const { data: synthese } = useQuery({
    queryKey: ['hr-attendance-summary', debut, fin],
    queryFn: () => apiService.hrAttendanceSummary({ start_date: debut, end_date: fin }),
  })

  const { data, isLoading } = useQuery({
    queryKey: ['hr-attendance', debut, fin],
    queryFn: () => apiService.hrList('attendance', {
      date__gte: debut, date__lte: fin, page_size: 300, ordering: '-date',
    }),
  })

  const valider = useMutation({
    mutationFn: (id: number) => apiService.hrAction('attendance', id, 'validate_day'),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['hr-attendance'] }),
  })

  const jours: Day[] = data?.results ?? data ?? []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label className="mb-1 block text-xs text-gray-500">Du</label>
          <input type="date" value={debut} onChange={(e) => setDebut(e.target.value)}
                 className="rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900" />
        </div>
        <div>
          <label className="mb-1 block text-xs text-gray-500">Au</label>
          <input type="date" value={fin} onChange={(e) => setFin(e.target.value)}
                 className="rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900" />
        </div>
      </div>

      {synthese && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <div className="card"><div className="card-content">
            <p className="text-[11px] uppercase tracking-wide text-gray-500">Heures travaillées</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">{synthese.total_worked_hours} h</p>
          </div></div>
          <div className="card"><div className="card-content">
            <p className="text-[11px] uppercase tracking-wide text-gray-500">Heures supplémentaires</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">{synthese.total_overtime_hours} h</p>
          </div></div>
          <div className="card"><div className="card-content">
            <p className="text-[11px] uppercase tracking-wide text-gray-500">Journées en retard</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">{synthese.late_days}</p>
          </div></div>
          <div className="card"><div className="card-content">
            <p className="text-[11px] uppercase tracking-wide text-gray-500">Journées</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">
              {(synthese.by_status || []).reduce((t: number, s: any) => t + s.count, 0)}
            </p>
          </div></div>
        </div>
      )}

      {isLoading ? (
        <div className="flex justify-center py-10"><LoadingSpinner /></div>
      ) : jours.length === 0 ? (
        <div className="py-12 text-center">
          <Clock className="mx-auto mb-3 h-10 w-10 text-gray-300" />
          <p className="text-sm text-gray-500">Aucune journée sur cette période.</p>
        </div>
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-gray-200 dark:border-gray-700">
              <tr className="text-left text-xs uppercase tracking-wide text-gray-500">
                <th className="px-3 py-2">Date</th>
                <th className="px-3 py-2">Employé</th>
                <th className="px-3 py-2">Statut</th>
                <th className="px-3 py-2">Entrée</th>
                <th className="px-3 py-2">Sortie</th>
                <th className="px-3 py-2 text-right">Travaillé</th>
                <th className="px-3 py-2 text-right">Retard</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {jours.map((j) => (
                <tr key={j.id} className="border-b border-gray-100 last:border-0 dark:border-gray-800">
                  <td className="px-3 py-2 whitespace-nowrap">
                    {new Date(j.date).toLocaleDateString('fr-FR')}
                  </td>
                  <td className="px-3 py-2 font-medium text-gray-900 dark:text-white">
                    {j.employee_name}
                  </td>
                  <td className="px-3 py-2">
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                      STATUTS[j.status]?.classe || 'bg-gray-100 text-gray-600'}`}>
                      {STATUTS[j.status]?.label || j.status}
                    </span>
                    {!j.is_paid && (
                      <span className="ml-1.5 text-[10px] text-red-600">non payée</span>
                    )}
                  </td>
                  <td className="px-3 py-2 tabular-nums">{heure(j.first_in)}</td>
                  <td className="px-3 py-2 tabular-nums">{heure(j.last_out)}</td>
                  <td className="px-3 py-2 text-right font-medium tabular-nums">
                    {Number(j.worked_hours)} h
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {j.late_minutes > 0
                      ? <span className="text-amber-600">{j.late_minutes} min</span>
                      : '—'}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {j.is_validated ? (
                      <CheckCircle2 className="ml-auto h-4 w-4 text-green-600"
                                    aria-label="Journée validée" />
                    ) : (
                      <button
                        onClick={() => valider.mutate(j.id)}
                        disabled={valider.isPending}
                        className="rounded border border-gray-300 px-2 py-1 text-[11px] text-gray-600 hover:bg-gray-50 disabled:opacity-50 dark:border-gray-600"
                      >
                        Valider
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <p className="flex items-center gap-1.5 text-[11px] text-gray-400">
        <MapPin className="h-3 w-3" />
        Les heures viennent des pointages, pas des passages : une journée pointée
        est une journée travaillée, quel que soit le nombre d'interventions.
        Valider une journée la fige — elle ne sera plus recalculée.
      </p>
    </div>
  )
}

export default AttendanceTab

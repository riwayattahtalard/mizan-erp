import React from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, CalendarOff, X } from 'lucide-react'

import apiService from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

/** Demandes de congé et soldes. */

type LeaveRequest = {
  id: number
  employee: number
  employee_name: string
  leave_type_name: string
  leave_type_code: string
  start_date: string
  end_date: string
  days_count: string
  status: string
  reason?: string
  decision_note?: string
}

const STATUTS: Record<string, { label: string; classe: string }> = {
  pending: { label: 'En attente', classe: 'bg-amber-100 text-amber-700' },
  approved: { label: 'Approuvée', classe: 'bg-green-100 text-green-700' },
  rejected: { label: 'Refusée', classe: 'bg-red-100 text-red-700' },
  cancelled: { label: 'Annulée', classe: 'bg-gray-100 text-gray-600' },
  draft: { label: 'Brouillon', classe: 'bg-gray-100 text-gray-600' },
}

const jour = (iso: string) => new Date(iso).toLocaleDateString('fr-FR')

const LeaveTab: React.FC = () => {
  const queryClient = useQueryClient()
  const [statut, setStatut] = React.useState('pending')
  const [erreur, setErreur] = React.useState<string | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['hr-leave-requests', statut],
    queryFn: () => apiService.hrList('leave-requests', {
      status: statut || undefined, page_size: 100,
    }),
  })

  const decider = useMutation({
    mutationFn: ({ id, action }: { id: number; action: string }) =>
      apiService.hrAction('leave-requests', id, action),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['hr-leave-requests'] })
      setErreur(null)
    },
    onError: (err: any) => setErreur(err?.response?.data?.error || 'Action impossible.'),
  })

  const demandes: LeaveRequest[] = data?.results ?? data ?? []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {[['pending', 'En attente'], ['approved', 'Approuvées'],
          ['rejected', 'Refusées'], ['', 'Toutes']].map(([valeur, label]) => (
          <button
            key={valeur}
            onClick={() => setStatut(valeur)}
            className={`rounded-lg px-3 py-1.5 text-sm transition-colors ${
              statut === valeur
                ? 'bg-brand-600 text-white'
                : 'bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-gray-700 dark:text-gray-300'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {erreur && (
        <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-500/10 dark:text-red-300">
          {erreur}
        </div>
      )}

      {isLoading ? (
        <div className="flex justify-center py-10"><LoadingSpinner /></div>
      ) : demandes.length === 0 ? (
        <div className="py-12 text-center">
          <CalendarOff className="mx-auto mb-3 h-10 w-10 text-gray-300" />
          <p className="text-sm text-gray-500">Aucune demande dans cette vue.</p>
        </div>
      ) : (
        <div className="space-y-2">
          {demandes.map((d) => (
            <div key={d.id} className="card">
              <div className="card-content flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium text-gray-900 dark:text-white">{d.employee_name}</p>
                  <p className="text-sm text-gray-500 dark:text-gray-400">
                    {d.leave_type_name} · du {jour(d.start_date)} au {jour(d.end_date)}
                    {' · '}<span className="font-medium">{Number(d.days_count)} j</span>
                  </p>
                  {d.reason && <p className="mt-1 text-xs text-gray-400">{d.reason}</p>}
                </div>

                <div className="flex items-center gap-2">
                  <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                    STATUTS[d.status]?.classe || 'bg-gray-100 text-gray-600'}`}>
                    {STATUTS[d.status]?.label || d.status}
                  </span>

                  {d.status === 'pending' && (
                    <>
                      <button
                        onClick={() => decider.mutate({ id: d.id, action: 'approve' })}
                        disabled={decider.isPending}
                        className="inline-flex items-center gap-1 rounded-lg bg-green-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-green-700 disabled:opacity-50"
                      >
                        <Check className="h-3 w-3" /> Approuver
                      </button>
                      <button
                        onClick={() => decider.mutate({ id: d.id, action: 'reject' })}
                        disabled={decider.isPending}
                        className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-2.5 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50 disabled:opacity-50 dark:border-gray-600"
                      >
                        <X className="h-3 w-3" /> Refuser
                      </button>
                    </>
                  )}
                  {d.status === 'approved' && (
                    <button
                      onClick={() => decider.mutate({ id: d.id, action: 'cancel' })}
                      disabled={decider.isPending}
                      className="rounded-lg border border-gray-300 px-2.5 py-1.5 text-xs text-gray-600 hover:bg-gray-50 disabled:opacity-50 dark:border-gray-600"
                    >
                      Annuler
                    </button>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <p className="text-[11px] text-gray-400">
        Approuver une demande écrit les journées correspondantes et débite le solde.
        L'annulation restitue le solde.
      </p>
    </div>
  )
}

export default LeaveTab

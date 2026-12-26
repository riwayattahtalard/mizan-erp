import React from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CalendarClock, Check, ShieldCheck } from 'lucide-react'

import apiService from '../../services/api'
import LoadingSpinner from '../ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'

/**
 * Échéances fiscales et sociales de la société (Tunisie).
 *
 * Les dates viennent du calendrier légal calculé côté serveur
 * (apps.fiscal.deadlines) ; le montant n'est affiché que lorsque le serveur sait
 * le calculer — aujourd'hui la seule déclaration mensuelle. Le pointage
 * « déposée » est purement déclaratif : l'app ne télédéclare rien.
 */

type Obligation = {
  code: string
  label: string
  short_label: string
  detail: string
  link: string | null
  period_key: string
  period_label: string
  due_date: string
  days_left: number
  status: 'overdue' | 'urgent' | 'upcoming' | 'filed'
  filed_at: string | null
  amount: number | null
  amount_source: 'computed' | 'filed' | null
}

const STATUS_STYLES: Record<Obligation['status'], string> = {
  overdue: 'border-red-200 bg-red-50 dark:bg-red-500/10 dark:border-red-500/20',
  urgent: 'border-amber-200 bg-amber-50 dark:bg-amber-500/10 dark:border-amber-500/20',
  upcoming: 'border-gray-200 bg-white dark:bg-gray-800 dark:border-gray-700',
  filed: 'border-green-200 bg-green-50/60 dark:bg-green-500/10 dark:border-green-500/20',
}

const BADGE_STYLES: Record<Obligation['status'], string> = {
  overdue: 'bg-red-100 text-red-700 dark:bg-red-500/20 dark:text-red-300',
  urgent: 'bg-amber-100 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300',
  upcoming: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300',
  filed: 'bg-green-100 text-green-700 dark:bg-green-500/20 dark:text-green-300',
}

const FiscalDeadlinesCard: React.FC<{ enabled?: boolean; companyId?: number }> = ({
  enabled = true,
  companyId,
}) => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [showAll, setShowAll] = React.useState(false)

  const { data, isLoading, isError } = useQuery({
    queryKey: ['fiscal-deadlines', companyId],
    queryFn: () => apiService.getFiscalDeadlines(),
    enabled,
    retry: 1,
    staleTime: 10 * 60 * 1000,
  })

  const markMutation = useMutation({
    mutationFn: (payload: Parameters<typeof apiService.markFiscalDeadline>[0]) =>
      apiService.markFiscalDeadline(payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['fiscal-deadlines'] }),
  })

  // Le module comptabilité peut être fermé à l'utilisateur : dans ce cas on
  // n'affiche rien plutôt qu'une erreur.
  if (isError) return null

  const obligations: Obligation[] = data?.obligations || []
  const summary = data?.summary
  const visible = showAll ? obligations : obligations.slice(0, 5)

  const badgeLabel = (item: Obligation) => {
    if (item.status === 'filed') return t('fiscalDeadlines.filed', 'Déposée')
    if (item.status === 'overdue') {
      return t('fiscalDeadlines.overdueBy', '{{count}} j de retard', { count: -item.days_left })
    }
    if (item.days_left === 0) return t('fiscalDeadlines.today', "Aujourd'hui")
    return t('fiscalDeadlines.inDays', 'Dans {{count}} j', { count: item.days_left })
  }

  return (
    <div className="card">
      <div className="card-header flex items-center justify-between">
        <h3 className="font-medium flex items-center gap-2">
          <CalendarClock className="h-4 w-4 text-brand-600" />
          {t('fiscalDeadlines.title', 'Échéances légales')}
        </h3>
        {summary && (
          summary.is_compliant ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700 dark:bg-green-500/20 dark:text-green-300">
              <ShieldCheck className="h-3 w-3" />
              {t('fiscalDeadlines.compliant', 'À jour')}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2 py-0.5 text-xs font-medium text-red-700 dark:bg-red-500/20 dark:text-red-300">
              <AlertTriangle className="h-3 w-3" />
              {t('fiscalDeadlines.lateCount', '{{count}} en retard', { count: summary.overdue })}
            </span>
          )
        )}
      </div>

      <div className="card-content space-y-2">
        {isLoading ? (
          <div className="flex justify-center py-6"><LoadingSpinner /></div>
        ) : obligations.length === 0 ? (
          <p className="py-4 text-center text-sm text-gray-400">
            {t('fiscalDeadlines.none', 'Aucune échéance dans les prochaines semaines')}
          </p>
        ) : (
          <>
            {visible.map((item) => (
              <div
                key={`${item.code}-${item.period_key}`}
                className={`rounded-lg border p-3 transition-colors ${STATUS_STYLES[item.status]}`}
              >
                <div className="flex items-start justify-between gap-3">
                  <button
                    type="button"
                    onClick={() => item.link && navigate(item.link)}
                    disabled={!item.link}
                    className="min-w-0 flex-1 text-left disabled:cursor-default"
                  >
                    <p className="truncate text-sm font-medium text-gray-900 dark:text-white">
                      {item.label}
                    </p>
                    <p className="truncate text-xs text-gray-500 dark:text-gray-400">
                      {item.period_label} · {t('fiscalDeadlines.dueOn', 'échéance le')}{' '}
                      {new Date(item.due_date).toLocaleDateString('fr-FR')}
                    </p>
                  </button>

                  <div className="flex flex-shrink-0 flex-col items-end gap-1">
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${BADGE_STYLES[item.status]}`}>
                      {badgeLabel(item)}
                    </span>
                    {item.amount !== null && (
                      <span className="text-sm font-semibold text-gray-900 dark:text-white">
                        {formatDT(item.amount)}
                      </span>
                    )}
                  </div>
                </div>

                <div className="mt-2 flex items-center justify-between gap-2">
                  <p className="truncate text-xs text-gray-400" title={item.detail}>{item.detail}</p>
                  <button
                    type="button"
                    disabled={markMutation.isPending}
                    onClick={() => markMutation.mutate({
                      code: item.code,
                      period_key: item.period_key,
                      due_date: item.due_date,
                      filed: item.status !== 'filed',
                      amount_paid: item.amount_source === 'computed' ? item.amount ?? undefined : undefined,
                    })}
                    className={`flex-shrink-0 inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-colors disabled:opacity-50 ${
                      item.status === 'filed'
                        ? 'text-green-700 hover:bg-green-100 dark:text-green-300'
                        : 'text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-gray-700'
                    }`}
                  >
                    <Check className="h-3 w-3" />
                    {item.status === 'filed'
                      ? t('fiscalDeadlines.undo', 'Annuler')
                      : t('fiscalDeadlines.markFiled', 'Marquer déposée')}
                  </button>
                </div>
              </div>
            ))}

            {obligations.length > 5 && (
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                className="w-full pt-1 text-xs text-brand-600 hover:underline"
              >
                {showAll
                  ? t('fiscalDeadlines.showLess', 'Réduire')
                  : t('fiscalDeadlines.showAll', 'Voir les {{count}} échéances', { count: obligations.length })}
              </button>
            )}

            <p className="pt-1 text-[11px] leading-snug text-gray-400">
              {t('fiscalDeadlines.disclaimer',
                "Aide au suivi : dates du régime de droit commun, aucune télédéclaration n'est effectuée.")}
            </p>
          </>
        )}
      </div>
    </div>
  )
}

export default FiscalDeadlinesCard

import React from 'react'

import LoadingSpinner from '../ui/LoadingSpinner'

/**
 * Coque commune des graphiques : titre, sous-titre explicatif, valeur de tête
 * optionnelle, et les états vide/chargement traités une fois pour toutes.
 *
 * Le sous-titre n'est pas décoratif : un graphique qu'il faut deviner ne sert
 * à rien. Il dit ce que le lecteur doit y chercher.
 */
const ChartCard: React.FC<{
  title: string
  subtitle?: string
  /** Chiffre de tête, à droite du titre (un seul, sinon ce n'est plus une tête). */
  headline?: React.ReactNode
  action?: React.ReactNode
  loading?: boolean
  empty?: boolean
  emptyLabel?: string
  height?: number
  className?: string
  children: React.ReactNode
}> = ({
  title, subtitle, headline, action, loading, empty,
  emptyLabel = 'Pas encore de données sur cette période.',
  height = 280, className = '', children,
}) => (
  <div className={`card flex flex-col ${className}`}>
    <div className="flex items-start justify-between gap-4 px-5 pt-5">
      <div className="min-w-0">
        <h3 className="truncate text-sm font-semibold text-ink-850 dark:text-mist-100">{title}</h3>
        {subtitle && (
          <p className="mt-0.5 text-xs leading-relaxed text-mist-600 dark:text-mist-500">
            {subtitle}
          </p>
        )}
      </div>
      {headline && <div className="flex-shrink-0 text-right">{headline}</div>}
      {action}
    </div>

    <div className="px-2 pb-3 pt-4" style={{ height }}>
      {loading ? (
        <div className="flex h-full items-center justify-center"><LoadingSpinner /></div>
      ) : empty ? (
        <div className="flex h-full items-center justify-center px-6 text-center">
          <p className="text-sm text-mist-500">{emptyLabel}</p>
        </div>
      ) : (
        children
      )}
    </div>
  </div>
)

/** Chiffre de tête d'une carte : grand, tabulaire, avec sa légende dessous. */
export const Headline: React.FC<{
  value: string
  label?: string
  tone?: 'default' | 'good' | 'warning' | 'critical'
}> = ({ value, label, tone = 'default' }) => {
  const toneClass = {
    default: 'text-ink-850 dark:text-mist-50',
    good: 'text-emerald-600 dark:text-emerald-400',
    warning: 'text-amber-600 dark:text-amber-400',
    critical: 'text-red-600 dark:text-red-400',
  }[tone]
  return (
    <div>
      <p className={`text-lg font-semibold tabular-nums ${toneClass}`}>{value}</p>
      {label && <p className="text-[11px] text-mist-500">{label}</p>}
    </div>
  )
}

export default ChartCard

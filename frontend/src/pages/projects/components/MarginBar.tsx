import React from 'react'

/**
 * Barre de marge : la part du chiffre d'affaires qui reste après les coûts.
 *
 * Le seuil de couleur n'est pas une convention esthétique — sous 15 % une
 * prestation de service ne couvre généralement pas ses frais de structure, et
 * une marge négative doit sauter aux yeux avant tout le reste.
 */
const MarginBar: React.FC<{ pct: number | null; compact?: boolean }> = ({ pct, compact }) => {
  if (pct === null || pct === undefined) {
    return <span className="text-xs text-gray-400">—</span>
  }

  const clamped = Math.max(0, Math.min(100, pct))
  const tone =
    pct < 0 ? 'bg-red-500'
      : pct < 15 ? 'bg-amber-500'
        : pct < 35 ? 'bg-brand-500'
          : 'bg-emerald-500'
  const text =
    pct < 0 ? 'text-red-600 dark:text-red-400'
      : pct < 15 ? 'text-amber-600 dark:text-amber-400'
        : 'text-gray-700 dark:text-gray-200'

  return (
    <div className={`flex items-center gap-2 ${compact ? 'w-28' : 'w-full'}`}>
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-gray-200 dark:bg-gray-700">
        <div className={`h-full rounded-full ${tone}`} style={{ width: `${clamped}%` }} />
      </div>
      <span className={`w-12 text-right text-xs font-medium tabular-nums ${text}`}>
        {pct.toFixed(0)} %
      </span>
    </div>
  )
}

export default MarginBar

import React from 'react'
import { Lock, Sparkles } from 'lucide-react'

import { useFeatureState } from '../../hooks/useFeature'
import { PLAN_LABELS } from '../../config/features'

/**
 * Garde d'affichage d'une fonctionnalité vendue.
 *
 * Le serveur décide (apps/companies/features.py), ce composant ne fait
 * qu'appliquer le mode qu'il renvoie :
 *
 *   enabled  → le contenu, tel quel
 *   teaser   → le contenu grisé, non cliquable, avec l'offre par-dessus
 *   readonly → le contenu, avec un bandeau « consultation seule »
 *   hidden   → rien
 *
 * `teaser` est le mode par défaut côté serveur : une fonctionnalité qu'on cache
 * ne se vend pas. On ne masque que ce qui n'a aucun sens au plan courant.
 */

type Props = {
  feature: string
  children: React.ReactNode
  /** Contenu de remplacement quand la fonctionnalité n'est pas acquise. */
  fallback?: React.ReactNode
  /** Force le masquage complet (listes, menus, barres d'outils denses). */
  hideWhenLocked?: boolean
  /** Rend le verrou en ligne (bouton, cellule) plutôt qu'en encart. */
  inline?: boolean
  className?: string
}

const planLabel = (plan: string | null) =>
  plan ? PLAN_LABELS[plan] ?? plan : null

/** Pastille « inclus dans <plan> », utilisable seule dans un menu. */
export const FeatureBadge: React.FC<{ feature: string; className?: string }> = ({
  feature,
  className = '',
}) => {
  const state = useFeatureState(feature)
  if (state.enabled || state.mode === 'hidden' || !state.required_plan) return null
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full bg-violet-100 px-2 py-0.5 text-[11px] font-medium text-violet-700 dark:bg-violet-500/20 dark:text-violet-300 ${className}`}
      title={`Inclus dans ${planLabel(state.required_plan)}`}
    >
      <Sparkles className="h-3 w-3" />
      {planLabel(state.required_plan)}
    </span>
  )
}

const FeatureGate: React.FC<Props> = ({
  feature,
  children,
  fallback,
  hideWhenLocked = false,
  inline = false,
  className = '',
}) => {
  const state = useFeatureState(feature)

  if (state.enabled) {
    if (state.mode === 'readonly') {
      return (
        <div className={className}>
          <p className="mb-2 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
            Consultation seule : votre abonnement ne permet plus de modifier cette section.
          </p>
          <div className="pointer-events-none opacity-90">{children}</div>
        </div>
      )
    }
    return <>{children}</>
  }

  if (state.mode === 'hidden' || hideWhenLocked) return null
  if (fallback !== undefined) return <>{fallback}</>

  if (inline) {
    return (
      <span
        className={`inline-flex cursor-not-allowed items-center gap-1.5 rounded-md border border-dashed border-gray-300 px-2.5 py-1 text-sm text-gray-400 dark:border-gray-600 dark:text-gray-500 ${className}`}
        title={
          state.required_plan
            ? `« ${state.label} » est inclus dans ${planLabel(state.required_plan)}.`
            : `« ${state.label} » n'est pas incluse dans votre abonnement.`
        }
      >
        <Lock className="h-3.5 w-3.5" />
        {state.label}
      </span>
    )
  }

  return (
    <div className={`relative overflow-hidden rounded-lg ${className}`}>
      <div aria-hidden className="pointer-events-none select-none opacity-30 blur-[1px]">
        {children}
      </div>
      <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-white/70 p-4 text-center backdrop-blur-[2px] dark:bg-gray-900/70">
        <span className="flex h-9 w-9 items-center justify-center rounded-full bg-violet-100 text-violet-600 dark:bg-violet-500/20 dark:text-violet-300">
          <Lock className="h-4 w-4" />
        </span>
        <p className="text-sm font-medium text-gray-900 dark:text-gray-100">{state.label}</p>
        {state.required_plan && (
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Inclus dans l'offre {planLabel(state.required_plan)}
          </p>
        )}
      </div>
    </div>
  )
}

export default FeatureGate

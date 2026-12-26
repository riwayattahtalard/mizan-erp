// Accès aux fonctionnalités souscrites, côté interface.
//
// Trois règles, pour que ça reste maniable :
//   1. jamais de `plan === 'enterprise'` dans un composant — seulement des clés ;
//   2. tant que l'abonnement n'est pas chargé, on n'entrave rien (le serveur
//      reste l'autorité via la permission HasFeature) ;
//   3. l'affichage se pilote avec le `mode`, pas avec un booléen : une fonction
//      non souscrite se vend (teaser), elle ne disparaît pas sans raison.
//
// Voir apps/companies/features.py et OFFRE_ET_ABONNEMENTS.md.
import { useEffect } from 'react'

import apiService from '../services/api'
import { useAppDispatch, useAppSelector } from '../store'
import {
  entitlementsLoading,
  setEntitlements,
  type FeatureMode,
  type FeatureState,
} from '../store/slices/entitlementsSlice'

const OPTIMISTIC: FeatureState = {
  key: '',
  label: '',
  enabled: true,
  mode: 'enabled',
  source: 'plan',
  required_plan: null,
}

/** Charge l'abonnement de la société courante et le rafraîchit à chaque bascule. */
export const useEntitlementsSync = () => {
  const dispatch = useAppDispatch()
  const companyId = useAppSelector((s) => s.company.currentCompany?.id)
  const loadedFor = useAppSelector((s) => s.entitlements.companyId)
  const loaded = useAppSelector((s) => s.entitlements.loaded)

  useEffect(() => {
    if (!companyId) return
    if (loaded && loadedFor === companyId) return

    let cancelled = false
    dispatch(entitlementsLoading(companyId))
    apiService
      .getEntitlements(companyId)
      .then((data) => {
        if (!cancelled) dispatch(setEntitlements({ companyId, data }))
      })
      .catch(() => {
        // Réseau ou droits : on ne bloque pas l'interface. Le serveur refusera
        // de toute façon ce qui n'est pas souscrit.
      })
    return () => {
      cancelled = true
    }
  }, [companyId, loadedFor, loaded, dispatch])
}

/** État complet d'une fonctionnalité (libellé, mode, plan requis). */
export const useFeatureState = (key: string): FeatureState => {
  const data = useAppSelector((s) => s.entitlements.data)
  if (!data) return { ...OPTIMISTIC, key }
  if (data.states[key]) return data.states[key]
  // Absente des états mais présente dans les droits : masquée côté serveur
  // parce qu'acquise sans rien à vendre.
  const enabled = data.features.includes(key)
  return {
    key,
    label: key,
    enabled,
    mode: enabled ? 'enabled' : 'hidden',
    source: 'plan',
    required_plan: null,
  }
}

/** La société a-t-elle droit à cette fonctionnalité ? */
export const useFeature = (key: string): boolean => useFeatureState(key).enabled

/** Version multiple : toutes les clés doivent être acquises. */
export const useFeatures = (keys: string[]): boolean => {
  const data = useAppSelector((s) => s.entitlements.data)
  if (!data) return true
  return keys.every((key) => data.features.includes(key))
}

/** Comment afficher une fonctionnalité : `enabled`, `teaser`, `readonly`, `hidden`. */
export const useFeatureMode = (key: string): FeatureMode => useFeatureState(key).mode

/** Plafond d'un quota. `null` = illimité, `undefined` = inconnu. */
export const useQuota = (name: string): number | null | undefined =>
  useAppSelector((s) => s.entitlements.data?.quotas?.[name])

/**
 * Accès non-réactif à l'abonnement, pour les cas où l'on doit interroger
 * plusieurs clés dans une boucle — un menu, un tableau de bord. Les hooks ne
 * s'appellent pas dans une itération : on prend l'abonnement une fois et on
 * interroge autant de clés qu'on veut.
 */
export const useEntitlements = () => {
  const data = useAppSelector((s) => s.entitlements.data)
  return {
    data,
    has: (key: string) => (data ? data.features.includes(key) : true),
    modeOf: (key: string): FeatureMode => {
      if (!data) return 'enabled'
      if (data.features.includes(key)) return 'enabled'
      return data.states[key]?.mode ?? 'hidden'
    },
    stateOf: (key: string): FeatureState | null => data?.states[key] ?? null,
  }
}

/** Plan courant, pour les écrans d'abonnement uniquement. */
export const usePlan = () => {
  // Deux sélecteurs scalaires plutôt qu'un objet : un objet littéral crée une
  // nouvelle référence à chaque passage et ferait re-rendre le composant à
  // chaque action du store.
  const plan = useAppSelector((s) => s.entitlements.data?.plan ?? null)
  const label = useAppSelector((s) => s.entitlements.data?.plan_label ?? null)
  return { plan, label }
}

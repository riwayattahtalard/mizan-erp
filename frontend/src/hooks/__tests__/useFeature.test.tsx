/**
 * Ouverture des fonctionnalités selon l'abonnement.
 *
 * Règle du produit : tant que l'abonnement n'est pas chargé, on n'entrave rien
 * (le serveur reste l'autorité via HasFeature) ; une fois chargé, une fonction
 * non souscrite se *vend* (teaser) ou se masque, selon ce que dit le serveur.
 * Le frontend ne connaît jamais la grille tarifaire.
 */
import React from 'react'
import { describe, it, expect, vi } from 'vitest'
import { renderHook } from '@testing-library/react'
import { configureStore } from '@reduxjs/toolkit'
import { Provider } from 'react-redux'

// `useFeature` importe le service API (axios + toasts) : inutile ici.
vi.mock('../../services/api', () => ({ default: { getEntitlements: vi.fn() } }))

import entitlementsReducer, {
  setEntitlements,
  type Entitlements,
} from '../../store/slices/entitlementsSlice'
import {
  useFeature,
  useFeatures,
  useFeatureMode,
  useFeatureState,
  useQuota,
  useEntitlements,
  usePlan,
} from '../useFeature'

const PRO: Entitlements = {
  plan: 'pro',
  plan_label: 'Pro',
  features: ['crm', 'projets'],
  states: {
    crm: {
      key: 'crm', label: 'CRM', enabled: true, mode: 'enabled',
      source: 'plan', required_plan: null,
    },
    comptabilite: {
      key: 'comptabilite', label: 'Comptabilité', enabled: false, mode: 'teaser',
      source: 'plan', required_plan: 'enterprise',
    },
    archives: {
      key: 'archives', label: 'Archives', enabled: false, mode: 'readonly',
      source: 'override', required_plan: null,
    },
  },
  quotas: { users: 10, sites: null },
  apps: ['terrain'],
}

/** Rend un hook avec un store réel, chargé ou non. */
const render = <T,>(hook: () => T, data: Entitlements | null) => {
  const store = configureStore({ reducer: { entitlements: entitlementsReducer } })
  if (data) store.dispatch(setEntitlements({ companyId: 7, data }))

  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <Provider store={store}>{children}</Provider>
  )
  return renderHook(hook, { wrapper }).result
}

describe('avant chargement de l’abonnement', () => {
  // Bloquer par défaut ferait clignoter l'interface à chaque rechargement.
  it('laisse tout passer plutôt que d’entraver l’interface', () => {
    expect(render(() => useFeature('comptabilite'), null).current).toBe(true)
    expect(render(() => useFeatures(['crm', 'inconnue']), null).current).toBe(true)
    expect(render(() => useFeatureMode('comptabilite'), null).current).toBe('enabled')
    expect(render(() => useEntitlements().has('peu importe'), null).current).toBe(true)
  })

  it('ne connaît aucun quota', () => {
    expect(render(() => useQuota('users'), null).current).toBeUndefined()
  })
})

describe('useFeature', () => {
  it('ouvre une fonctionnalité souscrite', () => {
    expect(render(() => useFeature('crm'), PRO).current).toBe(true)
  })

  it('refuse une fonctionnalité non souscrite', () => {
    expect(render(() => useFeature('comptabilite'), PRO).current).toBe(false)
  })

  it('refuse une clé inconnue une fois l’abonnement chargé', () => {
    expect(render(() => useFeature('clé-inexistante'), PRO).current).toBe(false)
  })
})

describe('useFeatures', () => {
  it('exige que toutes les clés soient acquises', () => {
    expect(render(() => useFeatures(['crm', 'projets']), PRO).current).toBe(true)
    expect(render(() => useFeatures(['crm', 'comptabilite']), PRO).current).toBe(false)
  })

  it('accepte une liste vide', () => {
    expect(render(() => useFeatures([]), PRO).current).toBe(true)
  })
})

describe('useFeatureMode', () => {
  it('restitue le mode de dégradation décidé par le serveur', () => {
    expect(render(() => useFeatureMode('crm'), PRO).current).toBe('enabled')
    expect(render(() => useFeatureMode('comptabilite'), PRO).current).toBe('teaser')
    expect(render(() => useFeatureMode('archives'), PRO).current).toBe('readonly')
  })

  it('masque une clé absente des états', () => {
    expect(render(() => useFeatureMode('clé-inexistante'), PRO).current).toBe('hidden')
  })
})

describe('useFeatureState', () => {
  it('expose le plan requis pour argumenter la vente', () => {
    const state = render(() => useFeatureState('comptabilite'), PRO).current
    expect(state.label).toBe('Comptabilité')
    expect(state.required_plan).toBe('enterprise')
    expect(state.enabled).toBe(false)
  })

  it('déduit un état ouvert pour une fonctionnalité acquise sans état publié', () => {
    // `projets` est dans `features` mais absent de `states` : acquise, rien à vendre.
    const state = render(() => useFeatureState('projets'), PRO).current
    expect(state.enabled).toBe(true)
    expect(state.mode).toBe('enabled')
  })
})

describe('useQuota', () => {
  it('rend le plafond, `null` valant illimité', () => {
    expect(render(() => useQuota('users'), PRO).current).toBe(10)
    expect(render(() => useQuota('sites'), PRO).current).toBeNull()
  })

  it('rend `undefined` pour un quota inconnu', () => {
    expect(render(() => useQuota('inconnu'), PRO).current).toBeUndefined()
  })
})

describe('useEntitlements (accès non réactif)', () => {
  it('permet d’interroger plusieurs clés sans appeler de hook en boucle', () => {
    const { has, modeOf, stateOf } = render(() => useEntitlements(), PRO).current

    expect(['crm', 'projets'].every(has)).toBe(true)
    expect(has('comptabilite')).toBe(false)
    expect(modeOf('crm')).toBe('enabled')
    expect(modeOf('comptabilite')).toBe('teaser')
    expect(modeOf('clé-inexistante')).toBe('hidden')
    expect(stateOf('comptabilite')?.required_plan).toBe('enterprise')
    expect(stateOf('clé-inexistante')).toBeNull()
  })
})

describe('usePlan', () => {
  it('expose le plan courant pour les écrans d’abonnement', () => {
    expect(render(() => usePlan(), PRO).current).toEqual({ plan: 'pro', label: 'Pro' })
  })

  it('rend des valeurs nulles tant que rien n’est chargé', () => {
    expect(render(() => usePlan(), null).current).toEqual({ plan: null, label: null })
  })
})

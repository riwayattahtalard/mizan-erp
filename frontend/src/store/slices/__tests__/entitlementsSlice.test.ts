/**
 * Droits d'abonnement de la société courante.
 *
 * Deux invariants de sécurité commerciale : les droits ne doivent jamais
 * survivre à une déconnexion (le compte suivant hériterait de l'offre du
 * précédent), ni à un changement de société (affichage de fonctions non
 * souscrites par le nouveau tenant).
 */
import { describe, it, expect } from 'vitest'

import reducer, {
  entitlementsLoading,
  setEntitlements,
  clearEntitlements,
  type Entitlements,
} from '../entitlementsSlice'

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
  },
  quotas: { users: 10, sites: null },
  apps: ['terrain'],
}

const loadedForCompany7 = () =>
  reducer(undefined, setEntitlements({ companyId: 7, data: PRO }))

describe('état initial', () => {
  it('ne prétend rien savoir tant que rien n’est chargé', () => {
    const state = reducer(undefined, { type: '@@INIT' })
    expect(state.loaded).toBe(false)
    expect(state.data).toBeNull()
    expect(state.companyId).toBeNull()
  })
})

describe('entitlementsLoading', () => {
  it('marque le chargement en conservant les droits de la même société', () => {
    const state = reducer(loadedForCompany7(), entitlementsLoading(7))

    expect(state.isLoading).toBe(true)
    expect(state.data).toEqual(PRO)
    expect(state.loaded).toBe(true)
  })

  it('purge les droits quand on bascule sur une autre société', () => {
    const state = reducer(loadedForCompany7(), entitlementsLoading(8))

    expect(state.companyId).toBe(8)
    expect(state.data).toBeNull()
    expect(state.loaded).toBe(false)
    expect(state.isLoading).toBe(true)
  })
})

describe('setEntitlements', () => {
  it('enregistre les droits reçus du serveur', () => {
    const state = loadedForCompany7()

    expect(state.companyId).toBe(7)
    expect(state.data).toEqual(PRO)
    expect(state.loaded).toBe(true)
    expect(state.isLoading).toBe(false)
  })
})

describe('remises à zéro', () => {
  it('clearEntitlements revient à l’état initial', () => {
    const state = reducer(loadedForCompany7(), clearEntitlements())
    expect(state.data).toBeNull()
    expect(state.loaded).toBe(false)
    expect(state.companyId).toBeNull()
  })

  it('une déconnexion efface les droits du compte précédent', () => {
    const state = reducer(loadedForCompany7(), { type: 'auth/logout' })

    expect(state.data).toBeNull()
    expect(state.loaded).toBe(false)
    expect(state.companyId).toBeNull()
  })
})

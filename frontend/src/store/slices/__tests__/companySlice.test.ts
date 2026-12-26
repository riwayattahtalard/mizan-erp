/**
 * Société courante. Elle détermine l'en-tête X-Company-ID envoyé à chaque
 * requête : une société laissée en mémoire après suppression ferait fuiter des
 * appels vers un tenant auquel l'utilisateur n'a plus accès.
 */
import { describe, it, expect, beforeEach } from 'vitest'

import reducer, {
  setCurrentCompany,
  setCompanies,
  addCompany,
  updateCompany,
  removeCompany,
  setLoading,
  setError,
  clearError,
  type Company,
} from '../companySlice'

const company = (id: number, name: string): Company => ({
  id,
  name,
  is_active: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
})

const ACME = company(7, 'ACME')
const AUTRE = company(8, 'Autre SARL')

beforeEach(() => {
  localStorage.clear()
})

describe('setCurrentCompany', () => {
  it('mémorise la société et son id pour les requêtes suivantes', () => {
    const state = reducer(undefined, setCurrentCompany(ACME))

    expect(state.currentCompany).toEqual(ACME)
    expect(JSON.parse(localStorage.getItem('currentCompany')!)).toEqual(ACME)
    expect(localStorage.getItem('currentCompanyId')).toBe('7')
  })
})

describe('setCompanies et addCompany', () => {
  it('remplace la liste des sociétés accessibles', () => {
    const state = reducer(undefined, setCompanies([ACME, AUTRE]))
    expect(state.companies).toEqual([ACME, AUTRE])
  })

  it('ajoute une société nouvellement créée', () => {
    const state = reducer(reducer(undefined, setCompanies([ACME])), addCompany(AUTRE))
    expect(state.companies).toEqual([ACME, AUTRE])
  })
})

describe('updateCompany', () => {
  it('met à jour la société dans la liste', () => {
    const renommee = { ...ACME, name: 'ACME Services' }
    const state = reducer(reducer(undefined, setCompanies([ACME, AUTRE])), updateCompany(renommee))

    expect(state.companies[0].name).toBe('ACME Services')
    expect(state.companies[1]).toEqual(AUTRE)
  })

  it('répercute la modification sur la société courante', () => {
    let state = reducer(undefined, setCompanies([ACME]))
    state = reducer(state, setCurrentCompany(ACME))
    state = reducer(state, updateCompany({ ...ACME, name: 'ACME Services' }))

    expect(state.currentCompany?.name).toBe('ACME Services')
  })

  it('laisse la société courante intacte si une autre est modifiée', () => {
    let state = reducer(undefined, setCompanies([ACME, AUTRE]))
    state = reducer(state, setCurrentCompany(ACME))
    state = reducer(state, updateCompany({ ...AUTRE, name: 'Autre SA' }))

    expect(state.currentCompany).toEqual(ACME)
  })

  it('ignore une société absente de la liste', () => {
    const state = reducer(reducer(undefined, setCompanies([ACME])), updateCompany(AUTRE))
    expect(state.companies).toEqual([ACME])
  })
})

describe('removeCompany', () => {
  it('retire la société de la liste', () => {
    const state = reducer(reducer(undefined, setCompanies([ACME, AUTRE])), removeCompany(8))
    expect(state.companies).toEqual([ACME])
  })

  it('désélectionne et dépersiste la société courante si c’est elle qu’on retire', () => {
    let state = reducer(undefined, setCompanies([ACME, AUTRE]))
    state = reducer(state, setCurrentCompany(ACME))
    state = reducer(state, removeCompany(7))

    expect(state.currentCompany).toBeNull()
    expect(localStorage.getItem('currentCompany')).toBeNull()
    expect(localStorage.getItem('currentCompanyId')).toBeNull()
  })

  it('conserve la société courante si on retire une autre société', () => {
    let state = reducer(undefined, setCompanies([ACME, AUTRE]))
    state = reducer(state, setCurrentCompany(ACME))
    state = reducer(state, removeCompany(8))

    expect(state.currentCompany).toEqual(ACME)
    expect(localStorage.getItem('currentCompanyId')).toBe('7')
  })
})

describe('indicateurs de chargement et d’erreur', () => {
  it('suit le chargement et l’erreur', () => {
    let state = reducer(undefined, setLoading(true))
    expect(state.isLoading).toBe(true)

    state = reducer(state, setError('Chargement impossible'))
    expect(state.error).toBe('Chargement impossible')

    state = reducer(state, clearError())
    expect(state.error).toBeNull()
  })
})

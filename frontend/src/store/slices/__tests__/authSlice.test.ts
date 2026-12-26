/**
 * Cycle d'authentification. Le point sensible est la persistance dans
 * localStorage : un jeton oublié à la déconnexion rouvrirait la session du
 * compte précédent au rechargement de la page.
 */
import { describe, it, expect, beforeEach } from 'vitest'

import reducer, {
  loginStart,
  loginSuccess,
  loginFailure,
  logout,
  sessionCheckUnavailable,
  updateUser,
  clearError,
  setTokens,
  type User,
} from '../authSlice'

const USER: User = {
  id: 1,
  email: 'oussama@example.com',
  firstName: 'Oussama',
  lastName: 'Safraou',
  isActive: true,
  isSuperuser: false,
  companies: [{ id: 7, name: 'ACME', role: 'company_admin' }],
}

const authenticated = () =>
  reducer(undefined, loginSuccess({ user: USER, token: 'acc', refreshToken: 'ref' }))

beforeEach(() => {
  localStorage.clear()
})

describe('loginStart', () => {
  it('passe en chargement et efface l’erreur précédente', () => {
    const state = reducer(reducer(undefined, loginFailure('Identifiants invalides')), loginStart())
    expect(state.isLoading).toBe(true)
    expect(state.error).toBeNull()
  })
})

describe('loginSuccess', () => {
  it('renseigne l’utilisateur et les jetons', () => {
    const state = authenticated()
    expect(state.isAuthenticated).toBe(true)
    expect(state.isLoading).toBe(false)
    expect(state.user).toEqual(USER)
    expect(state.token).toBe('acc')
    expect(state.refreshToken).toBe('ref')
    expect(state.error).toBeNull()
  })

  it('persiste les jetons pour survivre au rechargement', () => {
    authenticated()
    expect(localStorage.getItem('token')).toBe('acc')
    expect(localStorage.getItem('refreshToken')).toBe('ref')
  })
})

describe('loginFailure', () => {
  it('purge la session et retient le message d’erreur', () => {
    localStorage.setItem('token', 'périmé')
    localStorage.setItem('refreshToken', 'périmé')

    const state = reducer(authenticated(), loginFailure('Identifiants invalides'))

    expect(state.isAuthenticated).toBe(false)
    expect(state.user).toBeNull()
    expect(state.token).toBeNull()
    expect(state.error).toBe('Identifiants invalides')
    expect(localStorage.getItem('token')).toBeNull()
    expect(localStorage.getItem('refreshToken')).toBeNull()
  })
})

describe('logout', () => {
  it('vide l’état et le stockage local', () => {
    const state = reducer(authenticated(), logout())

    expect(state.isAuthenticated).toBe(false)
    expect(state.isLoading).toBe(false)
    expect(state.user).toBeNull()
    expect(state.token).toBeNull()
    expect(state.refreshToken).toBeNull()
    expect(localStorage.getItem('token')).toBeNull()
    expect(localStorage.getItem('refreshToken')).toBeNull()
  })
})

describe('sessionCheckUnavailable', () => {
  /**
   * Serveur injoignable au démarrage. L'application restait sur son écran
   * « Loading… » indéfiniment : la validation de session ne sortait de l'état
   * de chargement qu'en cas de succès ou de 401, jamais sur une panne réseau.
   * Impossible d'en sortir, pas même en rechargeant la page — les jetons
   * étaient toujours là et on repartait dans le même mur.
   */
  it('sort de l’état de chargement au lieu de rester bloqué', () => {
    const state = reducer(reducer(undefined, loginStart()),
                          sessionCheckUnavailable('Le serveur est injoignable.'))
    expect(state.isLoading).toBe(false)
    expect(state.error).toBe('Le serveur est injoignable.')
  })

  it('conserve les jetons : une coupure ne vaut pas une session expirée', () => {
    localStorage.setItem('token', 'acc')
    localStorage.setItem('refreshToken', 'ref')

    const state = reducer(authenticated(), sessionCheckUnavailable('Injoignable'))

    expect(state.isAuthenticated).toBe(true)
    expect(state.token).toBe('acc')
    expect(localStorage.getItem('token')).toBe('acc')
  })
})

describe('setTokens', () => {
  it('remplace les jetons après un rafraîchissement', () => {
    const state = reducer(authenticated(), setTokens({ token: 'acc2', refreshToken: 'ref2' }))

    expect(state.token).toBe('acc2')
    expect(state.refreshToken).toBe('ref2')
    expect(state.isAuthenticated).toBe(true)
    expect(localStorage.getItem('token')).toBe('acc2')
  })
})

describe('updateUser', () => {
  it('fusionne les champs modifiés sans écraser le reste', () => {
    const state = reducer(authenticated(), updateUser({ firstName: 'Oussama-Ali' }))
    expect(state.user?.firstName).toBe('Oussama-Ali')
    expect(state.user?.email).toBe(USER.email)
  })

  it('ne crée pas d’utilisateur si la session est vide', () => {
    const state = reducer(undefined, updateUser({ firstName: 'Personne' }))
    expect(state.user).toBeNull()
  })
})

describe('clearError', () => {
  it('efface l’erreur affichée', () => {
    const state = reducer(reducer(undefined, loginFailure('Erreur')), clearError())
    expect(state.error).toBeNull()
  })
})

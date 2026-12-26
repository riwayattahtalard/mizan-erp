/**
 * Intercepteurs axios de `apiService` — la plomberie que traversent *toutes*
 * les requêtes de l'application :
 *   - jeton d'accès et en-tête `X-Company-ID` (contexte multi-société) ;
 *   - rafraîchissement du jeton sur 401, sans boucle sur les routes d'auth ;
 *   - toasts de progression des exports (PDF/Excel).
 *
 * Les vrais intercepteurs sont récupérés au moment où `apiService` les
 * enregistre, puis appelés directement avec des configs simulées.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest'

const state = vi.hoisted(() => ({
  auth: { token: null as string | null, refreshToken: null as string | null },
  company: { currentCompany: null as { id: number } | null },
}))

const dispatch = vi.hoisted(() => vi.fn())
const toastMock = vi.hoisted(() => ({
  loading: vi.fn(() => 'toast-1'),
  success: vi.fn(),
  error: vi.fn(),
}))

// Les intercepteurs sont enregistrés dans le constructeur d'ApiService : on
// capture les fonctions passées à `interceptors.*.use` pour les exécuter.
const captured = vi.hoisted(() => ({
  request: null as any,
  responseOk: null as any,
  responseErr: null as any,
  instance: null as any,
}))

vi.mock('axios', () => {
  const instance: any = vi.fn()
  Object.assign(instance, {
    get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn(),
    interceptors: {
      request: { use: vi.fn((ok: any) => { captured.request = ok }) },
      response: {
        use: vi.fn((ok: any, err: any) => {
          captured.responseOk = ok
          captured.responseErr = err
        }),
      },
    },
  })
  captured.instance = instance
  return { default: { create: vi.fn(() => instance) } }
})
vi.mock('react-hot-toast', () => ({ toast: toastMock }))
vi.mock('../../store', () => ({ store: { getState: () => state, dispatch } }))
vi.mock('../../store/slices/authSlice', () => ({
  logout: vi.fn(() => ({ type: 'auth/logout' })),
  setTokens: vi.fn((payload) => ({ type: 'auth/setTokens', payload })),
}))

import { setTokens } from '../../store/slices/authSlice'
import '../api'

const http = captured.instance

/** Config axios minimale telle que la reçoit l'intercepteur de requête. */
const config = (overrides: Record<string, any> = {}) => ({
  url: '/contacts/', headers: {} as Record<string, any>, ...overrides,
})

// jsdom n'implémente pas la navigation : on remplace `window.location` par un
// objet nu, ce qui permet aussi de vérifier la redirection vers /login.
const location = { pathname: '/contacts', href: '' }

beforeEach(() => {
  vi.clearAllMocks()
  state.auth = { token: null, refreshToken: null }
  state.company = { currentCompany: null }
  toastMock.loading.mockReturnValue('toast-1')

  location.pathname = '/contacts'
  location.href = ''
  Object.defineProperty(window, 'location', { value: location, writable: true })
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})

describe('intercepteur de requête — authentification et société', () => {
  it('ajoute le jeton d’accès quand la session est ouverte', () => {
    state.auth.token = 'acc'
    expect(captured.request(config()).headers.Authorization).toBe('Bearer acc')
  })

  it('n’ajoute aucun en-tête d’auth sans jeton', () => {
    expect(captured.request(config()).headers.Authorization).toBeUndefined()
  })

  it('joint la société courante via X-Company-ID', () => {
    state.company.currentCompany = { id: 7 }
    expect(captured.request(config()).headers['X-Company-ID']).toBe('7')
  })

  it('n’envoie pas de société tant qu’aucune n’est sélectionnée', () => {
    expect(captured.request(config()).headers['X-Company-ID']).toBeUndefined()
  })
})

describe('intercepteur de requête — exports de documents', () => {
  const exportConfig = () => config({ url: '/billing/invoices/1/pdf/', responseType: 'blob' })

  it('allonge le délai et affiche un toast de progression', () => {
    const result: any = captured.request(exportConfig())

    // 10 s suffisent pour une requête JSON, pas pour un gros PDF/Excel.
    expect(result.timeout).toBe(60000)
    expect(toastMock.loading).toHaveBeenCalledTimes(1)
    expect(result._exportToastId).toBe('toast-1')
  })

  it('ne recrée pas de toast quand la requête est rejouée après refresh', () => {
    const replayed: any = captured.request({ ...exportConfig(), _exportToastId: 'toast-1' })

    expect(toastMock.loading).not.toHaveBeenCalled()
    expect(replayed._exportToastId).toBe('toast-1')
  })

  it('laisse les blobs non-documentaires silencieux (QR codes, aperçus)', () => {
    captured.request(config({ url: '/scan/qr/', responseType: 'blob' }))
    expect(toastMock.loading).not.toHaveBeenCalled()
  })

  it('respecte le drapeau silentExport', () => {
    captured.request(config({ url: '/billing/export/', responseType: 'blob', silentExport: true }))
    expect(toastMock.loading).not.toHaveBeenCalled()
  })
})

describe('intercepteur de réponse — succès', () => {
  it('clôt le toast d’export sur la réussite', () => {
    captured.responseOk({ config: { _exportToastId: 'toast-1' } })
    expect(toastMock.success).toHaveBeenCalledWith(expect.any(String), { id: 'toast-1' })
  })

  it('ne dit rien pour une réponse ordinaire', () => {
    captured.responseOk({ config: { url: '/contacts/' } })
    expect(toastMock.success).not.toHaveBeenCalled()
  })
})

describe('intercepteur de réponse — 401 et rafraîchissement du jeton', () => {
  const unauthorized = (url = '/contacts/') => ({
    response: { status: 401 },
    config: { url, headers: {} as Record<string, any> },
  })

  it('rafraîchit le jeton puis rejoue la requête', async () => {
    state.auth.refreshToken = 'ref'
    http.post.mockResolvedValueOnce({ data: { access: 'acc2', refresh: 'ref2' } })
    http.mockResolvedValueOnce({ data: 'ok' })

    const error = unauthorized()
    const result = await captured.responseErr(error)

    expect(http.post).toHaveBeenCalledWith('/auth/refresh/', { refresh: 'ref' })
    expect(setTokens).toHaveBeenCalledWith({ token: 'acc2', refreshToken: 'ref2' })
    // La requête rejouée porte le nouveau jeton.
    expect(error.config.headers.Authorization).toBe('Bearer acc2')
    expect(http).toHaveBeenCalledWith(error.config)
    expect(result).toEqual({ data: 'ok' })
  })

  it('déconnecte quand le rafraîchissement échoue', async () => {
    state.auth.refreshToken = 'ref-périmé'
    http.post.mockRejectedValueOnce(new Error('401'))

    await expect(captured.responseErr(unauthorized())).rejects.toBeDefined()
    expect(dispatch).toHaveBeenCalledWith({ type: 'auth/logout' })
  })

  it('déconnecte immédiatement s’il n’y a pas de refresh token', async () => {
    await expect(captured.responseErr(unauthorized())).rejects.toBeDefined()

    expect(http.post).not.toHaveBeenCalled()
    expect(dispatch).toHaveBeenCalledWith({ type: 'auth/logout' })
    expect(window.location.href).toBe('/login')
  })

  it('ne renvoie pas vers /login si on y est déjà (pas de boucle)', async () => {
    location.pathname = '/login'

    await expect(captured.responseErr(unauthorized())).rejects.toBeDefined()
    expect(window.location.href).toBe('')
  })

  it.each(['/auth/login/', '/auth/refresh/'])(
    'ne tente aucun refresh sur %s (sinon boucle infinie)',
    async (url) => {
      state.auth.refreshToken = 'ref'

      await expect(captured.responseErr(unauthorized(url))).rejects.toBeDefined()
      expect(http.post).not.toHaveBeenCalled()
      expect(dispatch).not.toHaveBeenCalled()
    },
  )

  it('ne rejoue qu’une fois une même requête', async () => {
    state.auth.refreshToken = 'ref'
    const error = { response: { status: 401 }, config: { url: '/contacts/', _retry: true } }

    await expect(captured.responseErr(error)).rejects.toBeDefined()
    expect(http.post).not.toHaveBeenCalled()
  })

  it('laisse passer les autres codes d’erreur sans toucher à la session', async () => {
    const error = { response: { status: 500 }, config: { url: '/contacts/' } }

    await expect(captured.responseErr(error)).rejects.toBe(error)
    expect(dispatch).not.toHaveBeenCalled()
  })
})

describe('intercepteur de réponse — échec d’export', () => {
  it('clôt le toast de progression avec l’erreur', async () => {
    const error = {
      response: { status: 500 },
      config: { url: '/billing/export/', _exportToastId: 'toast-1' },
    }

    await expect(captured.responseErr(error)).rejects.toBe(error)
    expect(toastMock.error).toHaveBeenCalledWith(expect.any(String), { id: 'toast-1' })
  })
})

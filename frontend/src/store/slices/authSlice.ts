import { createSlice, PayloadAction } from '@reduxjs/toolkit'

export interface User {
  id: number
  email: string
  firstName: string
  lastName: string
  isActive: boolean
  isSuperuser: boolean
  defaultCompanyId?: number
  companies: Array<{
    id: number
    name: string
    role: string
  }>
}

interface AuthState {
  user: User | null
  token: string | null
  refreshToken: string | null
  isAuthenticated: boolean
  isLoading: boolean
  error: string | null
}

// Helper function to check if tokens exist and are valid-looking
const hasValidTokens = (): boolean => {
  const token = localStorage.getItem('token')
  const refreshToken = localStorage.getItem('refreshToken')
  return !!(token && refreshToken && token !== 'null' && refreshToken !== 'null')
}

const initialState: AuthState = {
  user: null,
  token: localStorage.getItem('token'),
  refreshToken: localStorage.getItem('refreshToken'),
  // If we have tokens, assume authenticated until proven otherwise
  isAuthenticated: hasValidTokens(),
  // Start loading if we have tokens to validate
  isLoading: hasValidTokens(),
  error: null,
}

const authSlice = createSlice({
  name: 'auth',
  initialState,
  reducers: {
    loginStart: (state) => {
      state.isLoading = true
      state.error = null
    },
    loginSuccess: (state, action: PayloadAction<{ user: User; token: string; refreshToken: string }>) => {
      state.isLoading = false
      state.isAuthenticated = true
      state.user = action.payload.user
      state.token = action.payload.token
      state.refreshToken = action.payload.refreshToken
      state.error = null
      
      localStorage.setItem('token', action.payload.token)
      localStorage.setItem('refreshToken', action.payload.refreshToken)
    },
    loginFailure: (state, action: PayloadAction<string>) => {
      state.isLoading = false
      state.isAuthenticated = false
      state.user = null
      state.token = null
      state.refreshToken = null
      state.error = action.payload
      
      localStorage.removeItem('token')
      localStorage.removeItem('refreshToken')
    },
    // Le serveur n'a pas pu confirmer la session : panne réseau, backend
    // arrêté, lien coupé. On ne déconnecte PAS — un jeton valide ne devient
    // pas invalide parce que le serveur est injoignable, et vider les jetons
    // ferait perdre la session sur une coupure de trente secondes. Mais on
    // sort de l'état de chargement, sans quoi l'application reste sur son
    // écran « Loading… » indéfiniment, sans même pouvoir revenir au login.
    sessionCheckUnavailable: (state, action: PayloadAction<string>) => {
      state.isLoading = false
      state.error = action.payload
    },
    logout: (state) => {
      state.isAuthenticated = false
      state.isLoading = false
      state.user = null
      state.token = null
      state.refreshToken = null
      state.error = null
      
      localStorage.removeItem('token')
      localStorage.removeItem('refreshToken')
    },
    updateUser: (state, action: PayloadAction<Partial<User>>) => {
      if (state.user) {
        state.user = { ...state.user, ...action.payload }
      }
    },
    clearError: (state) => {
      state.error = null
    },
    setTokens: (state, action: PayloadAction<{ token: string; refreshToken: string }>) => {
      state.token = action.payload.token
      state.refreshToken = action.payload.refreshToken
      state.isAuthenticated = true
      
      localStorage.setItem('token', action.payload.token)
      localStorage.setItem('refreshToken', action.payload.refreshToken)
    },
  },
})

export const {
  sessionCheckUnavailable,
  loginStart,
  loginSuccess,
  loginFailure,
  logout,
  updateUser,
  clearError,
  setTokens,
} = authSlice.actions

export default authSlice.reducer

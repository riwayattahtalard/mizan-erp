import { createSlice, PayloadAction } from '@reduxjs/toolkit'

interface UiState {
  sidebarOpen: boolean
  theme: 'light' | 'dark'
  language: 'en' | 'fr'
  loading: {
    [key: string]: boolean
  }
  modals: {
    [key: string]: boolean
  }
}

// Load theme from localStorage with fallback
const loadThemeFromStorage = (): 'light' | 'dark' => {
  try {
    const stored = localStorage.getItem('theme')
    return (stored === 'dark' || stored === 'light') ? stored : 'light'
  } catch {
    return 'light'
  }
}

const initialState: UiState = {
  sidebarOpen: true,
  theme: loadThemeFromStorage(),
  // Français par défaut, comme l'annonce la configuration i18n
  // (`fallbackLng: 'fr'`) : un poste neuf affichait l'application en anglais
  // jusqu'au premier choix de langue, ce qui n'est pas le produit vendu.
  language: (localStorage.getItem('language') as 'en' | 'fr') || 'fr',
  loading: {},
  modals: {},
}

const uiSlice = createSlice({
  name: 'ui',
  initialState,
  reducers: {
    toggleSidebar: (state) => {
      state.sidebarOpen = !state.sidebarOpen
    },
    setSidebarOpen: (state, action: PayloadAction<boolean>) => {
      state.sidebarOpen = action.payload
    },
    setTheme: (state, action: PayloadAction<'light' | 'dark'>) => {
      state.theme = action.payload
      localStorage.setItem('theme', action.payload)
      
      // Apply theme to DOM
      if (action.payload === 'dark') {
        document.documentElement.classList.add('dark')
      } else {
        document.documentElement.classList.remove('dark')
      }
    },
    setLanguage: (state, action: PayloadAction<'en' | 'fr'>) => {
      state.language = action.payload
      localStorage.setItem('language', action.payload)
    },
    setLoading: (state, action: PayloadAction<{ key: string; loading: boolean }>) => {
      state.loading[action.payload.key] = action.payload.loading
    },
    clearLoading: (state, action: PayloadAction<string>) => {
      delete state.loading[action.payload]
    },
    openModal: (state, action: PayloadAction<string>) => {
      state.modals[action.payload] = true
    },
    closeModal: (state, action: PayloadAction<string>) => {
      state.modals[action.payload] = false
    },
    toggleModal: (state, action: PayloadAction<string>) => {
      state.modals[action.payload] = !state.modals[action.payload]
    },
  },
})

export const {
  toggleSidebar,
  setSidebarOpen,
  setTheme,
  setLanguage,
  setLoading,
  clearLoading,
  openModal,
  closeModal,
  toggleModal,
} = uiSlice.actions

export default uiSlice.reducer

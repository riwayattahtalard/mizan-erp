import { createSlice, PayloadAction } from '@reduxjs/toolkit'

export interface Company {
  id: number
  name: string
  legal_name?: string
  registration_number?: string
  tax_id?: string
  street?: string
  street2?: string
  city?: string
  zip_code?: string
  state?: string
  phone?: string
  email?: string
  website?: string
  description?: string
  is_active: boolean
  created_at: string
  updated_at: string
}

interface CompanyState {
  currentCompany: Company | null
  companies: Company[]
  isLoading: boolean
  error: string | null
}

// Load current company from localStorage
const loadCurrentCompanyFromStorage = (): Company | null => {
  try {
    const stored = localStorage.getItem('currentCompany')
    return stored ? JSON.parse(stored) : null
  } catch {
    return null
  }
}

const initialState: CompanyState = {
  currentCompany: loadCurrentCompanyFromStorage(),
  companies: [],
  isLoading: false,
  error: null,
}

const companySlice = createSlice({
  name: 'company',
  initialState,
  reducers: {
    setCurrentCompany: (state, action: PayloadAction<Company>) => {
      state.currentCompany = action.payload
      localStorage.setItem('currentCompany', JSON.stringify(action.payload))
      localStorage.setItem('currentCompanyId', action.payload.id.toString())
    },
    setCompanies: (state, action: PayloadAction<Company[]>) => {
      state.companies = action.payload
    },
    addCompany: (state, action: PayloadAction<Company>) => {
      state.companies.push(action.payload)
    },
    updateCompany: (state, action: PayloadAction<Company>) => {
      const index = state.companies.findIndex(c => c.id === action.payload.id)
      if (index !== -1) {
        state.companies[index] = action.payload
      }
      if (state.currentCompany?.id === action.payload.id) {
        state.currentCompany = action.payload
      }
    },
    removeCompany: (state, action: PayloadAction<number>) => {
      state.companies = state.companies.filter(c => c.id !== action.payload)
      if (state.currentCompany?.id === action.payload) {
        state.currentCompany = null
        localStorage.removeItem('currentCompany')
        localStorage.removeItem('currentCompanyId')
      }
    },
    setLoading: (state, action: PayloadAction<boolean>) => {
      state.isLoading = action.payload
    },
    setError: (state, action: PayloadAction<string | null>) => {
      state.error = action.payload
    },
    clearError: (state) => {
      state.error = null
    },
  },
})

export const {
  setCurrentCompany,
  setCompanies,
  addCompany,
  updateCompany,
  removeCompany,
  setLoading,
  setError,
  clearError,
} = companySlice.actions

export default companySlice.reducer

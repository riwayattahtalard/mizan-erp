// Abonnement de la société courante : plan, fonctionnalités, quotas.
// Alimenté par GET /companies/{id}/entitlements/ — le frontend ne connaît
// jamais la grille tarifaire, il ne fait qu'appliquer ce que le serveur dit.
// Voir apps/companies/features.py et OFFRE_ET_ABONNEMENTS.md.
import { createSlice, PayloadAction } from '@reduxjs/toolkit'

// Mode de dégradation quand une fonctionnalité n'est pas souscrite.
export type FeatureMode = 'enabled' | 'hidden' | 'teaser' | 'readonly' | 'quota'

export interface FeatureState {
  key: string
  label: string
  enabled: boolean
  mode: FeatureMode
  source: 'plan' | 'override' | 'unknown'
  required_plan: string | null
}

export interface Entitlements {
  plan: string
  plan_label: string
  features: string[]
  states: Record<string, FeatureState>
  quotas: Record<string, number | null>
  apps: string[]
}

interface EntitlementsState {
  companyId: number | null
  data: Entitlements | null
  isLoading: boolean
  // Tant que rien n'est chargé, on n'a pas d'avis : on laisse passer.
  // Bloquer par défaut ferait clignoter l'interface à chaque rechargement, et
  // le serveur reste de toute façon l'autorité (permission HasFeature).
  loaded: boolean
}

const initialState: EntitlementsState = {
  companyId: null,
  data: null,
  isLoading: false,
  loaded: false,
}

const entitlementsSlice = createSlice({
  name: 'entitlements',
  initialState,
  reducers: {
    entitlementsLoading: (state, action: PayloadAction<number>) => {
      if (state.companyId !== action.payload) {
        // Changement de société : on repart de zéro plutôt que d'afficher
        // brièvement les droits de la société précédente.
        state.data = null
        state.loaded = false
      }
      state.companyId = action.payload
      state.isLoading = true
    },
    setEntitlements: (
      state,
      action: PayloadAction<{ companyId: number; data: Entitlements }>,
    ) => {
      state.companyId = action.payload.companyId
      state.data = action.payload.data
      state.isLoading = false
      state.loaded = true
    },
    clearEntitlements: () => initialState,
  },
  extraReducers: (builder) => {
    // Une déconnexion ne doit jamais laisser les droits du compte précédent
    // en mémoire : le compte suivant hériterait de son offre le temps du
    // premier chargement.
    builder.addCase('auth/logout', () => initialState)
  },
})

export const { entitlementsLoading, setEntitlements, clearEntitlements } =
  entitlementsSlice.actions

export default entitlementsSlice.reducer

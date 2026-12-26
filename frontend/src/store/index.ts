import { configureStore } from '@reduxjs/toolkit'
import { TypedUseSelectorHook, useDispatch, useSelector } from 'react-redux'

import authSlice from './slices/authSlice'
import companySlice from './slices/companySlice'
import entitlementsSlice from './slices/entitlementsSlice'
import uiSlice from './slices/uiSlice'
import messagingSlice from './slices/messagingSlice'

export const store = configureStore({
  reducer: {
    auth: authSlice,
    company: companySlice,
    entitlements: entitlementsSlice,
    ui: uiSlice,
    messaging: messagingSlice,
  },
  middleware: (getDefaultMiddleware) =>
    getDefaultMiddleware({
      serializableCheck: {
        ignoredActions: ['persist/PERSIST'],
      },
    }),
})

export type RootState = ReturnType<typeof store.getState>
export type AppDispatch = typeof store.dispatch

export const useAppDispatch = () => useDispatch<AppDispatch>()
export const useAppSelector: TypedUseSelectorHook<RootState> = useSelector

import { createSlice, PayloadAction } from '@reduxjs/toolkit'

// Compteur global de messages non lus (badge du menu). Alimenté par le
// WebSocket du DashboardLayout et rafraîchi par la page Messagerie.
interface MessagingState {
  unreadCount: number
}

const initialState: MessagingState = {
  unreadCount: 0,
}

const messagingSlice = createSlice({
  name: 'messaging',
  initialState,
  reducers: {
    setUnreadCount: (state, action: PayloadAction<number>) => {
      state.unreadCount = Math.max(0, action.payload)
    },
  },
})

export const { setUnreadCount } = messagingSlice.actions
export default messagingSlice.reducer

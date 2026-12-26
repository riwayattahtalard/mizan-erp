import React, { useEffect } from 'react'
import { Outlet, Navigate, useLocation } from 'react-router-dom'

import Sidebar from '../navigation/Sidebar'
import Header from '../navigation/Header'
import CallOverlay from '../messaging/CallOverlay'
import { callManager } from '../../services/callManager'
import { useAppSelector, useAppDispatch } from '../../store'
import { setUnreadCount } from '../../store/slices/messagingSlice'
import { canAccessHref, landingHref } from '../../config/modules'
import { apiService } from '../../services/api'
import { chatSocket } from '../../services/chatSocket'
import AssistantLauncher from '../common/AssistantLauncher'

const DashboardLayout: React.FC = () => {
  const { sidebarOpen } = useAppSelector((state) => state.ui)
  const user = useAppSelector((state) => state.auth.user)
  const currentCompany = useAppSelector((state) => state.company?.currentCompany)
  const dispatch = useAppDispatch()
  const location = useLocation()

  // Connexion messagerie temps réel pour toute la session (badge du menu
  // même quand la page Messagerie n'est pas ouverte).
  useEffect(() => {
    if (!user || !currentCompany) return

    const refreshUnread = () => {
      apiService
        .getUnreadMessagesCount()
        .then((data) => dispatch(setUnreadCount(data.unread_count)))
        .catch(() => undefined)
    }

    refreshUnread()
    chatSocket.connect()
    callManager.init()
    const unsubscribe = chatSocket.subscribe((event) => {
      if (
        event.type === 'chat_message' ||
        event.type === 'chat_read' ||
        event.type === 'chat_conversation_updated'
      ) {
        refreshUnread()
      }
    })
    // Filet de sécurité si le WebSocket est coupé (veille, proxy...).
    const timer = setInterval(refreshUnread, 60000)

    return () => {
      unsubscribe()
      clearInterval(timer)
      chatSocket.disconnect()
    }
  }, [user?.id, currentCompany?.id, dispatch])

  // Garde d'accès par section : redirige vers la première section autorisée si
  // la section courante ne l'est pas (le Tableau de bord peut lui-même être
  // interdit, d'où la cible dynamique plutôt que /dashboard en dur).
  if (user && !canAccessHref(user as any, location.pathname)) {
    return <Navigate to={landingHref(user as any)} replace />
  }

  return (
    <div className="flex h-screen bg-mist-50 dark:bg-ink-950">
      {/* Sidebar */}
      <Sidebar />

      {/* Main content */}
      <div className={`flex-1 flex flex-col overflow-hidden transition-all duration-300 ${
        sidebarOpen ? 'lg:ml-64' : 'lg:ml-16'
      }`}>
        {/* Header */}
        <Header />

        {/* Page content */}
        {/* `pb-24` : le lanceur de l'assistant est en `fixed bottom-6 right-6`,
            et les actions des formulaires sont alignées à droite en bas de
            page — sans cette marge, le bouton « Enregistrer » passait sous le
            rond de l'assistant et l'utilisateur qui le visait ouvrait le chat. */}
        <main className="flex-1 overflow-y-auto p-6 pb-24">
          <Outlet />
        </main>
      </div>

      {/* Appels vocaux : sonne où que l'on soit dans l'application. */}
      <CallOverlay />

      {/* Assistant : joignable depuis n'importe quelle page. Ne s'affiche que
          si le moteur d'inférence est configuré et joignable. */}
      <AssistantLauncher />
    </div>
  )
}

export default DashboardLayout

// Client WebSocket de la messagerie interne.
//
// Se connecte à /ws/chat/ avec le JWT et la société courante en query string
// (les navigateurs ne permettent pas de header Authorization sur un WebSocket).
// Reconnexion automatique avec backoff, et re-résolution du token à chaque
// tentative (le jeton d'accès tourne toutes les heures).
import { store } from '../store'

export interface ChatEvent {
  type:
    | 'chat_message'
    | 'chat_read'
    | 'chat_typing'
    | 'chat_conversation_created'
    | 'chat_conversation_updated'
    | 'chat_message_deleted'
    | 'chat_message_updated'
    | 'chat_presence'
    | 'call_signal'
    | 'pong'
  [key: string]: any
}

type Listener = (event: ChatEvent) => void

const wsBaseUrl = (): string => {
  const explicit = (import.meta as any).env.VITE_WS_URL
  if (explicit) return explicit.replace(/\/$/, '')
  const api = (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1'
  // http(s)://host[/api/v1] -> ws(s)://host. En production l'API est configurée
  // en relatif (/api/v1) : on résout alors sur l'origine de la page.
  const url = new URL(api, window.location.origin)
  const proto = url.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${url.host}`
}

class ChatSocket {
  private ws: WebSocket | null = null
  private listeners = new Set<Listener>()
  private reconnectDelay = 1000
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private shouldRun = false

  connect() {
    this.shouldRun = true
    this.open()
  }

  disconnect() {
    this.shouldRun = false
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
    this.ws?.close()
    this.ws = null
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  /** Signale aux autres participants que l'on écrit dans cette conversation. */
  sendTyping(conversationId: number) {
    this.send({ type: 'typing', conversation_id: conversationId })
  }

  /** Envoie un message brut au serveur (signalisation d'appel, ping…). */
  send(data: Record<string, unknown>): boolean {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(data))
      return true
    }
    return false
  }

  get isConnected() {
    return this.ws?.readyState === WebSocket.OPEN
  }

  private open() {
    const state = store.getState()
    const token = state.auth.token
    const companyId = state.company?.currentCompany?.id
    if (!token || !companyId) {
      this.scheduleReconnect()
      return
    }

    try {
      this.ws = new WebSocket(
        `${wsBaseUrl()}/ws/chat/?token=${encodeURIComponent(token)}&company_id=${companyId}`
      )
    } catch {
      this.scheduleReconnect()
      return
    }

    this.ws.onopen = () => {
      this.reconnectDelay = 1000
    }

    this.ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data) as ChatEvent
        this.listeners.forEach((l) => l(data))
      } catch {
        // message non JSON : ignoré
      }
    }

    this.ws.onclose = () => {
      this.ws = null
      if (this.shouldRun) this.scheduleReconnect()
    }

    this.ws.onerror = () => {
      this.ws?.close()
    }
  }

  private scheduleReconnect() {
    if (!this.shouldRun || this.reconnectTimer) return
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null
      this.open()
    }, this.reconnectDelay)
    this.reconnectDelay = Math.min(this.reconnectDelay * 2, 30000)
  }
}

export const chatSocket = new ChatSocket()

// Client WebSocket de la messagerie (React Native).
//
// Le jeton JWT et la société passent en query string ; l'en-tête Origin est
// posé explicitement car React Native n'en envoie pas par défaut et le serveur
// (AllowedHostsOriginValidator) refuse les connexions sans origine valide.
import AsyncStorage from '@react-native-async-storage/async-storage';

import { API_BASE_URL } from '../config';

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
    | 'pong';
  [key: string]: any;
}

type Listener = (event: ChatEvent) => void;

// Pas de new URL() ici : l'implémentation URL de React Native est partielle.
const ORIGIN = API_BASE_URL.replace(/\/api\/v1\/?$/, '');
const WS_URL = `${ORIGIN.replace(/^http/, 'ws')}/ws/chat/`;

class ChatSocket {
  private ws: WebSocket | null = null;
  private listeners = new Set<Listener>();
  private reconnectDelay = 1000;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private shouldRun = false;
  private companyId: number | null = null;

  connect(companyId: number) {
    this.companyId = companyId;
    this.shouldRun = true;
    this.open();
  }

  disconnect() {
    this.shouldRun = false;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    this.ws?.close();
    this.ws = null;
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  }

  sendTyping(conversationId: number) {
    this.send({ type: 'typing', conversation_id: conversationId });
  }

  /** Envoie un message brut au serveur (signalisation d'appel, ping…). */
  send(data: Record<string, unknown>): boolean {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(data));
      return true;
    }
    return false;
  }

  private async open() {
    if (!this.shouldRun || this.companyId == null) return;
    // Déjà connecté/en cours : ne pas ouvrir un second socket (la connexion est
    // partagée entre les écrans et le gestionnaire d'appels).
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    const token = await AsyncStorage.getItem('mizan.token');
    if (!token) {
      this.scheduleReconnect();
      return;
    }

    const url = `${WS_URL}?token=${encodeURIComponent(token)}&company_id=${this.companyId}`;
    // @ts-ignore — RN accepte un 3e argument avec headers.
    this.ws = new WebSocket(url, null, { headers: { Origin: ORIGIN } });

    this.ws.onopen = () => { this.reconnectDelay = 1000; };
    this.ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data as string) as ChatEvent;
        this.listeners.forEach((l) => l(data));
      } catch { /* non JSON : ignoré */ }
    };
    this.ws.onclose = () => {
      this.ws = null;
      if (this.shouldRun) this.scheduleReconnect();
    };
    this.ws.onerror = () => { this.ws?.close(); };
  }

  private scheduleReconnect() {
    if (!this.shouldRun || this.reconnectTimer) return;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.open();
    }, this.reconnectDelay);
    this.reconnectDelay = Math.min(this.reconnectDelay * 2, 30000);
  }
}

export const chatSocket = new ChatSocket();

// Gestionnaire d'appels vocaux WebRTC (1-à-1, conversations directes).
//
// La signalisation (offre/réponse/ICE/fin) transite par le WebSocket du chat ;
// l'audio passe ensuite en pair-à-pair (ou via le relais TURN). Singleton
// vivant au niveau de l'application : un appel entrant sonne où que l'on soit.
import { apiService } from './api'
import { chatSocket, ChatEvent } from './chatSocket'

export type CallStatus = 'idle' | 'outgoing' | 'incoming' | 'active'

export interface CallInfo {
  status: CallStatus
  conversationId: number | null
  callId: string | null
  peerName: string
  muted: boolean
  startedAt: number | null
  endReason: string | null
}

const IDLE: CallInfo = {
  status: 'idle', conversationId: null, callId: null,
  peerName: '', muted: false, startedAt: null, endReason: null,
}

// Sonnerie sans réponse : on raccroche au bout de 45 s.
const RING_TIMEOUT_MS = 45000

type Listener = (info: CallInfo) => void

class CallManager {
  info: CallInfo = IDLE

  private pc: RTCPeerConnection | null = null
  private localStream: MediaStream | null = null
  private remoteAudio: HTMLAudioElement | null = null
  private pendingOffer: RTCSessionDescriptionInit | null = null
  private pendingCandidates: RTCIceCandidateInit[] = []
  private peerId: number | null = null
  private ringTimer: ReturnType<typeof setTimeout> | null = null
  private listeners = new Set<Listener>()
  private initialized = false

  /** À appeler une fois (DashboardLayout) : branche la signalisation. */
  init() {
    if (this.initialized) return
    this.initialized = true
    chatSocket.subscribe(this.onSignal)
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener)
    listener(this.info)
    return () => this.listeners.delete(listener)
  }

  private setInfo(patch: Partial<CallInfo>) {
    this.info = { ...this.info, ...patch }
    this.listeners.forEach((l) => l(this.info))
  }

  // ---- Actions utilisateur -------------------------------------------------

  async startCall(conversationId: number, peerName: string) {
    if (this.info.status !== 'idle') return
    const callId = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
    this.peerId = null
    this.setInfo({ status: 'outgoing', conversationId, callId, peerName, muted: false, endReason: null })
    try {
      await this.setupPeer(conversationId, callId)
      const offer = await this.pc!.createOffer()
      await this.pc!.setLocalDescription(offer)
      chatSocket.send({
        type: 'call_invite',
        conversation_id: conversationId,
        call_id: callId,
        sdp: this.pc!.localDescription,
      })
      this.armRingTimeout()
    } catch {
      this.cleanup('mic_error')
    }
  }

  async accept() {
    if (this.info.status !== 'incoming' || !this.pendingOffer) return
    const { conversationId, callId } = this.info
    this.clearRingTimeout()
    try {
      await this.setupPeer(conversationId!, callId!)
      await this.pc!.setRemoteDescription(this.pendingOffer)
      await this.flushCandidates()
      const answer = await this.pc!.createAnswer()
      await this.pc!.setLocalDescription(answer)
      chatSocket.send({
        type: 'call_answer',
        conversation_id: conversationId,
        call_id: callId,
        to_user_id: this.peerId,
        sdp: this.pc!.localDescription,
      })
      this.setInfo({ status: 'active', startedAt: Date.now() })
    } catch {
      this.hangup('mic_error')
    }
  }

  reject() {
    this.sendEnd('rejected')
    this.cleanup(null)
  }

  hangup(reason = 'hangup') {
    this.sendEnd(reason)
    this.cleanup(null)
  }

  toggleMute() {
    const track = this.localStream?.getAudioTracks()[0]
    if (!track) return
    track.enabled = !track.enabled
    this.setInfo({ muted: !track.enabled })
  }

  // ---- Signalisation reçue ---------------------------------------------------

  private onSignal = (event: ChatEvent) => {
    if (event.type !== 'call_signal') return

    if (event.kind === 'invite') {
      // Doublon du MÊME appel (rejeu serveur après reconnexion pendant la
      // sonnerie) : à ignorer — surtout ne pas répondre « occupé », ce qui
      // ferait raccrocher l'appelant au moment où l'on décroche.
      if (event.call_id === this.info.callId) return
      if (this.info.status !== 'idle') {
        // Vraiment déjà en ligne sur un AUTRE appel : « occupé ».
        chatSocket.send({
          type: 'call_end',
          conversation_id: event.conversation_id,
          call_id: event.call_id,
          to_user_id: event.from.id,
          reason: 'busy',
        })
        return
      }
      this.pendingOffer = event.sdp
      this.pendingCandidates = []
      this.peerId = event.from.id
      this.setInfo({
        status: 'incoming',
        conversationId: event.conversation_id,
        callId: event.call_id,
        peerName: event.from.name,
        muted: false,
        endReason: null,
      })
      this.armRingTimeout()
      return
    }

    if (event.call_id !== this.info.callId) return

    if (event.kind === 'answer') {
      if (this.info.status !== 'outgoing') return // réponse dupliquée/tardive
      this.clearRingTimeout()
      this.peerId = event.from.id
      this.pc?.setRemoteDescription(event.sdp)
        .then(() => this.flushCandidates())
        .catch(() => this.hangup())
      this.setInfo({ status: 'active', startedAt: Date.now() })
    } else if (event.kind === 'ice') {
      if (this.pc && this.pc.remoteDescription) {
        this.pc.addIceCandidate(event.candidate).catch(() => undefined)
      } else {
        this.pendingCandidates.push(event.candidate)
      }
    } else if (event.kind === 'end') {
      this.cleanup(event.reason || 'hangup')
    }
  }

  // ---- Interne ---------------------------------------------------------------

  private async setupPeer(conversationId: number, callId: string) {
    const config = await apiService.getIceServers()
    this.localStream = await navigator.mediaDevices.getUserMedia({ audio: true })
    this.pc = new RTCPeerConnection({ iceServers: config.iceServers })
    this.localStream.getTracks().forEach((t) => this.pc!.addTrack(t, this.localStream!))

    this.pc.onicecandidate = (e) => {
      if (e.candidate) {
        chatSocket.send({
          type: 'call_ice',
          conversation_id: conversationId,
          call_id: callId,
          to_user_id: this.peerId ?? undefined,
          candidate: e.candidate.toJSON(),
        })
      }
    }
    this.pc.ontrack = (e) => {
      this.remoteAudio = new Audio()
      this.remoteAudio.srcObject = e.streams[0]
      this.remoteAudio.play().catch(() => undefined)
    }
    this.pc.onconnectionstatechange = () => {
      const state = this.pc?.connectionState
      if (state === 'failed') {
        this.hangup('connection_lost')
      } else if (state === 'disconnected') {
        // Souvent transitoire (changement de réseau, 4G) : délai de grâce
        // avant de raccrocher, annulé si la connexion revient.
        this.armDisconnectTimer()
      } else if (state === 'connected') {
        this.clearDisconnectTimer()
      }
    }
  }

  private disconnectTimer: ReturnType<typeof setTimeout> | null = null

  private armDisconnectTimer() {
    if (this.disconnectTimer) return
    this.disconnectTimer = setTimeout(() => {
      this.disconnectTimer = null
      if (this.pc && this.pc.connectionState !== 'connected') {
        this.hangup('connection_lost')
      }
    }, 8000)
  }

  private clearDisconnectTimer() {
    if (this.disconnectTimer) clearTimeout(this.disconnectTimer)
    this.disconnectTimer = null
  }

  private async flushCandidates() {
    const candidates = this.pendingCandidates
    this.pendingCandidates = []
    for (const candidate of candidates) {
      await this.pc?.addIceCandidate(candidate).catch(() => undefined)
    }
  }

  private sendEnd(reason: string) {
    if (!this.info.callId || !this.info.conversationId) return
    chatSocket.send({
      type: 'call_end',
      conversation_id: this.info.conversationId,
      call_id: this.info.callId,
      to_user_id: this.peerId ?? undefined,
      reason,
    })
  }

  private armRingTimeout() {
    this.clearRingTimeout()
    this.ringTimer = setTimeout(() => {
      if (this.info.status === 'outgoing') this.hangup('timeout')
      else if (this.info.status === 'incoming') this.cleanup('missed')
    }, RING_TIMEOUT_MS)
  }

  private clearRingTimeout() {
    if (this.ringTimer) clearTimeout(this.ringTimer)
    this.ringTimer = null
  }

  private cleanup(endReason: string | null) {
    this.clearRingTimeout()
    this.clearDisconnectTimer()
    this.localStream?.getTracks().forEach((t) => t.stop())
    this.localStream = null
    try { this.pc?.close() } catch { /* déjà fermé */ }
    this.pc = null
    if (this.remoteAudio) {
      this.remoteAudio.pause()
      this.remoteAudio.srcObject = null
      this.remoteAudio = null
    }
    this.pendingOffer = null
    this.pendingCandidates = []
    this.peerId = null
    this.setInfo({ ...IDLE, endReason })
    // Efface le motif de fin après quelques secondes (affichage éphémère).
    if (endReason) {
      setTimeout(() => {
        if (this.info.status === 'idle' && this.info.endReason === endReason) {
          this.setInfo({ endReason: null })
        }
      }, 4000)
    }
  }
}

export const callManager = new CallManager()

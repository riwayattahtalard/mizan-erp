import React, { useEffect, useRef, useState } from 'react'
import { Mic, MicOff, Phone, PhoneOff } from 'lucide-react'

import { callManager, CallInfo } from '../../services/callManager'
import {
  armNotificationPermission, clearIncomingCall, notifyIncomingCall, notifyMissedCall,
} from '../../services/callNotifications'

const END_LABELS: Record<string, string> = {
  rejected: 'Appel refusé',
  busy: 'Occupé',
  timeout: 'Pas de réponse',
  missed: 'Appel manqué',
  hangup: 'Appel terminé',
  connection_lost: 'Connexion perdue',
  mic_error: 'Micro inaccessible',
}

const formatElapsed = (startedAt: number): string => {
  const total = Math.floor((Date.now() - startedAt) / 1000)
  const m = Math.floor(total / 60)
  const s = total % 60
  return `${m}:${String(s).padStart(2, '0')}`
}

/** Sonnerie générée en WebAudio (aucun fichier embarqué) : bien audible à
 * l'arrivée d'un appel, discrète pour la tonalité côté appelant. */
const useRingtone = (playing: boolean, incoming: boolean) => {
  useEffect(() => {
    if (!playing) return
    let ctx: AudioContext | null = null
    let interval: ReturnType<typeof setInterval> | null = null
    try {
      ctx = new AudioContext()
      const beep = () => {
        if (!ctx) return
        const osc = ctx.createOscillator()
        const gain = ctx.createGain()
        osc.frequency.value = incoming ? 880 : 440
        gain.gain.setValueAtTime(incoming ? 0.3 : 0.08, ctx.currentTime)
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4)
        osc.connect(gain).connect(ctx.destination)
        osc.start()
        osc.stop(ctx.currentTime + 0.4)
      }
      beep()
      interval = setInterval(beep, incoming ? 1200 : 2000)
    } catch {
      // pas d'audio disponible : sonnerie visuelle uniquement
    }
    return () => {
      if (interval) clearInterval(interval)
      ctx?.close().catch(() => undefined)
    }
  }, [playing, incoming])
}

const CallOverlay: React.FC = () => {
  const [info, setInfo] = useState<CallInfo>(callManager.info)
  const [, forceTick] = useState(0)
  const tickTimer = useRef<ReturnType<typeof setInterval> | null>(null)

  useEffect(() => callManager.subscribe(setInfo), [])
  useEffect(() => armNotificationPermission(), [])

  // Notifications navigateur : l'onglet peut être en arrière-plan.
  const previous = useRef<CallInfo>(info)
  useEffect(() => {
    const before = previous.current
    previous.current = info
    if (info.status === 'incoming' && before.status !== 'incoming') {
      notifyIncomingCall(info.peerName, info.callId)
    } else if (before.status === 'incoming' && info.status !== 'incoming') {
      clearIncomingCall()
      // Sans réponse (délai écoulé, l'appelant a raccroché) ; un refus
      // volontaire n'a pas de motif de fin.
      if (info.status === 'idle' && info.endReason) notifyMissedCall(before.peerName, before.callId)
    }
  }, [info])
  useEffect(() => () => clearIncomingCall(), [])

  // Chronomètre de l'appel actif.
  useEffect(() => {
    if (info.status === 'active') {
      tickTimer.current = setInterval(() => forceTick((n) => n + 1), 1000)
      return () => {
        if (tickTimer.current) clearInterval(tickTimer.current)
      }
    }
  }, [info.status])

  useRingtone(info.status === 'incoming' || info.status === 'outgoing', info.status === 'incoming')

  if (info.status === 'idle') {
    if (!info.endReason) return null
    return (
      <div className="fixed bottom-6 right-6 z-[60] px-4 py-2 rounded-lg bg-gray-900 text-white text-sm shadow-lg">
        {END_LABELS[info.endReason] || 'Appel terminé'}
      </div>
    )
  }

  return (
    <div className="fixed bottom-6 right-6 z-[60] w-72 rounded-2xl bg-gray-900 text-white shadow-2xl p-5">
      <div className="text-center mb-4">
        <div className="mx-auto w-14 h-14 rounded-full bg-brand-600 flex items-center justify-center mb-2">
          <Phone className={`w-6 h-6 ${info.status !== 'active' ? 'animate-pulse' : ''}`} />
        </div>
        <p className="font-semibold truncate">{info.peerName || 'Appel'}</p>
        <p className="text-xs text-gray-300 mt-0.5">
          {info.status === 'incoming' && 'Appel entrant…'}
          {info.status === 'outgoing' && 'Appel en cours…'}
          {info.status === 'active' && info.startedAt && formatElapsed(info.startedAt)}
        </p>
      </div>

      <div className="flex items-center justify-center gap-4">
        {info.status === 'incoming' && (
          <>
            <button
              onClick={() => callManager.reject()}
              className="p-3.5 rounded-full bg-red-600 hover:bg-red-700"
              title="Refuser"
            >
              <PhoneOff className="w-5 h-5" />
            </button>
            <button
              onClick={() => callManager.accept()}
              className="p-3.5 rounded-full bg-green-600 hover:bg-green-700 animate-bounce"
              title="Répondre"
            >
              <Phone className="w-5 h-5" />
            </button>
          </>
        )}

        {info.status === 'outgoing' && (
          <button
            onClick={() => callManager.hangup('cancelled')}
            className="p-3.5 rounded-full bg-red-600 hover:bg-red-700"
            title="Annuler"
          >
            <PhoneOff className="w-5 h-5" />
          </button>
        )}

        {info.status === 'active' && (
          <>
            <button
              onClick={() => callManager.toggleMute()}
              className={`p-3.5 rounded-full ${info.muted ? 'bg-yellow-500 hover:bg-yellow-600' : 'bg-gray-700 hover:bg-gray-600'}`}
              title={info.muted ? 'Réactiver le micro' : 'Couper le micro'}
            >
              {info.muted ? <MicOff className="w-5 h-5" /> : <Mic className="w-5 h-5" />}
            </button>
            <button
              onClick={() => callManager.hangup()}
              className="p-3.5 rounded-full bg-red-600 hover:bg-red-700"
              title="Raccrocher"
            >
              <PhoneOff className="w-5 h-5" />
            </button>
          </>
        )}
      </div>
    </div>
  )
}

export default CallOverlay

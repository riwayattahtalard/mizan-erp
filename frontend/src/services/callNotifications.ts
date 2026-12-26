/**
 * Notifications d'appel côté navigateur : l'appelé doit être prévenu même
 * quand l'onglet Mizan est en arrière-plan ou la fenêtre réduite (la fenêtre
 * d'appel seule ne se voit que dans l'onglet actif).
 *
 * - notification système « Appel entrant » (reste affichée jusqu'au clic,
 *   qui ramène sur l'onglet), fermée dès qu'on décroche ou que l'appel finit ;
 * - titre de l'onglet qui clignote pendant la sonnerie ;
 * - notification « Appel manqué » si personne n'a répondu.
 *
 * Les navigateurs n'autorisent la demande de permission qu'après un geste de
 * l'utilisateur : on la pose au premier clic/touche dans l'application.
 */

const supported = (): boolean => typeof window !== 'undefined' && 'Notification' in window

const pageInBackground = (): boolean =>
  document.visibilityState === 'hidden' || !document.hasFocus()

let current: Notification | null = null
let titleTimer: ReturnType<typeof setInterval> | null = null
let savedTitle: string | null = null

/** Demande la permission au premier geste de l'utilisateur (une seule fois). */
export function armNotificationPermission(): () => void {
  if (!supported() || Notification.permission !== 'default') return () => undefined
  const ask = () => {
    cleanup()
    if (Notification.permission === 'default') {
      Notification.requestPermission().catch(() => undefined)
    }
  }
  const cleanup = () => {
    window.removeEventListener('pointerdown', ask)
    window.removeEventListener('keydown', ask)
  }
  window.addEventListener('pointerdown', ask, { once: true })
  window.addEventListener('keydown', ask, { once: true })
  return cleanup
}

function notify(title: string, body: string, tag: string, sticky: boolean): Notification | null {
  if (!supported() || Notification.permission !== 'granted') return null
  try {
    const n = new Notification(title, { body, tag, requireInteraction: sticky, icon: '/mizan-mark.svg' })
    n.onclick = () => {
      window.focus()
      n.close()
    }
    return n
  } catch {
    return null // ex. navigateur mobile qui exige un service worker
  }
}

function startTitleBlink(peerName: string) {
  stopTitleBlink()
  savedTitle = document.title
  const alert = `📞 Appel de ${peerName || 'un collègue'}`
  let on = false
  titleTimer = setInterval(() => {
    on = !on
    document.title = on ? alert : (savedTitle ?? '')
  }, 1000)
  document.title = alert
}

function stopTitleBlink() {
  if (titleTimer) clearInterval(titleTimer)
  titleTimer = null
  if (savedTitle !== null) document.title = savedTitle
  savedTitle = null
}

/** Appel entrant : notification système si la page n'est pas au premier plan. */
export function notifyIncomingCall(peerName: string, callId: string | null) {
  startTitleBlink(peerName)
  if (pageInBackground()) {
    current?.close()
    current = notify('Appel entrant', `${peerName || 'Un collègue'} vous appelle`, `call-${callId ?? ''}`, true)
  }
}

/** Fin de sonnerie (décroché, refusé, raccroché…) : on retire tout. */
export function clearIncomingCall() {
  stopTitleBlink()
  current?.close()
  current = null
}

/** Appel resté sans réponse : trace visible même si l'on était absent. */
export function notifyMissedCall(peerName: string, callId: string | null) {
  if (pageInBackground()) {
    notify('Appel manqué', `${peerName || 'Un collègue'} a essayé de vous appeler`, `missed-${callId ?? ''}`, false)
  }
}

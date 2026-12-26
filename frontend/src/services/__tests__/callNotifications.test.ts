import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  armNotificationPermission, clearIncomingCall, notifyIncomingCall, notifyMissedCall,
} from '../callNotifications'

class FakeNotification {
  static permission: NotificationPermission = 'granted'
  static requestPermission = vi.fn(async () => 'granted' as NotificationPermission)
  static created: FakeNotification[] = []
  closed = false
  onclick: (() => void) | null = null
  constructor(public title: string, public options: NotificationOptions) {
    FakeNotification.created.push(this)
  }
  close() { this.closed = true }
}

const setBackground = (background: boolean) => {
  vi.spyOn(document, 'hasFocus').mockReturnValue(!background)
}

beforeEach(() => {
  FakeNotification.created = []
  FakeNotification.permission = 'granted'
  FakeNotification.requestPermission.mockClear()
  vi.stubGlobal('Notification', FakeNotification)
  document.title = 'Mizan'
})

afterEach(() => {
  clearIncomingCall()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('notifications d’appel', () => {
  it('notifie un appel entrant quand l’onglet est en arrière-plan, puis la retire', () => {
    setBackground(true)
    notifyIncomingCall('Agent Nord', 'c1')
    expect(FakeNotification.created).toHaveLength(1)
    const n = FakeNotification.created[0]
    expect(n.title).toBe('Appel entrant')
    expect(n.options.body).toBe('Agent Nord vous appelle')
    expect(n.options.requireInteraction).toBe(true)
    expect(document.title).toBe('📞 Appel de Agent Nord')

    clearIncomingCall()
    expect(n.closed).toBe(true)
    expect(document.title).toBe('Mizan')
  })

  it('pas de notification système quand l’onglet est au premier plan (la fenêtre d’appel suffit)', () => {
    setBackground(false)
    notifyIncomingCall('Agent Nord', 'c1')
    expect(FakeNotification.created).toHaveLength(0)
    expect(document.title).toBe('📞 Appel de Agent Nord')
  })

  it('rien sans permission accordée', () => {
    FakeNotification.permission = 'denied'
    setBackground(true)
    notifyIncomingCall('Agent Nord', 'c1')
    notifyMissedCall('Agent Nord', 'c1')
    expect(FakeNotification.created).toHaveLength(0)
  })

  it('appel manqué en arrière-plan', () => {
    setBackground(true)
    notifyMissedCall('Agent Nord', 'c1')
    expect(FakeNotification.created[0].title).toBe('Appel manqué')
    expect(FakeNotification.created[0].options.requireInteraction).toBe(false)
  })

  it('demande la permission au premier geste, une seule fois', () => {
    FakeNotification.permission = 'default'
    armNotificationPermission()
    expect(FakeNotification.requestPermission).not.toHaveBeenCalled()
    window.dispatchEvent(new Event('pointerdown'))
    window.dispatchEvent(new Event('pointerdown'))
    expect(FakeNotification.requestPermission).toHaveBeenCalledTimes(1)
  })
})

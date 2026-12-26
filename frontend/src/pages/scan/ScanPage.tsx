import React, { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Html5Qrcode } from 'html5-qrcode'
import { QrCode, LogIn, LogOut, CheckCircle2, XCircle, Camera, CameraOff, Clock } from 'lucide-react'

import { apiService } from '../../services/api'

interface ScanResult {
  ok: boolean
  action?: 'check_in' | 'check_out' | 'already_done'
  client_name?: string
  duration_minutes?: number | null
  message?: string
}

const SCANNER_ID = 'qr-scanner-region'

const ScanPage: React.FC = () => {
  const { t } = useTranslation()
  const [scanning, setScanning] = useState(false)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<ScanResult | null>(null)
  const [manual, setManual] = useState('')
  const scannerRef = useRef<Html5Qrcode | null>(null)
  const lastScanRef = useRef<{ value: string; at: number }>({ value: '', at: 0 })

  const submit = async (identifier: string, force = false) => {
    if (!identifier.trim() || busy) return
    setBusy(true)
    try {
      const res = await apiService.scanClient(identifier.trim(), force)
      // Une autre visite est en cours -> confirmer avant de l'annuler.
      if (res.conflict) {
        setBusy(false)
        const ok = window.confirm(
          t('scan.conflict', { inProgress: res.in_progress_client, client: res.client_name }),
        )
        if (ok) await submit(identifier, true)
        return
      }
      setResult({ ok: true, action: res.action, client_name: res.client_name, duration_minutes: res.duration_minutes })
    } catch (e: any) {
      setResult({ ok: false, message: e?.response?.data?.error || t('scan.notFound') })
    } finally {
      setBusy(false)
    }
  }

  const onDecoded = (text: string) => {
    const now = Date.now()
    // Anti-rebond : ignore le même code scanné 2 fois en 3 s.
    if (text === lastScanRef.current.value && now - lastScanRef.current.at < 3000) return
    lastScanRef.current = { value: text, at: now }
    submit(text)
  }

  const startCamera = async () => {
    setResult(null)
    try {
      const qr = new Html5Qrcode(SCANNER_ID)
      scannerRef.current = qr
      await qr.start(
        { facingMode: 'environment' },
        { fps: 10, qrbox: { width: 220, height: 220 } },
        onDecoded,
        () => {},
      )
      setScanning(true)
    } catch {
      setScanning(false)
      setResult({ ok: false, message: t('scan.cameraUnavailable') })
    }
  }

  const stopCamera = async () => {
    try {
      if (scannerRef.current) {
        await scannerRef.current.stop()
        await scannerRef.current.clear()
      }
    } catch { /* ignore */ }
    scannerRef.current = null
    setScanning(false)
  }

  useEffect(() => () => { stopCamera() }, [])

  const actionLabel = (a?: string) =>
    a === 'check_in' ? t('scan.checkInDone') : a === 'check_out' ? t('scan.checkOutDone') : t('scan.alreadyDone')

  return (
    <div className="max-w-md mx-auto p-4 space-y-4">
      <div className="flex items-center gap-3">
        <QrCode className="w-7 h-7 text-brand-600" />
        <div>
          <h1 className="text-xl font-bold text-gray-900">{t('scan.title')}</h1>
          <p className="text-sm text-gray-500">{t('scan.subtitle')}</p>
        </div>
      </div>

      {/* Zone caméra */}
      <div className="bg-white border border-gray-200 rounded-xl p-3">
        <div id={SCANNER_ID} className="w-full rounded-lg overflow-hidden bg-gray-900 min-h-[240px] flex items-center justify-center text-gray-400">
          {!scanning && <span className="text-sm">{t('scan.cameraOff')}</span>}
        </div>
        <div className="mt-3 flex gap-2">
          {!scanning ? (
            <button onClick={startCamera} className="flex-1 inline-flex items-center justify-center gap-2 px-4 py-3 bg-brand-600 text-white rounded-lg hover:bg-brand-700">
              <Camera className="w-5 h-5" /> {t('scan.startCamera')}
            </button>
          ) : (
            <button onClick={stopCamera} className="flex-1 inline-flex items-center justify-center gap-2 px-4 py-3 bg-gray-700 text-white rounded-lg hover:bg-gray-800">
              <CameraOff className="w-5 h-5" /> {t('scan.stop')}
            </button>
          )}
        </div>
      </div>

      {/* Résultat */}
      {result && (
        <div className={`rounded-xl p-4 border ${result.ok ? 'bg-green-50 border-green-200' : 'bg-red-50 border-red-200'}`}>
          {result.ok ? (
            <div className="flex items-start gap-3">
              {result.action === 'check_in' ? <LogIn className="w-6 h-6 text-green-600 mt-0.5" />
                : result.action === 'check_out' ? <LogOut className="w-6 h-6 text-green-600 mt-0.5" />
                : <CheckCircle2 className="w-6 h-6 text-green-600 mt-0.5" />}
              <div>
                <div className="font-semibold text-gray-900">{actionLabel(result.action)}</div>
                <div className="text-sm text-gray-700">{result.client_name}</div>
                {result.action === 'check_out' && result.duration_minutes != null && (
                  <div className="text-sm text-gray-700 flex items-center gap-1 mt-1">
                    <Clock className="w-4 h-4" /> {t('scan.duration')} {Math.floor(result.duration_minutes / 60)}h {result.duration_minutes % 60}min
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="flex items-start gap-3">
              <XCircle className="w-6 h-6 text-red-600 mt-0.5" />
              <div className="text-sm text-red-700">{result.message}</div>
            </div>
          )}
        </div>
      )}

      {/* Saisie manuelle (secours) */}
      <div className="bg-white border border-gray-200 rounded-xl p-3">
        <label className="text-sm text-gray-600">{t('scan.manualLabel')}</label>
        <div className="flex gap-2 mt-1">
          <input
            value={manual}
            onChange={(e) => setManual(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && (submit(manual), setManual(''))}
            placeholder={t('scan.manualPlaceholder')}
            className="input flex-1"
          />
          <button
            onClick={() => { submit(manual); setManual('') }}
            disabled={busy || !manual.trim()}
            className="px-4 py-2 bg-gray-800 text-white rounded-lg hover:bg-gray-900 disabled:opacity-50"
          >
            {t('scan.validate')}
          </button>
        </div>
      </div>
    </div>
  )
}

export default ScanPage

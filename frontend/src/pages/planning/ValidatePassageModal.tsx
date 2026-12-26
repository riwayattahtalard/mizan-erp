import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from 'react-hot-toast'
import { X, CheckCircle2 } from 'lucide-react'

import { apiService } from '../../services/api'
import { formatDate } from '../../utils/date'

interface Props {
  passage: any
  onClose: () => void
  onSaved: () => void
}

// Fin par défaut = heure de fin prévue, sinon début + 1 h (même règle que le serveur).
const defaultEnd = (start: string, end?: string) => {
  if (end) return end.slice(0, 5)
  const [h, m] = (start || '08:00').split(':').map(Number)
  return `${String(Math.min(23, h + 1)).padStart(2, '0')}:${String(m || 0).padStart(2, '0')}`
}

const ValidatePassageModal: React.FC<Props> = ({ passage, onClose, onSaved }) => {
  const { t } = useTranslation()
  const [checkIn, setCheckIn] = useState((passage.start_time || '08:00').slice(0, 5))
  const [checkOut, setCheckOut] = useState(defaultEnd(passage.start_time, passage.end_time))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const save = async () => {
    setSaving(true); setError('')
    try {
      await apiService.adminValidateAppointment(passage.id, { check_in: checkIn, check_out: checkOut })
      toast.success(t('passages.validate.success'))
      onSaved()
    } catch (e: any) {
      setError(e?.response?.data?.error || t('passages.validate.error'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-md" onClick={e => e.stopPropagation()}>
        <div className="flex items-start justify-between px-5 py-4 border-b border-gray-100">
          <div>
            <h3 className="font-semibold text-gray-900 flex items-center gap-2">
              <CheckCircle2 className="w-5 h-5 text-green-600" />{t('passages.validate.title')}
            </h3>
            <p className="text-sm text-gray-500 mt-0.5">
              {passage.client_name}{passage.site_name ? ` · ${passage.site_name}` : ''} — {formatDate(passage.date)} · {passage.agent_name}
            </p>
          </div>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>

        <div className="px-5 py-4 space-y-3">
          <p className="text-xs text-gray-500">{t('passages.validate.hint')}</p>
          <div className="grid grid-cols-2 gap-3">
            <label className="text-sm">
              <span className="label">{t('passages.validate.checkIn')}</span>
              <input type="time" value={checkIn} onChange={e => setCheckIn(e.target.value)} className="input" />
            </label>
            <label className="text-sm">
              <span className="label">{t('passages.validate.checkOut')}</span>
              <input type="time" value={checkOut} onChange={e => setCheckOut(e.target.value)} className="input" />
            </label>
          </div>
          {error && <p className="text-sm text-red-600">{error}</p>}
        </div>

        <div className="flex justify-end gap-2 px-5 py-4 border-t border-gray-100">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border border-gray-300 text-gray-700 text-sm font-medium hover:bg-gray-50">{t('passages.validate.cancel')}</button>
          <button onClick={save} disabled={saving || !checkIn || !checkOut} className="px-4 py-2 rounded-lg bg-green-600 text-white text-sm font-medium hover:bg-green-700 disabled:opacity-50">
            {t('passages.validate.confirm')}
          </button>
        </div>
      </div>
    </div>
  )
}

export default ValidatePassageModal

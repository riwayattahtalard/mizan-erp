import React, { useEffect, useState } from 'react'
import { QrCode, Download } from 'lucide-react'

import { apiService } from '../../../services/api'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'

interface Props {
  siteId: number
  siteName?: string
}

// QR code du site (encode « SITE-<id> »), scanné par l'agent au pointage.
const SiteQrCode: React.FC<Props> = ({ siteId, siteName }) => {
  const [url, setUrl] = useState<string>('')
  const [identifier, setIdentifier] = useState<string>('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  useEffect(() => {
    let revoked = ''
    let active = true
    setLoading(true)
    setError(false)
    apiService
      .getSiteQrCode(siteId)
      .then(({ url, identifier }) => {
        if (!active) { window.URL.revokeObjectURL(url); return }
        revoked = url
        setUrl(url)
        setIdentifier(identifier)
      })
      .catch(() => active && setError(true))
      .finally(() => active && setLoading(false))
    return () => {
      active = false
      if (revoked) window.URL.revokeObjectURL(revoked)
    }
  }, [siteId])

  const download = () => {
    if (!url) return
    const a = document.createElement('a')
    a.href = url
    a.download = `qrcode_site_${(siteName || 'site').replace(/[^\w\-]+/g, '_')}.png`
    document.body.appendChild(a)
    a.click()
    a.remove()
  }

  return (
    <div className="card">
      <div className="card-header flex items-center justify-between">
        <h3 className="text-lg font-medium flex items-center gap-2">
          <QrCode className="h-5 w-5 text-brand-600" /> QR Code
        </h3>
      </div>
      <div className="card-content flex flex-col items-center gap-3">
        {loading ? (
          <div className="py-8"><LoadingSpinner /></div>
        ) : error ? (
          <p className="text-sm text-gray-400 py-6">QR code indisponible.</p>
        ) : (
          <>
            <img src={url} alt="QR Code site" className="w-40 h-40 border border-gray-200 rounded-lg p-2" />
            <div className="text-center">
              <div className="text-xs text-gray-500">Code site</div>
              <div className="font-mono font-medium text-gray-900">{identifier || '—'}</div>
            </div>
            <button
              type="button"
              onClick={download}
              className="inline-flex items-center gap-2 px-3 py-2 text-sm border border-gray-300 rounded-lg hover:bg-gray-50"
            >
              <Download className="h-4 w-4" /> Télécharger
            </button>
          </>
        )}
      </div>
    </div>
  )
}

export default SiteQrCode

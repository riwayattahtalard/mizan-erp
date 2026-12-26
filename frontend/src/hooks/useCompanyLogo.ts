import { useEffect, useState } from 'react'

import { useAppSelector } from '../store'
import apiService from '../services/api'

/**
 * Logo de la société courante, en URL d'objet utilisable dans un <img>.
 * Les médias sont protégés par JWT : un <img src> ne peut pas les lire
 * directement, on les récupère en blob authentifié. `null` sans logo.
 */
export function useCompanyLogo(): string | null {
  const { currentCompany } = useAppSelector((state) => state.company)
  const rawLogo = (currentCompany as any)?.logo
  const [logoUrl, setLogoUrl] = useState<string | null>(null)

  useEffect(() => {
    let objectUrl: string | null = null
    let cancelled = false
    if (rawLogo && typeof rawLogo === 'string') {
      let path: string
      try {
        path = new URL(rawLogo).pathname
      } catch {
        path = rawLogo.startsWith('/') ? rawLogo : `/${rawLogo}`
      }
      apiService
        .fetchProtectedMedia(`/api/v1${path}`)
        .then((url) => {
          if (cancelled) { URL.revokeObjectURL(url); return }
          objectUrl = url
          setLogoUrl(url)
        })
        .catch(() => setLogoUrl(null))
    } else {
      setLogoUrl(null)
    }
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [rawLogo])

  return logoUrl
}

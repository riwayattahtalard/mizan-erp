import React, { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { MapPin, Crosshair, X } from 'lucide-react'

// Sélecteur de position : clic sur la carte OU saisie lat/lng.
// Réutilisable pour un site ou un client (siège). Émet (lat, lng) | (null,null).
interface Props {
  lat: number | null
  lng: number | null
  onChange: (lat: number | null, lng: number | null) => void
}

const LocationPicker: React.FC<Props> = ({ lat, lng, onChange }) => {
  const { t } = useTranslation()
  const divRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)
  const markerRef = useRef<L.Marker | null>(null)

  const setMarker = (la: number, ln: number, center = false) => {
    const map = mapRef.current
    if (!map) return
    if (!markerRef.current) markerRef.current = L.marker([la, ln]).addTo(map)
    else markerRef.current.setLatLng([la, ln])
    if (center) map.setView([la, ln], Math.max(map.getZoom(), 12))
  }

  useEffect(() => {
    if (!divRef.current || mapRef.current) return
    const start: [number, number] = lat != null && lng != null ? [lat, lng] : [34.0, 9.5]
    mapRef.current = L.map(divRef.current).setView(start, lat != null ? 12 : 6)
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap', maxZoom: 19 }).addTo(mapRef.current)
    mapRef.current.on('click', (e: L.LeafletMouseEvent) => {
      const la = Number(e.latlng.lat.toFixed(8))
      const ln = Number(e.latlng.lng.toFixed(8))
      setMarker(la, ln)
      onChange(la, ln)
    })
    if (lat != null && lng != null) setMarker(lat, lng)
    return () => { mapRef.current?.remove(); mapRef.current = null; markerRef.current = null }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Synchronise le marqueur si les valeurs changent depuis les inputs.
  useEffect(() => {
    if (lat != null && lng != null) setMarker(lat, lng, true)
    else if (markerRef.current && mapRef.current) { mapRef.current.removeLayer(markerRef.current); markerRef.current = null }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lat, lng])

  const useMyPosition = () => {
    if (!navigator.geolocation) return
    navigator.geolocation.getCurrentPosition((pos) => {
      onChange(Number(pos.coords.latitude.toFixed(8)), Number(pos.coords.longitude.toFixed(8)))
    })
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <div>
          <label className="block text-xs text-gray-500 mb-1">{t('common.latitude', 'Latitude')}</label>
          <input type="number" step="any" value={lat ?? ''} placeholder="36.8065"
            onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value), lng)}
            className="w-36 rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm" />
        </div>
        <div>
          <label className="block text-xs text-gray-500 mb-1">{t('common.longitude', 'Longitude')}</label>
          <input type="number" step="any" value={lng ?? ''} placeholder="10.1815"
            onChange={(e) => onChange(lat, e.target.value === '' ? null : Number(e.target.value))}
            className="w-36 rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm" />
        </div>
        <button type="button" onClick={useMyPosition}
          className="inline-flex items-center gap-1 rounded-md border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm hover:bg-gray-50 dark:hover:bg-gray-800">
          <Crosshair className="h-4 w-4" /> {t('common.myPosition', 'Ma position')}
        </button>
        {lat != null && lng != null && (
          <button type="button" onClick={() => onChange(null, null)}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm text-red-600 hover:bg-gray-50 dark:hover:bg-gray-800">
            <X className="h-4 w-4" /> {t('common.clear', 'Effacer')}
          </button>
        )}
      </div>
      <p className="flex items-center gap-1 text-xs text-gray-500"><MapPin className="h-3.5 w-3.5" /> {t('common.clickMapHint', 'Cliquez sur la carte pour placer le point.')}</p>
      <div ref={divRef} className="h-64 w-full overflow-hidden rounded-lg border border-gray-200 dark:border-gray-700" />
    </div>
  )
}

export default LocationPicker

import React, { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { MapPin, Route as RouteIcon, RotateCcw, TrendingDown, Clock, Users, Building2, CalendarCheck } from 'lucide-react'

import { apiService } from '../../../services/api'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import PageTabs from '../../../components/navigation/PageTabs'

const SOURCE_COLOR: Record<string, string> = { gps: '#16a34a', region: '#f59e0b', manual: '#2563eb', '': '#6b7280' }
const SOURCE_LABEL: Record<string, string> = { gps: 'GPS précis', region: 'Région (approx.)', manual: 'Saisie', '': 'Inconnue' }
const ROUTE_COLORS = ['#2563eb', '#16a34a', '#dc2626', '#9333ea', '#ea580c', '#0891b2', '#ca8a04', '#db2777']

type GeoPoints = Awaited<ReturnType<typeof apiService.getGeoPoints>>
type OptimizeResult = Awaited<ReturnType<typeof apiService.optimizeRoute>>

const ONGLETS = [{ label: 'Liste des sites', href: '/sites' }, { label: 'Carte & tournées', href: '/carte' }]

const SitesMap: React.FC = () => {
  const { t } = useTranslation()
  const mapDivRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)
  const layerRef = useRef<L.LayerGroup | null>(null)
  const routeLayerRef = useRef<L.LayerGroup | null>(null)

  const [result, setResult] = useState<OptimizeResult | null>(null)
  const [optimizing, setOptimizing] = useState(false)
  const [numAgents, setNumAgents] = useState(1)
  const [agentId, setAgentId] = useState<number | ''>('')
  const [day, setDay] = useState('')
  const [applying, setApplying] = useState(false)

  const applyToPlanning = async () => {
    if (!agentId || !day) return
    setApplying(true)
    try {
      const r = await apiService.applyRoute(agentId, day)
      toast.success(r.message || t('sites.map.applied', 'Ordre appliqué au planning.'))
    } catch (e: any) {
      toast.error(e?.response?.data?.error || t('errors.generic'))
    } finally {
      setApplying(false)
    }
  }

  const { data, isLoading } = useQuery<GeoPoints>({ queryKey: ['geo-points'], queryFn: () => apiService.getGeoPoints() })
  const { data: agentsRaw } = useQuery({ queryKey: ['agents'], queryFn: () => apiService.getAgents() })
  const agents: any[] = Array.isArray(agentsRaw) ? agentsRaw : (agentsRaw?.results ?? [])

  // Nombre d'équipes = nombre réel d'équipes, borné par le nombre de points.
  const teamCount = agents.length || 1
  const maxAgents = Math.max(1, Math.min(teamCount, data?.located ?? 1))

  const runOptimize = async () => {
    setOptimizing(true)
    try {
      const opts: any = { numAgents }
      if (agentId && day) { opts.agent = agentId; opts.date = day }
      else if (data) { opts.points = data.points.map((p) => ({ type: p.type, id: p.id })) }
      setResult(await apiService.optimizeRoute(opts))
    } catch (e: any) {
      toast.error(e?.response?.data?.error || t('errors.generic'))
    } finally {
      setOptimizing(false)
    }
  }

  const clearRoute = () => { setResult(null); routeLayerRef.current?.clearLayers() }

  useEffect(() => {
    if (!mapDivRef.current || mapRef.current) return
    mapRef.current = L.map(mapDivRef.current).setView([34.0, 9.5], 6)
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap', maxZoom: 19 }).addTo(mapRef.current)
    layerRef.current = L.layerGroup().addTo(mapRef.current)
    routeLayerRef.current = L.layerGroup().addTo(mapRef.current)
    return () => { mapRef.current?.remove(); mapRef.current = null }
  }, [])

  // Points d'intervention : rond = site, carré = siège client ; couleur = provenance.
  useEffect(() => {
    const map = mapRef.current, layer = layerRef.current
    if (!map || !layer || !data) return
    layer.clearLayers()
    const pts: [number, number][] = []
    for (const p of data.points) {
      const color = SOURCE_COLOR[p.geo_source] ?? SOURCE_COLOR['']
      const typeLabel = p.type === 'site' ? 'Site' : 'Siège client'
      let marker: L.Layer
      if (p.type === 'site') {
        marker = L.circleMarker([p.lat, p.lng], { radius: 6, color, fillColor: color, fillOpacity: 0.85, weight: 1 })
      } else {
        marker = L.marker([p.lat, p.lng], {
          icon: L.divIcon({ className: '', iconSize: [14, 14], iconAnchor: [7, 7],
            html: `<div style="width:12px;height:12px;background:${color};border:2px solid #fff;box-shadow:0 1px 2px rgba(0,0,0,.4)"></div>` }),
        })
      }
      const clientLine = p.client && p.type === 'site' ? `<br>${t('sites.map.client', 'Client')} : ${p.client}` : ''
      marker.bindPopup(`<strong>${p.label || '—'}</strong><br>${typeLabel} · ${SOURCE_LABEL[p.geo_source] || ''}${clientLine}`).addTo(layer)
      pts.push([p.lat, p.lng])
    }
    if (pts.length && !result) map.fitBounds(L.latLngBounds(pts).pad(0.2))
  }, [data, result])

  // Tournées optimisées : polyline colorée + marqueurs numérotés par agent.
  useEffect(() => {
    const map = mapRef.current, layer = routeLayerRef.current
    if (!map || !layer) return
    layer.clearLayers()
    if (!result) return
    const all: [number, number][] = []
    result.routes.forEach((r, ri) => {
      const color = ROUTE_COLORS[ri % ROUTE_COLORS.length]
      const pts: [number, number][] = r.stops.map((s) => [s.lat, s.lng])
      if (pts.length > 1) L.polyline(pts, { color, weight: 3, opacity: 0.85 }).addTo(layer)
      r.stops.forEach((s) => {
        L.marker([s.lat, s.lng], {
          icon: L.divIcon({ className: '', iconSize: [22, 22], iconAnchor: [11, 11],
            html: `<div style="background:${color};color:#fff;border-radius:9999px;width:22px;height:22px;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;border:2px solid #fff;box-shadow:0 1px 3px rgba(0,0,0,.4)">${s.sequence}</div>` }),
        }).bindPopup(`<strong>#${s.sequence} — ${s.label || '—'}</strong><br>${s.type === 'site' ? 'Site' : 'Siège'}${s.client ? ' · ' + s.client : ''} · ${t('sites.map.team', 'Équipe')} ${r.vehicle}`).addTo(layer)
        all.push([s.lat, s.lng])
      })
    })
    if (all.length) map.fitBounds(L.latLngBounds(all).pad(0.2))
  }, [result])

  const Stat: React.FC<{ label: string; value: number | string; tone?: string; icon?: any }> = ({ label, value, tone, icon: Icon }) => (
    <div className="rounded-xl border border-gray-200 dark:border-gray-700 p-3">
      <div className="flex items-center gap-1.5 text-xs text-gray-500">{Icon && <Icon className="h-3.5 w-3.5" />}{label}</div>
      <div className={`mt-0.5 text-xl font-bold ${tone || 'text-gray-900 dark:text-white'}`}>{value}</div>
    </div>
  )

  const coverage = data && data.total ? Math.round((data.located / data.total) * 100) : 0

  return (
    <div className="space-y-4">
      <PageTabs tabs={ONGLETS} />
      <div className="flex items-center gap-2">
        <MapPin className="h-6 w-6 text-brand-600" />
        <h1 className="text-xl font-bold text-gray-900 dark:text-white">{t('sites.map.title', 'Carte des points d’intervention')}</h1>
      </div>

      {data && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Stat label={t('sites.map.located', 'Géolocalisés')} value={`${data.located} / ${data.total}`} tone="text-brand-600" icon={MapPin} />
          <Stat label={t('sites.map.coverage', 'Couverture')} value={`${coverage}%`} />
          <Stat label={t('sites.map.sitesLoc', 'Sites')} value={data.sites.located} icon={MapPin} />
          <Stat label={t('sites.map.hqLoc', 'Sièges clients')} value={data.contacts.located} icon={Building2} />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-500">
        <span>● {t('sites.map.legendSite', 'Site')}</span>
        <span>■ {t('sites.map.legendHq', 'Siège client')}</span>
        <span><span className="inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: SOURCE_COLOR.gps }} /> {t('sites.map.gps', 'GPS précis')}</span>
        <span><span className="inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: SOURCE_COLOR.region }} /> {t('sites.map.region', 'Région (approx.)')}</span>
      </div>

      {data && data.located >= 2 && (
        <div className="flex flex-wrap items-end gap-3 rounded-xl border border-gray-200 dark:border-gray-700 p-3">
          {/* Répartition entre équipes : seulement s'il y a au moins 2 équipes. */}
          {maxAgents > 1 && (
            <div>
              <label className="block text-xs text-gray-500 mb-1"><Users className="inline h-3.5 w-3.5 mr-1" />{t('sites.map.splitTeams', 'Répartir entre')}</label>
              <select value={numAgents} onChange={(e) => setNumAgents(Number(e.target.value))}
                className="rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm">
                {Array.from({ length: maxAgents }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n} {t('sites.map.agentsWord', 'équipe(s)')}</option>)}
              </select>
            </div>
          )}
          <div>
            <label className="block text-xs text-gray-500 mb-1">{t('sites.map.agentDay', "Journée d'un agent (option)")}</label>
            <select value={agentId} onChange={(e) => setAgentId(e.target.value ? Number(e.target.value) : '')}
              className="rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm">
              <option value="">{t('sites.map.allPoints', 'Tous les points')}</option>
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name || a.username}{a.region ? ` — ${a.region}` : ''}
                </option>
              ))}
            </select>
          </div>
          {agentId !== '' && (
            <div>
              <label className="block text-xs text-gray-500 mb-1">{t('sites.map.date', 'Date')}</label>
              <input type="date" value={day} onChange={(e) => setDay(e.target.value)}
                className="rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm" />
            </div>
          )}
          <button onClick={runOptimize} disabled={optimizing || (agentId !== '' && !day)}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60">
            <RouteIcon className="h-4 w-4" /> {optimizing ? t('sites.map.optimizing', 'Optimisation…') : t('sites.map.optimize', 'Optimiser la tournée')}
          </button>
          {result && (
            <button onClick={clearRoute} className="inline-flex items-center gap-1 rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm hover:bg-gray-50 dark:hover:bg-gray-800">
              <RotateCcw className="h-4 w-4" /> {t('sites.map.reset', 'Réinitialiser')}
            </button>
          )}
        </div>
      )}

      {result && (
        <div className="space-y-2 rounded-xl border border-brand-200 bg-brand-50 px-5 py-3 dark:border-brand-800 dark:bg-brand-800/40">
          <div className="flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-2">
              <RouteIcon className="h-5 w-5 text-brand-600" />
              <span className="font-semibold text-brand-800 dark:text-brand-200">{result.agents} {t('sites.map.agentsWord', 'agent(s)')} · {result.count} {t('sites.map.stops', 'arrêts')}</span>
            </div>
            <div className="text-sm text-gray-700 dark:text-gray-300">
              {t('sites.map.optimizedDist', 'Optimisé')} : <strong>{result.optimized_km} km</strong>
              <span className="text-gray-400"> ({t('sites.map.was', 'avant')} {result.baseline_km} km)</span>
            </div>
            {result.saved_km > 0 && (
              <div className="inline-flex items-center gap-1 text-sm font-medium text-green-700 dark:text-green-400"><TrendingDown className="h-4 w-4" /> −{result.saved_km} km ({result.saved_pct}%)</div>
            )}
            <div className="inline-flex items-center gap-1 text-sm text-gray-600 dark:text-gray-300"><Clock className="h-4 w-4" /> ≈ {result.optimized_minutes} min</div>
            <span className="text-xs text-gray-400">{result.distance_source === 'osrm' ? t('sites.map.roadDist', 'distances routières (OSRM)') : t('sites.map.asCrow', 'à vol d’oiseau')}</span>
            {agentId !== '' && day && (
              <button onClick={applyToPlanning} disabled={applying}
                className="ml-auto inline-flex items-center gap-1 rounded-lg bg-green-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-green-700 disabled:opacity-60">
                <CalendarCheck className="h-4 w-4" /> {applying ? t('sites.map.applying', 'Application…') : t('sites.map.apply', 'Appliquer au planning')}
              </button>
            )}
          </div>
          {result.skipped.length > 0 && (
            <div className="rounded-lg bg-amber-50 border border-amber-200 px-3 py-2 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
              ⚠ {result.skipped.length} {t('sites.map.skipped', 'passage(s) ignoré(s) — lieu non géolocalisé')} : {result.skipped.map((s) => s.label || `#${s.id}`).join(', ')}
            </div>
          )}
          {result.routes.length > 1 && (
            <div className="flex flex-wrap gap-2">
              {result.routes.map((r, ri) => (
                <span key={ri} className="inline-flex items-center gap-1 rounded-full bg-white/70 dark:bg-gray-800 px-2 py-0.5 text-xs">
                  <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: ROUTE_COLORS[ri % ROUTE_COLORS.length] }} />
                  {t('sites.map.agent', 'Agent')} {r.vehicle} : {r.stops.length} {t('sites.map.stops', 'arrêts')} · {r.km} km
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {data && data.unlocated > 0 && !result && (
        <p className="text-sm text-gray-500">
          {t('sites.map.hint', '{{n}} point(s) sans position. Elle se renseigne automatiquement au pointage GPS des agents, ou par géocodage des adresses.', { n: data.unlocated })}
        </p>
      )}

      <div className="relative overflow-hidden rounded-xl border border-gray-200 dark:border-gray-700" style={{ height: '56vh' }}>
        {isLoading && (<div className="absolute inset-0 z-[500] flex items-center justify-center bg-white/60 dark:bg-gray-900/60"><LoadingSpinner size="lg" /></div>)}
        <div ref={mapDivRef} className="h-full w-full" />
      </div>
    </div>
  )
}

export default SitesMap

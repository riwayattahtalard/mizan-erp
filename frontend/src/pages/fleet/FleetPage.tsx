import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { AlertTriangle, Car, ImagePlus, Paperclip, Plus, Receipt, Trash2, X } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import CommentThread from '../../components/comments/CommentThread'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

/**
 * Parc automobile.
 *
 * L'écran s'ouvre sur les échéances à traiter — assurance, visite technique,
 * vignette — parce que ce sont elles qui coûtent quand on les oublie. Les coûts
 * viennent ensuite : ils se lisent une fois par mois, les échéances tous les
 * jours.
 */

const NATURES = [
  { value: 'fuel', label: 'Carburant' },
  { value: 'maintenance', label: 'Entretien' },
  { value: 'repair', label: 'Réparation' },
  { value: 'insurance', label: 'Assurance' },
  { value: 'inspection', label: 'Visite technique' },
  { value: 'vignette', label: 'Vignette' },
  { value: 'fine', label: 'Amende' },
  { value: 'other', label: 'Autre' },
]

// Natures qui prolongent une échéance : la date de validité devient obligatoire,
// sinon on paie l'assurance et l'alerte reste rouge.
const RENOUVELLE = new Set(['insurance', 'inspection', 'vignette'])

const COULEUR_ETAT: Record<string, string> = {
  expired: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300',
  soon: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300',
  unknown: 'bg-gray-100 text-gray-600 dark:bg-ink-800 dark:text-gray-400',
  ok: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300',
}

const FleetPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [creation, setCreation] = useState(false)
  const [detail, setDetail] = useState<number | null>(null)
  const [form, setForm] = useState({
    registration: '', name: '', kind: 'van', fuel: 'diesel',
    insurance_expiry: '', inspection_expiry: '', vignette_expiry: '',
  })
  const [depense, setDepense] = useState({
    kind: 'fuel', date: new Date().toISOString().slice(0, 10),
    amount: '', odometer: '', liters: '', renews_until: '', note: '',
  })
  // Le justificatif se photographie au moment de la dépense : sans lui, le
  // montant n'est ni déductible ni défendable en contrôle.
  const [justificatif, setJustificatif] = useState<File | null>(null)

  const actif = Boolean(currentCompany)

  const syntheseQuery = useQuery({
    queryKey: ['fleet-summary', currentCompany?.id],
    queryFn: () => apiService.getFleetSummary(),
    enabled: actif,
  })
  const vehiculesQuery = useQuery<any[]>({
    queryKey: ['vehicles', currentCompany?.id],
    queryFn: () => apiService.getVehicles({ view: 'active' }),
    enabled: actif,
  })
  const evenementsQuery = useQuery<any[]>({
    queryKey: ['vehicle-events', detail],
    queryFn: () => apiService.getVehicleEvents(detail as number),
    enabled: Boolean(detail),
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['vehicles'] })
    queryClient.invalidateQueries({ queryKey: ['fleet-summary'] })
    queryClient.invalidateQueries({ queryKey: ['vehicle-events'] })
  }
  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const creer = useMutation({
    mutationFn: () => apiService.saveVehicle({
      ...form,
      insurance_expiry: form.insurance_expiry || null,
      inspection_expiry: form.inspection_expiry || null,
      vignette_expiry: form.vignette_expiry || null,
    }),
    onSuccess: () => {
      toast.success('Véhicule ajouté.')
      setForm({ registration: '', name: '', kind: 'van', fuel: 'diesel',
                insurance_expiry: '', inspection_expiry: '', vignette_expiry: '' })
      setCreation(false)
      rafraichir()
    },
    onError: echec,
  })

  const ajouterDepense = useMutation({
    mutationFn: () => apiService.createVehicleEvent({
      vehicle: detail, kind: depense.kind, date: depense.date,
      amount: depense.amount || '0',
      odometer: depense.odometer || null,
      liters: depense.liters || null,
      renews_until: depense.renews_until || null,
      note: depense.note,
      receipt: justificatif,
    }),
    onSuccess: () => {
      toast.success('Dépense enregistrée.')
      setDepense({ ...depense, amount: '', odometer: '', liters: '',
                   renews_until: '', note: '' })
      setJustificatif(null)
      rafraichir()
    },
    onError: echec,
  })

  // Les justificatifs sont servis derrière le JWT (/media/ est fermé en
  // production) : on récupère le fichier en blob avant de l'ouvrir.
  const ouvrirJustificatif = async (url: string) => {
    try {
      let chemin: string
      try { chemin = new URL(url).pathname } catch { chemin = url.startsWith('/') ? url : `/${url}` }
      const objet = await apiService.fetchProtectedMedia(`/api/v1${chemin}`)
      const fenetre = window.open(objet, '_blank')
      if (!fenetre) {
        // Ouverture bloquée par le navigateur : on retombe sur un téléchargement.
        const lien = document.createElement('a')
        lien.href = objet
        lien.download = url.split('/').pop() || 'justificatif'
        lien.click()
      }
    } catch {
      toast.error("Justificatif introuvable.")
    }
  }

  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteVehicle(id),
    onSuccess: () => { toast.success('Véhicule retiré.'); setDetail(null); rafraichir() },
    onError: echec,
  })

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour consulter son parc.
      </div>
    )
  }

  const synthese: any = syntheseQuery.data || {}
  const alertes: any[] = synthese.alerts || []
  const vehicules = vehiculesQuery.data || []
  const coutParVehicule: Record<number, any> = Object.fromEntries(
    (synthese.rows || []).map((r: any) => [r.vehicle_id, r]))

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Parc automobile</h1>
          <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
            Ce que roule coûte. Les échéances d'abord, les coûts ensuite.
          </p>
        </div>
        <Button onClick={() => setCreation((v) => !v)}>
          <Plus className="h-4 w-4 mr-1" /> Ajouter un véhicule
        </Button>
      </div>

      {alertes.length > 0 && (
        <div className="card">
          <div className="card-content">
            <h2 className="mb-2 flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              Échéances à traiter
            </h2>
            <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
              {alertes.map((a, i) => (
                <li key={i} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span>
                    <span className="font-medium text-gray-900 dark:text-white">
                      {a.vehicle_label}
                    </span>
                    <span className="ml-2 text-gray-500">{a.label}</span>
                  </span>
                  <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                    COULEUR_ETAT[a.status]}`}>
                    {a.status === 'expired'
                      ? `expirée depuis ${Math.abs(a.days_left)} j`
                      : `dans ${a.days_left} j`}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {creation && (
        <div className="card">
          <div className="card-content space-y-3">
            <h3 className="font-semibold text-gray-900 dark:text-white">Nouveau véhicule</h3>
            <div className="grid gap-3 sm:grid-cols-4">
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Immatriculation</span>
                <input className="input mt-1" placeholder="123 TU 4567" value={form.registration}
                       onChange={(e) => setForm({ ...form, registration: e.target.value })} />
              </label>
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Nom d'usage</span>
                <input className="input mt-1" placeholder="Fourgon Tunis" value={form.name}
                       onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </label>
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Type</span>
                <select className="input mt-1" value={form.kind}
                        onChange={(e) => setForm({ ...form, kind: e.target.value })}>
                  <option value="car">Voiture</option>
                  <option value="van">Fourgon</option>
                  <option value="truck">Camion</option>
                  <option value="motorcycle">Moto</option>
                  <option value="machine">Engin</option>
                </select>
              </label>
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Carburant</span>
                <select className="input mt-1" value={form.fuel}
                        onChange={(e) => setForm({ ...form, fuel: e.target.value })}>
                  <option value="diesel">Gasoil</option>
                  <option value="petrol">Essence</option>
                  <option value="hybrid">Hybride</option>
                  <option value="electric">Électrique</option>
                </select>
              </label>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              {[
                ['insurance_expiry', 'Assurance jusqu\'au'],
                ['inspection_expiry', 'Visite technique jusqu\'au'],
                ['vignette_expiry', 'Vignette jusqu\'au'],
              ].map(([champ, libelle]) => (
                <label key={champ} className="block">
                  <span className="text-sm text-gray-600 dark:text-gray-300">{libelle}</span>
                  <input className="input mt-1" type="date"
                         value={(form as any)[champ]}
                         onChange={(e) => setForm({ ...form, [champ]: e.target.value })} />
                </label>
              ))}
            </div>
            <div className="flex gap-2">
              <Button loading={creer.isPending} disabled={!form.registration.trim()}
                      onClick={() => creer.mutate()}>Enregistrer</Button>
              <Button variant="outline" onClick={() => setCreation(false)}>Annuler</Button>
            </div>
          </div>
        </div>
      )}

      {vehiculesQuery.isLoading ? <LoadingSpinner /> : vehicules.length === 0 ? (
        <div className="card">
          <div className="card-content text-center py-12">
            <Car className="h-10 w-10 mx-auto text-gray-400 mb-3" />
            <h3 className="font-medium text-gray-900 dark:text-white">Aucun véhicule</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
              Le véhicule est le deuxième poste de charge après les salaires, et le
              seul qui n'apparaît nulle part de façon consolidée.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {vehicules.map((v) => {
            const cout = coutParVehicule[v.id] || {}
            const ouvert = detail === v.id
            return (
              <div key={v.id} className="card">
                <div className="card-content space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h3 className="font-semibold text-gray-900 dark:text-white">
                        {v.label}
                        <span className="ml-2 text-xs font-normal text-gray-500">
                          {v.kind_display} · {v.odometer.toLocaleString('fr-TN')} km
                        </span>
                      </h3>
                      <p className="mt-1 flex flex-wrap gap-2">
                        {v.expiries.map((e: any) => (
                          <span key={e.field}
                                className={`rounded-full px-2 py-0.5 text-xs ${COULEUR_ETAT[e.status]}`}>
                            {e.label} : {e.date ? formatDate(e.date) : 'non renseignée'}
                          </span>
                        ))}
                      </p>
                      {cout.total_cost && (
                        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                          {formatDT(cout.total_cost)} sur la période
                          {cout.cost_per_km && ` · ${formatDT(cout.cost_per_km)} / km`}
                          {cout.consumption_per_100km && ` · ${cout.consumption_per_100km} L/100`}
                          {!cout.cost_per_km && cout.events > 0
                            && ' · coût kilométrique inconnu (deux relevés requis)'}
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 gap-2">
                      <Button variant="outline" size="sm"
                              onClick={() => setDetail(ouvert ? null : v.id)}>
                        {ouvert ? 'Masquer' : 'Dépenses'}
                      </Button>
                      <Button variant="ghost" size="sm" aria-label={`Retirer ${v.label}`}
                              onClick={() => {
                                if (window.confirm(`Retirer ${v.label} du parc ?`)) {
                                  supprimer.mutate(v.id)
                                }
                              }}>
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </div>

                  {ouvert && (
                    <div className="space-y-3 border-t border-mist-200 dark:border-ink-700 pt-3">
                      <div className="flex flex-wrap items-end gap-2">
                        <label className="block w-40">
                          <span className="text-xs text-gray-500 dark:text-gray-400">Nature</span>
                          <select className="input mt-1" value={depense.kind}
                                  onChange={(e) => setDepense({ ...depense, kind: e.target.value })}>
                            {NATURES.map((n) => <option key={n.value} value={n.value}>{n.label}</option>)}
                          </select>
                        </label>
                        <label className="block w-36">
                          <span className="text-xs text-gray-500 dark:text-gray-400">Date</span>
                          <input className="input mt-1" type="date" value={depense.date}
                                 onChange={(e) => setDepense({ ...depense, date: e.target.value })} />
                        </label>
                        <label className="block w-28">
                          <span className="text-xs text-gray-500 dark:text-gray-400">Montant</span>
                          <input className="input mt-1" type="number" step="0.001"
                                 value={depense.amount}
                                 onChange={(e) => setDepense({ ...depense, amount: e.target.value })} />
                        </label>
                        <label className="block w-32">
                          <span className="text-xs text-gray-500 dark:text-gray-400">Kilométrage</span>
                          <input className="input mt-1" type="number" value={depense.odometer}
                                 onChange={(e) => setDepense({ ...depense, odometer: e.target.value })} />
                        </label>
                        {depense.kind === 'fuel' && (
                          <label className="block w-24">
                            <span className="text-xs text-gray-500 dark:text-gray-400">Litres</span>
                            <input className="input mt-1" type="number" step="0.01"
                                   value={depense.liters}
                                   onChange={(e) => setDepense({ ...depense, liters: e.target.value })} />
                          </label>
                        )}
                        {RENOUVELLE.has(depense.kind) && (
                          <label className="block w-40">
                            <span className="text-xs text-gray-500 dark:text-gray-400">
                              Valable jusqu'au
                            </span>
                            <input className="input mt-1" type="date" value={depense.renews_until}
                                   onChange={(e) => setDepense({ ...depense, renews_until: e.target.value })} />
                          </label>
                        )}
                        {justificatif ? (
                          <span className="flex items-center gap-2 rounded-md border border-mist-200 dark:border-ink-700 px-2 py-1.5 text-xs">
                            <Paperclip className="h-4 w-4 text-gray-400 shrink-0" />
                            <span className="max-w-[10rem] truncate" title={justificatif.name}>
                              {justificatif.name}
                            </span>
                            <span className="text-gray-400">
                              {Math.round(justificatif.size / 1024)} Ko
                            </span>
                            <button type="button" title="Retirer le justificatif"
                                    className="text-gray-400 hover:text-red-500"
                                    onClick={() => setJustificatif(null)}>
                              <X className="h-4 w-4" />
                            </button>
                          </span>
                        ) : (
                          <label className="flex cursor-pointer items-center gap-1 rounded-md border border-dashed border-mist-300 dark:border-ink-600 px-2 py-2 text-xs text-gray-500 dark:text-gray-400 hover:border-brand-500">
                            <ImagePlus className="h-4 w-4" /> Justificatif
                            <input type="file" className="hidden"
                                   accept="image/*,application/pdf"
                                   onChange={(e) => setJustificatif(e.target.files?.[0] || null)} />
                          </label>
                        )}
                        <Button size="md" loading={ajouterDepense.isPending}
                                onClick={() => ajouterDepense.mutate()}>
                          <Receipt className="h-4 w-4 mr-1" /> Enregistrer
                        </Button>
                      </div>
                      {RENOUVELLE.has(depense.kind) && !depense.renews_until && (
                        <p className="text-xs text-amber-700 dark:text-amber-400">
                          Sans date de validité, l'échéance ne sera pas repoussée et
                          l'alerte restera rouge après le paiement.
                        </p>
                      )}

                      {evenementsQuery.isLoading ? <LoadingSpinner /> : (
                        <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
                          {(evenementsQuery.data || []).slice(0, 15).map((e: any) => (
                            <li key={e.id} className="flex flex-wrap justify-between gap-2 py-2">
                              <span>
                                {formatDate(e.date)} · {e.kind_display}
                                {e.odometer && ` · ${e.odometer.toLocaleString('fr-TN')} km`}
                                {e.note && <span className="ml-2 text-gray-400">{e.note}</span>}
                              </span>
                              <span className="flex items-center gap-2">
                                {e.receipt && (
                                  <button type="button" title={e.receipt_name || 'Justificatif'}
                                          className="text-gray-400 hover:text-brand-600"
                                          onClick={() => ouvrirJustificatif(e.receipt)}>
                                    <Paperclip className="h-4 w-4" />
                                  </button>
                                )}
                                <span className="tabular-nums">{formatDT(e.amount)}</span>
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}

                      <CommentThread target="fleet.vehicle" objectId={v.id}
                                     title="Incidents et consignes" />
                    </div>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

export default FleetPage

import React, { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Plus, Store, Utensils } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

/**
 * Réglages du point de vente : caisses, salles et tables.
 *
 * Un module de caisse sans écran de configuration n'est atteignable que par
 * appel API — c'est-à-dire, pour son utilisateur, inexistant.
 */

const PosSettingsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const actif = Boolean(currentCompany)
  const [creation, setCreation] = useState(false)
  const [form, setForm] = useState({
    name: '', code: '', mode: 'retail', warehouse: '', default_contact: '',
  })

  const caissesQuery = useQuery({
    queryKey: ['pos-registers-all'],
    queryFn: () => apiService.getRegisters(),
    enabled: actif,
  })
  const depotsQuery = useQuery({
    queryKey: ['warehouses'],
    queryFn: () => apiService.get('/inventory/warehouses/').then((r: any) => r?.results ?? r),
    enabled: actif,
  })

  const enregistrer = useMutation({
    mutationFn: () =>
      apiService.saveRegister({
        name: form.name,
        code: form.code,
        mode: form.mode,
        warehouse: form.warehouse || null,
        default_contact: form.default_contact || null,
      }),
    onSuccess: () => {
      setCreation(false)
      setForm({ name: '', code: '', mode: 'retail', warehouse: '', default_contact: '' })
      queryClient.invalidateQueries({ queryKey: ['pos-registers-all'] })
      queryClient.invalidateQueries({ queryKey: ['pos-registers'] })
      toast.success('Caisse créée')
    },
    onError: (e: any) =>
      toast.error(e?.response?.data?.error || 'Création impossible'),
  })

  if (!actif) {
    return <div className="card"><div className="card-content">Sélectionnez une société.</div></div>
  }
  if (caissesQuery.isLoading) return <LoadingSpinner />

  const caisses = caissesQuery.data || []
  const depots = depotsQuery.data || []

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="card-content flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold mb-1">Caisses</h2>
            <p className="text-sm text-gray-600 dark:text-gray-400">
              Une caisse correspond à un comptoir physique : c'est elle qui porte
              le tiroir que l'on compte le soir. Deux comptoirs dans le même
              magasin font deux caisses, sinon l'écart de comptage n'est
              imputable à personne.
            </p>
          </div>
          <Button onClick={() => setCreation(true)}>
            <Plus className="h-4 w-4 mr-1" /> Nouvelle caisse
          </Button>
        </div>
      </div>

      {creation && (
        <div className="card">
          <div className="card-content grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-gray-500 mb-1">Nom</label>
              <input
                className="input"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Comptoir principal"
              />
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1">Code</label>
              <input
                className="input"
                value={form.code}
                onChange={(e) => setForm({ ...form, code: e.target.value })}
              />
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1">Mode</label>
              <select
                className="input"
                value={form.mode}
                onChange={(e) => setForm({ ...form, mode: e.target.value })}
              >
                <option value="retail">Commerce</option>
                <option value="restaurant">Restauration</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1">Dépôt</label>
              <select
                className="input"
                value={form.warehouse}
                onChange={(e) => setForm({ ...form, warehouse: e.target.value })}
              >
                <option value="">Aucun — la vente ne touche pas au stock</option>
                {depots.map((d: any) => (
                  <option key={d.id} value={d.id}>{d.name}</option>
                ))}
              </select>
              <p className="text-xs text-gray-500 mt-1">
                Sans dépôt, la caisse vend sans mouvement de stock : c'est le bon
                réglage pour un restaurant, qui vend des plats et non les articles
                qu'il stocke.
              </p>
            </div>
            <div className="sm:col-span-2 flex gap-2 justify-end">
              <Button variant="secondary" onClick={() => setCreation(false)}>Annuler</Button>
              <Button onClick={() => enregistrer.mutate()} disabled={!form.name}>
                Créer
              </Button>
            </div>
          </div>
        </div>
      )}

      <div className="space-y-4">
        {caisses.map((c: any) => (
          <CaisseCarte key={c.id} caisse={c} />
        ))}
        {caisses.length === 0 && !creation && (
          <div className="card">
            <div className="card-content text-sm text-gray-500 text-center py-8">
              Aucune caisse. Créez-en une pour commencer à encaisser.
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

const CaisseCarte: React.FC<{ caisse: any }> = ({ caisse }) => {
  const queryClient = useQueryClient()
  const restaurant = caisse.mode === 'restaurant'
  const [salle, setSalle] = useState('')
  const [table, setTable] = useState({ floor: '', name: '', seats: '4' })

  const sallesQuery = useQuery({
    queryKey: ['pos-floors', caisse.id],
    queryFn: () => apiService.getPosFloors({ register: caisse.id }),
    enabled: restaurant,
  })
  const tablesQuery = useQuery({
    queryKey: ['pos-tables', caisse.id],
    queryFn: () => apiService.getPosTables(),
    enabled: restaurant,
  })

  const salles = sallesQuery.data || []
  const tables = useMemo(() => {
    const ids = new Set(salles.map((s: any) => s.id))
    return (tablesQuery.data || []).filter((t: any) => ids.has(t.floor))
  }, [salles, tablesQuery.data])

  const creerSalle = useMutation({
    mutationFn: () => apiService.savePosFloor({ register: caisse.id, name: salle }),
    onSuccess: () => {
      setSalle('')
      queryClient.invalidateQueries({ queryKey: ['pos-floors', caisse.id] })
    },
    onError: () => toast.error('Création impossible'),
  })

  const creerTable = useMutation({
    mutationFn: () =>
      apiService.savePosTable({
        floor: table.floor, name: table.name, seats: Number(table.seats) || 4,
      }),
    onSuccess: () => {
      setTable({ ...table, name: '' })
      queryClient.invalidateQueries({ queryKey: ['pos-tables', caisse.id] })
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Création impossible'),
  })

  return (
    <div className="card">
      <div className="card-content space-y-3">
        <div className="flex items-center gap-2">
          {restaurant ? <Utensils className="h-4 w-4" /> : <Store className="h-4 w-4" />}
          <span className="font-semibold">{caisse.name}</span>
          <span className="text-xs text-gray-500">
            {restaurant ? 'Restauration' : 'Commerce'}
          </span>
          {caisse.open_session_id && (
            <span className="text-xs px-2 py-0.5 rounded bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300">
              session ouverte
            </span>
          )}
        </div>

        {restaurant && (
          <div className="space-y-3 pt-2 border-t border-mist-200 dark:border-ink-700">
            <div className="flex gap-2 items-end">
              <div className="flex-1">
                <label className="block text-xs text-gray-500 mb-1">Nouvelle salle</label>
                <input
                  className="input"
                  value={salle}
                  onChange={(e) => setSalle(e.target.value)}
                  placeholder="Salle, terrasse, étage…"
                />
              </div>
              <Button variant="secondary" onClick={() => creerSalle.mutate()} disabled={!salle}>
                Ajouter
              </Button>
            </div>

            {salles.map((s: any) => (
              <div key={s.id} className="rounded-lg bg-mist-50 dark:bg-ink-800/50 p-3">
                <div className="font-medium text-sm mb-2">{s.name}</div>
                <div className="flex flex-wrap gap-2">
                  {tables.filter((t: any) => t.floor === s.id).map((t: any) => (
                    <span
                      key={t.id}
                      className="px-2 py-1 rounded bg-white dark:bg-ink-900 text-xs"
                    >
                      {t.name} · {t.seats} pl.
                    </span>
                  ))}
                  {tables.filter((t: any) => t.floor === s.id).length === 0 && (
                    <span className="text-xs text-gray-500">Aucune table.</span>
                  )}
                </div>
                <div className="flex gap-2 items-end mt-2">
                  <input
                    className="input w-24"
                    placeholder="T1"
                    value={table.floor === String(s.id) ? table.name : ''}
                    onChange={(e) =>
                      setTable({ floor: String(s.id), name: e.target.value, seats: table.seats })}
                  />
                  <input
                    className="input w-20"
                    inputMode="numeric"
                    placeholder="Places"
                    value={table.floor === String(s.id) ? table.seats : '4'}
                    onChange={(e) =>
                      setTable({ ...table, floor: String(s.id), seats: e.target.value })}
                  />
                  <Button
                    variant="secondary"
                    onClick={() => creerTable.mutate()}
                    disabled={table.floor !== String(s.id) || !table.name}
                  >
                    Ajouter la table
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

export default PosSettingsPage

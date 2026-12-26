import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { AlertTriangle, Copy, Plus, RefreshCw, Send, Trash2, Webhook } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

/**
 * Clés d'API et webhooks.
 *
 * Une clé d'API est un accès permanent à la société, au même titre qu'un
 * compte — l'écran vit donc à côté de la gestion des utilisateurs. Le secret
 * n'apparaît qu'une fois : il n'est pas conservé en clair, pour qu'une fuite
 * de la base ne soit pas une fuite de toutes les intégrations.
 */

type Onglet = 'keys' | 'webhooks' | 'deliveries'

const ONGLETS: Array<{ key: Onglet; label: string }> = [
  { key: 'keys', label: "Clés d'API" },
  { key: 'webhooks', label: 'Webhooks' },
  { key: 'deliveries', label: 'Journal des envois' },
]

const ApiPage: React.FC = () => {
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [onglet, setOnglet] = useState<Onglet>('keys')

  if (!currentCompany) {
    return <div className="card"><div className="card-content">Sélectionnez une société.</div></div>
  }

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="card-content">
          <h1 className="text-lg font-semibold mb-1">API publique</h1>
          <p className="text-sm text-gray-600 dark:text-gray-400">
            Une clé d'API agit <strong>au nom d'un utilisateur</strong> : elle
            hérite exactement de ses droits, et jamais davantage. Restreindre une
            intégration se fait donc en choisissant le bon titulaire — pas en
            espérant que l'appelant se limite tout seul.
          </p>
        </div>
      </div>

      <div className="flex gap-2 border-b border-mist-200 dark:border-ink-700">
        {ONGLETS.map((o) => (
          <button
            key={o.key}
            type="button"
            onClick={() => setOnglet(o.key)}
            className={`px-4 py-2 text-sm border-b-2 -mb-px ${
              onglet === o.key
                ? 'border-brand-600 text-brand-600 font-medium'
                : 'border-transparent text-gray-500'
            }`}
          >
            {o.label}
          </button>
        ))}
      </div>

      {onglet === 'keys' && <Cles />}
      {onglet === 'webhooks' && <Webhooks />}
      {onglet === 'deliveries' && <Livraisons />}
    </div>
  )
}

// ---------------------------------------------------------------------------

const Cles: React.FC = () => {
  const queryClient = useQueryClient()
  const [creation, setCreation] = useState(false)
  const [secret, setSecret] = useState<string | null>(null)
  const [form, setForm] = useState({ name: '', scope: 'read', allowed_modules: [] as string[] })

  const clesQuery = useQuery({ queryKey: ['api-keys'], queryFn: () => apiService.getApiKeys() })
  const modulesQuery = useQuery({
    queryKey: ['api-modules'], queryFn: () => apiService.getApiModules(),
  })

  const creer = useMutation({
    mutationFn: () => apiService.createApiKey(form),
    onSuccess: (r: any) => {
      setSecret(r.secret)
      setCreation(false)
      setForm({ name: '', scope: 'read', allowed_modules: [] })
      queryClient.invalidateQueries({ queryKey: ['api-keys'] })
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Création impossible'),
  })

  const revoquer = useMutation({
    mutationFn: (id: number) => apiService.revokeApiKey(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['api-keys'] })
      toast.success('Clé révoquée')
    },
  })

  if (clesQuery.isLoading) return <LoadingSpinner />
  const cles = clesQuery.data || []
  const modules = modulesQuery.data || []

  return (
    <div className="space-y-4">
      {secret && (
        <div className="card border-2 border-amber-400">
          <div className="card-content space-y-2">
            <div className="flex items-center gap-2 text-amber-700 dark:text-amber-400 font-medium">
              <AlertTriangle className="h-4 w-4" />
              Copiez cette clé maintenant : elle ne sera plus jamais affichée.
            </div>
            <div className="flex gap-2">
              <code className="flex-1 p-2 rounded bg-mist-100 dark:bg-ink-800 text-xs break-all">
                {secret}
              </code>
              <Button
                variant="secondary"
                onClick={() => {
                  navigator.clipboard.writeText(secret)
                  toast.success('Copiée')
                }}
              >
                <Copy className="h-4 w-4" />
              </Button>
            </div>
            <p className="text-xs text-gray-500">
              Seule son empreinte est conservée. Une clé perdue se révoque et se
              recrée — elle ne se retrouve pas.
            </p>
            <Button variant="secondary" onClick={() => setSecret(null)}>J'ai copié</Button>
          </div>
        </div>
      )}

      <div className="flex justify-end">
        <Button onClick={() => setCreation(true)}>
          <Plus className="h-4 w-4 mr-1" /> Nouvelle clé
        </Button>
      </div>

      {creation && (
        <div className="card">
          <div className="card-content space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-gray-500 mb-1">À quoi sert cette clé</label>
                <input
                  className="input"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder="Synchronisation boutique en ligne"
                />
              </div>
              <div>
                <label className="block text-xs text-gray-500 mb-1">Portée</label>
                <select
                  className="input"
                  value={form.scope}
                  onChange={(e) => setForm({ ...form, scope: e.target.value })}
                >
                  <option value="read">Lecture seule</option>
                  <option value="write">Lecture et écriture</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs text-gray-500 mb-1">
                Sections (facultatif — sans sélection, les droits du titulaire)
              </label>
              <div className="flex flex-wrap gap-1">
                {modules.map((m: string) => {
                  const choisi = form.allowed_modules.includes(m)
                  return (
                    <button
                      key={m}
                      type="button"
                      onClick={() =>
                        setForm({
                          ...form,
                          allowed_modules: choisi
                            ? form.allowed_modules.filter((x) => x !== m)
                            : [...form.allowed_modules, m],
                        })}
                      className={`px-2 py-1 rounded text-xs ${
                        choisi
                          ? 'bg-brand-600 text-white'
                          : 'bg-mist-100 dark:bg-ink-800 text-gray-700 dark:text-gray-300'
                      }`}
                    >
                      {m}
                    </button>
                  )
                })}
              </div>
              <p className="text-xs text-gray-500 mt-1">
                Ces sections <strong>restreignent</strong>, elles n'élargissent
                jamais : une clé ne peut pas atteindre ce que son titulaire ne
                peut pas atteindre.
              </p>
            </div>

            <div className="flex gap-2 justify-end">
              <Button variant="secondary" onClick={() => setCreation(false)}>Annuler</Button>
              <Button onClick={() => creer.mutate()} disabled={!form.name}>Émettre</Button>
            </div>
          </div>
        </div>
      )}

      <div className="card overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-gray-500 border-b border-mist-200 dark:border-ink-700">
            <tr>
              <th className="px-4 py-2">Nom</th>
              <th className="px-4 py-2">Identifiant</th>
              <th className="px-4 py-2">Titulaire</th>
              <th className="px-4 py-2">Portée</th>
              <th className="px-4 py-2">Dernier usage</th>
              <th className="px-4 py-2">État</th>
              <th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-mist-100 dark:divide-ink-800">
            {cles.map((c: any) => (
              <tr key={c.id}>
                <td className="px-4 py-2">{c.name}</td>
                <td className="px-4 py-2"><code className="text-xs">{c.token_id}</code></td>
                <td className="px-4 py-2">{c.user_name || '—'}</td>
                <td className="px-4 py-2">
                  {c.scope === 'read' ? 'Lecture' : 'Lecture/écriture'}
                  {(c.allowed_modules || []).length > 0 && (
                    <span className="text-xs text-gray-500"> · {c.allowed_modules.join(', ')}</span>
                  )}
                </td>
                <td className="px-4 py-2 text-xs text-gray-500">
                  {c.last_used_at
                    ? `${new Date(c.last_used_at).toLocaleString('fr-FR')}${c.last_used_ip ? ` · ${c.last_used_ip}` : ''}`
                    : 'jamais'}
                </td>
                <td className="px-4 py-2">
                  <span className={`text-xs px-2 py-0.5 rounded ${
                    c.status === 'active'
                      ? 'bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300'
                      : 'bg-gray-100 text-gray-600 dark:bg-ink-800 dark:text-gray-400'
                  }`}>
                    {c.status === 'active' ? 'active' : c.status === 'revoked' ? 'révoquée' : 'expirée'}
                  </span>
                </td>
                <td className="px-4 py-2 text-right">
                  {c.status === 'active' && (
                    <button
                      type="button"
                      onClick={() => revoquer.mutate(c.id)}
                      className="text-red-600 hover:underline text-xs"
                    >
                      Révoquer
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {cles.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-gray-500">
                  Aucune clé. Les clés révoquées restent listées : la trace de ce
                  qui a existé est ce qui permet d'enquêter après un incident.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------

const Webhooks: React.FC = () => {
  const queryClient = useQueryClient()
  const [creation, setCreation] = useState(false)
  const [secret, setSecret] = useState<string | null>(null)
  const [form, setForm] = useState({ name: '', url: '', events: [] as string[] })

  const webhooksQuery = useQuery({
    queryKey: ['webhooks'], queryFn: () => apiService.getWebhooks(),
  })
  const evenementsQuery = useQuery({
    queryKey: ['api-events'], queryFn: () => apiService.getApiEvents(),
  })

  const creer = useMutation({
    mutationFn: () => apiService.createWebhook(form),
    onSuccess: (r: any) => {
      setSecret(r.secret)
      setCreation(false)
      setForm({ name: '', url: '', events: [] })
      queryClient.invalidateQueries({ queryKey: ['webhooks'] })
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Création impossible'),
  })

  const essayer = useMutation({
    mutationFn: (id: number) => apiService.testWebhook(id),
    onSuccess: () => toast.success('Essai envoyé — voyez le journal'),
  })
  const reactiver = useMutation({
    mutationFn: (id: number) => apiService.reactivateWebhook(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['webhooks'] }),
  })
  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteWebhook(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['webhooks'] }),
  })

  if (webhooksQuery.isLoading) return <LoadingSpinner />
  const webhooks = webhooksQuery.data || []
  const evenements = evenementsQuery.data || []

  return (
    <div className="space-y-4">
      {secret && (
        <div className="card border-2 border-amber-400">
          <div className="card-content space-y-2">
            <div className="flex items-center gap-2 text-amber-700 dark:text-amber-400 font-medium">
              <AlertTriangle className="h-4 w-4" /> Secret de signature
            </div>
            <code className="block p-2 rounded bg-mist-100 dark:bg-ink-800 text-xs break-all">
              {secret}
            </code>
            <p className="text-xs text-gray-500">
              Il sert à vérifier l'en-tête <code>X-Mizan-Signature</code> de chaque
              envoi : <code>t=&lt;horodatage&gt;,v1=HMAC-SHA256(secret, "horodatage.corps")</code>.
              Sans cette vérification, quiconque connaît votre URL peut vous
              fabriquer de faux événements.
            </p>
            <Button variant="secondary" onClick={() => setSecret(null)}>J'ai copié</Button>
          </div>
        </div>
      )}

      <div className="flex justify-end">
        <Button onClick={() => setCreation(true)}>
          <Plus className="h-4 w-4 mr-1" /> Nouveau webhook
        </Button>
      </div>

      {creation && (
        <div className="card">
          <div className="card-content space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-gray-500 mb-1">Nom</label>
                <input
                  className="input"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                />
              </div>
              <div>
                <label className="block text-xs text-gray-500 mb-1">URL</label>
                <input
                  className="input"
                  value={form.url}
                  onChange={(e) => setForm({ ...form, url: e.target.value })}
                  placeholder="https://…"
                />
              </div>
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1">Événements</label>
              <div className="flex flex-wrap gap-1">
                {evenements.map((e: any) => {
                  const choisi = form.events.includes(e.key)
                  return (
                    <button
                      key={e.key}
                      type="button"
                      onClick={() =>
                        setForm({
                          ...form,
                          events: choisi
                            ? form.events.filter((x) => x !== e.key)
                            : [...form.events, e.key],
                        })}
                      className={`px-2 py-1 rounded text-xs ${
                        choisi
                          ? 'bg-brand-600 text-white'
                          : 'bg-mist-100 dark:bg-ink-800 text-gray-700 dark:text-gray-300'
                      }`}
                      title={e.key}
                    >
                      {e.label}
                    </button>
                  )
                })}
              </div>
            </div>
            <div className="flex gap-2 justify-end">
              <Button variant="secondary" onClick={() => setCreation(false)}>Annuler</Button>
              <Button
                onClick={() => creer.mutate()}
                disabled={!form.name || !form.url || form.events.length === 0}
              >
                Créer
              </Button>
            </div>
          </div>
        </div>
      )}

      <div className="space-y-2">
        {webhooks.map((w: any) => (
          <div key={w.id} className="card">
            <div className="card-content flex flex-wrap items-center gap-3">
              <Webhook className="h-4 w-4 text-gray-400" />
              <div className="flex-1 min-w-0">
                <div className="font-medium">{w.name}</div>
                <div className="text-xs text-gray-500 truncate">{w.url}</div>
                <div className="text-xs text-gray-500">{(w.events || []).join(', ')}</div>
                {w.disabled_reason && (
                  <div className="text-xs text-red-600 mt-1">{w.disabled_reason}</div>
                )}
              </div>
              <Button variant="secondary" onClick={() => essayer.mutate(w.id)}>
                <Send className="h-4 w-4 mr-1" /> Essai
              </Button>
              {!w.is_active && (
                <Button variant="secondary" onClick={() => reactiver.mutate(w.id)}>
                  <RefreshCw className="h-4 w-4 mr-1" /> Réactiver
                </Button>
              )}
              <button
                type="button"
                onClick={() => supprimer.mutate(w.id)}
                className="text-gray-400 hover:text-red-600"
                aria-label="Supprimer"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          </div>
        ))}
        {webhooks.length === 0 && (
          <div className="card">
            <div className="card-content text-sm text-gray-500 text-center py-8">
              Aucun webhook. Un webhook prévient votre système dès qu'un événement
              se produit, au lieu de l'obliger à interroger l'API en boucle.
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------

const Livraisons: React.FC = () => {
  const queryClient = useQueryClient()
  const [statut, setStatut] = useState('')

  const { data, isLoading } = useQuery({
    queryKey: ['webhook-deliveries', statut],
    queryFn: () => apiService.getWebhookDeliveries(statut ? { status: statut } : undefined),
    refetchInterval: 20000,
  })

  const rejouer = useMutation({
    mutationFn: (id: number) => apiService.retryWebhookDelivery(id),
    onSuccess: () => {
      toast.success('Renvoi demandé')
      queryClient.invalidateQueries({ queryKey: ['webhook-deliveries'] })
    },
  })

  if (isLoading) return <LoadingSpinner />
  const livraisons = data || []

  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        {[
          { v: '', l: 'Tous' },
          { v: 'pending', l: 'En attente' },
          { v: 'succeeded', l: 'Reçus' },
          { v: 'failed', l: 'Échoués' },
        ].map((f) => (
          <button
            key={f.v}
            type="button"
            onClick={() => setStatut(f.v)}
            className={`px-3 py-1.5 rounded-full text-sm ${
              statut === f.v
                ? 'bg-brand-600 text-white'
                : 'bg-mist-100 dark:bg-ink-800 text-gray-700 dark:text-gray-300'
            }`}
          >
            {f.l}
          </button>
        ))}
      </div>

      <div className="card overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-gray-500 border-b border-mist-200 dark:border-ink-700">
            <tr>
              <th className="px-4 py-2">Événement</th>
              <th className="px-4 py-2">Destination</th>
              <th className="px-4 py-2">Date</th>
              <th className="px-4 py-2">Essais</th>
              <th className="px-4 py-2">Réponse</th>
              <th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-mist-100 dark:divide-ink-800">
            {livraisons.map((d: any) => (
              <tr key={d.id}>
                <td className="px-4 py-2"><code className="text-xs">{d.event}</code></td>
                <td className="px-4 py-2">{d.endpoint_name}</td>
                <td className="px-4 py-2 text-xs">
                  {new Date(d.created_at).toLocaleString('fr-FR')}
                </td>
                <td className="px-4 py-2">{d.attempts}</td>
                <td className="px-4 py-2 text-xs">
                  <span className={
                    d.status === 'succeeded' ? 'text-green-700 dark:text-green-400'
                      : d.status === 'failed' ? 'text-red-700 dark:text-red-400'
                        : 'text-amber-700 dark:text-amber-400'
                  }>
                    {d.response_status || d.error || d.status}
                  </span>
                </td>
                <td className="px-4 py-2 text-right">
                  {d.status !== 'succeeded' && (
                    <button
                      type="button"
                      onClick={() => rejouer.mutate(d.id)}
                      className="text-brand-600 hover:underline text-xs"
                    >
                      Renvoyer
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {livraisons.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-gray-500">
                  Aucun envoi. Ce journal existe pour qu'un webhook qui n'arrive pas
                  ne se débogue pas par téléphone.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default ApiPage

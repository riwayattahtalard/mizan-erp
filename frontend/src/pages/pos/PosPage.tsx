import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  Banknote, ChefHat, CreditCard, Grid3x3, Plus, Receipt, Search,
  Trash2, Users, X,
} from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'

/**
 * Écran de caisse.
 *
 * Une caisse se juge à la vitesse : le catalogue occupe la surface, le ticket
 * reste à droite en permanence, et l'encaissement tient en deux gestes. Le
 * champ de recherche garde le focus pour qu'une douchette code-barres tape
 * directement dedans — sans cela, le caissier devrait cliquer avant chaque
 * scan, ce qui suffit à faire abandonner l'outil.
 */

const MODES: Array<{ value: string; label: string; icon: React.ElementType }> = [
  { value: 'cash', label: 'Espèces', icon: Banknote },
  { value: 'card', label: 'Carte', icon: CreditCard },
  { value: 'check', label: 'Chèque', icon: Receipt },
  { value: 'voucher', label: 'Bon', icon: Receipt },
  { value: 'credit', label: 'À crédit', icon: Users },
]

// Coupures courantes : le caissier tape rarement le montant exact reçu, il
// appuie sur le billet que le client lui tend.
const COUPURES = ['5', '10', '20', '50']

type Article = {
  id: number
  name: string
  code: string
  barcode: string
  category: string
  category_id: number | null
  price_ttc: string
  tax_rate: string
  stockable: boolean
}

const PosPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const actif = Boolean(currentCompany)

  const [caisseId, setCaisseId] = useState<number | null>(null)
  const [ticketId, setTicketId] = useState<number | null>(null)
  const [recherche, setRecherche] = useState('')
  const [categorie, setCategorie] = useState<string>('')
  const [vueSalle, setVueSalle] = useState(false)
  const [paiement, setPaiement] = useState(false)
  const rechercheRef = useRef<HTMLInputElement>(null)

  const caissesQuery = useQuery({
    queryKey: ['pos-registers'],
    queryFn: () => apiService.getRegisters({ is_active: true }),
    enabled: actif,
  })
  const caisses = caissesQuery.data || []
  const caisse = useMemo(
    () => caisses.find((c: any) => c.id === caisseId) || null,
    [caisses, caisseId],
  )

  // Une seule caisse : inutile de la faire choisir.
  useEffect(() => {
    if (caisseId === null && caisses.length > 0) setCaisseId(caisses[0].id)
  }, [caisses, caisseId])

  useEffect(() => {
    setVueSalle(caisse?.mode === 'restaurant')
  }, [caisse?.mode])

  const sessionId = caisse?.open_session_id ?? null

  const catalogueQuery = useQuery({
    queryKey: ['pos-catalog'],
    queryFn: () => apiService.getPosCatalog(),
    enabled: actif && Boolean(sessionId),
    staleTime: 5 * 60 * 1000,
  })
  const articles: Article[] = catalogueQuery.data || []

  const ticketQuery = useQuery({
    queryKey: ['pos-order', ticketId],
    queryFn: () => apiService.getPosOrder(ticketId as number),
    enabled: Boolean(ticketId),
  })
  const ticket = ticketQuery.data

  const rafraichir = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: ['pos-order', ticketId] })
    queryClient.invalidateQueries({ queryKey: ['pos-registers'] })
    queryClient.invalidateQueries({ queryKey: ['pos-floor', caisseId] })
  }, [queryClient, ticketId, caisseId])

  const ouvrirSession = useMutation({
    mutationFn: (fond: string) => apiService.openPosSession(caisseId as number, fond),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['pos-registers'] })
      toast.success('Caisse ouverte')
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Ouverture impossible'),
  })

  const ouvrirTicket = useMutation({
    mutationFn: (data: any) =>
      apiService.createPosOrder({
        session: sessionId,
        // Empreinte du poste : un double appui ou une reprise après coupure
        // retombe sur le même ticket au lieu d'en créer deux.
        client_uid:
          typeof crypto !== 'undefined' && 'randomUUID' in crypto
            ? crypto.randomUUID()
            : `${Date.now()}-${Math.random()}`,
        ...data,
      }),
    onSuccess: (t: any) => {
      setTicketId(t.id)
      setVueSalle(false)
      rafraichir()
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Ouverture impossible'),
  })

  const ajouterLigne = useMutation({
    mutationFn: (data: any) => apiService.addPosLine(ticketId as number, data),
    onSuccess: (t: any) => {
      queryClient.setQueryData(['pos-order', ticketId], t)
      rechercheRef.current?.focus()
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Ajout impossible'),
  })

  const retirerLigne = useMutation({
    mutationFn: (lineId: number) => apiService.removePosLine(ticketId as number, lineId),
    onSuccess: (t: any) => queryClient.setQueryData(['pos-order', ticketId], t),
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Suppression impossible'),
  })

  const annuler = useMutation({
    mutationFn: () => apiService.cancelPosOrder(ticketId as number),
    onSuccess: () => { setTicketId(null); rafraichir() },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Annulation impossible'),
  })

  const envoyerCuisine = useMutation({
    mutationFn: () => apiService.sendPosOrderToKitchen(ticketId as number),
    onSuccess: (r: any) => {
      const n = r.sent?.length || 0
      toast.success(n ? `${n} ligne(s) envoyée(s) en cuisine` : 'Rien de nouveau à envoyer')
      rafraichir()
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Envoi impossible'),
  })

  const facturer = useMutation({
    mutationFn: () => apiService.invoicePosOrder(ticketId as number),
    onSuccess: (f: any) => {
      toast.success(`Facture ${f.invoice_number} émise`)
      rafraichir()
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Facturation impossible'),
  })

  const categories = useMemo(() => {
    const noms = new Set<string>()
    articles.forEach((a) => a.category && noms.add(a.category))
    return Array.from(noms).sort()
  }, [articles])

  const articlesVisibles = useMemo(() => {
    const q = recherche.trim().toLowerCase()
    return articles.filter((a) => {
      if (categorie && a.category !== categorie) return false
      if (!q) return true
      return (
        a.name.toLowerCase().includes(q) ||
        a.code?.toLowerCase().includes(q) ||
        a.barcode?.toLowerCase().includes(q)
      )
    })
  }, [articles, recherche, categorie])

  const selectionner = (article: Article) => {
    if (!ticketId) {
      toast.error('Ouvrez un ticket avant de vendre.')
      return
    }
    ajouterLigne.mutate({ article: article.id, quantity: '1' })
  }

  /** Entrée dans la recherche : un scan de code-barres unique se valide seul. */
  const validerRecherche = (e: React.FormEvent) => {
    e.preventDefault()
    const q = recherche.trim().toLowerCase()
    if (!q) return
    const exact = articles.find(
      (a) => a.barcode?.toLowerCase() === q || a.code?.toLowerCase() === q,
    )
    const cible = exact || (articlesVisibles.length === 1 ? articlesVisibles[0] : null)
    if (!cible) return
    selectionner(cible)
    setRecherche('')
  }

  if (!actif) {
    return <div className="card"><div className="card-content">Sélectionnez une société.</div></div>
  }
  if (caissesQuery.isLoading) return <LoadingSpinner />

  if (caisses.length === 0) {
    return (
      <div className="card">
        <div className="card-content space-y-2">
          <h2 className="text-lg font-semibold">Aucune caisse</h2>
          <p className="text-sm text-gray-600 dark:text-gray-400">
            Créez une caisse dans les réglages du point de vente pour commencer à
            encaisser. Une caisse correspond à un comptoir physique : c'est elle
            qui porte le tiroir que l'on compte le soir.
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <EnTete
        caisses={caisses}
        caisseId={caisseId}
        onCaisse={(id) => { setCaisseId(id); setTicketId(null) }}
        sessionId={sessionId}
        onOuvrir={(fond) => ouvrirSession.mutate(fond)}
        ouverture={ouvrirSession.isPending}
      />

      {!sessionId ? null : vueSalle && caisse?.mode === 'restaurant' ? (
        <PlanDeSalle
          registerId={caisse.id}
          onTicket={(id) => { setTicketId(id); setVueSalle(false) }}
          onNouveau={(tableId, couverts) =>
            ouvrirTicket.mutate({ table: tableId, covers: couverts })}
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          {/* Catalogue */}
          <div className="lg:col-span-2 space-y-3">
            <form onSubmit={validerRecherche} className="flex gap-2">
              <div className="relative flex-1">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400" />
                <input
                  ref={rechercheRef}
                  autoFocus
                  className="input pl-9"
                  placeholder="Rechercher ou scanner un code-barres…"
                  value={recherche}
                  onChange={(e) => setRecherche(e.target.value)}
                />
              </div>
              {caisse?.mode === 'restaurant' && (
                <Button variant="secondary" onClick={() => setVueSalle(true)} type="button">
                  <Grid3x3 className="h-4 w-4 mr-1" /> Salle
                </Button>
              )}
            </form>

            {categories.length > 0 && (
              <div className="flex gap-2 overflow-x-auto pb-1">
                <button
                  type="button"
                  onClick={() => setCategorie('')}
                  className={`px-3 py-1.5 rounded-full text-sm whitespace-nowrap ${
                    categorie === ''
                      ? 'bg-brand-600 text-white'
                      : 'bg-mist-100 dark:bg-ink-800 text-gray-700 dark:text-gray-300'
                  }`}
                >
                  Tout
                </button>
                {categories.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setCategorie(c)}
                    className={`px-3 py-1.5 rounded-full text-sm whitespace-nowrap ${
                      categorie === c
                        ? 'bg-brand-600 text-white'
                        : 'bg-mist-100 dark:bg-ink-800 text-gray-700 dark:text-gray-300'
                    }`}
                  >
                    {c}
                  </button>
                ))}
              </div>
            )}

            {catalogueQuery.isLoading ? (
              <LoadingSpinner />
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-2">
                {articlesVisibles.slice(0, 200).map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => selectionner(a)}
                    className="card text-left hover:ring-2 hover:ring-brand-500 transition min-h-[72px]"
                  >
                    <div className="p-3">
                      <div className="text-sm font-medium line-clamp-2">{a.name}</div>
                      <div className="text-brand-600 dark:text-brand-400 font-semibold mt-1">
                        {formatDT(Number(a.price_ttc))}
                      </div>
                    </div>
                  </button>
                ))}
                {articlesVisibles.length === 0 && (
                  <div className="col-span-full text-sm text-gray-500 py-6 text-center">
                    Aucun article ne correspond.
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Ticket */}
          <Ticket
            ticket={ticket}
            chargement={ticketQuery.isLoading}
            onNouveau={() => ouvrirTicket.mutate({})}
            onRetirer={(id) => retirerLigne.mutate(id)}
            onAnnuler={() => annuler.mutate()}
            onPayer={() => setPaiement(true)}
            onCuisine={() => envoyerCuisine.mutate()}
            onFacturer={() => facturer.mutate()}
            restaurant={caisse?.mode === 'restaurant'}
          />
        </div>
      )}

      {paiement && ticket && (
        <Encaissement
          ticket={ticket}
          onFermer={() => setPaiement(false)}
          onPaye={() => {
            setPaiement(false)
            setTicketId(null)
            rafraichir()
            toast.success('Ticket encaissé')
          }}
        />
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// En-tête : choix de la caisse et ouverture de session
// ---------------------------------------------------------------------------

const EnTete: React.FC<{
  caisses: any[]
  caisseId: number | null
  onCaisse: (id: number) => void
  sessionId: number | null
  onOuvrir: (fond: string) => void
  ouverture: boolean
}> = ({ caisses, caisseId, onCaisse, sessionId, onOuvrir, ouverture }) => {
  const [fond, setFond] = useState('0.000')

  return (
    <div className="card">
      <div className="card-content flex flex-wrap items-end gap-3">
        <div>
          <label className="block text-xs text-gray-500 mb-1">Caisse</label>
          <select
            className="input"
            value={caisseId ?? ''}
            onChange={(e) => onCaisse(Number(e.target.value))}
          >
            {caisses.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </div>

        {sessionId ? (
          <div className="flex items-center gap-2 text-sm text-green-700 dark:text-green-400">
            <span className="h-2 w-2 rounded-full bg-green-500" />
            Session ouverte
          </div>
        ) : (
          <>
            <div>
              <label className="block text-xs text-gray-500 mb-1">Fond de caisse</label>
              <input
                className="input w-32"
                value={fond}
                onChange={(e) => setFond(e.target.value)}
                inputMode="decimal"
              />
            </div>
            <Button onClick={() => onOuvrir(fond)} disabled={ouverture || !caisseId}>
              Ouvrir la caisse
            </Button>
            <p className="text-xs text-gray-500 basis-full">
              Le fond de caisse est la monnaie déjà dans le tiroir. Il entre dans
              le comptage du soir : le déclarer à zéro alors qu'il ne l'est pas
              fera apparaître un excédent tous les jours.
            </p>
          </>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Ticket en cours
// ---------------------------------------------------------------------------

const Ticket: React.FC<{
  ticket: any
  chargement: boolean
  restaurant: boolean
  onNouveau: () => void
  onRetirer: (id: number) => void
  onAnnuler: () => void
  onPayer: () => void
  onCuisine: () => void
  onFacturer: () => void
}> = ({ ticket, chargement, restaurant, onNouveau, onRetirer, onAnnuler, onPayer, onCuisine, onFacturer }) => {
  if (chargement) return <div className="card"><div className="card-content"><LoadingSpinner /></div></div>

  if (!ticket) {
    return (
      <div className="card">
        <div className="card-content text-center space-y-3 py-10">
          <Receipt className="h-8 w-8 mx-auto text-gray-300" />
          <p className="text-sm text-gray-500">Aucun ticket en cours.</p>
          <Button onClick={onNouveau}><Plus className="h-4 w-4 mr-1" /> Nouveau ticket</Button>
        </div>
      </div>
    )
  }

  const paye = ticket.status === 'paid'

  return (
    <div className="card flex flex-col max-h-[calc(100vh-12rem)]">
      <div className="card-content border-b border-mist-200 dark:border-ink-700 flex items-center justify-between">
        <div>
          <div className="font-semibold">{ticket.number}</div>
          <div className="text-xs text-gray-500">
            {ticket.table_name ? `Table ${ticket.table_name}` : 'Vente au comptoir'}
            {ticket.contact_name ? ` · ${ticket.contact_name}` : ''}
          </div>
        </div>
        {paye && (
          <span className="text-xs px-2 py-1 rounded bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300">
            Encaissé
          </span>
        )}
      </div>

      <div className="flex-1 overflow-y-auto divide-y divide-mist-100 dark:divide-ink-800">
        {(ticket.lines || []).map((l: any) => (
          <div key={l.id} className="px-4 py-2 flex items-center gap-2">
            <div className="flex-1 min-w-0">
              <div className="text-sm truncate">{l.label}</div>
              <div className="text-xs text-gray-500">
                {Number(l.quantity)} × {formatDT(Number(l.unit_price_ttc))}
                {Number(l.discount_percent) > 0 ? ` · −${Number(l.discount_percent)} %` : ''}
                {l.sent_at ? ' · envoyé' : ''}
              </div>
            </div>
            <div className="text-sm font-medium">{formatDT(Number(l.line_ttc))}</div>
            {!paye && (
              <button
                type="button"
                onClick={() => onRetirer(l.id)}
                className="text-gray-400 hover:text-red-600"
                aria-label="Retirer"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            )}
          </div>
        ))}
        {(ticket.lines || []).length === 0 && (
          <div className="px-4 py-6 text-sm text-gray-500 text-center">
            Ticket vide — touchez un article.
          </div>
        )}
      </div>

      <div className="card-content border-t border-mist-200 dark:border-ink-700 space-y-3">
        <div className="flex justify-between text-sm text-gray-500">
          <span>Dont TVA</span><span>{formatDT(Number(ticket.total_tax || 0))}</span>
        </div>
        <div className="flex justify-between text-xl font-bold">
          <span>Total</span><span>{formatDT(Number(ticket.total_ttc || 0))}</span>
        </div>

        {!paye ? (
          <div className="grid grid-cols-2 gap-2">
            {restaurant && (
              <Button variant="secondary" onClick={onCuisine} className="col-span-2">
                <ChefHat className="h-4 w-4 mr-1" /> Envoyer en cuisine
              </Button>
            )}
            <Button variant="secondary" onClick={onAnnuler}>Annuler</Button>
            <Button onClick={onPayer} disabled={(ticket.lines || []).length === 0}>
              Encaisser
            </Button>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="text-xs text-gray-500 space-y-1">
              {(ticket.payments || []).map((p: any) => (
                <div key={p.id} className="flex justify-between">
                  <span>{MODES.find((m) => m.value === p.method)?.label || p.method}</span>
                  <span>{formatDT(Number(p.amount))}</span>
                </div>
              ))}
            </div>
            {ticket.invoice_number ? (
              <div className="text-sm text-green-700 dark:text-green-400">
                Facture {ticket.invoice_number}
              </div>
            ) : (
              <Button variant="secondary" onClick={onFacturer} className="w-full">
                <Receipt className="h-4 w-4 mr-1" /> Émettre une facture
              </Button>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Encaissement
// ---------------------------------------------------------------------------

const Encaissement: React.FC<{
  ticket: any
  onFermer: () => void
  onPaye: () => void
}> = ({ ticket, onFermer, onPaye }) => {
  const total = Number(ticket.total_ttc || 0)
  const [mode, setMode] = useState('cash')
  const [saisie, setSaisie] = useState('')
  const [regles, setRegles] = useState<Array<{ method: string; amount: number; tendered?: number }>>([])

  const couvert = regles.reduce((s, r) => s + r.amount, 0)
  const reste = Math.round((total - couvert) * 1000) / 1000
  const encaisse = useMutation({
    mutationFn: (payments: any[]) => apiService.payPosOrder(ticket.id, payments),
    onSuccess: onPaye,
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Encaissement impossible'),
  })

  // Ce que le client tend, pour le rendu de monnaie. En dessous du reste dû,
  // il ne s'agit pas d'un rendu mais d'un règlement partiel.
  const tendu = Number(saisie.replace(',', '.')) || 0
  const rendu = mode === 'cash' && tendu > reste ? Math.round((tendu - reste) * 1000) / 1000 : 0

  const ajouter = (montant: number, tenduReel?: number) => {
    const valeur = Math.min(Math.round(montant * 1000) / 1000, reste)
    if (valeur <= 0) return
    setRegles((r) => [...r, { method: mode, amount: valeur, tendered: tenduReel }])
    setSaisie('')
  }

  const valider = () => {
    const lignes = regles.length > 0 ? regles : [{ method: mode, amount: total, tendered: tendu || undefined }]
    encaisse.mutate(
      lignes.map((r) => ({
        method: r.method,
        amount: r.amount.toFixed(3),
        tendered: r.tendered ? r.tendered.toFixed(3) : undefined,
      })),
    )
  }

  const complet = Math.abs(reste) < 0.0005

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="card w-full max-w-lg">
        <div className="card-content border-b border-mist-200 dark:border-ink-700 flex items-center justify-between">
          <h3 className="font-semibold">Encaisser {ticket.number}</h3>
          <button type="button" onClick={onFermer} aria-label="Fermer">
            <X className="h-5 w-5 text-gray-400" />
          </button>
        </div>

        <div className="card-content space-y-4">
          <div className="flex justify-between text-2xl font-bold">
            <span>Reste dû</span>
            <span>{formatDT(reste)}</span>
          </div>

          <div className="grid grid-cols-5 gap-2">
            {MODES.map((m) => {
              const Icone = m.icon
              return (
                <button
                  key={m.value}
                  type="button"
                  onClick={() => setMode(m.value)}
                  className={`p-2 rounded-lg text-xs flex flex-col items-center gap-1 ${
                    mode === m.value
                      ? 'bg-brand-600 text-white'
                      : 'bg-mist-100 dark:bg-ink-800 text-gray-700 dark:text-gray-300'
                  }`}
                >
                  <Icone className="h-4 w-4" />
                  {m.label}
                </button>
              )
            })}
          </div>

          {mode === 'credit' && !ticket.contact && (
            <p className="text-xs text-amber-700 dark:text-amber-400">
              Une vente à crédit exige un client identifié : sans lui, la créance
              ne se rattache à personne et n'apparaîtra dans aucune relance.
            </p>
          )}

          <div className="flex gap-2">
            <input
              className="input flex-1 text-right text-lg"
              inputMode="decimal"
              placeholder={reste.toFixed(3)}
              value={saisie}
              onChange={(e) => setSaisie(e.target.value)}
            />
            <Button
              variant="secondary"
              onClick={() => ajouter(tendu || reste, mode === 'cash' ? tendu || undefined : undefined)}
            >
              Ajouter
            </Button>
          </div>

          {mode === 'cash' && (
            <div className="flex gap-2">
              {COUPURES.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setSaisie(c)}
                  className="flex-1 py-2 rounded-lg bg-mist-100 dark:bg-ink-800 text-sm"
                >
                  {c} DT
                </button>
              ))}
              <button
                type="button"
                onClick={() => setSaisie(reste.toFixed(3))}
                className="flex-1 py-2 rounded-lg bg-mist-100 dark:bg-ink-800 text-sm"
              >
                Exact
              </button>
            </div>
          )}

          {rendu > 0 && (
            <div className="rounded-lg bg-green-50 dark:bg-green-900/20 p-3 flex justify-between items-center">
              <span className="text-sm text-green-800 dark:text-green-300">À rendre</span>
              <span className="text-2xl font-bold text-green-800 dark:text-green-300">
                {formatDT(rendu)}
              </span>
            </div>
          )}

          {regles.length > 0 && (
            <div className="text-sm space-y-1">
              {regles.map((r, i) => (
                <div key={i} className="flex justify-between items-center">
                  <span>{MODES.find((m) => m.value === r.method)?.label}</span>
                  <span className="flex items-center gap-2">
                    {formatDT(r.amount)}
                    <button
                      type="button"
                      onClick={() => setRegles((l) => l.filter((_, j) => j !== i))}
                      className="text-gray-400 hover:text-red-600"
                      aria-label="Retirer le règlement"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                </div>
              ))}
            </div>
          )}

          <Button
            className="w-full"
            onClick={valider}
            disabled={encaisse.isPending || (regles.length > 0 && !complet)}
          >
            {regles.length > 0 ? 'Valider les règlements' : `Encaisser ${formatDT(total)}`}
          </Button>
          {regles.length > 0 && !complet && (
            <p className="text-xs text-gray-500 text-center">
              Il reste {formatDT(reste)} à couvrir. Un ticket réglé à moitié n'est
              pas payé : c'est une table encore ouverte.
            </p>
          )}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Plan de salle
// ---------------------------------------------------------------------------

const PlanDeSalle: React.FC<{
  registerId: number
  onTicket: (id: number) => void
  onNouveau: (tableId: number, couverts: number) => void
}> = ({ registerId, onTicket, onNouveau }) => {
  const { data, isLoading } = useQuery({
    queryKey: ['pos-floor', registerId],
    queryFn: () => apiService.getFloorPlan(registerId),
    refetchInterval: 30000,
  })

  if (isLoading) return <LoadingSpinner />
  const salles = data || []

  if (salles.length === 0) {
    return (
      <div className="card">
        <div className="card-content text-sm text-gray-600 dark:text-gray-400">
          Aucune salle définie. Créez une salle et ses tables dans les réglages du
          point de vente pour ouvrir le plan.
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {salles.map((salle: any) => (
        <div key={salle.id} className="card">
          <div className="card-content">
            <h3 className="font-semibold mb-3">{salle.name}</h3>
            <div className="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-8 gap-2">
              {salle.tables.map((t: any) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() =>
                    t.occupied ? onTicket(t.order_id) : onNouveau(t.id, t.seats)}
                  className={`rounded-lg p-3 text-left transition min-h-[76px] ${
                    t.occupied
                      ? 'bg-amber-100 dark:bg-amber-900/30 ring-1 ring-amber-400'
                      : 'bg-mist-100 dark:bg-ink-800 hover:ring-2 hover:ring-brand-500'
                  }`}
                >
                  <div className="font-semibold">{t.name}</div>
                  <div className="text-xs text-gray-600 dark:text-gray-400 flex items-center gap-1">
                    <Users className="h-3 w-3" />
                    {t.occupied ? `${t.covers || t.seats}` : t.seats}
                  </div>
                  {t.occupied && (
                    <div className="text-xs font-medium mt-1">
                      {formatDT(Number(t.total_ttc))}
                    </div>
                  )}
                </button>
              ))}
              {salle.tables.length === 0 && (
                <div className="col-span-full text-sm text-gray-500">
                  Aucune table dans cette salle.
                </div>
              )}
            </div>
          </div>
        </div>
      ))}
    </div>
  )
}

export default PosPage

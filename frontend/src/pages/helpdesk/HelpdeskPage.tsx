import React, { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { AlertTriangle, CalendarPlus, LifeBuoy, Plus, Timer } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import CommentThread from '../../components/comments/CommentThread'
import { formatDateTime } from '../../utils/date'

/**
 * Assistance : la file des demandes entrantes.
 *
 * L'écran s'ouvre sur ce qui déborde — le hors-délai et le non affecté — et non
 * sur la liste complète. Une file d'assistance triée par date de création est
 * une liste qu'on ne lit pas : ce qu'on veut voir en arrivant, c'est ce qui va
 * poser problème aujourd'hui.
 */

interface Ticket {
  id: number
  number: string
  contact: number
  contact_name: string
  site: number | null
  site_name: string
  subject: string
  description: string
  category: string
  priority: 'low' | 'normal' | 'high' | 'urgent'
  priority_display: string
  status: string
  status_display: string
  source_display: string
  assigned_to_name: string
  resolution_due_at: string | null
  first_response_at: string | null
  resolved_at: string | null
  resolution: string
  appointment: number | null
  is_billable: boolean
  is_open: boolean
  is_breached: boolean
  created_at: string
}

const VUES = [
  { cle: 'open', label: 'En cours' },
  { cle: 'breached', label: 'Hors délai' },
  { cle: 'unassigned', label: 'Non affectés' },
  { cle: 'mine', label: 'À moi' },
  { cle: '', label: 'Tous' },
]

const COULEUR_PRIORITE: Record<string, string> = {
  urgent: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300',
  high: 'bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-300',
  normal: 'bg-gray-100 text-gray-700 dark:bg-ink-800 dark:text-gray-300',
  low: 'bg-gray-100 text-gray-500 dark:bg-ink-800 dark:text-gray-400',
}

const HelpdeskPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [vue, setVue] = useState('open')
  const [ouvert, setOuvert] = useState(false)
  const [detail, setDetail] = useState<number | null>(null)
  const [form, setForm] = useState({
    contact: '', site: '', subject: '', description: '',
    priority: 'normal', source: 'phone', category: '',
  })

  const actif = Boolean(currentCompany)

  const ticketsQuery = useQuery<Ticket[]>({
    queryKey: ['tickets', currentCompany?.id, vue],
    queryFn: () => apiService.getTickets({ view: vue || undefined }),
    enabled: actif,
  })
  const statsQuery = useQuery({
    queryKey: ['ticket-stats', currentCompany?.id],
    queryFn: () => apiService.getTicketStats(),
    enabled: actif,
  })
  const clientsQuery = useQuery({
    queryKey: ['contacts-for-tickets', currentCompany?.id],
    queryFn: () => apiService.getContacts({ page_size: 500 }),
    enabled: actif && ouvert,
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['tickets'] })
    queryClient.invalidateQueries({ queryKey: ['ticket-stats'] })
  }
  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const creer = useMutation({
    mutationFn: () => apiService.createTicket({
      contact: Number(form.contact),
      site: form.site ? Number(form.site) : null,
      subject: form.subject.trim(),
      description: form.description,
      priority: form.priority,
      source: form.source,
      category: form.category,
    }),
    onSuccess: () => {
      toast.success('Ticket enregistré.')
      setForm({ contact: '', site: '', subject: '', description: '',
                priority: 'normal', source: 'phone', category: '' })
      setOuvert(false)
      rafraichir()
    },
    onError: echec,
  })

  const transition = useMutation({
    mutationFn: ({ id, action, data }: { id: number; action: any; data?: any }) =>
      apiService.ticketAction(id, action, data || {}),
    onSuccess: rafraichir,
    onError: echec,
  })

  const tickets = useMemo(() => ticketsQuery.data || [], [ticketsQuery.data])
  const stats: any = statsQuery.data || {}
  const clients = (clientsQuery.data as any)?.results ?? clientsQuery.data ?? []

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour consulter l'assistance.
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Assistance</h1>
          <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
            Les demandes entrantes qui ne sont ni un passage prévu, ni un devis.
            Enregistrées, elles entrent dans le coût réel d'un contrat.
          </p>
        </div>
        <Button onClick={() => setOuvert((v) => !v)}>
          <Plus className="h-4 w-4 mr-1" /> Nouveau ticket
        </Button>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        {[
          { label: 'En cours', valeur: stats.open ?? '—' },
          { label: 'Hors délai', valeur: stats.breached ?? '—', alerte: (stats.breached ?? 0) > 0 },
          { label: 'Non affectés', valeur: stats.unassigned ?? '—' },
          {
            label: 'Résolution moyenne',
            valeur: stats.avg_resolution_hours != null ? `${stats.avg_resolution_hours} h` : '—',
          },
        ].map((carte) => (
          <div key={carte.label} className="card">
            <div className="card-content py-4">
              <p className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">
                {carte.label}
              </p>
              <p className={`text-2xl font-semibold tabular-nums ${
                carte.alerte ? 'text-red-600' : 'text-gray-900 dark:text-white'}`}>
                {carte.valeur}
              </p>
            </div>
          </div>
        ))}
      </div>

      {ouvert && (
        <div className="card">
          <div className="card-content space-y-3">
            <h3 className="font-semibold text-gray-900 dark:text-white">
              Nouveau ticket
            </h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Client</span>
                <select className="input mt-1" value={form.contact}
                        onChange={(e) => setForm({ ...form, contact: e.target.value })}>
                  <option value="">Choisir…</option>
                  {clients.map((c: any) => (
                    <option key={c.id} value={c.id}>{c.display_name || c.name}</option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Objet</span>
                <input className="input mt-1" placeholder="Machine à l'arrêt au 2e étage"
                       value={form.subject}
                       onChange={(e) => setForm({ ...form, subject: e.target.value })} />
              </label>
            </div>
            <label className="block">
              <span className="text-sm text-gray-600 dark:text-gray-300">Description</span>
              <textarea className="input mt-1" rows={3} value={form.description}
                        onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Priorité</span>
                <select className="input mt-1" value={form.priority}
                        onChange={(e) => setForm({ ...form, priority: e.target.value })}>
                  <option value="low">Basse</option>
                  <option value="normal">Normale</option>
                  <option value="high">Haute</option>
                  <option value="urgent">Urgente</option>
                </select>
                <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">
                  Elle fixe les délais de réponse et de résolution.
                </span>
              </label>
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Origine</span>
                <select className="input mt-1" value={form.source}
                        onChange={(e) => setForm({ ...form, source: e.target.value })}>
                  <option value="phone">Appel téléphonique</option>
                  <option value="email">E-mail</option>
                  <option value="whatsapp">WhatsApp</option>
                  <option value="internal">Signalement interne</option>
                  <option value="field">Constat terrain</option>
                </select>
              </label>
              <label className="block">
                <span className="text-sm text-gray-600 dark:text-gray-300">Catégorie</span>
                <input className="input mt-1" value={form.category}
                       onChange={(e) => setForm({ ...form, category: e.target.value })} />
              </label>
            </div>
            <div className="flex gap-2">
              <Button loading={creer.isPending}
                      disabled={!form.contact || !form.subject.trim()}
                      onClick={() => creer.mutate()}>
                Enregistrer
              </Button>
              <Button variant="outline" onClick={() => setOuvert(false)}>Annuler</Button>
            </div>
          </div>
        </div>
      )}

      <nav className="flex gap-1 border-b border-gray-200 dark:border-ink-700 overflow-x-auto">
        {VUES.map((v) => (
          <button
            key={v.cle} onClick={() => setVue(v.cle)}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px whitespace-nowrap ${
              vue === v.cle
                ? 'border-brand-600 text-brand-700 dark:text-brand-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            {v.label}
          </button>
        ))}
      </nav>

      {ticketsQuery.isLoading ? <LoadingSpinner /> : tickets.length === 0 ? (
        <div className="card">
          <div className="card-content text-center py-12">
            <LifeBuoy className="h-10 w-10 mx-auto text-gray-400 mb-3" />
            <h3 className="font-medium text-gray-900 dark:text-white">Rien dans cette vue</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
              Chaque appel enregistré ici entre dans le coût du contrat du client.
              C'est ce chiffre qui manque au moment de renégocier.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {tickets.map((ticket) => (
            <div key={ticket.id} className="card">
              <div className="card-content space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-gray-500">{ticket.number}</span>
                      <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                        COULEUR_PRIORITE[ticket.priority]}`}>
                        {ticket.priority_display}
                      </span>
                      {ticket.is_breached && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-red-100 dark:bg-red-900/40 px-2 py-0.5 text-xs text-red-800 dark:text-red-300">
                          <AlertTriangle className="h-3 w-3" /> hors délai
                        </span>
                      )}
                      {ticket.appointment && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-brand-100 dark:bg-brand-900/40 px-2 py-0.5 text-xs text-brand-700 dark:text-brand-300">
                          <CalendarPlus className="h-3 w-3" /> intervention
                        </span>
                      )}
                    </p>
                    <h3 className="mt-1 font-semibold text-gray-900 dark:text-white">
                      {ticket.subject}
                    </h3>
                    <p className="text-sm text-gray-500 dark:text-gray-400">
                      {ticket.contact_name}
                      {ticket.site_name && ` · ${ticket.site_name}`}
                      {` · ${ticket.source_display}`}
                      {` · ${ticket.status_display}`}
                      {ticket.assigned_to_name && ` · ${ticket.assigned_to_name}`}
                    </p>
                    {ticket.is_open && ticket.resolution_due_at && (
                      <p className="mt-1 flex items-center gap-1 text-sm text-gray-500 dark:text-gray-400">
                        <Timer className="h-3.5 w-3.5" />
                        À résoudre avant le {formatDateTime(ticket.resolution_due_at)}
                      </p>
                    )}
                  </div>

                  <div className="flex shrink-0 flex-wrap gap-2">
                    {ticket.is_open && !ticket.first_response_at && (
                      <Button variant="outline" size="sm"
                              onClick={() => transition.mutate({ id: ticket.id, action: 'respond' })}>
                        J'ai répondu
                      </Button>
                    )}
                    {ticket.is_open && (
                      <Button size="sm"
                              onClick={() => {
                                const texte = window.prompt('Comment le problème a-t-il été réglé ?')
                                if (texte !== null) {
                                  transition.mutate({
                                    id: ticket.id, action: 'resolve',
                                    data: { resolution: texte },
                                  })
                                }
                              }}>
                        Résoudre
                      </Button>
                    )}
                    {!ticket.is_open && (
                      <Button variant="outline" size="sm"
                              onClick={() => transition.mutate({ id: ticket.id, action: 'reopen' })}>
                        Rouvrir
                      </Button>
                    )}
                    <Button variant="ghost" size="sm"
                            onClick={() => setDetail(detail === ticket.id ? null : ticket.id)}>
                      {detail === ticket.id ? 'Masquer' : 'Suivi'}
                    </Button>
                  </div>
                </div>

                {ticket.resolution && (
                  <p className="rounded-lg bg-green-50 dark:bg-green-900/20 p-3 text-sm text-green-800 dark:text-green-300">
                    {ticket.resolution}
                  </p>
                )}

                {detail === ticket.id && (
                  <CommentThread
                    target="helpdesk.ticket"
                    objectId={ticket.id}
                    title="Suivi"
                    allowClientVisible
                  />
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default HelpdeskPage

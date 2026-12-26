import React, { useEffect, useState } from 'react'
import axios from 'axios'
import { LifeBuoy, Plus, Send } from 'lucide-react'

import { formatDate } from '../../utils/date'

/**
 * Assistance dans le portail client.
 *
 * C'est ce qui fait qu'un client revient sur le lien : savoir où en est sa
 * demande. Sans cette section, le portail s'ouvre une fois pour télécharger une
 * facture, puis s'oublie — et le standard continue de sonner.
 *
 * Le client ne choisit pas la priorité : l'engagement de délai est celui de
 * l'entreprise, pas une case à cocher par le demandeur.
 */

const API_BASE = (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1'

const STATUT: Record<string, { label: string; cls: string }> = {
  new: { label: 'Reçue', cls: 'bg-brand-100 text-brand-700' },
  open: { label: 'En cours', cls: 'bg-amber-100 text-amber-700' },
  pending: { label: 'En attente de votre retour', cls: 'bg-amber-100 text-amber-700' },
  resolved: { label: 'Résolue', cls: 'bg-green-100 text-green-700' },
  closed: { label: 'Clôturée', cls: 'bg-gray-100 text-gray-500' },
}

interface Message {
  id: number
  body: string
  author: string
  from_client: boolean
  created_at: string
}

interface Ticket {
  id: number
  number: string
  subject: string
  description: string
  status: string
  status_display: string
  created_at: string
  resolution: string
  site: string
  messages?: Message[]
}

const PortalSupport: React.FC<{ token: string }> = ({ token }) => {
  const [tickets, setTickets] = useState<Ticket[]>([])
  const [ouvert, setOuvert] = useState(false)
  const [detail, setDetail] = useState<Ticket | null>(null)
  const [form, setForm] = useState({ subject: '', description: '' })
  const [reponse, setReponse] = useState('')
  const [enCours, setEnCours] = useState(false)
  const [erreur, setErreur] = useState<string | null>(null)

  const charger = () => {
    axios.get(`${API_BASE}/portal/${token}/tickets/`)
      .then((r) => setTickets(r.data))
      .catch(() => {})
  }

  useEffect(charger, [token])

  const ouvrirDetail = (ticket: Ticket) => {
    axios.get(`${API_BASE}/portal/${token}/tickets/${ticket.id}/`)
      .then((r) => { setDetail(r.data); setReponse('') })
      .catch(() => {})
  }

  const creer = () => {
    setEnCours(true); setErreur(null)
    axios.post(`${API_BASE}/portal/${token}/tickets/`, form)
      .then((r) => {
        setForm({ subject: '', description: '' })
        setOuvert(false)
        setDetail(r.data)
        charger()
      })
      .catch((e) => setErreur(
        e?.response?.data?.error || "Votre demande n'a pas pu être envoyée."))
      .finally(() => setEnCours(false))
  }

  const repondre = () => {
    if (!detail || !reponse.trim()) return
    setEnCours(true); setErreur(null)
    axios.post(`${API_BASE}/portal/${token}/tickets/${detail.id}/reply/`, { body: reponse })
      .then((r) => { setDetail(r.data); setReponse(''); charger() })
      .catch((e) => setErreur(
        e?.response?.data?.error || "Votre message n'a pas pu être envoyé."))
      .finally(() => setEnCours(false))
  }

  return (
    <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
      <div className="px-5 py-4 border-b border-gray-100 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <LifeBuoy className="h-5 w-5 text-brand-600" />
          <h2 className="font-semibold text-gray-900">Vos demandes</h2>
        </div>
        <button
          onClick={() => { setOuvert((v) => !v); setDetail(null) }}
          className="inline-flex items-center gap-1 rounded-md bg-brand-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-brand-700"
        >
          <Plus className="h-3.5 w-3.5" /> Nouvelle demande
        </button>
      </div>

      {erreur && (
        <p className="mx-5 mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{erreur}</p>
      )}

      {ouvert && (
        <div className="border-b border-gray-100 p-5 space-y-3">
          <label className="block">
            <span className="text-sm text-gray-600">Objet de votre demande</span>
            <input
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm"
              placeholder="Aucun passage ce matin"
              value={form.subject}
              onChange={(e) => setForm({ ...form, subject: e.target.value })}
            />
          </label>
          <label className="block">
            <span className="text-sm text-gray-600">Détails</span>
            <textarea
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm"
              rows={3} value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
          </label>
          <p className="text-xs text-gray-500">
            Votre demande est enregistrée et suivie. Vous serez recontacté selon
            les délais prévus à votre contrat.
          </p>
          <button
            onClick={creer} disabled={enCours || !form.subject.trim()}
            className="rounded-md bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50"
          >
            Envoyer
          </button>
        </div>
      )}

      {tickets.length === 0 && !ouvert ? (
        <p className="p-5 text-sm text-gray-500">
          Vous n'avez aucune demande en cours.
        </p>
      ) : (
        <ul className="divide-y divide-gray-100">
          {tickets.map((ticket) => {
            const st = STATUT[ticket.status] || { label: ticket.status_display, cls: 'bg-gray-100 text-gray-600' }
            const actif = detail?.id === ticket.id
            return (
              <li key={ticket.id} className="px-5 py-4">
                <button
                  onClick={() => (actif ? setDetail(null) : ouvrirDetail(ticket))}
                  className="flex w-full flex-wrap items-center justify-between gap-2 text-left"
                >
                  <span className="min-w-0">
                    <span className="font-medium text-gray-900">{ticket.subject}</span>
                    <span className="block text-xs text-gray-500">
                      {ticket.number} · {formatDate(ticket.created_at)}
                      {ticket.site && ` · ${ticket.site}`}
                    </span>
                  </span>
                  <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>
                    {st.label}
                  </span>
                </button>

                {actif && detail && (
                  <div className="mt-3 space-y-3 border-t border-gray-100 pt-3">
                    {detail.description && (
                      <p className="whitespace-pre-wrap text-sm text-gray-600">
                        {detail.description}
                      </p>
                    )}

                    {(detail.messages || []).map((m) => (
                      <div
                        key={m.id}
                        className={`rounded-lg p-3 text-sm ${
                          m.from_client
                            ? 'ml-8 bg-brand-50 text-brand-900'
                            : 'mr-8 bg-gray-50 text-gray-700'
                        }`}
                      >
                        <p className="mb-1 text-xs text-gray-500">
                          {m.author} · {formatDate(m.created_at)}
                        </p>
                        <p className="whitespace-pre-wrap">{m.body}</p>
                      </div>
                    ))}

                    {detail.resolution && (
                      <p className="rounded-lg bg-green-50 p-3 text-sm text-green-800">
                        {detail.resolution}
                      </p>
                    )}

                    <div className="flex gap-2">
                      <input
                        className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm"
                        placeholder="Écrire un message…"
                        value={reponse}
                        onChange={(e) => setReponse(e.target.value)}
                        onKeyDown={(e) => { if (e.key === 'Enter') repondre() }}
                      />
                      <button
                        onClick={repondre} disabled={enCours || !reponse.trim()}
                        className="inline-flex items-center gap-1 rounded-md bg-brand-600 px-3 py-2 text-sm text-white hover:bg-brand-700 disabled:opacity-50"
                      >
                        <Send className="h-4 w-4" />
                      </button>
                    </div>
                    {!['resolved', 'closed'].includes(detail.status) ? null : (
                      <p className="text-xs text-gray-500">
                        Cette demande est close. Un nouveau message la rouvrira.
                      </p>
                    )}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

export default PortalSupport

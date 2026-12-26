import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { AtSign, MessageSquare, Pencil, Send, Trash2 } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import { formatDateTime } from '../../utils/date'

/**
 * Fil de discussion attaché à un enregistrement.
 *
 * À poser sur n'importe quelle fiche déclarée côté serveur. Le composant gère
 * seul ses droits : le serveur refuse la lecture à qui n'a pas accès à la
 * section, et le fil s'affiche alors vide plutôt qu'en erreur — inutile
 * d'annoncer à quelqu'un l'existence d'une conversation qu'il ne peut pas lire.
 *
 * Les mentions se choisissent dans une liste, elles ne se devinent pas du
 * texte : le libellé d'un compte peut changer, l'identifiant non.
 */

interface Message {
  id: number
  body: string
  author: number | null
  author_name: string
  mentions: number[]
  mention_names: string[]
  is_internal: boolean
  is_from_client: boolean
  created_at: string
  edited_at: string | null
  deleted_at: string | null
  can_edit: boolean
}

interface Props {
  target: string
  objectId: number
  title?: string
  /**
   * Autorise le partage d'un message avec le client via son portail. À n'activer
   * que sur les fiches qui ont une contrepartie côté client — un ticket, pas un
   * bon de commande fournisseur.
   */
  allowClientVisible?: boolean
}

const CommentThread: React.FC<Props> = ({
  target, objectId, title = 'Discussion', allowClientVisible = false,
}) => {
  const queryClient = useQueryClient()
  const moi = useAppSelector((s) => s.auth.user) as any
  const [texte, setTexte] = useState('')
  const [mentions, setMentions] = useState<number[]>([])
  const [choixMention, setChoixMention] = useState(false)
  const [visibleClient, setVisibleClient] = useState(false)
  const [edition, setEdition] = useState<{ id: number; body: string } | null>(null)

  const cle = ['comments', target, objectId]

  const filQuery = useQuery<Message[]>({
    queryKey: cle,
    queryFn: () => apiService.getComments(target, objectId),
    enabled: Boolean(target && objectId),
    // Un 403 signifie « pas accès à cette section » : on n'insiste pas.
    retry: false,
  })

  const mentionnablesQuery = useQuery<{ id: number; name: string }[]>({
    queryKey: [...cle, 'mentionable'],
    queryFn: () => apiService.getMentionable(target, objectId),
    enabled: choixMention,
    staleTime: 5 * 60 * 1000,
  })

  const rafraichir = () => queryClient.invalidateQueries({ queryKey: cle })
  const echec = (e: any) =>
    toast.error(e?.response?.data?.detail || e?.response?.data?.body?.[0]
      || "Le message n'a pas pu être envoyé.")

  const envoyer = useMutation({
    mutationFn: () => apiService.postComment(
      target, objectId, texte, mentions, !visibleClient),
    onSuccess: () => {
      setTexte('')
      setMentions([])
      setChoixMention(false)
      setVisibleClient(false)
      rafraichir()
    },
    onError: echec,
  })

  const modifier = useMutation({
    mutationFn: ({ id, body }: { id: number; body: string }) =>
      apiService.updateComment(target, objectId, id, body),
    onSuccess: () => { setEdition(null); rafraichir() },
    onError: echec,
  })

  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteComment(target, objectId, id),
    onSuccess: rafraichir,
    onError: echec,
  })

  // Accès refusé : on n'affiche rien du tout.
  if (filQuery.isError) return null

  const messages = filQuery.data || []
  const nomsMentionnes = mentionnablesQuery.data?.filter((u) => mentions.includes(u.id)) || []

  return (
    <div className="card">
      <div className="card-content space-y-4">
        <h3 className="flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
          <MessageSquare className="h-4 w-4 text-brand-600" />
          {title}
          {messages.length > 0 && (
            <span className="rounded-full bg-gray-100 dark:bg-ink-800 px-2 py-0.5 text-xs font-normal">
              {messages.length}
            </span>
          )}
        </h3>

        {messages.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Rien n'a encore été noté ici. Ce qui s'écrit dans ce fil reste
            attaché à la fiche — contrairement à un message envoyé ailleurs.
          </p>
        ) : (
          <ul className="space-y-3">
            {messages.map((message) => (
              <li key={message.id} className="flex gap-3">
                <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-100 dark:bg-brand-900/40 text-xs font-medium text-brand-700 dark:text-brand-300">
                  {(message.author_name || '?').slice(0, 2).toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-baseline gap-x-2">
                    <span className="font-medium text-gray-900 dark:text-white">
                      {message.author_name || 'Utilisateur retiré'}
                    </span>
                    <span className="text-xs text-gray-400">
                      {formatDateTime(message.created_at)}
                      {message.edited_at && ' · modifié'}
                    </span>
                    {message.is_from_client && (
                      <span className="rounded-full bg-brand-100 dark:bg-brand-900/40 px-2 py-0.5 text-xs text-brand-700 dark:text-brand-300">
                        depuis le portail
                      </span>
                    )}
                    {!message.is_internal && !message.is_from_client && (
                      <span className="rounded-full bg-amber-100 dark:bg-amber-900/30 px-2 py-0.5 text-xs text-amber-800 dark:text-amber-300">
                        visible du client
                      </span>
                    )}
                  </p>

                  {edition?.id === message.id ? (
                    <div className="mt-1 flex gap-2">
                      <input
                        className="input flex-1" value={edition.body}
                        onChange={(e) => setEdition({ ...edition, body: e.target.value })}
                      />
                      <Button
                        size="sm" loading={modifier.isPending}
                        disabled={!edition.body.trim()}
                        onClick={() => modifier.mutate(edition)}
                      >
                        Enregistrer
                      </Button>
                      <Button variant="outline" size="sm" onClick={() => setEdition(null)}>
                        Annuler
                      </Button>
                    </div>
                  ) : message.deleted_at ? (
                    <p className="text-sm italic text-gray-400">Message supprimé</p>
                  ) : (
                    <p className="whitespace-pre-wrap text-sm text-gray-700 dark:text-gray-200">
                      {message.body}
                    </p>
                  )}

                  {message.mention_names.length > 0 && (
                    <p className="mt-1 text-xs text-brand-700 dark:text-brand-400">
                      <AtSign className="mr-0.5 inline h-3 w-3" />
                      {message.mention_names.join(', ')}
                    </p>
                  )}
                </div>

                {message.can_edit && !message.deleted_at && edition?.id !== message.id && (
                  <div className="flex shrink-0 gap-1">
                    <Button
                      variant="ghost" size="sm" aria-label="Modifier le message"
                      onClick={() => setEdition({ id: message.id, body: message.body })}
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      variant="ghost" size="sm" aria-label="Supprimer le message"
                      onClick={() => supprimer.mutate(message.id)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}

        <div className="space-y-2 border-t border-mist-200 dark:border-ink-700 pt-3">
          <div className="flex gap-2">
            <input
              className="input flex-1"
              placeholder="Noter une information sur cette fiche…"
              value={texte}
              onChange={(e) => setTexte(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && texte.trim()) {
                  e.preventDefault()
                  envoyer.mutate()
                }
              }}
            />
            <Button
              variant="outline" size="md" aria-label="Mentionner quelqu'un"
              onClick={() => setChoixMention((v) => !v)}
            >
              <AtSign className="h-4 w-4" />
            </Button>
            <Button
              size="md" loading={envoyer.isPending} disabled={!texte.trim()}
              onClick={() => envoyer.mutate()}
            >
              <Send className="h-4 w-4" />
            </Button>
          </div>

          {choixMention && (
            <div className="rounded-lg border border-mist-200 dark:border-ink-700 p-3">
              <p className="mb-2 text-xs text-gray-500 dark:text-gray-400">
                Seules les personnes ayant accès à cette section sont proposées.
              </p>
              <div className="flex flex-wrap gap-2">
                {(mentionnablesQuery.data || [])
                  .filter((u) => u.id !== moi?.id)
                  .map((u) => {
                    const choisi = mentions.includes(u.id)
                    return (
                      <button
                        key={u.id}
                        type="button"
                        onClick={() => setMentions((l) =>
                          choisi ? l.filter((i) => i !== u.id) : [...l, u.id])}
                        className={`rounded-full border px-3 py-1 text-sm ${
                          choisi
                            ? 'border-brand-600 bg-brand-50 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300'
                            : 'border-gray-300 dark:border-ink-600 text-gray-600 dark:text-gray-300'
                        }`}
                      >
                        {u.name}
                      </button>
                    )
                  })}
              </div>
            </div>
          )}

          {allowClientVisible && (
            <label className="inline-flex items-start gap-2 text-sm text-gray-700 dark:text-gray-200">
              <input
                type="checkbox" className="mt-0.5 h-4 w-4 rounded border-gray-300"
                checked={visibleClient}
                onChange={(e) => setVisibleClient(e.target.checked)}
              />
              <span>
                Visible par le client dans son portail
                <span className="block text-xs text-gray-500 dark:text-gray-400">
                  Décoché par défaut : publier doit être un geste conscient.
                </span>
              </span>
            </label>
          )}

          {nomsMentionnes.length > 0 && (
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Seront prévenus : {nomsMentionnes.map((u) => u.name).join(', ')}
            </p>
          )}
        </div>
      </div>
    </div>
  )
}

export default CommentThread

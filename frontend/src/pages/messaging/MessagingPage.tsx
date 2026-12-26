import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  ArrowLeft, Download, FileText, LogOut, MessageCircle, Mic, Paperclip, Pause,
  Pencil, Phone, Play, Plus, Search, Send, Settings, Trash2, Users, UserMinus,
  UserPlus, X,
} from 'lucide-react'

import { useAppSelector, useAppDispatch } from '../../store'
import { setUnreadCount } from '../../store/slices/messagingSlice'
import { apiService } from '../../services/api'
import { chatSocket, ChatEvent } from '../../services/chatSocket'
import { callManager } from '../../services/callManager'
import { formatDayMonth, formatTime as formatClockTime } from '../../utils/date'

interface ChatUser {
  id: number
  username: string
  full_name: string
  avatar?: string | null
}

interface LastMessage {
  id: number
  content: string
  sender_id: number | null
  created_at: string
}

interface Conversation {
  id: number
  is_group: boolean
  name: string
  display_name: string
  participants: ChatUser[]
  created_by: number | null
  last_message: LastMessage | null
  unread_count: number
  reads: Record<string, string | null>
  last_message_at: string
}

interface Message {
  id: number
  conversation: number
  sender: ChatUser | null
  content: string
  attachment_url: string | null
  attachment_type: 'audio' | 'image' | 'file' | 'call' | ''
  attachment_name: string | null
  attachment_size: number | null
  duration_seconds: number | null
  is_deleted: boolean
  edited_at: string | null
  created_at: string
}

// Applique localement l'effet d'une suppression (bulle « Message supprimé »).
const asDeleted = (m: Message): Message => ({
  ...m, is_deleted: true, content: '', attachment_url: null, attachment_type: '',
  attachment_name: null, attachment_size: null, duration_seconds: null,
})

const formatSize = (bytes: number): string =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} Ko` : `${(bytes / 1024 / 1024).toFixed(1)} Mo`

const formatTime = (iso: string): string => {
  const date = new Date(iso)
  const now = new Date()
  const sameDay = date.toDateString() === now.toDateString()
  if (sameDay) return formatClockTime(date)
  return formatDayMonth(date)
}

const formatDuration = (seconds: number): string => {
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m}:${String(s).padStart(2, '0')}`
}

const MessagingPage: React.FC = () => {
  const { t } = useTranslation()
  const me = useAppSelector((state) => state.auth.user) as { id: number } | null
  const dispatch = useAppDispatch()

  const [conversations, setConversations] = useState<Conversation[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [draft, setDraft] = useState('')
  const [search, setSearch] = useState('')
  const [typingUser, setTypingUser] = useState<string | null>(null)
  const [showNewModal, setShowNewModal] = useState(false)
  const [showGroupModal, setShowGroupModal] = useState(false)
  const [loadingMessages, setLoadingMessages] = useState(false)
  const [sending, setSending] = useState(false)
  const [onlineIds, setOnlineIds] = useState<number[]>([])
  const [editing, setEditing] = useState<Message | null>(null)
  const [msgResults, setMsgResults] = useState<Message[]>([])

  const bottomRef = useRef<HTMLDivElement>(null)
  const typingTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const lastTypingSent = useRef(0)
  const selectedIdRef = useRef<number | null>(null)
  selectedIdRef.current = selectedId

  const selected = useMemo(
    () => conversations.find((c) => c.id === selectedId) || null,
    [conversations, selectedId]
  )

  const refreshGlobalUnread = useCallback(() => {
    apiService
      .getUnreadMessagesCount()
      .then((data) => dispatch(setUnreadCount(data.unread_count)))
      .catch(() => undefined)
  }, [dispatch])

  const loadConversations = useCallback(async () => {
    try {
      const data = await apiService.getConversations()
      const list: Conversation[] = Array.isArray(data) ? data : data.results || []
      setConversations(list)
      // Si la conversation ouverte a disparu (retiré du groupe), on la ferme.
      if (selectedIdRef.current && !list.some((c) => c.id === selectedIdRef.current)) {
        setSelectedId(null)
        setMessages([])
      }
    } catch (e) {
      console.warn('Chargement des conversations échoué :', e)
    }
  }, [])

  // Événements temps réel (la connexion WebSocket vit dans le DashboardLayout).
  useEffect(() => {
    loadConversations()

    const unsubscribe = chatSocket.subscribe((event: ChatEvent) => {
      if (event.type === 'chat_message') {
        const msg = event.message as Message
        const convId = event.conversation_id as number

        if (convId === selectedIdRef.current) {
          setMessages((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev, msg]))
          setTypingUser(null)
          // Conversation ouverte : on la marque lue immédiatement.
          if (msg.sender && me && msg.sender.id !== me.id) {
            apiService.markConversationRead(convId).then(refreshGlobalUnread).catch(() => undefined)
          }
        }

        setConversations((prev) => {
          const updated = prev.map((c) =>
            c.id === convId
              ? {
                  ...c,
                  last_message: {
                    id: msg.id,
                    content: msg.content || (msg.attachment_type === 'audio' ? `🎤 ${t('messaging.voiceMessage')}` : `📎 ${t('messaging.attachment')}`),
                    sender_id: msg.sender?.id ?? null,
                    created_at: msg.created_at,
                  },
                  last_message_at: msg.created_at,
                  unread_count:
                    convId === selectedIdRef.current || (me && msg.sender?.id === me.id)
                      ? c.unread_count
                      : c.unread_count + 1,
                }
              : c
          )
          return updated.sort(
            (a, b) => new Date(b.last_message_at).getTime() - new Date(a.last_message_at).getTime()
          )
        })
      } else if (event.type === 'chat_typing') {
        if (event.conversation_id === selectedIdRef.current) {
          setTypingUser(event.user_name as string)
          if (typingTimer.current) clearTimeout(typingTimer.current)
          typingTimer.current = setTimeout(() => setTypingUser(null), 3000)
        }
      } else if (event.type === 'chat_conversation_created' || event.type === 'chat_conversation_updated') {
        loadConversations()
      } else if (event.type === 'chat_message_deleted') {
        const mid = event.message_id as number
        if (event.conversation_id === selectedIdRef.current) {
          setMessages((prev) => prev.map((m) => (m.id === mid ? asDeleted(m) : m)))
        }
        setConversations((prev) =>
          prev.map((c) =>
            c.id === event.conversation_id && c.last_message?.id === mid
              ? { ...c, last_message: { ...c.last_message, content: t('messaging.messageDeleted') } }
              : c
          )
        )
      } else if (event.type === 'chat_message_updated') {
        const msg = event.message as Message
        if (event.conversation_id === selectedIdRef.current) {
          setMessages((prev) => prev.map((m) => (m.id === msg.id ? msg : m)))
        }
        setConversations((prev) =>
          prev.map((c) =>
            c.id === event.conversation_id && c.last_message?.id === msg.id
              ? { ...c, last_message: { ...c.last_message, content: msg.content.slice(0, 200) } }
              : c
          )
        )
      } else if (event.type === 'chat_presence') {
        const userId = event.user_id as number
        setOnlineIds((prev) =>
          event.online
            ? prev.includes(userId) ? prev : [...prev, userId]
            : prev.filter((id) => id !== userId)
        )
      } else if (event.type === 'chat_read') {
        setConversations((prev) =>
          prev.map((c) =>
            c.id === event.conversation_id
              ? { ...c, reads: { ...c.reads, [String(event.user_id)]: event.read_at as string } }
              : c
          )
        )
      }
    })

    // Présence initiale (les changements arrivent ensuite par WebSocket).
    apiService.getOnlineUsers().then((d) => setOnlineIds(d.online)).catch(() => undefined)

    return () => {
      unsubscribe()
      if (typingTimer.current) clearTimeout(typingTimer.current)
    }
  }, [loadConversations, me, refreshGlobalUnread, t])

  // Ouverture d'une conversation : charge les messages et marque lu.
  const openConversation = useCallback(async (conversationId: number) => {
    setSelectedId(conversationId)
    setMessages([])
    setTypingUser(null)
    setLoadingMessages(true)
    try {
      const data = await apiService.getConversationMessages(conversationId)
      setMessages(data.results)
      setHasMore(data.has_more)
      await apiService.markConversationRead(conversationId)
      setConversations((prev) =>
        prev.map((c) => (c.id === conversationId ? { ...c, unread_count: 0 } : c))
      )
      refreshGlobalUnread()
    } catch (e) {
      console.warn('Chargement des messages échoué :', e)
    } finally {
      setLoadingMessages(false)
    }
  }, [refreshGlobalUnread])

  const loadOlder = async () => {
    if (!selectedId || messages.length === 0) return
    try {
      const data = await apiService.getConversationMessages(selectedId, messages[0].id)
      setMessages((prev) => [...data.results, ...prev])
      setHasMore(data.has_more)
    } catch (e) {
      console.warn('Chargement des anciens messages échoué :', e)
    }
  }

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length, typingUser])

  const appendSent = (msg: Message) => {
    setMessages((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev, msg]))
  }

  const handleSend = async () => {
    const content = draft.trim()
    if (!content || !selectedId || sending) return
    setSending(true)
    try {
      if (editing) {
        const msg = await apiService.editMessage(selectedId, editing.id, content)
        setMessages((prev) => prev.map((m) => (m.id === msg.id ? msg : m)))
        setEditing(null)
      } else {
        const msg = await apiService.sendMessage(selectedId, content)
        appendSent(msg)
      }
      setDraft('')
    } catch (e) {
      console.warn("Envoi du message échoué :", e)
    } finally {
      setSending(false)
    }
  }

  const startEdit = (msg: Message) => {
    setEditing(msg)
    setDraft(msg.content)
  }

  const cancelEdit = () => {
    setEditing(null)
    setDraft('')
  }

  const handleDelete = async (msg: Message) => {
    if (!selectedId) return
    if (!window.confirm(t('messaging.confirmDeleteMessage'))) return
    try {
      await apiService.deleteMessage(selectedId, msg.id)
      setMessages((prev) => prev.map((m) => (m.id === msg.id ? asDeleted(m) : m)))
      if (editing?.id === msg.id) cancelEdit()
    } catch (e) {
      console.warn('Suppression du message échouée :', e)
    }
  }

  const handleSendFile = async (file: File) => {
    if (!selectedId) return
    setSending(true)
    try {
      const msg = await apiService.sendAttachment(selectedId, file)
      appendSent(msg)
    } catch (e: any) {
      console.warn('Envoi de la pièce jointe échoué :', e)
      window.alert(e?.response?.data?.non_field_errors?.[0] || 'Envoi de la pièce jointe impossible.')
    } finally {
      setSending(false)
    }
  }

  const handleSendVoice = async (blob: Blob, durationSec: number, mimeType: string) => {
    if (!selectedId) return
    setSending(true)
    try {
      const ext = mimeType.includes('mp4') ? 'm4a' : 'webm'
      const msg = await apiService.sendVoiceMessage(selectedId, blob, durationSec, `voice.${ext}`)
      appendSent(msg)
    } catch (e) {
      console.warn('Envoi du message vocal échoué :', e)
    } finally {
      setSending(false)
    }
  }

  const handleDraftChange = (value: string) => {
    setDraft(value)
    // Indicateur de frappe : au plus un signal toutes les 2 s.
    if (selectedId && Date.now() - lastTypingSent.current > 2000) {
      lastTypingSent.current = Date.now()
      chatSocket.sendTyping(selectedId)
    }
  }

  // Ouverture d'une conversation : reset de l'édition en cours.
  useEffect(() => {
    setEditing(null)
  }, [selectedId])

  // Recherche de messages (débouncée) en plus du filtre sur les noms.
  useEffect(() => {
    const q = search.trim()
    if (q.length < 2) {
      setMsgResults([])
      return
    }
    const timer = setTimeout(() => {
      apiService
        .searchMessages(q)
        .then((d) => setMsgResults(d.results))
        .catch(() => setMsgResults([]))
    }, 300)
    return () => clearTimeout(timer)
  }, [search])

  const filteredConversations = conversations.filter((c) =>
    c.display_name.toLowerCase().includes(search.toLowerCase())
  )

  // Interlocuteur d'une conversation directe (présence, accusés de lecture).
  const otherOf = (conv: Conversation): ChatUser | null =>
    conv.is_group || me == null ? null : conv.participants.find((p) => p.id !== me.id) || null

  const isOnline = (conv: Conversation): boolean => {
    const other = otherOf(conv)
    return other != null && onlineIds.includes(other.id)
  }

  // « Vu » : dernier de MES messages lu par l'interlocuteur (conversations directes).
  const seenMessageId = useMemo(() => {
    if (!selected || selected.is_group || me == null) return null
    const other = otherOf(selected)
    const readAt = other ? selected.reads?.[String(other.id)] : null
    if (!readAt) return null
    const readTime = new Date(readAt).getTime()
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i]
      if (m.sender?.id === me.id && new Date(m.created_at).getTime() <= readTime) return m.id
    }
    return null
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, messages, me])

  return (
    <div className="h-[calc(100vh-8rem)] flex bg-white dark:bg-gray-800 rounded-lg shadow overflow-hidden">
      {/* Liste des conversations : plein écran sur mobile, colonne fixe dès md.
          Masquée sur mobile quand une conversation est ouverte (vue détail). */}
      <div className={`w-full md:w-80 flex-shrink-0 border-r border-gray-200 dark:border-gray-700 flex-col ${selectedId ? 'hidden md:flex' : 'flex'}`}>
        <div className="p-4 border-b border-gray-200 dark:border-gray-700">
          <div className="flex items-center justify-between mb-3">
            <h1 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
              <MessageCircle className="w-5 h-5" /> Messagerie
            </h1>
            <button
              onClick={() => setShowNewModal(true)}
              className="p-2 rounded-lg bg-brand-600 text-white hover:bg-brand-700"
              title={t('messaging.newConversation')}
            >
              <Plus className="w-4 h-4" />
            </button>
          </div>
          <div className="relative">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t('messaging.search')}
              className="w-full pl-9 pr-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-brand-500"
            />
          </div>
        </div>

        <div className="flex-1 overflow-y-auto">
          {filteredConversations.length === 0 && (
            <p className="p-4 text-sm text-gray-500 dark:text-gray-400">
              Aucune conversation. Créez-en une avec le bouton +.
            </p>
          )}
          {filteredConversations.map((conv) => (
            <button
              key={conv.id}
              onClick={() => openConversation(conv.id)}
              className={`w-full text-left px-4 py-3 border-b border-gray-100 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700 ${
                conv.id === selectedId ? 'bg-brand-50 dark:bg-gray-700' : ''
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="font-medium text-sm text-gray-900 dark:text-white truncate flex items-center gap-1.5">
                  {conv.is_group && <Users className="w-3.5 h-3.5 text-gray-400" />}
                  {!conv.is_group && (
                    <span
                      className={`w-2 h-2 rounded-full flex-shrink-0 ${
                        isOnline(conv) ? 'bg-green-500' : 'bg-gray-300 dark:bg-gray-600'
                      }`}
                    />
                  )}
                  {conv.display_name}
                </span>
                <span className="text-xs text-gray-400 flex-shrink-0 ml-2">
                  {conv.last_message ? formatTime(conv.last_message.created_at) : ''}
                </span>
              </div>
              <div className="flex items-center justify-between mt-0.5">
                <span className="text-xs text-gray-500 dark:text-gray-400 truncate">
                  {conv.last_message?.content || t('messaging.newConversation')}
                </span>
                {conv.unread_count > 0 && (
                  <span className="ml-2 flex-shrink-0 inline-flex items-center justify-center min-w-[1.25rem] h-5 px-1.5 text-xs font-semibold text-white bg-brand-600 rounded-full">
                    {conv.unread_count}
                  </span>
                )}
              </div>
            </button>
          ))}

          {/* Résultats de recherche dans les messages */}
          {search.trim().length >= 2 && msgResults.length > 0 && (
            <div>
              <p className="px-4 pt-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-gray-400">
                Messages trouvés
              </p>
              {msgResults.map((m) => (
                <button
                  key={`search-${m.id}`}
                  onClick={() => openConversation(m.conversation)}
                  className="w-full text-left px-4 py-2 border-b border-gray-100 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700"
                >
                  <span className="block text-xs font-medium text-gray-700 dark:text-gray-300">
                    {m.sender?.full_name || '—'} · {formatTime(m.created_at)}
                  </span>
                  <span className="block text-xs text-gray-500 dark:text-gray-400 truncate">
                    {m.content}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Fil de discussion : caché sur mobile tant qu'aucune conversation n'est
          ouverte (la liste occupe alors tout l'écran). */}
      <div className={`flex-1 flex-col min-w-0 ${selectedId ? 'flex' : 'hidden md:flex'}`}>
        {!selected ? (
          <div className="flex-1 flex items-center justify-center text-gray-400 dark:text-gray-500">
            <div className="text-center">
              <MessageCircle className="w-12 h-12 mx-auto mb-3 opacity-40" />
              <p>{t('messaging.selectConversation')}</p>
            </div>
          </div>
        ) : (
          <>
            <div className="px-4 py-3 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between gap-2">
              <button
                onClick={() => setSelectedId(null)}
                className="md:hidden p-2 -ml-2 rounded-lg text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 flex-shrink-0"
                title={t('messaging.backToConversations')}
              >
                <ArrowLeft className="w-5 h-5" />
              </button>
              <div className="min-w-0 flex-1">
                <h2 className="font-semibold text-gray-900 dark:text-white flex items-center gap-2 truncate">
                  {selected.is_group && <Users className="w-4 h-4 text-gray-400 flex-shrink-0" />}
                  {selected.display_name}
                </h2>
                {selected.is_group ? (
                  <p className="text-xs text-gray-500 dark:text-gray-400 truncate">
                    {selected.participants.map((p) => p.full_name).join(', ')}
                  </p>
                ) : (
                  <p className={`text-xs ${isOnline(selected) ? 'text-green-600 dark:text-green-400' : 'text-gray-400'}`}>
                    {isOnline(selected) ? 'En ligne' : 'Hors ligne'}
                  </p>
                )}
              </div>
              {!selected.is_group && (
                <button
                  onClick={() => callManager.startCall(selected.id, selected.display_name)}
                  className="p-2 rounded-lg text-green-600 hover:bg-green-50 dark:hover:bg-green-900/30 flex-shrink-0"
                  title={t('messaging.voiceCall')}
                >
                  <Phone className="w-4 h-4" />
                </button>
              )}
              {selected.is_group && (
                <button
                  onClick={() => setShowGroupModal(true)}
                  className="p-2 rounded-lg text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 flex-shrink-0"
                  title={t('messaging.groupSettings')}
                >
                  <Settings className="w-4 h-4" />
                </button>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-4 space-y-2">
              {hasMore && (
                <div className="text-center">
                  <button
                    onClick={loadOlder}
                    className="text-xs text-brand-600 dark:text-brand-400 hover:underline"
                  >
                    Charger les messages précédents
                  </button>
                </div>
              )}
              {loadingMessages && (
                <p className="text-center text-sm text-gray-400">Chargement…</p>
              )}
              {messages.map((msg) => {
                const mine = me != null && msg.sender?.id === me.id
                return (
                  <div key={msg.id}>
                    <div className={`group flex items-center gap-1 ${mine ? 'justify-end' : 'justify-start'}`}>
                      {/* Actions sur MES messages (au survol) */}
                      {mine && !msg.is_deleted && (
                        <span className="opacity-0 group-hover:opacity-100 transition-opacity flex gap-0.5">
                          {!msg.attachment_type && (
                            <button
                              onClick={() => startEdit(msg)}
                              className="p-1 rounded text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
                              title={t('common.edit')}
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                          )}
                          <button
                            onClick={() => handleDelete(msg)}
                            className="p-1 rounded text-gray-400 hover:text-red-500"
                            title={t('messaging.deleteForEveryone')}
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </span>
                      )}
                      <div
                        className={`max-w-[70%] rounded-2xl px-4 py-2 ${
                          mine
                            ? 'bg-brand-600 text-white rounded-br-md'
                            : 'bg-gray-100 dark:bg-gray-700 text-gray-900 dark:text-white rounded-bl-md'
                        }`}
                      >
                        {!mine && selected.is_group && msg.sender && (
                          <p className="text-xs font-semibold mb-0.5 text-brand-600 dark:text-brand-300">
                            {msg.sender.full_name}
                          </p>
                        )}
                        {msg.is_deleted ? (
                          <p className="text-sm italic opacity-70">{t('messaging.messageDeleted')}</p>
                        ) : msg.attachment_type === 'audio' && msg.attachment_url ? (
                          <AudioMessage
                            url={msg.attachment_url}
                            duration={msg.duration_seconds}
                            mine={mine}
                          />
                        ) : msg.attachment_type === 'image' && msg.attachment_url ? (
                          <ImageAttachment url={msg.attachment_url} name={msg.attachment_name} />
                        ) : msg.attachment_type === 'file' && msg.attachment_url ? (
                          <FileAttachment
                            url={msg.attachment_url}
                            name={msg.attachment_name}
                            size={msg.attachment_size}
                            mine={mine}
                          />
                        ) : null}
                        {!msg.is_deleted && !!msg.content && (
                          <p className="text-sm whitespace-pre-wrap break-words">{msg.content}</p>
                        )}
                        <p className={`text-[10px] mt-1 ${mine ? 'text-brand-200' : 'text-gray-400'}`}>
                          {msg.edited_at && !msg.is_deleted ? 'modifié · ' : ''}
                          {formatTime(msg.created_at)}
                        </p>
                      </div>
                    </div>
                    {msg.id === seenMessageId && (
                      <p className="text-right text-[10px] text-gray-400 mt-0.5 pr-1">Vu ✓✓</p>
                    )}
                  </div>
                )
              })}
              {typingUser && (
                <p className="text-xs text-gray-400 italic">{typingUser} est en train d'écrire…</p>
              )}
              <div ref={bottomRef} />
            </div>

            <Composer
              draft={draft}
              sending={sending}
              editing={editing != null}
              onCancelEdit={cancelEdit}
              onDraftChange={handleDraftChange}
              onSend={handleSend}
              onSendVoice={handleSendVoice}
              onSendFile={handleSendFile}
            />
          </>
        )}
      </div>

      {showNewModal && (
        <NewConversationModal
          meId={me?.id ?? null}
          onClose={() => setShowNewModal(false)}
          onCreated={async (conv) => {
            setShowNewModal(false)
            await loadConversations()
            openConversation(conv.id)
          }}
        />
      )}

      {showGroupModal && selected && (
        <GroupSettingsModal
          conversation={selected}
          meId={me?.id ?? null}
          onClose={() => setShowGroupModal(false)}
          onChanged={loadConversations}
          onLeft={() => {
            setShowGroupModal(false)
            setSelectedId(null)
            setMessages([])
            loadConversations()
          }}
        />
      )}
    </div>
  )
}

/** Zone de saisie : texte + pièce jointe + message vocal (MediaRecorder). */
const Composer: React.FC<{
  draft: string
  sending: boolean
  editing: boolean
  onCancelEdit: () => void
  onDraftChange: (v: string) => void
  onSend: () => void
  onSendVoice: (blob: Blob, durationSec: number, mimeType: string) => void
  onSendFile: (file: File) => void
}> = ({ draft, sending, editing, onCancelEdit, onDraftChange, onSend, onSendVoice, onSendFile }) => {
  const { t } = useTranslation()
  const [recording, setRecording] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [micError, setMicError] = useState<string | null>(null)

  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const discardRef = useRef(false)
  const startedAtRef = useRef(0)

  const cleanup = () => {
    if (timerRef.current) clearInterval(timerRef.current)
    timerRef.current = null
    recorderRef.current?.stream.getTracks().forEach((t) => t.stop())
    recorderRef.current = null
    setRecording(false)
    setElapsed(0)
  }

  useEffect(() => cleanup, [])

  const startRecording = async () => {
    setMicError(null)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mimeType = MediaRecorder.isTypeSupported('audio/webm')
        ? 'audio/webm'
        : 'audio/mp4' // Safari
      const recorder = new MediaRecorder(stream, { mimeType })
      chunksRef.current = []
      discardRef.current = false
      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data)
      }
      recorder.onstop = () => {
        const duration = Math.max(1, Math.round((Date.now() - startedAtRef.current) / 1000))
        if (!discardRef.current && chunksRef.current.length > 0) {
          onSendVoice(new Blob(chunksRef.current, { type: mimeType }), duration, mimeType)
        }
        cleanup()
      }
      recorderRef.current = recorder
      startedAtRef.current = Date.now()
      recorder.start()
      setRecording(true)
      setElapsed(0)
      timerRef.current = setInterval(
        () => setElapsed(Math.round((Date.now() - startedAtRef.current) / 1000)),
        500
      )
    } catch {
      setMicError("Micro inaccessible : vérifiez l'autorisation du navigateur.")
    }
  }

  const stopAndSend = () => {
    discardRef.current = false
    recorderRef.current?.stop()
  }

  const cancelRecording = () => {
    discardRef.current = true
    recorderRef.current?.stop()
  }

  if (recording) {
    return (
      <div className="p-3 border-t border-gray-200 dark:border-gray-700 flex items-center gap-3">
        <span className="flex items-center gap-2 text-sm text-red-600 font-medium">
          <span className="w-2.5 h-2.5 rounded-full bg-red-600 animate-pulse" />
          {formatDuration(elapsed)}
        </span>
        <span className="flex-1 text-sm text-gray-500 dark:text-gray-400">
          Enregistrement en cours…
        </span>
        <button
          onClick={cancelRecording}
          className="p-2.5 rounded-lg text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700"
          title={t('common.cancel')}
        >
          <Trash2 className="w-4 h-4" />
        </button>
        <button
          onClick={stopAndSend}
          className="p-2.5 rounded-lg bg-brand-600 text-white hover:bg-brand-700"
          title={t('messaging.sendVoice')}
        >
          <Send className="w-4 h-4" />
        </button>
      </div>
    )
  }

  return (
    <div className="border-t border-gray-200 dark:border-gray-700">
      {editing && (
        <div className="px-3 pt-2 flex items-center justify-between text-xs text-brand-600 dark:text-brand-300">
          <span className="flex items-center gap-1.5">
            <Pencil className="w-3 h-3" /> Modification du message
          </span>
          <button onClick={onCancelEdit} className="p-1 hover:text-brand-800" title="Annuler la modification">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
      {micError && <p className="px-3 pt-2 text-xs text-red-600">{micError}</p>}
      <div className="p-3 flex items-end gap-2">
        <input
          ref={fileInputRef}
          type="file"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) onSendFile(file)
            e.target.value = ''
          }}
        />
        <button
          onClick={() => fileInputRef.current?.click()}
          disabled={sending}
          className="p-2.5 rounded-lg text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-50"
          title={t('messaging.attachFile')}
        >
          <Paperclip className="w-4 h-4" />
        </button>
        <textarea
          value={draft}
          onChange={(e) => onDraftChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              onSend()
            }
          }}
          rows={1}
          placeholder={t('messaging.writeMessage')}
          className="flex-1 resize-none rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-900 dark:text-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
        />
        {draft.trim() || editing ? (
          <button
            onClick={onSend}
            disabled={sending || !draft.trim()}
            className="p-2.5 rounded-lg bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-50"
            title={editing ? t('messaging.saveEdit') : t('messaging.send')}
          >
            <Send className="w-4 h-4" />
          </button>
        ) : (
          <button
            onClick={startRecording}
            disabled={sending}
            className="p-2.5 rounded-lg bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-50"
            title={t('messaging.voiceMessage')}
          >
            <Mic className="w-4 h-4" />
          </button>
        )}
      </div>
    </div>
  )
}

/** Bulle audio : télécharge le média protégé (JWT) à la première lecture. */
const AudioMessage: React.FC<{
  url: string
  duration: number | null
  mine: boolean
}> = ({ url, duration, mine }) => {
  const [playing, setPlaying] = useState(false)
  const [loading, setLoading] = useState(false)
  const [progress, setProgress] = useState(0)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const objectUrlRef = useRef<string | null>(null)

  useEffect(() => {
    return () => {
      audioRef.current?.pause()
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current)
    }
  }, [])

  const toggle = async () => {
    if (playing) {
      audioRef.current?.pause()
      return
    }
    if (!audioRef.current) {
      setLoading(true)
      try {
        const objectUrl = await apiService.fetchProtectedMedia(url)
        objectUrlRef.current = objectUrl
        const audio = new Audio(objectUrl)
        audio.onplay = () => setPlaying(true)
        audio.onpause = () => setPlaying(false)
        audio.onended = () => {
          setPlaying(false)
          setProgress(0)
        }
        audio.ontimeupdate = () => {
          if (audio.duration > 0) setProgress(audio.currentTime / audio.duration)
        }
        audioRef.current = audio
      } catch {
        setLoading(false)
        return
      }
      setLoading(false)
    }
    audioRef.current.play().catch(() => undefined)
  }

  const barBg = mine ? 'bg-brand-400/60' : 'bg-gray-300 dark:bg-gray-500'
  const barFg = mine ? 'bg-white' : 'bg-brand-600'

  return (
    <div className="flex items-center gap-2 min-w-[11rem]">
      <button
        onClick={toggle}
        disabled={loading}
        className={`p-1.5 rounded-full flex-shrink-0 ${
          mine ? 'bg-white/20 hover:bg-white/30' : 'bg-brand-600/10 hover:bg-brand-600/20'
        }`}
        title={playing ? 'Pause' : 'Écouter'}
      >
        {playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
      </button>
      <div className={`flex-1 h-1.5 rounded-full overflow-hidden ${barBg}`}>
        <div className={`h-full ${barFg}`} style={{ width: `${Math.round(progress * 100)}%` }} />
      </div>
      <span className="text-xs flex-shrink-0">
        {loading ? '…' : duration != null ? formatDuration(duration) : '🎤'}
      </span>
    </div>
  )
}

/** Image jointe : chargée avec le JWT, cliquable pour l'ouvrir en grand. */
const ImageAttachment: React.FC<{ url: string; name: string | null }> = ({ url, name }) => {
  const [src, setSrc] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let revoked: string | null = null
    apiService
      .fetchProtectedMedia(url)
      .then((objectUrl) => {
        revoked = objectUrl
        setSrc(objectUrl)
      })
      .catch(() => setFailed(true))
    return () => {
      if (revoked) URL.revokeObjectURL(revoked)
    }
  }, [url])

  if (failed) return <p className="text-sm italic opacity-70">Image indisponible</p>
  if (!src) {
    return <div className="w-48 h-32 rounded-lg bg-black/10 dark:bg-white/10 animate-pulse" />
  }
  return (
    <img
      src={src}
      alt={name || 'image'}
      className="rounded-lg max-h-64 max-w-full cursor-pointer"
      onClick={() => window.open(src, '_blank')}
    />
  )
}

/** Fichier joint : nom + taille, téléchargement authentifié au clic. */
const FileAttachment: React.FC<{
  url: string
  name: string | null
  size: number | null
  mine: boolean
}> = ({ url, name, size, mine }) => {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)

  const download = async () => {
    if (busy) return
    setBusy(true)
    try {
      const objectUrl = await apiService.fetchProtectedMedia(url)
      const a = document.createElement('a')
      a.href = objectUrl
      a.download = name || 'fichier'
      a.click()
      setTimeout(() => URL.revokeObjectURL(objectUrl), 10000)
    } catch {
      // réessayable au prochain clic
    } finally {
      setBusy(false)
    }
  }

  return (
    <button
      onClick={download}
      className={`flex items-center gap-2 rounded-lg px-2 py-1.5 -mx-1 text-left ${
        mine ? 'hover:bg-white/10' : 'hover:bg-black/5 dark:hover:bg-white/10'
      }`}
      title={t('messaging.download')}
    >
      <FileText className="w-6 h-6 flex-shrink-0 opacity-80" />
      <span className="min-w-0">
        <span className="block text-sm font-medium truncate max-w-[14rem]">{name || 'Fichier'}</span>
        {size != null && <span className="block text-xs opacity-70">{formatSize(size)}</span>}
      </span>
      <Download className={`w-4 h-4 flex-shrink-0 opacity-70 ${busy ? 'animate-bounce' : ''}`} />
    </button>
  )
}

const NewConversationModal: React.FC<{
  meId: number | null
  onClose: () => void
  onCreated: (conv: Conversation) => void
}> = ({ meId, onClose, onCreated }) => {
  const { t } = useTranslation()
  const [users, setUsers] = useState<ChatUser[]>([])
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [groupName, setGroupName] = useState('')
  const [filter, setFilter] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    apiService
      .getUserDirectory()
      .then((data) => {
        const list: any[] = data.results || data
        setUsers(list.filter((u) => u.id !== meId))
      })
      .catch(() => setError(t('messaging.loadUsersFailed')))
  }, [meId, t])

  const toggle = (id: number) =>
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))

  const handleCreate = async () => {
    if (selectedIds.length === 0 || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      const conv = await apiService.createConversation({
        participant_ids: selectedIds,
        name: selectedIds.length > 1 ? groupName : '',
        is_group: selectedIds.length > 1,
      })
      onCreated(conv)
    } catch (e: any) {
      setError(e?.response?.data?.detail || t('messaging.createFailed'))
      setSubmitting(false)
    }
  }

  const visibleUsers = users.filter((u) =>
    (u.full_name || u.username).toLowerCase().includes(filter.toLowerCase())
  )

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50" onClick={onClose}>
      <div
        className="w-full max-w-md bg-white dark:bg-gray-800 rounded-lg shadow-xl p-5"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
            {t('messaging.newConversation')}
          </h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="w-5 h-5" />
          </button>
        </div>

        {selectedIds.length > 1 && (
          <input
            value={groupName}
            onChange={(e) => setGroupName(e.target.value)}
            placeholder={t('messaging.groupNamePlaceholder')}
            className="w-full mb-3 rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-900 dark:text-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
          />
        )}

        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder={t('messaging.searchUser')}
          className="w-full mb-2 rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-900 dark:text-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
        />

        <div className="max-h-64 overflow-y-auto border border-gray-200 dark:border-gray-700 rounded-lg divide-y divide-gray-100 dark:divide-gray-700">
          {visibleUsers.map((u) => (
            <label
              key={u.id}
              className="flex items-center gap-3 px-3 py-2 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700"
            >
              <input
                type="checkbox"
                checked={selectedIds.includes(u.id)}
                onChange={() => toggle(u.id)}
                className="rounded border-gray-300"
              />
              <span className="text-sm text-gray-900 dark:text-white">
                {u.full_name || u.username}
              </span>
            </label>
          ))}
          {visibleUsers.length === 0 && (
            <p className="px-3 py-4 text-sm text-gray-400 text-center">{t('messaging.noUser')}</p>
          )}
        </div>

        {error && <p className="mt-2 text-sm text-red-600">{error}</p>}

        <div className="mt-4 flex justify-end gap-2">
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700"
          >
            {t('common.cancel')}
          </button>
          <button
            onClick={handleCreate}
            disabled={selectedIds.length === 0 || submitting}
            className="px-4 py-2 text-sm rounded-lg bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-50"
          >
            {submitting ? t('messaging.creating') : t('messaging.start')}
          </button>
        </div>
      </div>
    </div>
  )
}

/** Paramètres d'un groupe : renommer, ajouter/retirer des membres, quitter. */
const GroupSettingsModal: React.FC<{
  conversation: Conversation
  meId: number | null
  onClose: () => void
  onChanged: () => void
  onLeft: () => void
}> = ({ conversation, meId, onClose, onChanged, onLeft }) => {
  const { t } = useTranslation()
  const isCreator = meId != null && conversation.created_by === meId
  const [name, setName] = useState(conversation.name || conversation.display_name)
  const [candidates, setCandidates] = useState<ChatUser[]>([])
  const [addIds, setAddIds] = useState<number[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const memberIds = new Set(conversation.participants.map((p) => p.id))
    apiService
      .getUserDirectory()
      .then((data) => {
        const list: ChatUser[] = data.results || data
        setCandidates(list.filter((u) => !memberIds.has(u.id)))
      })
      .catch(() => undefined)
  }, [conversation])

  const run = async (fn: () => Promise<any>, after?: () => void) => {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await fn()
      onChanged()
      after?.()
    } catch (e: any) {
      setError(e?.response?.data?.detail || t('messaging.operationFailed'))
    } finally {
      setBusy(false)
    }
  }

  const rename = () =>
    run(() => apiService.renameConversation(conversation.id, name.trim()))

  const addMembers = () =>
    run(
      () => apiService.updateConversationParticipants(conversation.id, { add_ids: addIds }),
      () => setAddIds([])
    )

  const removeMember = (userId: number) =>
    run(() => apiService.updateConversationParticipants(conversation.id, { remove_ids: [userId] }))

  const leave = () => {
    if (meId == null) return
    run(
      () => apiService.updateConversationParticipants(conversation.id, { remove_ids: [meId] }),
      onLeft
    )
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50" onClick={onClose}>
      <div
        className="w-full max-w-md bg-white dark:bg-gray-800 rounded-lg shadow-xl p-5 max-h-[85vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
            {t('messaging.groupSettings')}
          </h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Renommer */}
        <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
          {t('messaging.groupName')}
        </label>
        <div className="flex gap-2 mb-4">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="flex-1 rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-900 dark:text-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
          />
          <button
            onClick={rename}
            disabled={busy || !name.trim()}
            className="px-3 py-2 text-sm rounded-lg bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-50"
          >
            {t('messaging.rename')}
          </button>
        </div>

        {/* Membres */}
        <p className="text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
          {t('messaging.members', { count: conversation.participants.length })}
        </p>
        <div className="border border-gray-200 dark:border-gray-700 rounded-lg divide-y divide-gray-100 dark:divide-gray-700 mb-4">
          {conversation.participants.map((p) => (
            <div key={p.id} className="flex items-center justify-between px-3 py-2">
              <span className="text-sm text-gray-900 dark:text-white">
                {p.full_name || p.username}
                {p.id === conversation.created_by && (
                  <span className="ml-2 text-[10px] uppercase text-brand-600 dark:text-brand-300 font-semibold">
                    {t('messaging.creator')}
                  </span>
                )}
              </span>
              {isCreator && p.id !== meId && p.id !== conversation.created_by && (
                <button
                  onClick={() => removeMember(p.id)}
                  disabled={busy}
                  className="p-1.5 rounded text-red-500 hover:bg-red-50 dark:hover:bg-red-900/30"
                  title={t('messaging.removeFromGroup')}
                >
                  <UserMinus className="w-4 h-4" />
                </button>
              )}
            </div>
          ))}
        </div>

        {/* Ajouter des membres */}
        {candidates.length > 0 && (
          <>
            <p className="text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
              {t('messaging.addMembers')}
            </p>
            <div className="max-h-40 overflow-y-auto border border-gray-200 dark:border-gray-700 rounded-lg divide-y divide-gray-100 dark:divide-gray-700 mb-2">
              {candidates.map((u) => (
                <label
                  key={u.id}
                  className="flex items-center gap-3 px-3 py-2 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700"
                >
                  <input
                    type="checkbox"
                    checked={addIds.includes(u.id)}
                    onChange={() =>
                      setAddIds((prev) =>
                        prev.includes(u.id) ? prev.filter((x) => x !== u.id) : [...prev, u.id]
                      )
                    }
                    className="rounded border-gray-300"
                  />
                  <span className="text-sm text-gray-900 dark:text-white">
                    {u.full_name || u.username}
                  </span>
                </label>
              ))}
            </div>
            <button
              onClick={addMembers}
              disabled={busy || addIds.length === 0}
              className="w-full mb-4 px-3 py-2 text-sm rounded-lg bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-50 flex items-center justify-center gap-2"
            >
              <UserPlus className="w-4 h-4" />
              {t('messaging.add')} {addIds.length > 0 ? `(${addIds.length})` : ''}
            </button>
          </>
        )}

        {error && <p className="mb-3 text-sm text-red-600">{error}</p>}

        {/* Quitter */}
        {!isCreator && (
          <button
            onClick={leave}
            disabled={busy}
            className="w-full px-3 py-2 text-sm rounded-lg border border-red-300 text-red-600 hover:bg-red-50 dark:hover:bg-red-900/30 flex items-center justify-center gap-2"
          >
            <LogOut className="w-4 h-4" />
            {t('messaging.leaveGroup')}
          </button>
        )}
      </div>
    </div>
  )
}

export default MessagingPage

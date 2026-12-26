import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  View, Text, FlatList, StyleSheet, TextInput, TouchableOpacity, Image,
  KeyboardAvoidingView, Platform, ActivityIndicator, Modal, Pressable, Alert, AppState,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import {
  AudioModule, RecordingPresets, setAudioModeAsync,
  useAudioPlayer, useAudioPlayerStatus, useAudioRecorder,
} from 'expo-audio';
import * as ImagePicker from 'expo-image-picker';
import * as DocumentPicker from 'expo-document-picker';
import * as FileSystem from 'expo-file-system/legacy';
import * as Sharing from 'expo-sharing';

import { useAuth } from '@mizan/core';
import { api } from '@mizan/core';
import {
  ChatUser, Conversation, Message,
  deleteMessage, editMessage, fetchCompanyUsers, fetchConversation, fetchMessages,
  markRead, renameConversation, sendAttachment, sendMessage, sendVoiceMessage,
  updateParticipants,
} from '@mizan/core';
import { chatSocket, ChatEvent } from '@mizan/core';
import { callManager } from '../call/callManager';
import { API_BASE_URL, COLORS } from '@mizan/core';

const ORIGIN = API_BASE_URL.replace(/\/api\/v1\/?$/, '');

const hhmm = (iso: string) =>
  new Date(iso).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });

const mmss = (seconds: number) => {
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
};

const formatSize = (bytes: number) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} Ko` : `${(bytes / 1024 / 1024).toFixed(1)} Mo`;

const authHeader = () => (api.defaults.headers.common['Authorization'] as string) || '';

// Applique localement l'effet d'une suppression (bulle « Message supprimé »).
const asDeleted = (m: Message): Message => ({
  ...m, is_deleted: true, content: '', attachment_url: null, attachment_type: '',
  attachment_name: null, attachment_size: null, duration_seconds: null,
});

export default function ChatScreen({ route, navigation }: any) {
  const { conversationId, isGroup: isGroupParam, title } =
    route.params as { conversationId: number; isGroup?: boolean; title?: string };
  const { user } = useAuth();

  // Détail de la conversation : titre (deep-link sans params), type groupe,
  // et repères de lecture (« Vu »).
  const [conv, setConv] = useState<Conversation | null>(null);
  const isGroup = isGroupParam ?? conv?.is_group ?? false;

  useEffect(() => {
    fetchConversation(conversationId)
      .then((data) => {
        setConv(data);
        if (!title) navigation.setOptions({ title: data.display_name });
      })
      .catch(() => undefined);
  }, [conversationId, navigation, title]);
  const insets = useSafeAreaInsets();
  // Marge basse pour ne pas passer sous la barre de navigation Android / le
  // home indicator iOS. On garde au moins le padding d'origine (8).
  const inputBarStyle = [styles.inputBar, { paddingBottom: insets.bottom + 8 }];

  // Liste inversée : messages du plus récent au plus ancien.
  const [messages, setMessages] = useState<Message[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [typingUser, setTypingUser] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [editing, setEditing] = useState<Message | null>(null);

  // Enregistrement vocal.
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const recTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const recStartedAt = useRef(0);

  const typingTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastTypingSent = useRef(0);

  // En-tête : appel vocal (conversation directe) ou réglages (groupe).
  useEffect(() => {
    navigation.setOptions({
      headerRight: () => isGroup ? (
        <TouchableOpacity onPress={() => setShowSettings(true)} style={{ paddingHorizontal: 8 }}>
          <Ionicons name="settings-outline" size={22} color="#fff" />
        </TouchableOpacity>
      ) : (
        <TouchableOpacity
          onPress={() => callManager.startCall(
            conversationId,
            title || conv?.display_name || 'Appel',
          )}
          style={{ paddingHorizontal: 8 }}
        >
          <Ionicons name="call-outline" size={22} color="#fff" />
        </TouchableOpacity>
      ),
    });
  }, [isGroup, navigation, conversationId, title, conv?.display_name]);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await fetchMessages(conversationId);
      setMessages([...data.results].reverse());
      setHasMore(data.has_more);
      await markRead(conversationId);
    } catch {
      // hors-ligne
    } finally {
      if (!silent) setLoading(false);
    }
  }, [conversationId]);

  useEffect(() => { load(); }, [load]);

  // Recharge les messages au retour de l'app au premier plan : le WebSocket a pu
  // manquer des messages pendant l'arrière-plan (ex. réouverture via une
  // notification). Rechargement silencieux pour ne pas masquer la liste.
  useEffect(() => {
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') load(true);
    });
    return () => sub.remove();
  }, [load]);

  useEffect(() => {
    const unsubscribe = chatSocket.subscribe((event: ChatEvent) => {
      if (event.type === 'chat_message' && event.conversation_id === conversationId) {
        const msg = event.message as Message;
        setMessages((prev) => (prev.some((m) => m.id === msg.id) ? prev : [msg, ...prev]));
        setTypingUser(null);
        if (msg.sender && user && msg.sender.id !== user.id) {
          markRead(conversationId).catch(() => undefined);
        }
      } else if (event.type === 'chat_typing' && event.conversation_id === conversationId) {
        setTypingUser(event.user_name as string);
        if (typingTimer.current) clearTimeout(typingTimer.current);
        typingTimer.current = setTimeout(() => setTypingUser(null), 3000);
      } else if (event.type === 'chat_message_deleted' && event.conversation_id === conversationId) {
        const mid = event.message_id as number;
        setMessages((prev) => prev.map((m) => (m.id === mid ? asDeleted(m) : m)));
      } else if (event.type === 'chat_message_updated' && event.conversation_id === conversationId) {
        const msg = event.message as Message;
        setMessages((prev) => prev.map((m) => (m.id === msg.id ? msg : m)));
      } else if (event.type === 'chat_read' && event.conversation_id === conversationId) {
        // Accusé de lecture de l'interlocuteur (« Vu »).
        setConv((prev) => prev ? {
          ...prev,
          reads: { ...prev.reads, [String(event.user_id)]: event.read_at as string },
        } : prev);
      }
    });
    return () => {
      unsubscribe();
      if (typingTimer.current) clearTimeout(typingTimer.current);
      if (recTimer.current) clearInterval(recTimer.current);
    };
  }, [conversationId, user]);

  const loadOlder = async () => {
    if (!hasMore || messages.length === 0) return;
    try {
      const oldest = messages[messages.length - 1];
      const data = await fetchMessages(conversationId, oldest.id);
      setMessages((prev) => [...prev, ...[...data.results].reverse()]);
      setHasMore(data.has_more);
    } catch {
      // hors-ligne
    }
  };

  const appendSent = (msg: Message) =>
    setMessages((prev) => (prev.some((m) => m.id === msg.id) ? prev : [msg, ...prev]));

  const send = async () => {
    const content = draft.trim();
    if (!content || sending) return;
    setSending(true);
    try {
      if (editing) {
        const msg = await editMessage(conversationId, editing.id, content);
        setMessages((prev) => prev.map((m) => (m.id === msg.id ? msg : m)));
        setEditing(null);
      } else {
        const msg = await sendMessage(conversationId, content);
        appendSent(msg);
      }
      setDraft('');
    } catch {
      // le brouillon est conservé, l'utilisateur peut réessayer
    } finally {
      setSending(false);
    }
  };

  // Long press sur un de MES messages : modifier (texte) ou supprimer.
  const onLongPressMessage = (msg: Message) => {
    if (!user || msg.sender?.id !== user.id || msg.is_deleted) return;
    const buttons: any[] = [];
    if (!msg.attachment_type) {
      buttons.push({
        text: 'Modifier',
        onPress: () => {
          setEditing(msg);
          setDraft(msg.content);
        },
      });
    }
    buttons.push({
      text: 'Supprimer pour tous',
      style: 'destructive',
      onPress: async () => {
        try {
          await deleteMessage(conversationId, msg.id);
          setMessages((prev) => prev.map((m) => (m.id === msg.id ? asDeleted(m) : m)));
          if (editing?.id === msg.id) { setEditing(null); setDraft(''); }
        } catch {
          Alert.alert('Message', 'Suppression impossible.');
        }
      },
    });
    buttons.push({ text: 'Annuler', style: 'cancel' });
    Alert.alert('Message', undefined, buttons);
  };

  // « Vu » : mon message le plus récent lu par l'interlocuteur (conv. directe).
  const seenMessageId = React.useMemo(() => {
    if (!conv || conv.is_group || !user) return null;
    const other = conv.participants.find((p) => p.id !== user.id);
    const readAt = other ? conv.reads?.[String(other.id)] : null;
    if (!readAt) return null;
    const readTime = new Date(readAt).getTime();
    const seen = messages.find(
      (m) => m.sender?.id === user.id && !m.is_deleted
        && new Date(m.created_at).getTime() <= readTime,
    );
    return seen ? seen.id : null;
  }, [conv, messages, user]);

  const onChangeDraft = (value: string) => {
    setDraft(value);
    if (Date.now() - lastTypingSent.current > 2000) {
      lastTypingSent.current = Date.now();
      chatSocket.sendTyping(conversationId);
    }
  };

  // ---- Pièces jointes ------------------------------------------------------

  const uploadAttachment = async (file: { uri: string; name: string; type: string }) => {
    setSending(true);
    try {
      const msg = await sendAttachment(conversationId, file);
      appendSent(msg);
    } catch {
      Alert.alert('Pièce jointe', "Envoi impossible (15 Mo max).");
    } finally {
      setSending(false);
    }
  };

  const pickImage = async () => {
    const res = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'], quality: 0.7,
    });
    const asset = !res.canceled ? res.assets?.[0] : null;
    if (asset) {
      await uploadAttachment({
        uri: asset.uri,
        name: asset.fileName || 'photo.jpg',
        type: asset.mimeType || 'image/jpeg',
      });
    }
  };

  const pickDocument = async () => {
    const res = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true });
    const asset = !res.canceled ? res.assets?.[0] : null;
    if (asset) {
      await uploadAttachment({
        uri: asset.uri,
        name: asset.name || 'fichier',
        type: asset.mimeType || 'application/octet-stream',
      });
    }
  };

  const takePhoto = async () => {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) {
      Alert.alert('Caméra', "Autorisez l'accès à la caméra pour prendre une photo.");
      return;
    }
    const res = await ImagePicker.launchCameraAsync({ quality: 0.7 });
    const asset = !res.canceled ? res.assets?.[0] : null;
    if (asset) {
      await uploadAttachment({
        uri: asset.uri,
        name: asset.fileName || 'photo.jpg',
        type: asset.mimeType || 'image/jpeg',
      });
    }
  };

  const pickAttachment = () => {
    Alert.alert('Pièce jointe', 'Que voulez-vous envoyer ?', [
      { text: 'Prendre une photo', onPress: takePhoto },
      { text: 'Galerie', onPress: pickImage },
      { text: 'Document', onPress: pickDocument },
      { text: 'Annuler', style: 'cancel' },
    ]);
  };

  // ---- Message vocal -------------------------------------------------------

  const startRecording = async () => {
    try {
      const perm = await AudioModule.requestRecordingPermissionsAsync();
      if (!perm.granted) {
        Alert.alert('Micro', "Autorisez l'accès au micro pour envoyer un vocal.");
        return;
      }
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await recorder.prepareToRecordAsync();
      recorder.record();
      recStartedAt.current = Date.now();
      setElapsed(0);
      setRecording(true);
      recTimer.current = setInterval(
        () => setElapsed(Math.round((Date.now() - recStartedAt.current) / 1000)),
        500,
      );
    } catch {
      Alert.alert('Micro', "Impossible de démarrer l'enregistrement.");
    }
  };

  const finishRecording = async (send_: boolean) => {
    if (recTimer.current) clearInterval(recTimer.current);
    recTimer.current = null;
    setRecording(false);
    const duration = Math.max(1, Math.round((Date.now() - recStartedAt.current) / 1000));
    try {
      await recorder.stop();
      // Rebascule en mode lecture (haut-parleur).
      await setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true });
      if (send_ && recorder.uri) {
        setSending(true);
        const msg = await sendVoiceMessage(conversationId, recorder.uri, duration);
        appendSent(msg);
      }
    } catch {
      Alert.alert('Vocal', "Envoi du message vocal impossible.");
    } finally {
      setSending(false);
    }
  };

  return (
    <KeyboardAvoidingView
      style={styles.container}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      keyboardVerticalOffset={Platform.OS === 'ios' ? 90 : 0}
    >
      {loading ? (
        <View style={styles.center}><ActivityIndicator color={COLORS.primary} /></View>
      ) : (
        <FlatList
          inverted
          data={messages}
          keyExtractor={(m) => String(m.id)}
          contentContainerStyle={{ padding: 12 }}
          onEndReached={loadOlder}
          onEndReachedThreshold={0.2}
          renderItem={({ item }) => {
            const mine = user != null && item.sender?.id === user.id;
            return (
              <View>
                <View style={[styles.bubbleRow, mine ? styles.right : styles.left]}>
                  <TouchableOpacity
                    activeOpacity={0.85}
                    onLongPress={() => onLongPressMessage(item)}
                    style={[styles.bubble, mine ? styles.bubbleMine : styles.bubbleOther]}
                  >
                    {!mine && isGroup && !!item.sender && (
                      <Text style={styles.sender}>{item.sender.full_name || item.sender.username}</Text>
                    )}
                    {item.is_deleted ? (
                      <Text style={[mine ? styles.textMine : styles.textOther, styles.deleted]}>
                        Message supprimé
                      </Text>
                    ) : item.attachment_type === 'audio' && item.attachment_url ? (
                      <VoiceBubble url={item.attachment_url} duration={item.duration_seconds} mine={mine} />
                    ) : item.attachment_type === 'image' && item.attachment_url ? (
                      <ImageBubble url={item.attachment_url} name={item.attachment_name} />
                    ) : item.attachment_type === 'file' && item.attachment_url ? (
                      <FileBubble
                        url={item.attachment_url}
                        name={item.attachment_name}
                        size={item.attachment_size}
                        mine={mine}
                      />
                    ) : null}
                    {!item.is_deleted && !!item.content && (
                      <Text style={mine ? styles.textMine : styles.textOther}>{item.content}</Text>
                    )}
                    <Text style={[styles.time, mine ? styles.timeMine : styles.timeOther]}>
                      {item.edited_at && !item.is_deleted ? 'modifié · ' : ''}
                      {hhmm(item.created_at)}
                    </Text>
                  </TouchableOpacity>
                </View>
                {item.id === seenMessageId && <Text style={styles.seen}>Vu ✓✓</Text>}
              </View>
            );
          }}
        />
      )}

      {!!typingUser && (
        <Text style={styles.typing}>{typingUser} est en train d'écrire…</Text>
      )}

      {!!editing && (
        <View style={styles.editBanner}>
          <Ionicons name="pencil" size={14} color={COLORS.primary} />
          <Text style={styles.editBannerText}>Modification du message</Text>
          <TouchableOpacity onPress={() => { setEditing(null); setDraft(''); }}>
            <Ionicons name="close" size={18} color={COLORS.gray} />
          </TouchableOpacity>
        </View>
      )}

      {recording ? (
        <View style={inputBarStyle}>
          <View style={styles.recDot} />
          <Text style={styles.recTime}>{mmss(elapsed)}</Text>
          <Text style={styles.recHint}>Enregistrement…</Text>
          <TouchableOpacity style={styles.recCancel} onPress={() => finishRecording(false)}>
            <Ionicons name="trash-outline" size={22} color={COLORS.red} />
          </TouchableOpacity>
          <TouchableOpacity style={styles.sendBtn} onPress={() => finishRecording(true)}>
            <Ionicons name="send" size={20} color={COLORS.white} />
          </TouchableOpacity>
        </View>
      ) : (
        <View style={inputBarStyle}>
          <TouchableOpacity
            style={styles.attachBtn}
            disabled={sending}
            onPress={pickAttachment}
          >
            <Ionicons name="attach" size={24} color={COLORS.gray} />
          </TouchableOpacity>
          <TextInput
            style={styles.input}
            value={draft}
            onChangeText={onChangeDraft}
            placeholder="Écrire un message…"
            placeholderTextColor={COLORS.gray}
            multiline
          />
          {draft.trim() ? (
            <TouchableOpacity
              style={[styles.sendBtn, sending && { opacity: 0.5 }]}
              disabled={sending}
              onPress={send}
            >
              <Ionicons name="send" size={20} color={COLORS.white} />
            </TouchableOpacity>
          ) : (
            <TouchableOpacity
              style={[styles.sendBtn, sending && { opacity: 0.5 }]}
              disabled={sending}
              onPress={startRecording}
            >
              <Ionicons name="mic" size={22} color={COLORS.white} />
            </TouchableOpacity>
          )}
        </View>
      )}

      {showSettings && (
        <GroupSettingsModal
          conversationId={conversationId}
          meId={user?.id ?? null}
          onClose={() => setShowSettings(false)}
          onRenamed={(name) => navigation.setOptions({ title: name })}
          onLeft={() => {
            setShowSettings(false);
            navigation.goBack();
          }}
        />
      )}
    </KeyboardAvoidingView>
  );
}

/** Bulle vocale : lecture en streaming authentifié (header JWT). */
function VoiceBubble({ url, duration, mine }: {
  url: string;
  duration: number | null;
  mine: boolean;
}) {
  const player = useAudioPlayer();
  const status = useAudioPlayerStatus(player);
  const loadedRef = useRef(false);

  const toggle = () => {
    if (status.playing) {
      player.pause();
      return;
    }
    if (!loadedRef.current) {
      const auth = (api.defaults.headers.common['Authorization'] as string) || '';
      player.replace({ uri: `${ORIGIN}${url}`, headers: { Authorization: auth } });
      loadedRef.current = true;
    } else if (status.didJustFinish || (status.duration > 0 && status.currentTime >= status.duration)) {
      player.seekTo(0);
    }
    player.play();
  };

  const progress = status.duration > 0 ? Math.min(1, status.currentTime / status.duration) : 0;
  const tint = mine ? COLORS.white : COLORS.primary;

  return (
    <View style={vb.row}>
      <TouchableOpacity onPress={toggle} style={[vb.playBtn, { borderColor: tint }]}>
        <Ionicons name={status.playing ? 'pause' : 'play'} size={16} color={tint} />
      </TouchableOpacity>
      <View style={[vb.track, { backgroundColor: mine ? 'rgba(255,255,255,0.35)' : COLORS.border }]}>
        <View style={[vb.fill, { width: `${Math.round(progress * 100)}%`, backgroundColor: tint }]} />
      </View>
      <Text style={[vb.duration, { color: mine ? 'rgba(255,255,255,0.85)' : COLORS.gray }]}>
        {duration != null ? mmss(duration) : '🎤'}
      </Text>
    </View>
  );
}

/** Image jointe : chargée avec le header JWT ; toucher = partager/ouvrir. */
function ImageBubble({ url, name }: { url: string; name: string | null }) {
  const [busy, setBusy] = useState(false);

  const open = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const local = `${FileSystem.cacheDirectory}${name || 'image.jpg'}`;
      await FileSystem.downloadAsync(`${ORIGIN}${url}`, local, {
        headers: { Authorization: authHeader() },
      });
      if (await Sharing.isAvailableAsync()) await Sharing.shareAsync(local);
    } catch {
      Alert.alert('Image', 'Ouverture impossible.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <TouchableOpacity onPress={open} activeOpacity={0.8}>
      <Image
        source={{ uri: `${ORIGIN}${url}`, headers: { Authorization: authHeader() } }}
        style={ab.image}
        resizeMode="cover"
      />
      {busy && <ActivityIndicator style={ab.imageSpinner} color={COLORS.white} />}
    </TouchableOpacity>
  );
}

/** Fichier joint : téléchargé avec le JWT puis ouvert via la feuille de partage. */
function FileBubble({ url, name, size, mine }: {
  url: string;
  name: string | null;
  size: number | null;
  mine: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const tint = mine ? COLORS.white : COLORS.text;

  const open = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const local = `${FileSystem.cacheDirectory}${name || 'fichier'}`;
      await FileSystem.downloadAsync(`${ORIGIN}${url}`, local, {
        headers: { Authorization: authHeader() },
      });
      if (await Sharing.isAvailableAsync()) await Sharing.shareAsync(local);
    } catch {
      Alert.alert('Fichier', 'Téléchargement impossible.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <TouchableOpacity style={ab.fileRow} onPress={open} activeOpacity={0.7}>
      <Ionicons name="document-outline" size={26} color={tint} />
      <View style={{ flexShrink: 1 }}>
        <Text style={[ab.fileName, { color: tint }]} numberOfLines={1}>
          {name || 'Fichier'}
        </Text>
        {size != null && (
          <Text style={[ab.fileSize, { color: mine ? 'rgba(255,255,255,0.8)' : COLORS.gray }]}>
            {formatSize(size)}
          </Text>
        )}
      </View>
      {busy ? (
        <ActivityIndicator size="small" color={tint} />
      ) : (
        <Ionicons name="download-outline" size={20} color={tint} />
      )}
    </TouchableOpacity>
  );
}

/** Réglages d'un groupe : renommer, membres, quitter. */
function GroupSettingsModal({ conversationId, meId, onClose, onRenamed, onLeft }: {
  conversationId: number;
  meId: number | null;
  onClose: () => void;
  onRenamed: (name: string) => void;
  onLeft: () => void;
}) {
  const [conv, setConv] = useState<Conversation | null>(null);
  const [name, setName] = useState('');
  const [candidates, setCandidates] = useState<ChatUser[]>([]);
  const [addIds, setAddIds] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isCreator = conv != null && meId != null && conv.created_by === meId;

  const reload = useCallback(async () => {
    try {
      const data = await fetchConversation(conversationId);
      setConv(data);
      setName(data.name || data.display_name);
      const memberIds = new Set(data.participants.map((p) => p.id));
      const users = await fetchCompanyUsers();
      setCandidates(users.filter((u) => !memberIds.has(u.id)));
    } catch {
      setError('Chargement impossible.');
    }
  }, [conversationId]);

  useEffect(() => { reload(); }, [reload]);

  const run = async (fn: () => Promise<any>, after?: () => void) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await fn();
      await reload();
      after?.();
    } catch (e: any) {
      setError(e?.response?.data?.detail || 'Opération impossible.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal visible transparent animationType="slide" onRequestClose={onClose}>
      <Pressable style={gs.overlay} onPress={onClose}>
        <Pressable style={gs.card} onPress={() => undefined}>
          <Text style={gs.title}>Paramètres du groupe</Text>

          {conv == null ? (
            <ActivityIndicator color={COLORS.primary} style={{ marginVertical: 24 }} />
          ) : (
            <>
              <View style={gs.renameRow}>
                <TextInput style={gs.input} value={name} onChangeText={setName} />
                <TouchableOpacity
                  style={[gs.btnPrimary, (!name.trim() || busy) && { opacity: 0.5 }]}
                  disabled={!name.trim() || busy}
                  onPress={() => run(
                    () => renameConversation(conversationId, name.trim()),
                    () => onRenamed(name.trim()),
                  )}
                >
                  <Text style={gs.btnPrimaryText}>Renommer</Text>
                </TouchableOpacity>
              </View>

              <Text style={gs.section}>Membres ({conv.participants.length})</Text>
              <View style={gs.list}>
                {conv.participants.map((p) => (
                  <View key={p.id} style={gs.memberRow}>
                    <Text style={gs.memberName}>
                      {p.full_name || p.username}
                      {p.id === conv.created_by ? '  ★' : ''}
                    </Text>
                    {isCreator && p.id !== meId && p.id !== conv.created_by && (
                      <TouchableOpacity
                        disabled={busy}
                        onPress={() => run(() => updateParticipants(conversationId, { remove_ids: [p.id] }))}
                      >
                        <Ionicons name="person-remove-outline" size={20} color={COLORS.red} />
                      </TouchableOpacity>
                    )}
                  </View>
                ))}
              </View>

              {candidates.length > 0 && (
                <>
                  <Text style={gs.section}>Ajouter des membres</Text>
                  <View style={[gs.list, { maxHeight: 180 }]}>
                    <FlatList
                      data={candidates}
                      keyExtractor={(u) => String(u.id)}
                      renderItem={({ item }) => (
                        <TouchableOpacity
                          style={gs.memberRow}
                          onPress={() => setAddIds((prev) =>
                            prev.includes(item.id) ? prev.filter((x) => x !== item.id) : [...prev, item.id])}
                        >
                          <Text style={gs.memberName}>{item.full_name || item.username}</Text>
                          <Ionicons
                            name={addIds.includes(item.id) ? 'checkbox' : 'square-outline'}
                            size={20}
                            color={addIds.includes(item.id) ? COLORS.primary : COLORS.gray}
                          />
                        </TouchableOpacity>
                      )}
                    />
                  </View>
                  <TouchableOpacity
                    style={[gs.btnPrimary, gs.btnFull, (addIds.length === 0 || busy) && { opacity: 0.5 }]}
                    disabled={addIds.length === 0 || busy}
                    onPress={() => run(
                      () => updateParticipants(conversationId, { add_ids: addIds }),
                      () => setAddIds([]),
                    )}
                  >
                    <Text style={gs.btnPrimaryText}>
                      Ajouter{addIds.length > 0 ? ` (${addIds.length})` : ''}
                    </Text>
                  </TouchableOpacity>
                </>
              )}

              {!!error && <Text style={gs.error}>{error}</Text>}

              {!isCreator && meId != null && (
                <TouchableOpacity
                  style={[gs.btnLeave, busy && { opacity: 0.5 }]}
                  disabled={busy}
                  onPress={() => run(
                    () => updateParticipants(conversationId, { remove_ids: [meId] }),
                    onLeft,
                  )}
                >
                  <Ionicons name="exit-outline" size={18} color={COLORS.red} />
                  <Text style={gs.btnLeaveText}>Quitter le groupe</Text>
                </TouchableOpacity>
              )}

              <TouchableOpacity style={gs.btnClose} onPress={onClose}>
                <Text style={gs.btnCloseText}>Fermer</Text>
              </TouchableOpacity>
            </>
          )}
        </Pressable>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.lightGray },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center' },
  bubbleRow: { flexDirection: 'row', marginVertical: 3 },
  left: { justifyContent: 'flex-start' },
  right: { justifyContent: 'flex-end' },
  bubble: { maxWidth: '78%', borderRadius: 16, paddingHorizontal: 12, paddingVertical: 8 },
  bubbleMine: { backgroundColor: COLORS.primary, borderBottomRightRadius: 4 },
  bubbleOther: { backgroundColor: COLORS.white, borderBottomLeftRadius: 4 },
  sender: { fontSize: 12, fontWeight: '700', color: COLORS.primary, marginBottom: 2 },
  textMine: { color: COLORS.white, fontSize: 15 },
  textOther: { color: COLORS.text, fontSize: 15 },
  time: { fontSize: 10, marginTop: 3, alignSelf: 'flex-end' },
  timeMine: { color: 'rgba(255,255,255,0.7)' },
  timeOther: { color: COLORS.gray },
  typing: { paddingHorizontal: 16, paddingBottom: 4, fontSize: 12, fontStyle: 'italic', color: COLORS.gray },
  deleted: { fontStyle: 'italic', opacity: 0.7 },
  seen: { alignSelf: 'flex-end', fontSize: 10, color: COLORS.gray, marginTop: 1, marginRight: 4 },
  editBanner: {
    flexDirection: 'row', alignItems: 'center', gap: 6,
    paddingHorizontal: 12, paddingVertical: 6,
    backgroundColor: COLORS.white, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: COLORS.border,
  },
  editBannerText: { flex: 1, fontSize: 12, color: COLORS.primary, fontWeight: '600' },
  inputBar: {
    flexDirection: 'row', alignItems: 'center', padding: 8, gap: 8,
    backgroundColor: COLORS.white, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: COLORS.border,
  },
  input: {
    flex: 1, maxHeight: 100, borderWidth: 1, borderColor: COLORS.border, borderRadius: 20,
    paddingHorizontal: 14, paddingVertical: 8, fontSize: 15, color: COLORS.text, backgroundColor: COLORS.white,
  },
  sendBtn: {
    width: 40, height: 40, borderRadius: 20, backgroundColor: COLORS.primary,
    justifyContent: 'center', alignItems: 'center',
  },
  attachBtn: { width: 36, height: 40, justifyContent: 'center', alignItems: 'center' },
  recDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: COLORS.red, marginLeft: 6 },
  recTime: { fontSize: 15, fontWeight: '600', color: COLORS.red, width: 46 },
  recHint: { flex: 1, fontSize: 14, color: COLORS.gray },
  recCancel: { padding: 8 },
});

const ab = StyleSheet.create({
  image: { width: 220, height: 165, borderRadius: 10, backgroundColor: 'rgba(0,0,0,0.08)' },
  imageSpinner: { position: 'absolute', top: '45%', alignSelf: 'center' },
  fileRow: { flexDirection: 'row', alignItems: 'center', gap: 8, minWidth: 170, paddingVertical: 2 },
  fileName: { fontSize: 14, fontWeight: '600' },
  fileSize: { fontSize: 12 },
});

const vb = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 8, minWidth: 170, paddingVertical: 2 },
  playBtn: {
    width: 30, height: 30, borderRadius: 15, borderWidth: 1.5,
    justifyContent: 'center', alignItems: 'center',
  },
  track: { flex: 1, height: 4, borderRadius: 2, overflow: 'hidden' },
  fill: { height: '100%' },
  duration: { fontSize: 12, minWidth: 32, textAlign: 'right' },
});

const gs = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)', justifyContent: 'center', padding: 20 },
  card: { backgroundColor: COLORS.white, borderRadius: 12, padding: 16, maxHeight: '88%' },
  title: { fontSize: 18, fontWeight: '700', color: COLORS.text, marginBottom: 12 },
  renameRow: { flexDirection: 'row', gap: 8, marginBottom: 12 },
  input: {
    flex: 1, borderWidth: 1, borderColor: COLORS.border, borderRadius: 8,
    paddingHorizontal: 12, paddingVertical: 8, color: COLORS.text,
  },
  section: { fontSize: 12, fontWeight: '600', color: COLORS.gray, marginBottom: 4, marginTop: 4 },
  list: {
    borderWidth: 1, borderColor: COLORS.border, borderRadius: 8, marginBottom: 10,
  },
  memberRow: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
    paddingHorizontal: 12, paddingVertical: 10,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: COLORS.border,
  },
  memberName: { fontSize: 15, color: COLORS.text },
  btnPrimary: {
    backgroundColor: COLORS.primary, borderRadius: 8, paddingHorizontal: 14,
    paddingVertical: 10, alignItems: 'center', justifyContent: 'center',
  },
  btnFull: { marginBottom: 10 },
  btnPrimaryText: { color: COLORS.white, fontWeight: '600' },
  btnLeave: {
    flexDirection: 'row', gap: 6, alignItems: 'center', justifyContent: 'center',
    borderWidth: 1, borderColor: COLORS.red, borderRadius: 8, paddingVertical: 10, marginBottom: 8,
  },
  btnLeaveText: { color: COLORS.red, fontWeight: '600' },
  btnClose: { alignItems: 'center', paddingVertical: 10 },
  btnCloseText: { color: COLORS.gray },
  error: { color: COLORS.red, marginBottom: 8 },
});

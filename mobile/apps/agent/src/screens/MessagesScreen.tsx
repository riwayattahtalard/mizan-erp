import React, { useCallback, useEffect, useState } from 'react';
import {
  View, Text, FlatList, StyleSheet, RefreshControl, TouchableOpacity,
  Modal, TextInput, Pressable,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import { useAuth } from '@mizan/core';
import {
  Conversation, ChatUser, Message,
  fetchConversations, fetchCompanyUsers, createConversation,
  fetchOnlineUsers, searchMessages,
} from '@mizan/core';
import { chatSocket, ChatEvent } from '@mizan/core';
import { useAutoRefresh } from '@mizan/core';
import { COLORS } from '@mizan/core';

const hhmmOrDate = (iso: string) => {
  const d = new Date(iso);
  const now = new Date();
  if (d.toDateString() === now.toDateString()) {
    return d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  }
  return d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit' });
};

export default function MessagesScreen({ navigation }: any) {
  const { user, companyId } = useAuth();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [loading, setLoading] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [onlineIds, setOnlineIds] = useState<number[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<Message[]>([]);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      setConversations(await fetchConversations());
      fetchOnlineUsers().then(setOnlineIds).catch(() => undefined);
    } catch {
      // hors-ligne : on garde la liste affichée
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useAutoRefresh(load);

  // Recherche dans les messages (débouncée).
  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) {
      setResults([]);
      return;
    }
    const timer = setTimeout(() => {
      searchMessages(q).then(setResults).catch(() => setResults([]));
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);

  // Abonnement aux événements temps réel (la connexion vit dans App.tsx).
  useEffect(() => {
    if (companyId == null) return;
    const unsubscribe = chatSocket.subscribe((event: ChatEvent) => {
      if (
        event.type === 'chat_message' ||
        event.type === 'chat_conversation_created' ||
        event.type === 'chat_conversation_updated'
      ) {
        load(true);
      } else if (event.type === 'chat_presence') {
        const userId = event.user_id as number;
        setOnlineIds((prev) =>
          event.online
            ? prev.includes(userId) ? prev : [...prev, userId]
            : prev.filter((id) => id !== userId),
        );
      }
    });
    return () => unsubscribe();
  }, [companyId, load]);

  const openChat = (conv: Conversation) => {
    navigation.navigate('Chat', { conversationId: conv.id, title: conv.display_name, isGroup: conv.is_group });
  };

  const isOnline = (conv: Conversation) => {
    if (conv.is_group || !user) return false;
    const other = conv.participants.find((p) => p.id !== user.id);
    return other != null && onlineIds.includes(other.id);
  };

  const searching = query.trim().length >= 2;

  return (
    <View style={styles.container}>
      <View style={styles.searchBar}>
        <Ionicons name="search" size={18} color={COLORS.gray} />
        <TextInput
          style={styles.searchInput}
          value={query}
          onChangeText={setQuery}
          placeholder="Rechercher un message…"
          placeholderTextColor={COLORS.gray}
        />
        {query.length > 0 && (
          <TouchableOpacity onPress={() => setQuery('')}>
            <Ionicons name="close-circle" size={18} color={COLORS.gray} />
          </TouchableOpacity>
        )}
      </View>

      {searching ? (
        <FlatList
          data={results}
          keyExtractor={(m) => `s-${m.id}`}
          ListEmptyComponent={<Text style={styles.empty}>Aucun message trouvé.</Text>}
          renderItem={({ item }) => (
            <TouchableOpacity
              style={styles.row}
              activeOpacity={0.7}
              onPress={() => navigation.navigate('Chat', { conversationId: item.conversation })}
            >
              <View style={styles.rowBody}>
                <View style={styles.rowTop}>
                  <Text style={styles.name} numberOfLines={1}>
                    {item.sender?.full_name || item.sender?.username || '—'}
                  </Text>
                  <Text style={styles.time}>{hhmmOrDate(item.created_at)}</Text>
                </View>
                <Text style={styles.preview} numberOfLines={2}>{item.content}</Text>
              </View>
            </TouchableOpacity>
          )}
        />
      ) : (
      <FlatList
        data={conversations}
        keyExtractor={(c) => String(c.id)}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        ListEmptyComponent={!loading ? (
          <Text style={styles.empty}>Aucune conversation. Utilisez le bouton + pour en démarrer une.</Text>
        ) : null}
        renderItem={({ item }) => (
          <TouchableOpacity style={styles.row} activeOpacity={0.7} onPress={() => openChat(item)}>
            <View style={styles.avatar}>
              <Ionicons
                name={item.is_group ? 'people' : 'person'}
                size={22}
                color={COLORS.white}
              />
              {isOnline(item) && <View style={styles.onlineDot} />}
            </View>
            <View style={styles.rowBody}>
              <View style={styles.rowTop}>
                <Text style={styles.name} numberOfLines={1}>{item.display_name}</Text>
                {!!item.last_message && (
                  <Text style={styles.time}>{hhmmOrDate(item.last_message.created_at)}</Text>
                )}
              </View>
              <View style={styles.rowTop}>
                <Text style={styles.preview} numberOfLines={1}>
                  {item.last_message?.content || 'Nouvelle conversation'}
                </Text>
                {item.unread_count > 0 && (
                  <View style={styles.badge}>
                    <Text style={styles.badgeText}>{item.unread_count}</Text>
                  </View>
                )}
              </View>
            </View>
          </TouchableOpacity>
        )}
      />
      )}

      <TouchableOpacity style={styles.fab} activeOpacity={0.8} onPress={() => setShowNew(true)}>
        <Ionicons name="add" size={28} color={COLORS.white} />
      </TouchableOpacity>

      <NewConversationModal
        visible={showNew}
        meId={user?.id ?? null}
        onClose={() => setShowNew(false)}
        onCreated={(conv) => {
          setShowNew(false);
          load();
          openChat(conv);
        }}
      />
    </View>
  );
}

function NewConversationModal({ visible, meId, onClose, onCreated }: {
  visible: boolean;
  meId: number | null;
  onClose: () => void;
  onCreated: (conv: Conversation) => void;
}) {
  const [users, setUsers] = useState<ChatUser[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [groupName, setGroupName] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!visible) return;
    setSelected([]);
    setGroupName('');
    setError(null);
    fetchCompanyUsers()
      .then((list) => setUsers(list.filter((u) => u.id !== meId)))
      .catch(() => setError('Impossible de charger les utilisateurs.'));
  }, [visible, meId]);

  const toggle = (id: number) =>
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const create = async () => {
    if (selected.length === 0 || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const conv = await createConversation(
        selected, selected.length > 1 ? groupName : '', selected.length > 1,
      );
      onCreated(conv);
    } catch {
      setError('Création impossible.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <Pressable style={styles.modalOverlay} onPress={onClose}>
        <Pressable style={styles.modalCard} onPress={() => undefined}>
          <Text style={styles.modalTitle}>Nouvelle conversation</Text>
          {selected.length > 1 && (
            <TextInput
              style={styles.input}
              value={groupName}
              onChangeText={setGroupName}
              placeholder="Nom du groupe (optionnel)"
              placeholderTextColor={COLORS.gray}
            />
          )}
          <FlatList
            style={{ maxHeight: 320 }}
            data={users}
            keyExtractor={(u) => String(u.id)}
            renderItem={({ item }) => (
              <TouchableOpacity style={styles.userRow} onPress={() => toggle(item.id)}>
                <Ionicons
                  name={selected.includes(item.id) ? 'checkbox' : 'square-outline'}
                  size={22}
                  color={selected.includes(item.id) ? COLORS.primary : COLORS.gray}
                />
                <Text style={styles.userName}>{item.full_name || item.username}</Text>
              </TouchableOpacity>
            )}
            ListEmptyComponent={<Text style={styles.empty}>Aucun utilisateur</Text>}
          />
          {!!error && <Text style={styles.error}>{error}</Text>}
          <View style={styles.modalActions}>
            <TouchableOpacity style={[styles.btn, styles.btnGhost]} onPress={onClose}>
              <Text style={styles.btnGhostText}>Annuler</Text>
            </TouchableOpacity>
            <TouchableOpacity
              style={[styles.btn, styles.btnPrimary, selected.length === 0 && { opacity: 0.5 }]}
              disabled={selected.length === 0 || submitting}
              onPress={create}
            >
              <Text style={styles.btnPrimaryText}>{submitting ? 'Création…' : 'Démarrer'}</Text>
            </TouchableOpacity>
          </View>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.white },
  empty: { textAlign: 'center', color: COLORS.gray, marginTop: 32, paddingHorizontal: 24 },
  row: {
    flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 12,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: COLORS.border,
  },
  avatar: {
    width: 44, height: 44, borderRadius: 22, backgroundColor: COLORS.primary,
    justifyContent: 'center', alignItems: 'center', marginRight: 12,
  },
  onlineDot: {
    position: 'absolute', bottom: 0, right: 0, width: 12, height: 12, borderRadius: 6,
    backgroundColor: COLORS.green, borderWidth: 2, borderColor: COLORS.white,
  },
  searchBar: {
    flexDirection: 'row', alignItems: 'center', gap: 8,
    marginHorizontal: 12, marginTop: 10, marginBottom: 4,
    paddingHorizontal: 12, paddingVertical: 8,
    backgroundColor: COLORS.lightGray, borderRadius: 10,
  },
  searchInput: { flex: 1, fontSize: 15, color: COLORS.text, padding: 0 },
  rowBody: { flex: 1 },
  rowTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  name: { fontSize: 16, fontWeight: '600', color: COLORS.text, flex: 1, marginRight: 8 },
  time: { fontSize: 12, color: COLORS.gray },
  preview: { fontSize: 13, color: COLORS.gray, flex: 1, marginRight: 8, marginTop: 2 },
  badge: {
    minWidth: 20, height: 20, borderRadius: 10, backgroundColor: COLORS.primary,
    justifyContent: 'center', alignItems: 'center', paddingHorizontal: 6,
  },
  badgeText: { color: COLORS.white, fontSize: 11, fontWeight: '700' },
  fab: {
    position: 'absolute', right: 20, bottom: 24, width: 56, height: 56, borderRadius: 28,
    backgroundColor: COLORS.primary, justifyContent: 'center', alignItems: 'center',
    elevation: 4, shadowColor: '#000', shadowOpacity: 0.2, shadowRadius: 4, shadowOffset: { width: 0, height: 2 },
  },
  modalOverlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)', justifyContent: 'center', padding: 20 },
  modalCard: { backgroundColor: COLORS.white, borderRadius: 12, padding: 16 },
  modalTitle: { fontSize: 18, fontWeight: '700', color: COLORS.text, marginBottom: 12 },
  input: {
    borderWidth: 1, borderColor: COLORS.border, borderRadius: 8, paddingHorizontal: 12,
    paddingVertical: 8, marginBottom: 10, color: COLORS.text,
  },
  userRow: { flexDirection: 'row', alignItems: 'center', paddingVertical: 10, gap: 10 },
  userName: { fontSize: 15, color: COLORS.text },
  error: { color: COLORS.red, marginTop: 8 },
  modalActions: { flexDirection: 'row', justifyContent: 'flex-end', gap: 10, marginTop: 14 },
  btn: { paddingHorizontal: 16, paddingVertical: 10, borderRadius: 8 },
  btnGhost: { borderWidth: 1, borderColor: COLORS.border },
  btnGhostText: { color: COLORS.text },
  btnPrimary: { backgroundColor: COLORS.primary },
  btnPrimaryText: { color: COLORS.white, fontWeight: '600' },
});

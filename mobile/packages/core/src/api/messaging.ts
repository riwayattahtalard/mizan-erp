// API de la messagerie interne.
import { api } from './client';

export interface ChatUser {
  id: number;
  username: string;
  full_name: string;
  avatar?: string | null;
}

export interface LastMessage {
  id: number;
  content: string;
  sender_id: number | null;
  created_at: string;
}

export interface Conversation {
  id: number;
  is_group: boolean;
  name: string;
  display_name: string;
  participants: ChatUser[];
  created_by: number | null;
  last_message: LastMessage | null;
  unread_count: number;
  reads: Record<string, string | null>;
  last_message_at: string;
}

export interface Message {
  id: number;
  conversation: number;
  sender: ChatUser | null;
  content: string;
  attachment_url: string | null;
  attachment_type: 'audio' | 'image' | 'file' | 'call' | '';
  attachment_name: string | null;
  attachment_size: number | null;
  duration_seconds: number | null;
  is_deleted: boolean;
  edited_at: string | null;
  created_at: string;
}

export async function fetchConversations(): Promise<Conversation[]> {
  const res = await api.get('/messaging/conversations/');
  return Array.isArray(res.data) ? res.data : res.data.results;
}

export async function createConversation(
  participantIds: number[], name = '', isGroup = false,
): Promise<Conversation> {
  const res = await api.post('/messaging/conversations/', {
    participant_ids: participantIds, name, is_group: isGroup,
  });
  return res.data;
}

export async function fetchMessages(
  conversationId: number, before?: number,
): Promise<{ results: Message[]; has_more: boolean }> {
  const res = await api.get(`/messaging/conversations/${conversationId}/messages/`, {
    params: before ? { before } : undefined,
  });
  return res.data;
}

export async function sendMessage(conversationId: number, content: string): Promise<Message> {
  const res = await api.post(`/messaging/conversations/${conversationId}/messages/`, { content });
  return res.data;
}

export async function markRead(conversationId: number): Promise<void> {
  await api.post(`/messaging/conversations/${conversationId}/read/`);
}

export async function fetchUnreadCount(): Promise<number> {
  const res = await api.get('/messaging/conversations/unread-count/');
  return res.data.unread_count ?? 0;
}

export async function fetchConversation(conversationId: number): Promise<Conversation> {
  const res = await api.get(`/messaging/conversations/${conversationId}/`);
  return res.data;
}

export async function sendVoiceMessage(
  conversationId: number, fileUri: string, durationSeconds: number,
): Promise<Message> {
  const form = new FormData();
  // RN FormData accepte {uri, name, type} pour un fichier local.
  form.append('attachment', {
    uri: fileUri, name: 'voice.m4a', type: 'audio/mp4',
  } as any);
  form.append('duration_seconds', String(durationSeconds));
  const res = await api.post(`/messaging/conversations/${conversationId}/messages/`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return res.data;
}

export async function sendAttachment(
  conversationId: number,
  file: { uri: string; name: string; type: string },
): Promise<Message> {
  const form = new FormData();
  form.append('attachment', file as any);
  const res = await api.post(`/messaging/conversations/${conversationId}/messages/`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return res.data;
}

export async function editMessage(
  conversationId: number, messageId: number, content: string,
): Promise<Message> {
  const res = await api.patch(`/messaging/conversations/${conversationId}/messages/${messageId}/`, { content });
  return res.data;
}

export async function deleteMessage(conversationId: number, messageId: number): Promise<void> {
  await api.delete(`/messaging/conversations/${conversationId}/messages/${messageId}/`);
}

export async function searchMessages(query: string): Promise<Message[]> {
  const res = await api.get('/messaging/conversations/search/', { params: { q: query } });
  return res.data.results;
}

export async function fetchIceServers(): Promise<any[]> {
  const res = await api.get('/messaging/conversations/ice-servers/');
  return res.data.iceServers ?? [];
}

export async function fetchOnlineUsers(): Promise<number[]> {
  const res = await api.get('/messaging/conversations/online/');
  return res.data.online ?? [];
}

export async function renameConversation(conversationId: number, name: string): Promise<Conversation> {
  const res = await api.post(`/messaging/conversations/${conversationId}/rename/`, { name });
  return res.data;
}

export async function updateParticipants(
  conversationId: number, changes: { add_ids?: number[]; remove_ids?: number[] },
): Promise<any> {
  const res = await api.post(`/messaging/conversations/${conversationId}/participants/`, changes);
  return res.data;
}

// Annuaire des collègues : ouvert à tout membre de la société. La liste
// /auth/users/ relève de la section Utilisateurs, qu'un agent n'a pas.
export async function fetchCompanyUsers(): Promise<ChatUser[]> {
  const res = await api.get('/auth/users/directory/');
  return res.data.results || res.data;
}

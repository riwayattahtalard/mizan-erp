import { api } from './client';

// Profil et réglages de l'utilisateur connecté (endpoints /auth/users/profile/
// et /auth/users/settings/, mêmes que le web).

export interface UserProfile {
  id: number;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  phone?: string | null;
  avatar_url?: string | null;
  is_superuser?: boolean;
}

export interface UserSettings {
  language?: string;
  timezone?: string;
  theme?: string;
  email_notifications: boolean;
  push_notifications: boolean;
  profile_visibility?: string;
}

export const getProfile = async (): Promise<UserProfile> =>
  (await api.get('/auth/users/profile/')).data;

export const updateProfile = async (
  data: Partial<Pick<UserProfile, 'first_name' | 'last_name' | 'phone' | 'email'>>,
): Promise<UserProfile> => (await api.patch('/auth/users/profile/', data)).data;

export const getSettings = async (): Promise<UserSettings> =>
  (await api.get('/auth/users/settings/')).data;

export const updateSettings = async (
  data: Partial<UserSettings>,
): Promise<UserSettings> => (await api.patch('/auth/users/settings/', data)).data;

// Envoie une photo de profil (fichier local choisi via expo-image-picker).
export const uploadAvatar = async (uri: string): Promise<UserProfile> => {
  const name = uri.split('/').pop() || 'avatar.jpg';
  const ext = (name.split('.').pop() || 'jpg').toLowerCase();
  const type = ext === 'png' ? 'image/png' : ext === 'webp' ? 'image/webp' : 'image/jpeg';
  const form = new FormData();
  // Structure fichier attendue par React Native pour un multipart/form-data.
  form.append('avatar', { uri, name, type } as any);
  const res = await api.post('/auth/users/upload-avatar/', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return res.data;
};

// Les médias sont protégés par JWT côté Pi : on sert l'avatar via l'endpoint
// authentifié /api/v1/media/... et on passe l'en-tête Authorization à <Image>.
export const authedMediaUri = (url?: string | null): string | null => {
  if (!url) return null;
  return url.replace('/media/', '/api/v1/media/');
};

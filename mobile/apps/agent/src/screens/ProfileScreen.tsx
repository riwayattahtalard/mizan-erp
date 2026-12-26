import React, { useCallback, useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, TextInput, TouchableOpacity, ScrollView,
  ActivityIndicator, Alert, KeyboardAvoidingView, Platform, Image,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import * as ImagePicker from 'expo-image-picker';

import { useAuth } from '@mizan/core';
import { getProfile, updateProfile, uploadAvatar, authedMediaUri, UserProfile } from '@mizan/core';
import { api } from '@mizan/core';
import { COLORS } from '@mizan/core';

const initials = (p?: UserProfile | null) => {
  const a = (p?.first_name || '').trim();
  const b = (p?.last_name || '').trim();
  const two = `${a.charAt(0)}${b.charAt(0)}`.trim();
  return (two || p?.username?.charAt(0) || '?').toUpperCase();
};

export default function ProfileScreen({ navigation }: any) {
  const { logout, updateUser } = useAuth();
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [phone, setPhone] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const [avatarError, setAvatarError] = useState(false);

  const authHeader = (api.defaults.headers.common['Authorization'] as string) || '';
  const avatarUri = authedMediaUri(profile?.avatar_url);

  const load = useCallback(async () => {
    try {
      const p = await getProfile();
      setProfile(p);
      setFirstName(p.first_name || '');
      setLastName(p.last_name || '');
      setPhone(p.phone || '');
    } catch {
      Alert.alert('Profil', 'Impossible de charger le profil.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const dirty = profile != null && (
    firstName !== (profile.first_name || '') ||
    lastName !== (profile.last_name || '') ||
    phone !== (profile.phone || '')
  );

  const save = async () => {
    if (!dirty || saving) return;
    setSaving(true);
    try {
      const updated = await updateProfile({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        phone: phone.trim(),
      });
      setProfile(updated);
      updateUser({ first_name: updated.first_name, last_name: updated.last_name });
      Alert.alert('Profil', 'Profil mis à jour.');
    } catch {
      Alert.alert('Profil', 'Enregistrement impossible.');
    } finally {
      setSaving(false);
    }
  };

  const pickAvatar = async () => {
    if (uploadingAvatar) return;
    const perm = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) {
      Alert.alert('Photos', "Autorisez l'accès aux photos pour changer votre avatar.");
      return;
    }
    const result = await ImagePicker.launchImageLibraryAsync({
      allowsEditing: true,
      aspect: [1, 1],
      quality: 0.6,
    });
    if (result.canceled || !result.assets?.length) return;
    setUploadingAvatar(true);
    setAvatarError(false);
    try {
      const updated = await uploadAvatar(result.assets[0].uri);
      setProfile(updated);
    } catch {
      Alert.alert('Photo', "Envoi de la photo impossible.");
    } finally {
      setUploadingAvatar(false);
    }
  };

  const confirmLogout = () => {
    Alert.alert('Déconnexion', 'Voulez-vous vraiment vous déconnecter ?', [
      { text: 'Annuler', style: 'cancel' },
      { text: 'Se déconnecter', style: 'destructive', onPress: () => logout() },
    ]);
  };

  if (loading) {
    return (
      <View style={styles.center}><ActivityIndicator size="large" color={COLORS.primary} /></View>
    );
  }

  return (
    <KeyboardAvoidingView
      style={{ flex: 1, backgroundColor: COLORS.lightGray }}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.avatarWrap}>
          <TouchableOpacity onPress={pickAvatar} activeOpacity={0.8} disabled={uploadingAvatar}>
            <View style={styles.avatar}>
              {avatarUri && !avatarError ? (
                <Image
                  source={{ uri: avatarUri, headers: authHeader ? { Authorization: authHeader } : undefined }}
                  style={styles.avatarImg}
                  onError={() => setAvatarError(true)}
                />
              ) : (
                <Text style={styles.avatarText}>{initials(profile)}</Text>
              )}
            </View>
            <View style={styles.cameraBadge}>
              {uploadingAvatar
                ? <ActivityIndicator size="small" color={COLORS.white} />
                : <Ionicons name="camera" size={15} color={COLORS.white} />}
            </View>
          </TouchableOpacity>
          <Text style={styles.name}>{profile?.full_name || profile?.username}</Text>
          <Text style={styles.email}>{profile?.email}</Text>
        </View>

        <View style={styles.card}>
          <Text style={styles.label}>Prénom</Text>
          <TextInput style={styles.input} value={firstName} onChangeText={setFirstName} placeholder="Prénom" placeholderTextColor={COLORS.gray} />
          <Text style={styles.label}>Nom</Text>
          <TextInput style={styles.input} value={lastName} onChangeText={setLastName} placeholder="Nom" placeholderTextColor={COLORS.gray} />
          <Text style={styles.label}>Téléphone</Text>
          <TextInput style={styles.input} value={phone} onChangeText={setPhone} placeholder="Téléphone" placeholderTextColor={COLORS.gray} keyboardType="phone-pad" />

          <TouchableOpacity
            style={[styles.saveBtn, (!dirty || saving) && { opacity: 0.5 }]}
            disabled={!dirty || saving}
            onPress={save}
          >
            <Text style={styles.saveBtnText}>{saving ? 'Enregistrement…' : 'Enregistrer'}</Text>
          </TouchableOpacity>
        </View>

        <TouchableOpacity style={styles.row} onPress={() => navigation.navigate('Settings')}>
          <Ionicons name="settings-outline" size={22} color={COLORS.text} />
          <Text style={styles.rowText}>Réglages</Text>
          <Ionicons name="chevron-forward" size={20} color={COLORS.gray} />
        </TouchableOpacity>

        <TouchableOpacity style={[styles.row, styles.logoutRow]} onPress={confirmLogout}>
          <Ionicons name="log-out-outline" size={22} color={COLORS.red} />
          <Text style={[styles.rowText, { color: COLORS.red }]}>Déconnexion</Text>
        </TouchableOpacity>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', backgroundColor: COLORS.lightGray },
  content: { padding: 16, paddingBottom: 32 },
  avatarWrap: { alignItems: 'center', marginBottom: 20, marginTop: 8 },
  avatar: {
    width: 88, height: 88, borderRadius: 44, backgroundColor: COLORS.primary,
    justifyContent: 'center', alignItems: 'center', marginBottom: 10, overflow: 'hidden',
  },
  avatarText: { color: COLORS.white, fontSize: 32, fontWeight: '700' },
  avatarImg: { width: 88, height: 88, borderRadius: 44 },
  cameraBadge: {
    position: 'absolute', right: 0, bottom: 10, width: 28, height: 28, borderRadius: 14,
    backgroundColor: COLORS.primary, borderWidth: 2, borderColor: COLORS.lightGray,
    justifyContent: 'center', alignItems: 'center',
  },
  name: { fontSize: 20, fontWeight: '700', color: COLORS.text },
  email: { fontSize: 14, color: COLORS.gray, marginTop: 2 },
  card: { backgroundColor: COLORS.white, borderRadius: 12, padding: 16, marginBottom: 16 },
  label: { fontSize: 12, fontWeight: '600', color: COLORS.gray, marginBottom: 4, marginTop: 10 },
  input: {
    borderWidth: 1, borderColor: COLORS.border, borderRadius: 8, paddingHorizontal: 12,
    paddingVertical: 10, fontSize: 15, color: COLORS.text, backgroundColor: COLORS.white,
  },
  saveBtn: {
    backgroundColor: COLORS.primary, borderRadius: 8, paddingVertical: 12,
    alignItems: 'center', marginTop: 18,
  },
  saveBtnText: { color: COLORS.white, fontWeight: '700', fontSize: 15 },
  row: {
    flexDirection: 'row', alignItems: 'center', gap: 12, backgroundColor: COLORS.white,
    borderRadius: 12, paddingHorizontal: 16, paddingVertical: 16, marginBottom: 12,
  },
  rowText: { flex: 1, fontSize: 16, color: COLORS.text },
  logoutRow: { marginTop: 4 },
});

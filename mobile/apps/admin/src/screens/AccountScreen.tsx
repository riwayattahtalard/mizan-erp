import React from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity, Switch, Alert, ActivityIndicator,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import {
  useAuth, COLORS, apiErrorMessage, getSettings, updateSettings, UserSettings,
  getEntitlements, Entitlements, centeredContent,
} from '@mizan/core';

import appConfig from '../../app.json';
import { ADMIN } from '../theme';

const APP_VERSION = (appConfig as any)?.expo?.version || '';

export default function AccountScreen() {
  const { user, companyId, companies, switchCompany, logout } = useAuth();
  const [settings, setSettings] = React.useState<UserSettings | null>(null);
  const [entitlements, setEntitlements] = React.useState<Entitlements | null>(null);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    getSettings().then(setSettings).catch(() => undefined);
  }, []);

  // L'abonnement peut changer en cours de route (ajout de l'app, résiliation).
  React.useEffect(() => {
    if (companyId == null) return;
    getEntitlements(companyId).then(setEntitlements).catch(() => setEntitlements(null));
  }, [companyId]);

  // Bascule optimiste : l'UI répond tout de suite, on annule si l'API refuse.
  const toggle = async (key: 'push_notifications' | 'email_notifications', value: boolean) => {
    if (!settings || busy) return;
    const previous = settings;
    setSettings({ ...settings, [key]: value });
    setBusy(true);
    try {
      await updateSettings({ [key]: value });
    } catch (e: any) {
      setSettings(previous);
      Alert.alert('Réglages', apiErrorMessage(e, 'Modification impossible.'));
    } finally {
      setBusy(false);
    }
  };

  const confirmLogout = () => {
    Alert.alert('Déconnexion', 'Voulez-vous vous déconnecter ?', [
      { text: 'Annuler', style: 'cancel' },
      { text: 'Se déconnecter', style: 'destructive', onPress: () => logout() },
    ]);
  };

  const fullName = [user?.first_name, user?.last_name].filter(Boolean).join(' ');

  return (
    <ScrollView
      style={styles.screen}
      contentContainerStyle={[styles.content, centeredContent]}
    >
      <View style={styles.identity}>
        <View style={styles.avatar}>
          <Text style={styles.avatarText}>
            {(fullName || user?.email || '?').slice(0, 2).toUpperCase()}
          </Text>
        </View>
        <Text style={styles.name}>{fullName || 'Utilisateur'}</Text>
        <Text style={styles.email}>{user?.email}</Text>
      </View>

      {companies.length > 1 && (
        <>
          <Text style={styles.section}>Société active</Text>
          <View style={styles.card}>
            {companies.map((company, index) => (
              <TouchableOpacity
                key={company.id}
                style={[styles.row, index > 0 && styles.rowDivider]}
                onPress={() => switchCompany(company.id)}
              >
                <Ionicons
                  name={company.id === companyId ? 'radio-button-on' : 'radio-button-off'}
                  size={20}
                  color={company.id === companyId ? ADMIN.primary : COLORS.gray}
                />
                <Text style={styles.rowTitle}>{company.name}</Text>
              </TouchableOpacity>
            ))}
          </View>
        </>
      )}

      <Text style={styles.section}>Notifications</Text>
      <View style={styles.card}>
        {!settings ? (
          <View style={styles.rowLoading}>
            <ActivityIndicator color={ADMIN.primary} />
          </View>
        ) : (
          <>
            <View style={styles.row}>
              <Ionicons name="notifications-outline" size={20} color={COLORS.text} />
              <View style={styles.rowBody}>
                <Text style={styles.rowTitle}>Notifications push</Text>
                <Text style={styles.rowSub}>Alertes sur ce téléphone</Text>
              </View>
              <Switch
                value={!!settings.push_notifications}
                onValueChange={(v) => toggle('push_notifications', v)}
                trackColor={{ true: ADMIN.primary }}
              />
            </View>
            <View style={[styles.row, styles.rowDivider]}>
              <Ionicons name="mail-outline" size={20} color={COLORS.text} />
              <View style={styles.rowBody}>
                <Text style={styles.rowTitle}>Notifications email</Text>
                <Text style={styles.rowSub}>Résumés envoyés par courriel</Text>
              </View>
              <Switch
                value={!!settings.email_notifications}
                onValueChange={(v) => toggle('email_notifications', v)}
                trackColor={{ true: ADMIN.primary }}
              />
            </View>
          </>
        )}
      </View>

      <Text style={styles.section}>Abonnement</Text>
      <View style={styles.card}>
        <View style={styles.row}>
          <Ionicons name="pricetag-outline" size={20} color={COLORS.text} />
          <View style={styles.rowBody}>
            <Text style={styles.rowTitle}>Applications incluses</Text>
            <Text style={styles.rowSub}>
              {entitlements
                ? entitlements.apps.map((key) => entitlements.labels[key] ?? key).join(' · ')
                : 'Indisponible hors connexion'}
            </Text>
          </View>
        </View>
      </View>

      <Text style={styles.section}>Application</Text>
      <View style={styles.card}>
        <View style={styles.row}>
          <Ionicons name="information-circle-outline" size={20} color={COLORS.text} />
          <View style={styles.rowBody}>
            <Text style={styles.rowTitle}>Mizan Direction</Text>
            <Text style={styles.rowSub}>Version {APP_VERSION}</Text>
          </View>
        </View>
      </View>

      <TouchableOpacity style={styles.logout} onPress={confirmLogout}>
        <Ionicons name="log-out-outline" size={20} color={COLORS.red} />
        <Text style={styles.logoutText}>Se déconnecter</Text>
      </TouchableOpacity>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: COLORS.lightGray },
  content: { padding: 16, paddingBottom: 40 },

  identity: { alignItems: 'center', marginBottom: 24 },
  avatar: {
    width: 64, height: 64, borderRadius: 32, backgroundColor: ADMIN.primary,
    alignItems: 'center', justifyContent: 'center', marginBottom: 10,
  },
  avatarText: { color: '#fff', fontSize: 20, fontWeight: '700' },
  name: { fontSize: 18, fontWeight: '700', color: COLORS.text },
  email: { fontSize: 13, color: COLORS.gray, marginTop: 2 },

  section: {
    fontSize: 12, fontWeight: '700', color: COLORS.gray,
    textTransform: 'uppercase', marginBottom: 8, marginTop: 8,
  },
  card: {
    backgroundColor: COLORS.white, borderRadius: 14, marginBottom: 16,
    borderWidth: 1, borderColor: COLORS.border, overflow: 'hidden',
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, padding: 14 },
  rowLoading: { padding: 20, alignItems: 'center' },
  rowDivider: { borderTopWidth: 1, borderTopColor: COLORS.border },
  rowBody: { flex: 1 },
  rowTitle: { flex: 1, fontSize: 15, color: COLORS.text },
  rowSub: { fontSize: 12, color: COLORS.gray, marginTop: 2 },

  logout: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
    paddingVertical: 14, borderRadius: 12, borderWidth: 1, borderColor: COLORS.red,
    backgroundColor: COLORS.white, marginTop: 8,
  },
  logoutText: { color: COLORS.red, fontSize: 15, fontWeight: '600' },
});

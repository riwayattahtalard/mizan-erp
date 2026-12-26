import React, { useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, Switch, ActivityIndicator, Alert, ScrollView,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import { getSettings, updateSettings, UserSettings } from '@mizan/core';
import { COLORS } from '@mizan/core';
import appConfig from '../../app.json';

const APP_VERSION = (appConfig as any)?.expo?.version || '';

export default function SettingsScreen() {
  const [settings, setSettings] = useState<UserSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getSettings()
      .then(setSettings)
      .catch(() => Alert.alert('Réglages', 'Impossible de charger les réglages.'))
      .finally(() => setLoading(false));
  }, []);

  // Bascule optimiste : on met à jour l'UI tout de suite, on annule si l'API échoue.
  const toggle = async (key: 'push_notifications' | 'email_notifications', value: boolean) => {
    if (!settings || busy) return;
    const previous = settings;
    setSettings({ ...settings, [key]: value });
    setBusy(true);
    try {
      await updateSettings({ [key]: value });
    } catch {
      setSettings(previous);
      Alert.alert('Réglages', 'Modification impossible.');
    } finally {
      setBusy(false);
    }
  };

  if (loading || !settings) {
    return (
      <View style={styles.center}><ActivityIndicator size="large" color={COLORS.primary} /></View>
    );
  }

  return (
    <ScrollView style={{ flex: 1, backgroundColor: COLORS.lightGray }} contentContainerStyle={{ padding: 16 }}>
      <Text style={styles.section}>Notifications</Text>
      <View style={styles.card}>
        <View style={styles.row}>
          <Ionicons name="notifications-outline" size={22} color={COLORS.text} />
          <View style={styles.rowBody}>
            <Text style={styles.rowTitle}>Notifications push</Text>
            <Text style={styles.rowSub}>Alertes de changement de planning</Text>
          </View>
          <Switch
            value={!!settings.push_notifications}
            onValueChange={(v) => toggle('push_notifications', v)}
            trackColor={{ true: COLORS.primary }}
          />
        </View>
        <View style={styles.divider} />
        <View style={styles.row}>
          <Ionicons name="mail-outline" size={22} color={COLORS.text} />
          <View style={styles.rowBody}>
            <Text style={styles.rowTitle}>Notifications e-mail</Text>
            <Text style={styles.rowSub}>Résumés et alertes par courriel</Text>
          </View>
          <Switch
            value={!!settings.email_notifications}
            onValueChange={(v) => toggle('email_notifications', v)}
            trackColor={{ true: COLORS.primary }}
          />
        </View>
      </View>

      <Text style={styles.section}>À propos</Text>
      <View style={styles.card}>
        <View style={styles.row}>
          <Ionicons name="information-circle-outline" size={22} color={COLORS.text} />
          <View style={styles.rowBody}>
            <Text style={styles.rowTitle}>Version de l'application</Text>
          </View>
          <Text style={styles.version}>{APP_VERSION}</Text>
        </View>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', backgroundColor: COLORS.lightGray },
  section: { fontSize: 13, fontWeight: '700', color: COLORS.gray, marginBottom: 8, marginTop: 8, marginLeft: 4 },
  card: { backgroundColor: COLORS.white, borderRadius: 12, paddingHorizontal: 16, marginBottom: 20 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 14 },
  rowBody: { flex: 1 },
  rowTitle: { fontSize: 16, color: COLORS.text },
  rowSub: { fontSize: 12, color: COLORS.gray, marginTop: 2 },
  divider: { height: StyleSheet.hairlineWidth, backgroundColor: COLORS.border },
  version: { fontSize: 15, color: COLORS.gray, fontWeight: '600' },
});

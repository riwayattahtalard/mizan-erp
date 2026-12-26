import React, { useEffect, useState } from 'react';
import { View, Text, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';

import { isOnline, subscribeNetwork } from '../api/client';
import { COLORS } from '../config';

/**
 * Bandeau affiché quand le backend est injoignable (pas de réseau ou serveur
 * hors-ligne). Piloté par les échecs de requêtes (voir client.ts), sans
 * dépendance native de connectivité.
 */
export default function OfflineBanner() {
  const [online, setOnlineState] = useState(isOnline());
  const insets = useSafeAreaInsets();

  useEffect(() => subscribeNetwork(setOnlineState), []);

  if (online) return null;

  return (
    <View style={[styles.bar, { paddingTop: insets.top + 6 }]}>
      <Ionicons name="cloud-offline-outline" size={16} color={COLORS.white} />
      <Text style={styles.text}>Hors ligne — vérifiez votre connexion</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
    backgroundColor: COLORS.gray, paddingBottom: 6, paddingHorizontal: 12,
  },
  text: { color: COLORS.white, fontSize: 13, fontWeight: '600' },
});

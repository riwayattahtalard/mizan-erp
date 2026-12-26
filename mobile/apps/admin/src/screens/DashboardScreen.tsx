import React from 'react';
import {
  View, Text, StyleSheet, ScrollView, RefreshControl, ActivityIndicator, TouchableOpacity,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import { COLORS, useAuth, apiErrorMessage, centeredContent } from '@mizan/core';

import { getDashboard, MobileDashboard } from '../api/billing';
import { ADMIN, formatAmount, formatCompact } from '../theme';

export default function DashboardScreen({ navigation }: any) {
  const { user } = useAuth();
  const [data, setData] = React.useState<MobileDashboard | null>(null);
  const [error, setError] = React.useState('');
  const [refreshing, setRefreshing] = React.useState(false);

  const load = React.useCallback(async () => {
    try {
      setData(await getDashboard());
      setError('');
    } catch (e: any) {
      setError(apiErrorMessage(e, 'Impossible de charger les indicateurs.'));
    }
  }, []);

  React.useEffect(() => {
    load();
    // Rafraîchit au retour sur l'onglet (une facture validée change les chiffres).
    return navigation.addListener?.('focus', load);
  }, [load, navigation]);

  const onRefresh = React.useCallback(async () => {
    setRefreshing(true);
    await load();
    setRefreshing(false);
  }, [load]);

  if (!data && !error) {
    return (
      <View style={styles.center}>
        <ActivityIndicator size="large" color={ADMIN.primary} />
      </View>
    );
  }

  const currency = data?.currency ?? 'TND';
  const growth = data?.revenue_growth;

  return (
    <ScrollView
      style={styles.screen}
      contentContainerStyle={[styles.content, centeredContent]}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} />}
    >
      <Text style={styles.hello}>Bonjour {user?.first_name || ''}</Text>
      <Text style={styles.period}>Mois en cours</Text>

      {!!error && <Text style={styles.error}>{error}</Text>}

      {!!data && (
        <>
          <View style={styles.heroCard}>
            <Text style={styles.heroLabel}>Chiffre d'affaires facturé</Text>
            <Text style={styles.heroValue}>{formatAmount(data.revenue_month, currency)}</Text>
            {growth != null && (
              <View style={styles.growthRow}>
                <Ionicons
                  name={growth >= 0 ? 'trending-up' : 'trending-down'}
                  size={16}
                  color={growth >= 0 ? '#4ade80' : '#fca5a5'}
                />
                <Text style={[styles.growth, { color: growth >= 0 ? '#4ade80' : '#fca5a5' }]}>
                  {growth >= 0 ? '+' : ''}{growth} % vs mois précédent
                </Text>
              </View>
            )}
          </View>

          <View style={styles.row}>
            <Tile
              icon="wallet-outline"
              tint={COLORS.green}
              label="Encaissé"
              value={formatCompact(data.collected_month, currency)}
              hint="ce mois-ci"
            />
            <Tile
              icon="alert-circle-outline"
              tint={COLORS.red}
              label="Impayés"
              value={formatCompact(data.outstanding_amount, currency)}
              hint={`${data.outstanding_count} facture${data.outstanding_count > 1 ? 's' : ''} en retard`}
              onPress={() => navigation.navigate('Invoices', { filter: 'overdue' })}
            />
          </View>

          <TouchableOpacity
            style={styles.actionCard}
            onPress={() => navigation.navigate('Invoices', { filter: 'draft' })}
          >
            <View style={[styles.actionIcon, { backgroundColor: COLORS.orange }]}>
              <Ionicons name="document-text-outline" size={20} color="#fff" />
            </View>
            <View style={{ flex: 1 }}>
              <Text style={styles.actionTitle}>
                {data.to_validate_count} facture{data.to_validate_count > 1 ? 's' : ''} à valider
              </Text>
              <Text style={styles.actionHint}>Brouillons en attente de numéro légal</Text>
            </View>
            <Ionicons name="chevron-forward" size={20} color={COLORS.gray} />
          </TouchableOpacity>

          <Text style={styles.footnote}>
            Mois précédent : {formatAmount(data.revenue_prev_month, currency)}
          </Text>
        </>
      )}
    </ScrollView>
  );
}

function Tile({ icon, tint, label, value, hint, onPress }: {
  icon: keyof typeof Ionicons.glyphMap;
  tint: string;
  label: string;
  value: string;
  hint: string;
  onPress?: () => void;
}) {
  const Container: any = onPress ? TouchableOpacity : View;
  return (
    <Container style={styles.tile} onPress={onPress}>
      <Ionicons name={icon} size={20} color={tint} />
      <Text style={styles.tileValue}>{value}</Text>
      <Text style={styles.tileLabel}>{label}</Text>
      <Text style={styles.tileHint}>{hint}</Text>
    </Container>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: COLORS.lightGray },
  content: { padding: 16, paddingBottom: 32 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  hello: { fontSize: 22, fontWeight: '700', color: COLORS.text },
  period: { fontSize: 13, color: COLORS.gray, marginBottom: 16 },
  error: { color: COLORS.red, marginBottom: 12 },

  heroCard: { backgroundColor: ADMIN.primary, borderRadius: 16, padding: 20, marginBottom: 12 },
  heroLabel: { color: '#cbd5e1', fontSize: 13 },
  heroValue: { color: '#fff', fontSize: 28, fontWeight: '800', marginTop: 6 },
  growthRow: { flexDirection: 'row', alignItems: 'center', marginTop: 8, gap: 6 },
  growth: { fontSize: 13, fontWeight: '600' },

  row: { flexDirection: 'row', gap: 12, marginBottom: 12 },
  tile: {
    flex: 1, backgroundColor: COLORS.white, borderRadius: 14, padding: 16,
    borderWidth: 1, borderColor: COLORS.border,
  },
  tileValue: { fontSize: 20, fontWeight: '700', color: COLORS.text, marginTop: 8 },
  tileLabel: { fontSize: 13, color: COLORS.text, marginTop: 2 },
  tileHint: { fontSize: 11, color: COLORS.gray, marginTop: 2 },

  actionCard: {
    flexDirection: 'row', alignItems: 'center', gap: 12, backgroundColor: COLORS.white,
    borderRadius: 14, padding: 16, borderWidth: 1, borderColor: COLORS.border,
  },
  actionIcon: { width: 38, height: 38, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  actionTitle: { fontSize: 15, fontWeight: '600', color: COLORS.text },
  actionHint: { fontSize: 12, color: COLORS.gray, marginTop: 2 },

  footnote: { fontSize: 12, color: COLORS.gray, textAlign: 'center', marginTop: 16 },
});

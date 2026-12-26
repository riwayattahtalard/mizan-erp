import React, { useCallback, useMemo, useState } from 'react';
import { View, Text, SectionList, StyleSheet, RefreshControl, TouchableOpacity } from 'react-native';

import { useAuth } from '@mizan/core';
import { getAppointments, Appointment } from '@mizan/core';
import { useAutoRefresh } from '@mizan/core';
import { COLORS } from '@mizan/core';
import { hhmm, todayISO, addDays, frDate, formatDuration, centeredContent } from '@mizan/core';

export default function HistoryScreen({ navigation }: any) {
  const { user } = useAuth();
  const [items, setItems] = useState<Appointment[]>([]);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      // 60 derniers jours, visites réellement clôturées (pointage de sortie).
      const data = await getAppointments({
        date_from: addDays(todayISO(), -60), date_to: todayISO(), agent: user?.id,
      });
      setItems(data.filter(a => a.check_out_at));
    } catch {
      // Erreur transitoire (réseau/token) : on garde les données déjà affichées
      // au lieu de vider l'écran (évite le « rien ne s'affiche » en navigation).
    } finally {
      if (!silent) setLoading(false);
    }
  }, [user?.id]);

  useAutoRefresh(load);

  const sections = useMemo(() => {
    const byDate: Record<string, Appointment[]> = {};
    items.forEach(i => { (byDate[i.date] = byDate[i.date] || []).push(i); });
    return Object.keys(byDate).sort().reverse().map(date => ({
      title: frDate(date),
      data: byDate[date].sort((a, b) => (b.check_out_at || '').localeCompare(a.check_out_at || '')),
    }));
  }, [items]);

  return (
    <View style={styles.container}>
      <SectionList
        sections={sections}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={[{ padding: 16 }, centeredContent]}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        ListEmptyComponent={!loading ? <Text style={styles.empty}>Aucune visite terminée sur les 60 derniers jours.</Text> : null}
        renderSectionHeader={({ section }) => <Text style={styles.sectionHeader}>{section.title}</Text>}
        renderItem={({ item }) => (
          <TouchableOpacity
            style={styles.card}
            activeOpacity={0.7}
            onPress={() => navigation.navigate('Products', {
              appointmentId: item.id,
              clientName: item.client_name,
              initialProducts: item.products_used || [],
              editMode: true,
            })}
          >
            <View style={styles.row}>
              <Text style={styles.client}>{item.client_name}</Text>
              {item.actual_duration_minutes != null && (
                <Text style={styles.duration}>{formatDuration(item.actual_duration_minutes)}</Text>
              )}
            </View>
            {!!item.site_name && <Text style={styles.site}>🏢 {item.site_name}</Text>}
            <Text style={styles.times}>
              Entrée {item.check_in_at ? hhmm(item.check_in_at.slice(11)) : '—'} · Sortie {item.check_out_at ? hhmm(item.check_out_at.slice(11)) : '—'}
            </Text>
            {item.products_used && item.products_used.length > 0 ? (
              <View style={styles.products}>
                {item.products_used.map(p => (
                  <Text key={p.id} style={styles.product}>• {p.article_name || 'Produit'} × {p.quantity}</Text>
                ))}
              </View>
            ) : (
              <Text style={styles.noProduct}>Aucun produit enregistré</Text>
            )}
            <Text style={styles.editHint}>✎ Modifier les produits ›</Text>
          </TouchableOpacity>
        )}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.lightGray },
  empty: { textAlign: 'center', color: COLORS.gray, marginTop: 40 },
  sectionHeader: { fontSize: 14, fontWeight: '700', color: COLORS.text, marginTop: 12, marginBottom: 6, textTransform: 'capitalize' },
  card: { backgroundColor: '#fff', borderRadius: 12, padding: 14, marginBottom: 10 },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  client: { fontSize: 16, fontWeight: '600', color: COLORS.text, flex: 1 },
  duration: { fontSize: 14, fontWeight: '700', color: COLORS.green },
  site: { fontSize: 13, color: COLORS.text, marginTop: 2 },
  times: { fontSize: 13, color: COLORS.gray, marginTop: 4 },
  products: { marginTop: 8, borderTopWidth: 1, borderTopColor: COLORS.border, paddingTop: 8 },
  product: { fontSize: 13, color: COLORS.text, marginBottom: 2 },
  noProduct: { fontSize: 12, color: COLORS.gray, marginTop: 8, fontStyle: 'italic' },
  editHint: { fontSize: 13, color: COLORS.primary, fontWeight: '600', marginTop: 10, textAlign: 'right' },
});

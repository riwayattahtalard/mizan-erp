import React, { useCallback, useMemo, useState } from 'react';
import { View, Text, FlatList, ScrollView, StyleSheet, RefreshControl, TouchableOpacity } from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import { useAuth } from '@mizan/core';
import { getAppointments, Appointment } from '@mizan/core';
import { useAutoRefresh } from '@mizan/core';
import { COLORS } from '@mizan/core';
import { hhmm, statusLabel, statusColor, todayISO, formatDuration, centeredContent } from '@mizan/core';

// Ordre d'affichage : les visites à faire d'abord (en cours puis planifiées),
// les terminées et annulées à la fin de la liste.
const STATUS_ORDER: Record<string, number> = { in_progress: 0, planned: 1, done: 2, cancelled: 3 };

type Filter = 'all' | 'planned' | 'in_progress' | 'done' | 'cancelled';
const FILTERS: { key: Filter; label: string }[] = [
  { key: 'all', label: 'Toutes' },
  { key: 'planned', label: 'Planifiées' },
  { key: 'in_progress', label: 'En cours' },
  { key: 'done', label: 'Terminées' },
  { key: 'cancelled', label: 'Annulées' },
];

export default function HomeScreen({ navigation }: any) {
  const { user } = useAuth();
  const [items, setItems] = useState<Appointment[]>([]);
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState<Filter>('all');

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const today = todayISO();
      const data = await getAppointments({ date_from: today, date_to: today, agent: user?.id });
      setItems(data);
    } catch {
      // Erreur transitoire (réseau/token) : on garde les données déjà affichées
      // au lieu de vider l'écran (évite le « rien ne s'affiche » en navigation).
    } finally {
      if (!silent) setLoading(false);
    }
  }, [user?.id]);

  useAutoRefresh(load);

  const done = items.filter(i => i.status === 'done').length;

  const shown = useMemo(() => {
    const filtered = filter === 'all' ? items : items.filter(i => i.status === filter);
    return [...filtered].sort(
      (a, b) =>
        (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9) ||
        a.start_time.localeCompare(b.start_time)
    );
  }, [items, filter]);

  const countFor = (f: Filter) => (f === 'all' ? items.length : items.filter(i => i.status === f).length);

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <View>
          <Text style={styles.hello}>Bonjour {user?.first_name || ''}</Text>
          <Text style={styles.sub}>{items.length} visite(s) aujourd'hui · {done} terminée(s)</Text>
        </View>
        <TouchableOpacity onPress={() => navigation.navigate('Profile')} hitSlop={10} style={styles.profileBtn}>
          <Ionicons name="person-circle-outline" size={34} color="#fff" />
        </TouchableOpacity>
      </View>

      <View style={styles.filters}>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.filtersContent}>
          {FILTERS.map(f => (
            <TouchableOpacity
              key={f.key}
              onPress={() => setFilter(f.key)}
              style={[styles.chip, filter === f.key && styles.chipActive]}
            >
              <Text style={[styles.chipText, filter === f.key && styles.chipTextActive]}>
                {f.label} ({countFor(f.key)})
              </Text>
            </TouchableOpacity>
          ))}
        </ScrollView>
      </View>

      <FlatList
        data={shown}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={[{ padding: 16 }, centeredContent]}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        ListEmptyComponent={!loading ? (
          <Text style={styles.empty}>
            {filter === 'all' ? "Aucune visite prévue aujourd'hui." : 'Aucune visite pour ce filtre.'}
          </Text>
        ) : null}
        renderItem={({ item }) => (
          <TouchableOpacity style={styles.card} onPress={() => navigation.navigate('Scan')}>
            <View style={styles.timeCol}>
              <Text style={styles.time}>{hhmm(item.start_time)}</Text>
              {item.end_time ? <Text style={styles.timeEnd}>{hhmm(item.end_time)}</Text> : null}
            </View>
            <View style={{ flex: 1 }}>
              <Text style={styles.client}>{item.client_name}</Text>
              {!!item.site_name && <Text style={styles.site}>🏢 {item.site_name}</Text>}
              {!!item.client_address && <Text style={styles.addr}>{item.client_address}</Text>}
              {item.status === 'done' && item.actual_duration_minutes != null && (
                <Text style={styles.duration}>Durée : {formatDuration(item.actual_duration_minutes)}</Text>
              )}
            </View>
            <View style={[styles.badge, { backgroundColor: statusColor(item.status) }]}>
              <Text style={styles.badgeText}>{statusLabel[item.status] || item.status}</Text>
            </View>
          </TouchableOpacity>
        )}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.lightGray },
  header: { backgroundColor: COLORS.primary, padding: 16, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  hello: { color: '#fff', fontSize: 20, fontWeight: '700' },
  sub: { color: '#dbeafe', fontSize: 13, marginTop: 2 },
  profileBtn: { padding: 2 },
  filters: { backgroundColor: '#fff' },
  filtersContent: { paddingHorizontal: 12, paddingVertical: 8, gap: 8 },
  chip: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 16, backgroundColor: COLORS.lightGray },
  chipActive: { backgroundColor: COLORS.primary },
  chipText: { color: COLORS.gray, fontSize: 13, fontWeight: '600' },
  chipTextActive: { color: '#fff' },
  empty: { textAlign: 'center', color: COLORS.gray, marginTop: 40 },
  card: { backgroundColor: '#fff', borderRadius: 12, padding: 14, flexDirection: 'row', alignItems: 'center', marginBottom: 10, gap: 12 },
  timeCol: { width: 54, alignItems: 'center' },
  time: { fontSize: 16, fontWeight: '700', color: COLORS.text },
  timeEnd: { fontSize: 12, color: COLORS.gray },
  client: { fontSize: 16, fontWeight: '600', color: COLORS.text },
  site: { fontSize: 13, color: COLORS.text, marginTop: 2 },
  addr: { fontSize: 13, color: COLORS.gray, marginTop: 2 },
  duration: { fontSize: 12, color: COLORS.green, marginTop: 4 },
  badge: { paddingHorizontal: 8, paddingVertical: 4, borderRadius: 6 },
  badgeText: { color: '#fff', fontSize: 11, fontWeight: '600' },
});

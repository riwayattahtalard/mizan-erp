import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { View, Text, SectionList, StyleSheet, TouchableOpacity, RefreshControl } from 'react-native';
import * as Notifications from 'expo-notifications';

import { useAuth } from '@mizan/core';
import { getAppointments, Appointment } from '@mizan/core';
import { useAutoRefresh } from '@mizan/core';
import { COLORS } from '@mizan/core';
import { hhmm, statusLabel, statusColor, todayISO, addDays, frDate, centeredContent, toLocalISO } from '@mizan/core';

type Mode = 'day' | 'week' | 'month';

function rangeFor(mode: Mode, anchor: string): { start: string; end: string; label: string } {
  const d = new Date(anchor + 'T00:00:00');
  if (mode === 'day') {
    return { start: anchor, end: anchor, label: frDate(anchor) };
  }
  if (mode === 'week') {
    const day = (d.getDay() + 6) % 7; // lundi = 0
    const start = addDays(anchor, -day);
    const end = addDays(start, 6);
    return { start, end, label: `Semaine du ${start.slice(8)}/${start.slice(5, 7)}` };
  }
  const start = anchor.slice(0, 8) + '01';
  const last = new Date(d.getFullYear(), d.getMonth() + 1, 0);
  const end = toLocalISO(last);
  return { start, end, label: d.toLocaleDateString('fr-FR', { month: 'long', year: 'numeric' }) };
}

export default function PlanningScreen({ navigation }: any) {
  const { user } = useAuth();
  const [mode, setMode] = useState<Mode>('week');
  const [anchor, setAnchor] = useState(todayISO());
  const [items, setItems] = useState<Appointment[]>([]);
  const [loading, setLoading] = useState(false);

  const { start, end, label } = useMemo(() => rangeFor(mode, anchor), [mode, anchor]);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await getAppointments({ date_from: start, date_to: end, agent: user?.id });
      setItems(data);
    } catch {
      // Erreur transitoire (réseau/token) : on garde les données déjà affichées
      // au lieu de vider l'écran (évite le « rien ne s'affiche » en navigation).
    } finally {
      if (!silent) setLoading(false);
    }
  }, [start, end, user?.id]);

  useAutoRefresh(load);

  // Recharge le planning dès qu'une notification de mise à jour arrive
  // (au premier plan) ou quand l'équipe tape dessus.
  useEffect(() => {
    const isApptUpdate = (n: any) =>
      n?.request?.content?.data?.type === 'appointment';
    const received = Notifications.addNotificationReceivedListener((n) => {
      if (isApptUpdate(n)) load();
    });
    const responded = Notifications.addNotificationResponseReceivedListener((r) => {
      if (isApptUpdate(r?.notification)) load();
    });
    return () => { received.remove(); responded.remove(); };
  }, [load]);

  const sections = useMemo(() => {
    const byDate: Record<string, Appointment[]> = {};
    items.forEach(i => { (byDate[i.date] = byDate[i.date] || []).push(i); });
    return Object.keys(byDate).sort().map(date => ({
      title: frDate(date),
      data: byDate[date].sort((a, b) => a.start_time.localeCompare(b.start_time)),
    }));
  }, [items]);

  const step = (dir: number) => {
    if (mode === 'day') setAnchor(addDays(anchor, dir));
    else if (mode === 'week') setAnchor(addDays(anchor, dir * 7));
    else {
      const d = new Date(anchor + 'T00:00:00');
      d.setMonth(d.getMonth() + dir);
      setAnchor(toLocalISO(d));
    }
  };

  return (
    <View style={styles.container}>
      <View style={styles.tabs}>
        {(['day', 'week', 'month'] as Mode[]).map(m => (
          <TouchableOpacity key={m} onPress={() => setMode(m)} style={[styles.tab, mode === m && styles.tabActive]}>
            <Text style={[styles.tabText, mode === m && styles.tabTextActive]}>
              {m === 'day' ? 'Jour' : m === 'week' ? 'Semaine' : 'Mois'}
            </Text>
          </TouchableOpacity>
        ))}
      </View>

      <View style={styles.nav}>
        <TouchableOpacity onPress={() => step(-1)} style={styles.navBtn}><Text style={styles.navText}>‹</Text></TouchableOpacity>
        <TouchableOpacity onPress={() => setAnchor(todayISO())}><Text style={styles.navLabel}>{label}</Text></TouchableOpacity>
        <TouchableOpacity onPress={() => step(1)} style={styles.navBtn}><Text style={styles.navText}>›</Text></TouchableOpacity>
      </View>

      <SectionList
        sections={sections}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={[{ padding: 16 }, centeredContent]}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        ListEmptyComponent={!loading ? <Text style={styles.empty}>Aucune visite sur cette période.</Text> : null}
        renderSectionHeader={({ section }) => <Text style={styles.sectionHeader}>{section.title}</Text>}
        renderItem={({ item }) => {
          // Passage déjà pointé (entrée enregistrée) : on permet d'ajouter/modifier les produits.
          const editable = !!item.check_in_at;
          const openProducts = () => navigation.navigate('Products', {
            appointmentId: item.id,
            clientName: item.client_name,
            initialProducts: item.products_used || [],
            editMode: true,
          });
          const Wrapper: any = editable ? TouchableOpacity : View;
          return (
            <Wrapper style={styles.card} onPress={editable ? openProducts : undefined}>
              <Text style={styles.time}>{hhmm(item.start_time)}{item.end_time ? ` - ${hhmm(item.end_time)}` : ''}</Text>
              <View style={{ flex: 1 }}>
                <Text style={styles.client}>{item.client_name}</Text>
                {!!item.site_name && <Text style={styles.site}>🏢 {item.site_name}</Text>}
                {!!item.client_address && <Text style={styles.addr}>{item.client_address}</Text>}
                {editable && (
                  <Text style={styles.editHint}>
                    {item.products_used?.length
                      ? `${item.products_used.length} produit(s) · modifier ›`
                      : 'Ajouter les produits ›'}
                  </Text>
                )}
              </View>
              <View style={[styles.badge, { backgroundColor: statusColor(item.status) }]}>
                <Text style={styles.badgeText}>{statusLabel[item.status] || item.status}</Text>
              </View>
            </Wrapper>
          );
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.lightGray },
  tabs: { flexDirection: 'row', backgroundColor: '#fff', padding: 8, gap: 8 },
  tab: { flex: 1, paddingVertical: 8, borderRadius: 8, alignItems: 'center', backgroundColor: COLORS.lightGray },
  tabActive: { backgroundColor: COLORS.primary },
  tabText: { color: COLORS.gray, fontWeight: '600' },
  tabTextActive: { color: '#fff' },
  nav: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 10, backgroundColor: '#fff', borderTopWidth: 1, borderTopColor: COLORS.border },
  navBtn: { paddingHorizontal: 16, paddingVertical: 4 },
  navText: { fontSize: 24, color: COLORS.primary },
  navLabel: { fontSize: 15, fontWeight: '600', color: COLORS.text, textTransform: 'capitalize' },
  empty: { textAlign: 'center', color: COLORS.gray, marginTop: 40 },
  sectionHeader: { fontSize: 14, fontWeight: '700', color: COLORS.text, marginTop: 12, marginBottom: 6, textTransform: 'capitalize' },
  card: { backgroundColor: '#fff', borderRadius: 10, padding: 12, marginBottom: 8, flexDirection: 'row', alignItems: 'center', gap: 10 },
  time: { fontSize: 13, fontWeight: '700', color: COLORS.primary, width: 96 },
  client: { fontSize: 15, color: COLORS.text },
  site: { fontSize: 13, color: COLORS.text, marginTop: 2 },
  addr: { fontSize: 13, color: COLORS.gray, marginTop: 2 },
  editHint: { fontSize: 12, color: COLORS.primary, marginTop: 2, fontWeight: '600' },
  badge: { paddingHorizontal: 8, paddingVertical: 3, borderRadius: 6 },
  badgeText: { color: '#fff', fontSize: 11, fontWeight: '600' },
});

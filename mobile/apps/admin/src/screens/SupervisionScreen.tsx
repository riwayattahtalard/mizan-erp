import React from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator, RefreshControl,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import {
  COLORS, apiErrorMessage, todayISO, addDays, frDate, hhmm, statusLabel, statusColor,
  centeredContent,
} from '@mizan/core';

import { getAgentDays, AgentDay } from '../api/supervision';
import { ADMIN } from '../theme';

export default function SupervisionScreen() {
  const [date, setDate] = React.useState(todayISO());
  const [days, setDays] = React.useState<AgentDay[]>([]);
  const [expanded, setExpanded] = React.useState<number | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [refreshing, setRefreshing] = React.useState(false);
  const [error, setError] = React.useState('');

  const load = React.useCallback(async () => {
    try {
      setDays(await getAgentDays(date));
      setError('');
    } catch (e: any) {
      setError(apiErrorMessage(e, 'Impossible de charger la supervision.'));
    } finally {
      setLoading(false);
    }
  }, [date]);

  React.useEffect(() => {
    setLoading(true);
    load();
  }, [load]);

  const onRefresh = React.useCallback(async () => {
    setRefreshing(true);
    await load();
    setRefreshing(false);
  }, [load]);

  const renderAgent = ({ item }: { item: AgentDay }) => {
    const isOpen = expanded === item.agent.id;
    const progress = item.total ? item.done / item.total : 0;

    return (
      <View style={styles.card}>
        <TouchableOpacity
          style={styles.cardHead}
          onPress={() => setExpanded(isOpen ? null : item.agent.id)}
        >
          <View style={styles.avatar}>
            <Text style={styles.avatarText}>
              {item.agent.name.slice(0, 2).toUpperCase()}
            </Text>
          </View>

          <View style={{ flex: 1 }}>
            <Text style={styles.agentName}>{item.agent.name}</Text>
            {item.onSite ? (
              <View style={styles.onSiteRow}>
                <View style={styles.dot} />
                <Text style={styles.onSiteText} numberOfLines={1}>
                  Sur site · {item.onSite.client_name || 'client'}
                </Text>
              </View>
            ) : (
              <Text style={styles.agentHint}>
                {item.total === 0
                  ? 'Aucun passage planifié'
                  : `${item.done}/${item.total} passage${item.total > 1 ? 's' : ''} terminé${item.done > 1 ? 's' : ''}`}
              </Text>
            )}
          </View>

          {item.total > 0 && (
            <View style={styles.progressWrap}>
              <View style={styles.progressTrack}>
                <View style={[styles.progressFill, { width: `${Math.round(progress * 100)}%` }]} />
              </View>
              <Text style={styles.progressText}>{Math.round(progress * 100)} %</Text>
            </View>
          )}

          <Ionicons
            name={isOpen ? 'chevron-up' : 'chevron-down'}
            size={18}
            color={COLORS.gray}
          />
        </TouchableOpacity>

        {isOpen && item.appointments.map((appointment) => (
          <View key={appointment.id} style={styles.stop}>
            <Text style={styles.stopTime}>{hhmm(appointment.start_time)}</Text>
            <View style={{ flex: 1 }}>
              <Text style={styles.stopClient} numberOfLines={1}>
                {appointment.client_name || '—'}
              </Text>
              {!!appointment.site_name && (
                <Text style={styles.stopSite} numberOfLines={1}>{appointment.site_name}</Text>
              )}
            </View>
            <Text style={[styles.stopStatus, { color: statusColor(appointment.status) }]}>
              {statusLabel[appointment.status] ?? appointment.status}
            </Text>
          </View>
        ))}

        {isOpen && item.appointments.length === 0 && (
          <Text style={styles.stopEmpty}>Rien de planifié ce jour-là.</Text>
        )}
      </View>
    );
  };

  return (
    <View style={styles.screen}>
      <View style={styles.dateBar}>
        <TouchableOpacity onPress={() => setDate(addDays(date, -1))} style={styles.dateBtn}>
          <Ionicons name="chevron-back" size={20} color={ADMIN.primary} />
        </TouchableOpacity>
        <TouchableOpacity onPress={() => setDate(todayISO())} style={{ flex: 1 }}>
          <Text style={styles.dateText}>{frDate(date)}</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={() => setDate(addDays(date, 1))} style={styles.dateBtn}>
          <Ionicons name="chevron-forward" size={20} color={ADMIN.primary} />
        </TouchableOpacity>
      </View>

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={ADMIN.primary} />
        </View>
      ) : (
        <FlatList
          data={days}
          keyExtractor={(d) => String(d.agent.id)}
          renderItem={renderAgent}
          contentContainerStyle={[styles.list, centeredContent]}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} />}
          ListEmptyComponent={
            <Text style={styles.empty}>{error || 'Aucun agent dans cette société.'}</Text>
          }
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: COLORS.lightGray },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  list: { padding: 16, paddingBottom: 32 },
  empty: { textAlign: 'center', color: COLORS.gray, marginTop: 32 },

  dateBar: {
    flexDirection: 'row', alignItems: 'center', backgroundColor: COLORS.white,
    paddingHorizontal: 8, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: COLORS.border,
  },
  dateBtn: { padding: 8 },
  dateText: { textAlign: 'center', fontSize: 15, fontWeight: '600', color: COLORS.text },

  card: {
    backgroundColor: COLORS.white, borderRadius: 14, marginBottom: 12,
    borderWidth: 1, borderColor: COLORS.border, overflow: 'hidden',
  },
  cardHead: { flexDirection: 'row', alignItems: 'center', gap: 12, padding: 14 },
  avatar: {
    width: 40, height: 40, borderRadius: 20, backgroundColor: ADMIN.primaryLight,
    alignItems: 'center', justifyContent: 'center',
  },
  avatarText: { color: '#fff', fontWeight: '700', fontSize: 14 },
  agentName: { fontSize: 15, fontWeight: '600', color: COLORS.text },
  agentHint: { fontSize: 12, color: COLORS.gray, marginTop: 2 },
  onSiteRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 3 },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: COLORS.green },
  onSiteText: { fontSize: 12, color: COLORS.green, fontWeight: '600' },

  progressWrap: { alignItems: 'flex-end', width: 64 },
  progressTrack: {
    width: 56, height: 6, borderRadius: 3, backgroundColor: COLORS.lightGray, overflow: 'hidden',
  },
  progressFill: { height: 6, backgroundColor: COLORS.green },
  progressText: { fontSize: 10, color: COLORS.gray, marginTop: 3 },

  stop: {
    flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 14,
    paddingVertical: 10, borderTopWidth: 1, borderTopColor: COLORS.border,
  },
  stopTime: { fontSize: 13, fontWeight: '600', color: COLORS.text, width: 46 },
  stopClient: { fontSize: 14, color: COLORS.text },
  stopSite: { fontSize: 11, color: COLORS.gray },
  stopStatus: { fontSize: 11, fontWeight: '600' },
  stopEmpty: {
    paddingHorizontal: 14, paddingBottom: 14, fontSize: 12, color: COLORS.gray,
  },
});

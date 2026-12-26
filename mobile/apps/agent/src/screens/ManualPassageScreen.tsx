import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  View, Text, StyleSheet, TouchableOpacity, ActivityIndicator, FlatList,
} from 'react-native';

import { Appointment, getAppointments, createPassageRequest, getPassageRequest, PassageRequest } from '@mizan/core';
import { COLORS } from '@mizan/core';
import { todayISO, hhmm, centeredContent } from '@mizan/core';

type Phase = 'select' | 'waiting' | 'approved' | 'rejected' | 'error';

const POLL_MS = 4000;

export default function ManualPassageScreen({ navigation }: any) {
  const [phase, setPhase] = useState<Phase>('select');
  const [loading, setLoading] = useState(true);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [request, setRequest] = useState<PassageRequest | null>(null);
  const [message, setMessage] = useState('');
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopPolling = () => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
  };

  // Charge les visites du jour non clôturées (un seul client par visite à pointer).
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const data = await getAppointments({ date: todayISO() });
        if (alive) setAppts(data.filter((a) => a.status !== 'done' && a.status !== 'cancelled'));
      } catch {
        if (alive) { setPhase('error'); setMessage('Impossible de charger votre planning.'); }
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => { alive = false; stopPolling(); };
  }, []);

  const onApproved = useCallback((req: PassageRequest) => {
    stopPolling();
    if (req.kind === 'check_out') {
      // Sortie validée -> on enchaîne sur les produits utilisés puis la clôture.
      navigation.replace('Products', { appointmentId: req.appointment, clientName: req.client_name });
    } else {
      setRequest(req);
      setPhase('approved');
    }
  }, [navigation]);

  const startWaiting = async (clientId: number) => {
    setPhase('waiting');
    try {
      const req = await createPassageRequest(clientId);
      setRequest(req);
      if (req.status === 'approved') { onApproved(req); return; }
      pollRef.current = setInterval(async () => {
        try {
          const fresh = await getPassageRequest(req.id);
          if (fresh.status === 'approved') onApproved(fresh);
          else if (fresh.status === 'rejected') { stopPolling(); setRequest(fresh); setPhase('rejected'); }
        } catch { /* on retente au prochain tick */ }
      }, POLL_MS);
    } catch (e: any) {
      stopPolling();
      setPhase('error');
      setMessage(e?.response?.data?.error || 'Erreur lors de l’envoi de la demande.');
    }
  };

  if (loading) {
    return <View style={styles.center}><ActivityIndicator size="large" color={COLORS.primary} /></View>;
  }

  if (phase === 'waiting') {
    return (
      <View style={styles.center}>
        <ActivityIndicator size="large" color={COLORS.primary} />
        <Text style={styles.title}>En attente de validation…</Text>
        <Text style={styles.info}>
          Votre demande de {request?.kind === 'check_out' ? 'sortie' : 'entrée'} chez «{' '}
          {request?.client_name} » a été envoyée au responsable. Restez sur cette page,
          la validation se fera automatiquement.
        </Text>
        <TouchableOpacity style={styles.secondaryBtn} onPress={() => { stopPolling(); navigation.goBack(); }}>
          <Text style={styles.secondaryText}>Annuler</Text>
        </TouchableOpacity>
      </View>
    );
  }

  if (phase === 'approved') {
    return (
      <View style={styles.center}>
        <Text style={[styles.title, { color: COLORS.green }]}>✓ Entrée validée</Text>
        <Text style={styles.info}>Le responsable a accepté votre passage chez « {request?.client_name} ».</Text>
        <TouchableOpacity style={styles.button} onPress={() => navigation.goBack()}>
          <Text style={styles.buttonText}>Continuer</Text>
        </TouchableOpacity>
      </View>
    );
  }

  if (phase === 'rejected' || phase === 'error') {
    return (
      <View style={styles.center}>
        <Text style={[styles.title, { color: COLORS.red }]}>
          {phase === 'rejected' ? '✕ Demande refusée' : '✕ Erreur'}
        </Text>
        <Text style={styles.info}>
          {phase === 'rejected'
            ? `Le responsable a refusé la demande chez « ${request?.client_name} ».`
            : message}
        </Text>
        <TouchableOpacity style={styles.button} onPress={() => navigation.goBack()}>
          <Text style={styles.buttonText}>Retour</Text>
        </TouchableOpacity>
      </View>
    );
  }

  // phase === 'select'
  return (
    <View style={styles.container}>
      <Text style={styles.header}>
        Responsable absent ? Choisissez le client pour demander une validation manuelle du pointage.
      </Text>
      <FlatList
        data={appts}
        keyExtractor={(a) => String(a.id)}
        contentContainerStyle={[{ padding: 16 }, centeredContent]}
        ListEmptyComponent={<Text style={styles.info}>Aucune visite à pointer aujourd’hui.</Text>}
        renderItem={({ item }) => {
          const next = item.check_in_at ? 'Sortie' : 'Entrée';
          return (
            <TouchableOpacity style={styles.card} onPress={() => startWaiting(item.client)}>
              <Text style={styles.cardClient}>{item.client_name}</Text>
              <Text style={styles.cardMeta}>
                {hhmm(item.start_time)} · demande de {next.toLowerCase()}
              </Text>
            </TouchableOpacity>
          );
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.white },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24, backgroundColor: COLORS.white },
  header: { padding: 16, fontSize: 15, color: COLORS.text, backgroundColor: COLORS.lightGray },
  title: { fontSize: 22, fontWeight: '700', textAlign: 'center', marginTop: 16, color: COLORS.text },
  info: { color: COLORS.gray, textAlign: 'center', marginVertical: 12, fontSize: 15, lineHeight: 21 },
  card: {
    backgroundColor: COLORS.white, borderWidth: 1, borderColor: COLORS.border, borderRadius: 12,
    padding: 16, marginBottom: 12,
  },
  cardClient: { fontSize: 17, fontWeight: '600', color: COLORS.text },
  cardMeta: { fontSize: 14, color: COLORS.gray, marginTop: 4 },
  button: { backgroundColor: COLORS.primary, borderRadius: 10, padding: 16, alignItems: 'center', marginTop: 24, alignSelf: 'stretch' },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  secondaryBtn: { padding: 14, alignItems: 'center', marginTop: 16 },
  secondaryText: { color: COLORS.gray, fontSize: 15, fontWeight: '600' },
});

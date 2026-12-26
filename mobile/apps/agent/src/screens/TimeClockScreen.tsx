import React, { useCallback, useState } from 'react';
import {
  ActivityIndicator, Alert, RefreshControl, ScrollView, StyleSheet, Text,
  TouchableOpacity, View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import {
  COLORS, apiErrorMessage, getMyAttendance, getPunchState, punch, toLocalISO,
  useAutoRefresh,
} from '@mizan/core';
import type { AttendanceHistory, PunchState } from '@mizan/core';
import { getCurrentCoords } from '../location';

/**
 * Pointage RH : entrée et sortie de la journée de travail.
 *
 * À ne pas confondre avec le scan d'un passage, qui marque une intervention
 * chez un client. Ici on mesure le TEMPS DE TRAVAIL : un agent qui n'a que
 * deux courtes interventions dans sa journée a quand même travaillé sa
 * journée, et c'est ce pointage qui le prouve.
 *
 * Le sens (entrée ou sortie) est décidé par le serveur d'après le dernier
 * pointage du jour : le bouton affiche seulement ce qui va se passer.
 */

const heure = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) : '—';

const jourCourt = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString('fr-FR', {
    weekday: 'short', day: 'numeric', month: 'short' });

const ETATS: Record<string, { label: string; couleur: string }> = {
  present: { label: 'Travaillé', couleur: '#16a34a' },
  absent: { label: 'Absent', couleur: '#dc2626' },
  leave: { label: 'Congé', couleur: '#2563eb' },
  sick: { label: 'Maladie', couleur: '#7c3aed' },
  holiday: { label: 'Férié', couleur: '#0891b2' },
  rest: { label: 'Repos', couleur: '#94a3b8' },
};

/** Lundi de la semaine en cours, au format ISO. */
const lundiCourant = () => {
  const d = new Date();
  // getDay() met dimanche à 0 : la semaine française commence le lundi.
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return toLocalISO(d);
};

export default function TimeClockScreen() {
  const [state, setState] = useState<PunchState | null>(null);
  const [histo, setHisto] = useState<AttendanceHistory | null>(null);
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      // L'historique accompagne l'état du jour : un salarié qui ouvre son
      // pointage veut aussi vérifier ses heures avant de les découvrir sur son
      // bulletin. Les deux appels partent ensemble pour n'attendre qu'une fois.
      const [etat, journees] = await Promise.all([getPunchState(), getMyAttendance()]);
      setState(etat);
      setHisto(journees);
    } catch (e) {
      if (!silent) Alert.alert('Erreur', apiErrorMessage(e, 'Impossible de lire votre pointage.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useAutoRefresh(load);

  const pointer = async () => {
    setSending(true);
    try {
      // La position est un plus, jamais un blocage : GPS coupé ou refusé, on
      // pointe quand même. Empêcher un salarié de pointer parce que le signal
      // est mauvais serait pire que de perdre la localisation.
      const coords = await getCurrentCoords();
      const res = await punch(
        coords ? { latitude: coords.latitude, longitude: coords.longitude } : undefined,
      );
      setState((s) => (s ? { ...s, punches: [...s.punches, res.punch], day: res.day,
        next_direction: res.punch.direction === 'in' ? 'out' : 'in' } : s));
      // Un départ vient de clore la journée : le total des heures a changé.
      // Silencieux — l'échec du rafraîchissement ne doit pas laisser croire que
      // le pointage, lui, n'est pas passé.
      getMyAttendance().then(setHisto).catch(() => undefined);
      if (!coords) {
        Alert.alert('Pointage enregistré',
          "La position n'a pas pu être relevée. Le pointage est bien pris en compte.");
      }
    } catch (e) {
      Alert.alert('Pointage impossible', apiErrorMessage(e, 'Réessayez dans un instant.'));
    } finally {
      setSending(false);
    }
  };

  const entree = state?.next_direction === 'in';
  const jour = state?.day;

  // Le total de la semaine se déduit des journées déjà chargées : demander au
  // serveur une seconde fenêtre pour le même chiffre serait un appel de trop.
  const debutSemaine = lundiCourant();
  const heuresSemaine = (histo?.days || [])
    .filter((d) => d.date >= debutSemaine)
    .reduce((total, d) => total + Number(d.worked_hours || 0), 0);

  return (
    <ScrollView
      style={styles.container}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={() => load()} />}
    >
      <View style={styles.card}>
        <Text style={styles.date}>
          {new Date().toLocaleDateString('fr-FR', {
            weekday: 'long', day: 'numeric', month: 'long' })}
        </Text>

        <TouchableOpacity
          style={[styles.bouton, entree ? styles.boutonEntree : styles.boutonSortie,
                  sending && styles.boutonDesactive]}
          onPress={pointer}
          disabled={sending}
        >
          {sending ? (
            <ActivityIndicator color="#fff" />
          ) : (
            <>
              <Ionicons name={entree ? 'log-in-outline' : 'log-out-outline'}
                        size={34} color="#fff" />
              <Text style={styles.boutonTexte}>
                {entree ? 'Pointer mon arrivée' : 'Pointer mon départ'}
              </Text>
            </>
          )}
        </TouchableOpacity>

        {jour && (
          <View style={styles.resume}>
            <View style={styles.resumeItem}>
              <Text style={styles.resumeLabel}>Arrivée</Text>
              <Text style={styles.resumeValeur}>{heure(jour.first_in)}</Text>
            </View>
            <View style={styles.resumeItem}>
              <Text style={styles.resumeLabel}>Départ</Text>
              <Text style={styles.resumeValeur}>{heure(jour.last_out)}</Text>
            </View>
            <View style={styles.resumeItem}>
              <Text style={styles.resumeLabel}>Travaillé</Text>
              <Text style={styles.resumeValeur}>{Number(jour.worked_hours)} h</Text>
            </View>
          </View>
        )}

        {!!jour?.late_minutes && (
          <Text style={styles.retard}>Retard enregistré : {jour.late_minutes} min</Text>
        )}
      </View>

      {!!state?.punches.length && (
        <View style={styles.card}>
          <Text style={styles.titre}>Pointages du jour</Text>
          {state.punches.map((p) => (
            <View key={p.id} style={styles.ligne}>
              <Ionicons
                name={p.direction === 'in' ? 'arrow-down-circle' : 'arrow-up-circle'}
                size={20}
                color={p.direction === 'in' ? COLORS.green : '#64748b'}
              />
              <Text style={styles.ligneTexte}>
                {p.direction === 'in' ? 'Arrivée' : 'Départ'} à {heure(p.punched_at)}
              </Text>
              <Ionicons
                name={p.has_location ? 'location' : 'location-outline'}
                size={16}
                color={p.has_location ? '#64748b' : '#cbd5e1'}
              />
            </View>
          ))}
        </View>
      )}

      {!!histo && (
        <View style={styles.card}>
          <Text style={styles.titre}>Mes heures</Text>

          <View style={styles.resume}>
            <View style={styles.resumeItem}>
              <Text style={styles.resumeLabel}>Cette semaine</Text>
              <Text style={styles.resumeValeur}>{heuresSemaine.toFixed(1)} h</Text>
            </View>
            <View style={styles.resumeItem}>
              <Text style={styles.resumeLabel}>30 jours</Text>
              <Text style={styles.resumeValeur}>{histo.total_worked_hours.toFixed(1)} h</Text>
            </View>
            <View style={styles.resumeItem}>
              <Text style={styles.resumeLabel}>Jours pointés</Text>
              <Text style={styles.resumeValeur}>{histo.worked_days}</Text>
            </View>
          </View>

          {histo.total_overtime_hours > 0 && (
            <Text style={styles.supplementaires}>
              Heures supplémentaires : {histo.total_overtime_hours.toFixed(1)} h
            </Text>
          )}

          {histo.days.length === 0 ? (
            <Text style={styles.aucun}>Aucune journée enregistrée sur la période.</Text>
          ) : histo.days.slice(0, 14).map((d) => (
            <View key={d.id} style={styles.ligne}>
              <Text style={styles.dateLigne}>{jourCourt(d.date)}</Text>
              <Text style={styles.heuresLigne}>
                {heure(d.first_in)} – {heure(d.last_out)}
              </Text>
              <Text style={styles.dureeLigne}>{Number(d.worked_hours).toFixed(1)} h</Text>
              <Text style={[styles.etatLigne,
                            { color: ETATS[d.status]?.couleur || '#64748b' }]}>
                {ETATS[d.status]?.label || d.status}
              </Text>
            </View>
          ))}

          <Text style={styles.aide}>
            Une erreur dans vos heures ? Signalez-la à votre responsable : seul
            lui peut corriger un pointage.
          </Text>
        </View>
      )}

      <Text style={styles.note}>
        Ce pointage mesure votre temps de travail. Il est distinct du scan d'un
        passage, qui enregistre une intervention chez un client.
      </Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#f1f5f9' },
  card: { backgroundColor: '#fff', margin: 12, marginBottom: 0, borderRadius: 12, padding: 16 },
  date: { fontSize: 15, color: '#64748b', textTransform: 'capitalize', marginBottom: 14 },
  bouton: { borderRadius: 12, paddingVertical: 22, alignItems: 'center', gap: 8 },
  boutonEntree: { backgroundColor: '#16a34a' },
  boutonSortie: { backgroundColor: '#475569' },
  boutonDesactive: { opacity: 0.6 },
  boutonTexte: { color: '#fff', fontSize: 17, fontWeight: '600' },
  resume: { flexDirection: 'row', marginTop: 18, borderTopWidth: 1, borderTopColor: '#e2e8f0',
            paddingTop: 14 },
  resumeItem: { flex: 1, alignItems: 'center' },
  resumeLabel: { fontSize: 11, color: '#94a3b8', textTransform: 'uppercase' },
  resumeValeur: { fontSize: 17, fontWeight: '600', color: '#0f172a', marginTop: 2 },
  retard: { marginTop: 10, fontSize: 13, color: '#d97706' },
  titre: { fontSize: 15, fontWeight: '600', color: '#0f172a', marginBottom: 10 },
  ligne: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 8,
           borderBottomWidth: 1, borderBottomColor: '#f1f5f9' },
  ligneTexte: { flex: 1, fontSize: 14, color: '#334155' },
  supplementaires: { fontSize: 13, color: '#0f766e', marginTop: 10 },
  aucun: { fontSize: 13, color: '#94a3b8', marginTop: 10 },
  dateLigne: { width: 86, fontSize: 13, color: '#334155', textTransform: 'capitalize' },
  heuresLigne: { flex: 1, fontSize: 13, color: '#64748b' },
  dureeLigne: { width: 48, fontSize: 13, fontWeight: '600', color: '#0f172a',
                textAlign: 'right' },
  etatLigne: { width: 72, fontSize: 11, fontWeight: '600', textAlign: 'right' },
  aide: { fontSize: 12, color: '#94a3b8', marginTop: 12, lineHeight: 17 },
  note: { margin: 16, fontSize: 12, color: '#94a3b8', lineHeight: 17 },
});

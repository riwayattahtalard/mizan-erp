import React from 'react';
import {
  ActivityIndicator, Alert, FlatList, RefreshControl, StyleSheet, Text,
  TouchableOpacity, View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import {
  COLORS, apiErrorMessage, addDays, centeredContent, frDate, todayISO, useAutoRefresh,
} from '@mizan/core';

import {
  decideLeave, getPendingLeaves, getTeamAttendance, PendingLeave, TeamAttendance,
} from '../api/hr';
import { ADMIN } from '../theme';

/**
 * RH de terrain, côté Direction : trancher les congés et voir qui travaille.
 *
 * Ces deux gestes vivaient jusqu'ici uniquement dans le back-office web : un
 * agent envoyait sa demande depuis son téléphone, et son responsable devait
 * ouvrir un ordinateur pour y répondre. C'est le trajet que cet écran ferme.
 *
 * La présence affichée est celle du POINTAGE (heures de travail), pas celle
 * des passages clients — un agent peut être au travail toute la journée sans
 * aucune intervention. L'onglet Équipes montre l'autre moitié : les passages.
 */

const ETATS: Record<string, { label: string; couleur: string; icone: any }> = {
  present: { label: 'Au travail', couleur: '#16a34a', icone: 'checkmark-circle' },
  not_punched: { label: 'Pas de pointage', couleur: '#94a3b8', icone: 'ellipse-outline' },
  absent: { label: 'Absent', couleur: '#dc2626', icone: 'close-circle' },
  leave: { label: 'Congé', couleur: '#2563eb', icone: 'airplane' },
  holiday: { label: 'Férié', couleur: '#0891b2', icone: 'flag' },
  rest: { label: 'Repos', couleur: '#94a3b8', icone: 'moon' },
};

const heure = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) : '—';

export default function HrScreen() {
  const [vue, setVue] = React.useState<'leaves' | 'presence'>('leaves');
  const [date, setDate] = React.useState(todayISO());
  const [demandes, setDemandes] = React.useState<PendingLeave[]>([]);
  const [presence, setPresence] = React.useState<TeamAttendance | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [refraichit, setRefraichit] = React.useState(false);
  const [enCours, setEnCours] = React.useState<number | null>(null);
  const [erreur, setErreur] = React.useState('');

  const load = React.useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const [l, p] = await Promise.all([getPendingLeaves(), getTeamAttendance(date)]);
      setDemandes(l);
      setPresence(p);
      setErreur('');
    } catch (e) {
      // Un responsable sans la section RH, ou une société sans l'option, doit
      // lire pourquoi l'écran est vide plutôt que de croire à une panne.
      setErreur(apiErrorMessage(e, 'Impossible de charger les données RH.'));
    } finally {
      setLoading(false);
    }
  }, [date]);

  useAutoRefresh(load);

  // Le tirer-pour-actualiser garde la liste à l'écran : passer par `load()`
  // rendrait la main au spinner plein écran et ferait clignoter la page à
  // chaque geste.
  const rafraichir = React.useCallback(async () => {
    setRefraichit(true);
    await load(true);
    setRefraichit(false);
  }, [load]);

  const decider = (demande: PendingLeave, decision: 'approve' | 'reject') => {
    const verbe = decision === 'approve' ? 'Approuver' : 'Refuser';
    Alert.alert(
      `${verbe} la demande`,
      `${demande.employee_name}\n${demande.leave_type_name} : `
      + `${Number(demande.days_count)} j du ${frDate(demande.start_date)} `
      + `au ${frDate(demande.end_date)}.`,
      [
        { text: 'Annuler', style: 'cancel' },
        {
          text: verbe,
          style: decision === 'reject' ? 'destructive' : 'default',
          onPress: async () => {
            setEnCours(demande.id);
            try {
              await decideLeave(demande.id, decision);
              await load(true);
            } catch (e) {
              Alert.alert('Décision impossible',
                apiErrorMessage(e, "La décision n'a pas pu être enregistrée."));
            } finally {
              setEnCours(null);
            }
          },
        },
      ],
    );
  };

  const onglets = (
    <View style={styles.onglets}>
      {([['leaves', `À valider${demandes.length ? ` (${demandes.length})` : ''}`],
         ['presence', 'Présence']] as const).map(([cle, libelle]) => (
        <TouchableOpacity
          key={cle}
          style={[styles.onglet, vue === cle && styles.ongletActif]}
          onPress={() => setVue(cle)}
        >
          <Text style={[styles.ongletTexte, vue === cle && styles.ongletTexteActif]}>
            {libelle}
          </Text>
        </TouchableOpacity>
      ))}
    </View>
  );

  if (loading && !presence) {
    return (
      <View style={styles.centre}>
        <ActivityIndicator size="large" color={ADMIN.primary} />
      </View>
    );
  }

  // Une erreur survenue alors qu'on a déjà des données ne doit pas effacer
  // l'écran : le bandeau suffit, la liste précédente reste consultable.
  if (erreur && !presence) {
    return (
      <View style={styles.centre}>
        <Ionicons name="lock-closed-outline" size={40} color="#cbd5e1" />
        <Text style={styles.erreur}>{erreur}</Text>
        <TouchableOpacity style={styles.reessayer} onPress={() => load()}>
          <Text style={styles.reessayerTexte}>Réessayer</Text>
        </TouchableOpacity>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      {onglets}
      {!!erreur && <Text style={styles.bandeauErreur}>{erreur}</Text>}

      {vue === 'leaves' ? (
        <FlatList
          data={demandes}
          keyExtractor={(d) => String(d.id)}
          contentContainerStyle={[styles.liste, centeredContent]}
          refreshControl={<RefreshControl refreshing={refraichit} onRefresh={rafraichir} />}
          ListEmptyComponent={(
            <View style={styles.vide}>
              <Ionicons name="checkmark-done-outline" size={40} color="#cbd5e1" />
              <Text style={styles.videTexte}>Aucune demande en attente.</Text>
            </View>
          )}
          renderItem={({ item }) => (
            <View style={styles.carte}>
              <View style={styles.carteEnTete}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.nom}>{item.employee_name}</Text>
                  <Text style={styles.typeConge}>{item.leave_type_name}</Text>
                </View>
                <Text style={styles.jours}>{Number(item.days_count)} j</Text>
              </View>

              <Text style={styles.periode}>
                du {frDate(item.start_date)} au {frDate(item.end_date)}
                {item.half_day_start && ' · départ ½ journée'}
                {item.half_day_end && ' · retour ½ journée'}
              </Text>

              {!!item.reason && <Text style={styles.motif}>« {item.reason} »</Text>}

              {/* Le justificatif conditionne l'approbation côté serveur pour
                  certains types : le signaler évite un refus incompréhensible.
                  L'exigence vient du type lui-même, jamais d'une liste de codes
                  en dur — un client crée ses propres types de congé. */}
              {item.leave_type_requires_certificate && !item.certificate && (
                <Text style={styles.alerte}>
                  Aucun justificatif joint : l'approbation sera refusée tant
                  qu'il manque.
                </Text>
              )}

              {enCours === item.id ? (
                <ActivityIndicator style={{ marginTop: 14 }} color={ADMIN.primary} />
              ) : (
                <View style={styles.actions}>
                  <TouchableOpacity
                    style={[styles.action, styles.refuser]}
                    onPress={() => decider(item, 'reject')}
                  >
                    <Ionicons name="close" size={16} color="#dc2626" />
                    <Text style={styles.refuserTexte}>Refuser</Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={[styles.action, styles.approuver]}
                    onPress={() => decider(item, 'approve')}
                  >
                    <Ionicons name="checkmark" size={16} color="#fff" />
                    <Text style={styles.approuverTexte}>Approuver</Text>
                  </TouchableOpacity>
                </View>
              )}
            </View>
          )}
        />
      ) : (
        <FlatList
          data={presence?.employees || []}
          keyExtractor={(e) => String(e.employee_id)}
          contentContainerStyle={[styles.liste, centeredContent]}
          refreshControl={<RefreshControl refreshing={refraichit} onRefresh={rafraichir} />}
          ListHeaderComponent={(
            <>
              <View style={styles.navDate}>
                <TouchableOpacity onPress={() => setDate(addDays(date, -1))} hitSlop={12}>
                  <Ionicons name="chevron-back" size={22} color={ADMIN.primary} />
                </TouchableOpacity>
                <Text style={styles.dateTexte}>{frDate(date)}</Text>
                <TouchableOpacity
                  onPress={() => setDate(addDays(date, 1))}
                  hitSlop={12}
                  // Personne n'a encore pointé demain : la navigation s'arrête
                  // à aujourd'hui plutôt que d'afficher une équipe fantôme.
                  disabled={date >= todayISO()}
                >
                  <Ionicons name="chevron-forward" size={22}
                            color={date >= todayISO() ? '#cbd5e1' : ADMIN.primary} />
                </TouchableOpacity>
              </View>

              {!!presence && (
                <View style={styles.compteurs}>
                  {([['present', 'Au travail'], ['leave', 'Congé'],
                     ['absent', 'Absents'], ['not_punched', 'Sans pointage']] as const)
                    .map(([cle, libelle]) => (
                      <View key={cle} style={styles.compteur}>
                        <Text style={[styles.compteurValeur,
                                      { color: ETATS[cle]?.couleur }]}>
                          {presence.counts[cle]}
                        </Text>
                        <Text style={styles.compteurLabel}>{libelle}</Text>
                      </View>
                    ))}
                </View>
              )}
            </>
          )}
          ListEmptyComponent={(
            <View style={styles.vide}>
              <Ionicons name="people-outline" size={40} color="#cbd5e1" />
              <Text style={styles.videTexte}>Aucun salarié actif.</Text>
            </View>
          )}
          renderItem={({ item }) => {
            const etat = ETATS[item.state] || ETATS.not_punched;
            return (
              <View style={styles.lignePresence}>
                <Ionicons name={etat.icone} size={20} color={etat.couleur} />
                <View style={{ flex: 1 }}>
                  <Text style={styles.nomPresence}>{item.full_name}</Text>
                  {!!item.job_title && (
                    <Text style={styles.poste}>{item.job_title}</Text>
                  )}
                  {item.state === 'present' && (
                    <Text style={styles.horaires}>
                      {heure(item.first_in)} – {heure(item.last_out)}
                      {item.late_minutes > 0 && ` · ${item.late_minutes} min de retard`}
                    </Text>
                  )}
                </View>
                <View style={{ alignItems: 'flex-end' }}>
                  <Text style={[styles.etatTexte, { color: etat.couleur }]}>
                    {etat.label}
                  </Text>
                  {item.state === 'present' && (
                    <Text style={styles.heuresTexte}>
                      {Number(item.worked_hours).toFixed(1)} h
                    </Text>
                  )}
                </View>
              </View>
            );
          }}
          ListFooterComponent={(
            <Text style={styles.note}>
              Présence mesurée par le pointage des heures, pas par les passages
              clients : un agent sans intervention peut être au travail.
            </Text>
          )}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.lightGray },
  centre: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 30, gap: 14 },
  erreur: { textAlign: 'center', color: COLORS.gray, fontSize: 14, lineHeight: 20 },
  reessayer: { borderWidth: 1, borderColor: ADMIN.primary, borderRadius: 8,
               paddingHorizontal: 18, paddingVertical: 10 },
  reessayerTexte: { color: ADMIN.primary, fontWeight: '600' },
  onglets: { flexDirection: 'row', backgroundColor: '#fff', paddingHorizontal: 12,
             paddingVertical: 8, gap: 8 },
  onglet: { flex: 1, alignItems: 'center', paddingVertical: 9, borderRadius: 8,
            backgroundColor: COLORS.lightGray },
  ongletActif: { backgroundColor: ADMIN.primary },
  ongletTexte: { fontSize: 13, fontWeight: '600', color: COLORS.gray },
  ongletTexteActif: { color: '#fff' },
  bandeauErreur: { backgroundColor: '#fef2f2', color: '#b91c1c', fontSize: 12,
                   paddingHorizontal: 14, paddingVertical: 8 },
  liste: { padding: 14, gap: 12 },
  vide: { alignItems: 'center', paddingVertical: 60, gap: 12 },
  videTexte: { color: COLORS.gray, fontSize: 14 },
  carte: { backgroundColor: '#fff', borderRadius: 12, padding: 14 },
  carteEnTete: { flexDirection: 'row', alignItems: 'flex-start', gap: 10 },
  nom: { fontSize: 16, fontWeight: '600', color: COLORS.text },
  typeConge: { fontSize: 13, color: ADMIN.accent, marginTop: 2, fontWeight: '600' },
  jours: { fontSize: 18, fontWeight: '700', color: COLORS.text },
  periode: { fontSize: 13, color: COLORS.gray, marginTop: 8 },
  motif: { fontSize: 13, color: '#475569', fontStyle: 'italic', marginTop: 6 },
  alerte: { fontSize: 12, color: '#b45309', marginTop: 8 },
  actions: { flexDirection: 'row', gap: 10, marginTop: 14 },
  action: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
            gap: 6, paddingVertical: 11, borderRadius: 9 },
  refuser: { borderWidth: 1, borderColor: '#fecaca', backgroundColor: '#fef2f2' },
  refuserTexte: { color: '#dc2626', fontWeight: '600', fontSize: 14 },
  approuver: { backgroundColor: '#16a34a' },
  approuverTexte: { color: '#fff', fontWeight: '600', fontSize: 14 },
  navDate: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
             backgroundColor: '#fff', borderRadius: 12, paddingHorizontal: 16,
             paddingVertical: 12 },
  dateTexte: { fontSize: 15, fontWeight: '600', color: COLORS.text },
  compteurs: { flexDirection: 'row', backgroundColor: '#fff', borderRadius: 12,
               paddingVertical: 14, marginTop: 12 },
  compteur: { flex: 1, alignItems: 'center' },
  compteurValeur: { fontSize: 20, fontWeight: '700' },
  compteurLabel: { fontSize: 11, color: COLORS.gray, marginTop: 2 },
  lignePresence: { flexDirection: 'row', alignItems: 'center', gap: 12,
                   backgroundColor: '#fff', borderRadius: 12, padding: 14 },
  nomPresence: { fontSize: 15, fontWeight: '600', color: COLORS.text },
  poste: { fontSize: 12, color: COLORS.gray, marginTop: 1 },
  horaires: { fontSize: 12, color: COLORS.gray, marginTop: 3 },
  etatTexte: { fontSize: 12, fontWeight: '600' },
  heuresTexte: { fontSize: 15, fontWeight: '700', color: COLORS.text, marginTop: 2 },
  note: { fontSize: 12, color: COLORS.gray, lineHeight: 17, paddingHorizontal: 4,
          paddingTop: 6 },
});

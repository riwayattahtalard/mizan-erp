import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator, Alert, Modal, RefreshControl, ScrollView, StyleSheet,
  Switch, Text, TextInput, TouchableOpacity, View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';

import {
  apiErrorMessage, cancelMyLeave, getLeaveTypes, getMyLeaves, getMyProfile,
  previewLeave, requestLeave, todayISO, useAutoRefresh,
} from '@mizan/core';
import type { LeavePreview, LeaveRequest, LocalFile, MyProfile } from '@mizan/core';
import DateField, { dateLisible } from '../components/DateField';

/**
 * Espace personnel du salarié : soldes de congé, demandes, bulletins.
 *
 * Toutes les données viennent de `/hr/me/…` — le serveur les résout depuis le
 * compte connecté. L'application ne demande jamais les données d'un autre.
 *
 * À ne pas confondre avec l'onglet Passage : ici on gère la relation de
 * travail (congés, paie), pas les interventions chez les clients.
 */

const STATUTS: Record<string, { label: string; couleur: string }> = {
  pending: { label: 'En attente', couleur: '#d97706' },
  approved: { label: 'Approuvée', couleur: '#16a34a' },
  rejected: { label: 'Refusée', couleur: '#dc2626' },
  cancelled: { label: 'Annulée', couleur: '#94a3b8' },
};

const jour = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString('fr-FR');

/**
 * Une demande est retirable tant qu'elle n'a pas produit ses effets : en
 * attente toujours, approuvée seulement si le congé n'a pas commencé. Le
 * serveur applique la même règle — l'afficher ici évite de proposer un bouton
 * qui serait refusé.
 */
const estAnnulable = (c: LeaveRequest) =>
  c.status === 'pending' || (c.status === 'approved' && c.start_date > todayISO());

export default function MyHrScreen() {
  const [profil, setProfil] = useState<MyProfile | null>(null);
  const [conges, setConges] = useState<LeaveRequest[]>([]);
  const [loading, setLoading] = useState(false);
  const [formOuvert, setFormOuvert] = useState(false);
  const [annulation, setAnnulation] = useState<number | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const [p, c] = await Promise.all([getMyProfile(), getMyLeaves()]);
      setProfil(p);
      setConges(c);
    } catch (e) {
      // Un compte sans fiche employé n'est pas une erreur à hurler : l'écran
      // affiche simplement son état vide.
      if (!silent) setProfil(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useAutoRefresh(load);

  const annuler = (demande: LeaveRequest) => {
    Alert.alert(
      'Retirer la demande',
      `${demande.leave_type_name} du ${jour(demande.start_date)} au `
      + `${jour(demande.end_date)} : confirmer le retrait ?`,
      [
        { text: 'Non', style: 'cancel' },
        {
          text: 'Retirer',
          style: 'destructive',
          onPress: async () => {
            setAnnulation(demande.id);
            try {
              await cancelMyLeave(demande.id);
              await load(true);
            } catch (e) {
              Alert.alert('Retrait impossible',
                apiErrorMessage(e, "La demande n'a pas pu être retirée."));
            } finally {
              setAnnulation(null);
            }
          },
        },
      ],
    );
  };

  if (loading && !profil) {
    return <View style={styles.centre}><ActivityIndicator size="large" /></View>;
  }

  if (!profil) {
    return (
      <View style={styles.centre}>
        <Ionicons name="person-outline" size={44} color="#cbd5e1" />
        <Text style={styles.vide}>
          Aucune fiche employé n'est rattachée à votre compte.{'\n'}
          Contactez votre responsable.
        </Text>
      </View>
    );
  }

  return (
    <>
      <ScrollView
        style={styles.container}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={() => load()} />}
      >
        <View style={styles.card}>
          <Text style={styles.nom}>{profil.employee.full_name}</Text>
          <Text style={styles.sousTitre}>
            {profil.employee.job_title || 'Salarié'} · matricule {profil.employee.matricule}
          </Text>
        </View>

        <View style={styles.card}>
          <View style={styles.enTete}>
            <Text style={styles.titre}>Mes soldes de congé</Text>
            <TouchableOpacity style={styles.boutonDemande} onPress={() => setFormOuvert(true)}>
              <Ionicons name="add" size={16} color="#fff" />
              <Text style={styles.boutonDemandeTexte}>Demander</Text>
            </TouchableOpacity>
          </View>

          {profil.balances.length === 0 ? (
            <Text style={styles.muet}>Aucun droit ouvert cette année.</Text>
          ) : profil.balances.map((b) => (
            <View key={b.id} style={styles.ligne}>
              <Text style={styles.ligneTexte}>{b.leave_type_name}</Text>
              <Text style={styles.solde}>{Number(b.remaining_days)} j</Text>
              <Text style={styles.detail}>
                ({Number(b.acquired_days)} acquis − {Number(b.taken_days)} pris)
              </Text>
            </View>
          ))}
        </View>

        <View style={styles.card}>
          <Text style={styles.titre}>Mes demandes</Text>
          {conges.length === 0 ? (
            <Text style={styles.muet}>Aucune demande.</Text>
          ) : conges.slice(0, 10).map((c) => (
            <View key={c.id} style={styles.ligne}>
              <View style={{ flex: 1 }}>
                <Text style={styles.ligneTexte}>{c.leave_type_name}</Text>
                <Text style={styles.detail}>
                  du {jour(c.start_date)} au {jour(c.end_date)} · {Number(c.days_count)} j
                </Text>
                {!!c.decision_note && (
                  <Text style={styles.motifDecision}>« {c.decision_note} »</Text>
                )}
              </View>
              <View style={{ alignItems: 'flex-end', gap: 4 }}>
                <Text style={[styles.badge, { color: STATUTS[c.status]?.couleur || '#64748b' }]}>
                  {STATUTS[c.status]?.label || c.status}
                </Text>
                {estAnnulable(c) && (
                  annulation === c.id
                    ? <ActivityIndicator size="small" />
                    : (
                      <TouchableOpacity onPress={() => annuler(c)} hitSlop={8}>
                        <Text style={styles.retirer}>Retirer</Text>
                      </TouchableOpacity>
                    )
                )}
              </View>
            </View>
          ))}
        </View>

        <View style={styles.card}>
          <Text style={styles.titre}>Mes derniers bulletins</Text>
          {profil.recent_payslips.length === 0 ? (
            <Text style={styles.muet}>Aucun bulletin disponible.</Text>
          ) : profil.recent_payslips.map((b) => (
            <View key={b.id} style={styles.ligne}>
              <Text style={styles.ligneTexte}>{b.period_label}</Text>
              <Text style={styles.solde}>{Number(b.net_salary).toFixed(3)} DT</Text>
              {!b.is_locked && <Text style={styles.provisoire}>provisoire</Text>}
            </View>
          ))}
        </View>
      </ScrollView>

      <LeaveForm
        visible={formOuvert}
        onFermer={() => setFormOuvert(false)}
        onEnvoye={() => { setFormOuvert(false); load(true); }}
      />
    </>
  );
}

type TypeConge = { id: number; code: string; name: string; requires_certificate: boolean };

function LeaveForm({ visible, onFermer, onEnvoye }: {
  visible: boolean; onFermer: () => void; onEnvoye: () => void;
}) {
  const [types, setTypes] = useState<TypeConge[]>([]);
  const [typeId, setTypeId] = useState<number | null>(null);
  const [debut, setDebut] = useState('');
  const [fin, setFin] = useState('');
  const [demiDebut, setDemiDebut] = useState(false);
  const [demiFin, setDemiFin] = useState(false);
  const [motif, setMotif] = useState('');
  const [justificatif, setJustificatif] = useState<LocalFile | null>(null);
  const [apercu, setApercu] = useState<LeavePreview | null>(null);
  const [calcul, setCalcul] = useState(false);
  const [envoi, setEnvoi] = useState(false);

  const reinitialiser = () => {
    setTypeId(null); setDebut(''); setFin(''); setDemiDebut(false);
    setDemiFin(false); setMotif(''); setApercu(null); setJustificatif(null);
  };

  /**
   * Photo ou document : un certificat médical se prend en photo bien plus
   * souvent qu'il n'arrive en PDF sur un téléphone de terrain.
   */
  const choisirJustificatif = () => {
    Alert.alert('Justificatif', 'Comment voulez-vous le joindre ?', [
      { text: 'Annuler', style: 'cancel' },
      {
        text: 'Photo',
        onPress: async () => {
          const perm = await ImagePicker.requestCameraPermissionsAsync();
          if (!perm.granted) {
            Alert.alert('Caméra', "Autorisez l'accès à la caméra pour photographier le document.");
            return;
          }
          const res = await ImagePicker.launchCameraAsync({ quality: 0.7 });
          const asset = !res.canceled ? res.assets?.[0] : null;
          if (asset) {
            setJustificatif({
              uri: asset.uri,
              name: asset.fileName || 'justificatif.jpg',
              type: asset.mimeType || 'image/jpeg',
            });
          }
        },
      },
      {
        text: 'Fichier',
        onPress: async () => {
          const res = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true });
          const asset = !res.canceled ? res.assets?.[0] : null;
          if (asset) {
            setJustificatif({
              uri: asset.uri,
              name: asset.name || 'justificatif',
              type: asset.mimeType || 'application/octet-stream',
            });
          }
        },
      },
    ]);
  };

  useEffect(() => {
    if (visible) getLeaveTypes().then(setTypes).catch(() => setTypes([]));
  }, [visible]);

  // Une fin antérieure au début n'a pas de sens : on la recale plutôt que
  // d'attendre le refus du serveur.
  useEffect(() => {
    if (debut && fin && fin < debut) setFin(debut);
  }, [debut]);

  // Décompte à chaque changement, mais après une pause : sans elle, faire
  // défiler un calendrier lancerait un appel par jour survolé.
  useEffect(() => {
    if (!typeId || !debut || !fin) { setApercu(null); return; }
    let vivant = true;
    setCalcul(true);
    const timer = setTimeout(() => {
      previewLeave({
        leave_type: typeId, start_date: debut, end_date: fin,
        half_day_start: demiDebut, half_day_end: demiFin,
      })
        .then((p) => { if (vivant) setApercu(p); })
        .catch(() => { if (vivant) setApercu(null); })
        .finally(() => { if (vivant) setCalcul(false); });
    }, 350);
    return () => { vivant = false; clearTimeout(timer); };
  }, [typeId, debut, fin, demiDebut, demiFin]);

  const typeChoisi = types.find((t) => t.id === typeId);
  const plusieursJours = !!debut && !!fin && fin > debut;
  const bloque = !!apercu?.blocking_reason;
  const complet = !!typeId && !!debut && !!fin;

  const envoyer = async () => {
    if (!complet) {
      Alert.alert('Champs manquants', 'Choisissez un type et les dates.');
      return;
    }
    setEnvoi(true);
    try {
      await requestLeave({
        leave_type: typeId!, start_date: debut, end_date: fin,
        half_day_start: demiDebut, half_day_end: demiFin && plusieursJours,
        reason: motif, certificate: justificatif,
      });
      reinitialiser();
      onEnvoye();
    } catch (e) {
      // Le serveur renvoie un message actionnable (solde insuffisant,
      // chevauchement…) : on l'affiche tel quel plutôt qu'un message générique.
      Alert.alert('Demande refusée',
        apiErrorMessage(e, "La demande n'a pas pu être enregistrée."));
    } finally {
      setEnvoi(false);
    }
  };

  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onFermer}>
      <View style={styles.modalFond}>
        <View style={styles.modal}>
          <View style={styles.enTete}>
            <Text style={styles.titre}>Demande de congé</Text>
            <TouchableOpacity onPress={onFermer} hitSlop={10}>
              <Ionicons name="close" size={22} color="#64748b" />
            </TouchableOpacity>
          </View>

          <ScrollView keyboardShouldPersistTaps="handled">
            <Text style={styles.label}>Type</Text>
            <View style={styles.puces}>
              {types.map((t) => (
                <TouchableOpacity
                  key={t.id}
                  onPress={() => setTypeId(t.id)}
                  style={[styles.puce, typeId === t.id && styles.puceActive]}
                >
                  <Text style={[styles.puceTexte, typeId === t.id && styles.puceTexteActive]}>
                    {t.name}
                  </Text>
                </TouchableOpacity>
              ))}
            </View>

            <DateField label="Du" value={debut} onChange={setDebut} />
            <DateField label="Au" value={fin} onChange={setFin} minDate={debut || undefined} />

            <View style={styles.demiLigne}>
              <Text style={styles.demiTexte}>Départ en demi-journée</Text>
              <Switch value={demiDebut} onValueChange={setDemiDebut} />
            </View>
            {plusieursJours && (
              <View style={styles.demiLigne}>
                <Text style={styles.demiTexte}>Retour en demi-journée</Text>
                <Switch value={demiFin} onValueChange={setDemiFin} />
              </View>
            )}

            {complet && (
              <View style={[styles.apercu, bloque && styles.apercuBloque]}>
                {calcul ? (
                  <ActivityIndicator size="small" />
                ) : apercu ? (
                  <>
                    <Text style={styles.apercuJours}>
                      {Number(apercu.days_count)} jour
                      {Number(apercu.days_count) > 1 ? 's' : ''} décompté
                      {Number(apercu.days_count) > 1 ? 's' : ''}
                    </Text>
                    {apercu.remaining_days != null && (
                      <Text style={styles.apercuDetail}>
                        Solde disponible : {Number(apercu.remaining_days)} j
                      </Text>
                    )}
                    {/* Les repos hebdomadaires et jours fériés sont déjà
                        retirés par le serveur : le dire évite la question. */}
                    <Text style={styles.apercuDetail}>
                      Repos et jours fériés exclus.
                    </Text>
                    {bloque && (
                      <Text style={styles.apercuMotif}>{apercu.blocking_reason}</Text>
                    )}
                  </>
                ) : (
                  <Text style={styles.apercuDetail}>Décompte indisponible hors ligne.</Text>
                )}
              </View>
            )}

            {typeChoisi?.requires_certificate && (
              <View style={styles.justificatif}>
                <Text style={styles.justificatifTexte}>
                  Un justificatif est exigé pour approuver ce congé. Vous pouvez
                  le joindre maintenant ou le remettre plus tard à votre
                  responsable — la demande part dans les deux cas.
                </Text>

                {justificatif ? (
                  <View style={styles.fichierLigne}>
                    <Ionicons name="document-attach-outline" size={16} color="#92400e" />
                    <Text style={styles.fichierNom} numberOfLines={1}>
                      {justificatif.name}
                    </Text>
                    <TouchableOpacity onPress={() => setJustificatif(null)} hitSlop={8}>
                      <Ionicons name="close-circle" size={18} color="#92400e" />
                    </TouchableOpacity>
                  </View>
                ) : (
                  <TouchableOpacity style={styles.joindre} onPress={choisirJustificatif}>
                    <Ionicons name="attach" size={16} color="#92400e" />
                    <Text style={styles.joindreTexte}>Joindre un justificatif</Text>
                  </TouchableOpacity>
                )}
              </View>
            )}

            <Text style={styles.label}>Motif (facultatif)</Text>
            <TextInput style={[styles.input, { height: 70 }]} value={motif}
                       onChangeText={setMotif} multiline textAlignVertical="top" />

            <TouchableOpacity
              style={[styles.envoyer, (envoi || bloque || !complet) && { opacity: 0.5 }]}
              onPress={envoyer}
              disabled={envoi || bloque || !complet}
            >
              {envoi ? <ActivityIndicator color="#fff" />
                     : <Text style={styles.envoyerTexte}>Envoyer la demande</Text>}
            </TouchableOpacity>

            {!!debut && !!fin && !bloque && (
              <Text style={styles.rappel}>
                Du {dateLisible(debut)} au {dateLisible(fin)}.
              </Text>
            )}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#f1f5f9' },
  centre: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 30, gap: 12 },
  vide: { textAlign: 'center', color: '#94a3b8', fontSize: 14, lineHeight: 20 },
  card: { backgroundColor: '#fff', margin: 12, marginBottom: 0, borderRadius: 12, padding: 16 },
  nom: { fontSize: 18, fontWeight: '600', color: '#0f172a' },
  sousTitre: { fontSize: 13, color: '#64748b', marginTop: 2 },
  enTete: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
            marginBottom: 10 },
  titre: { fontSize: 15, fontWeight: '600', color: '#0f172a' },
  muet: { color: '#94a3b8', fontSize: 13, paddingVertical: 6 },
  ligne: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 9,
           borderBottomWidth: 1, borderBottomColor: '#f1f5f9' },
  ligneTexte: { flex: 1, fontSize: 14, color: '#334155' },
  solde: { fontSize: 15, fontWeight: '600', color: '#0f172a' },
  detail: { fontSize: 12, color: '#94a3b8' },
  motifDecision: { fontSize: 12, color: '#64748b', fontStyle: 'italic', marginTop: 2 },
  badge: { fontSize: 12, fontWeight: '600' },
  retirer: { fontSize: 12, color: '#dc2626', fontWeight: '600' },
  provisoire: { fontSize: 11, color: '#d97706' },
  boutonDemande: { flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: '#2563eb',
                   paddingHorizontal: 10, paddingVertical: 6, borderRadius: 8 },
  boutonDemandeTexte: { color: '#fff', fontSize: 13, fontWeight: '600' },
  modalFond: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)', justifyContent: 'flex-end' },
  modal: { backgroundColor: '#fff', borderTopLeftRadius: 16, borderTopRightRadius: 16,
           padding: 18, maxHeight: '90%' },
  label: { fontSize: 12, color: '#64748b', marginTop: 12, marginBottom: 5 },
  input: { borderWidth: 1, borderColor: '#e2e8f0', borderRadius: 8, paddingHorizontal: 12,
           paddingVertical: 10, fontSize: 15 },
  puces: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  puce: { borderWidth: 1, borderColor: '#e2e8f0', borderRadius: 16, paddingHorizontal: 12,
          paddingVertical: 6 },
  puceActive: { backgroundColor: '#2563eb', borderColor: '#2563eb' },
  puceTexte: { fontSize: 13, color: '#475569' },
  puceTexteActive: { color: '#fff' },
  demiLigne: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
               marginTop: 12 },
  demiTexte: { fontSize: 14, color: '#334155' },
  apercu: { marginTop: 16, backgroundColor: '#eff6ff', borderRadius: 10, padding: 12,
            minHeight: 60, justifyContent: 'center' },
  apercuBloque: { backgroundColor: '#fef2f2' },
  apercuJours: { fontSize: 16, fontWeight: '700', color: '#0f172a' },
  apercuDetail: { fontSize: 12, color: '#64748b', marginTop: 2 },
  apercuMotif: { fontSize: 13, color: '#b91c1c', marginTop: 6, lineHeight: 18 },
  justificatif: { backgroundColor: '#fffbeb', borderRadius: 8, padding: 12, marginTop: 12 },
  justificatifTexte: { fontSize: 12, color: '#92400e', lineHeight: 17 },
  joindre: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6,
             borderWidth: 1, borderColor: '#fcd34d', borderRadius: 8, paddingVertical: 10,
             marginTop: 10 },
  joindreTexte: { color: '#92400e', fontSize: 13, fontWeight: '600' },
  fichierLigne: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 10 },
  fichierNom: { flex: 1, fontSize: 13, color: '#92400e' },
  envoyer: { backgroundColor: '#2563eb', borderRadius: 10, paddingVertical: 14,
             alignItems: 'center', marginTop: 18 },
  envoyerTexte: { color: '#fff', fontSize: 15, fontWeight: '600' },
  rappel: { fontSize: 12, color: '#94a3b8', textAlign: 'center', marginTop: 10,
            marginBottom: 6 },
});

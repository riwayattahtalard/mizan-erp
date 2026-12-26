import React, { useMemo, useState } from 'react';
import { Modal, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import { toLocalISO } from '@mizan/core';

/**
 * Champ de date avec calendrier, sans dépendance native.
 *
 * Le sélecteur natif (`@react-native-community/datetimepicker`) imposerait un
 * module natif de plus, donc un `prebuild` et un APK reconstruit à chaque
 * mise à jour — alors que l'application se met à jour par OTA. Un calendrier
 * en JavaScript coûte quelques dizaines de lignes et n'a aucune de ces
 * conséquences.
 *
 * Il remplace une saisie « AAAA-MM-JJ » au clavier : sur le terrain, personne
 * ne tape une date au format ISO sans se tromper, et une faute de frappe
 * partait jusqu'au serveur avant d'être vue.
 */

const JOURS = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];
const MOIS = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
];

/** Date lisible : « lun. 8 juin 2026 ». */
export const dateLisible = (iso: string) =>
  iso
    ? new Date(`${iso}T12:00:00`).toLocaleDateString('fr-FR', {
        weekday: 'short', day: 'numeric', month: 'long', year: 'numeric' })
    : '';

/** Cases du mois affiché, alignées sur une semaine commençant le lundi. */
function grilleDuMois(annee: number, mois: number): (string | null)[] {
  const premier = new Date(annee, mois, 1);
  // getDay() met dimanche à 0 ; la semaine française commence le lundi.
  const decalage = (premier.getDay() + 6) % 7;
  const nbJours = new Date(annee, mois + 1, 0).getDate();

  const cases: (string | null)[] = Array(decalage).fill(null);
  for (let j = 1; j <= nbJours; j += 1) {
    cases.push(toLocalISO(new Date(annee, mois, j)));
  }
  return cases;
}

export default function DateField({ label, value, onChange, minDate }: {
  label: string;
  value: string;
  onChange: (iso: string) => void;
  /** Bornes basses (ISO) : les jours antérieurs ne sont pas sélectionnables. */
  minDate?: string;
}) {
  const [ouvert, setOuvert] = useState(false);
  const depart = value ? new Date(`${value}T12:00:00`) : new Date();
  const [curseur, setCurseur] = useState({
    annee: depart.getFullYear(), mois: depart.getMonth(),
  });

  const cases = useMemo(
    () => grilleDuMois(curseur.annee, curseur.mois), [curseur.annee, curseur.mois]);

  const ouvrir = () => {
    // Le calendrier s'ouvre toujours sur le mois de la valeur courante, pas
    // sur celui laissé par une ouverture précédente.
    const base = value ? new Date(`${value}T12:00:00`) : new Date();
    setCurseur({ annee: base.getFullYear(), mois: base.getMonth() });
    setOuvert(true);
  };

  const deplacer = (delta: number) => setCurseur((c) => {
    const d = new Date(c.annee, c.mois + delta, 1);
    return { annee: d.getFullYear(), mois: d.getMonth() };
  });

  const choisir = (iso: string) => { onChange(iso); setOuvert(false); };

  return (
    <>
      <Text style={styles.label}>{label}</Text>
      <TouchableOpacity style={styles.champ} onPress={ouvrir}>
        <Ionicons name="calendar-outline" size={18} color="#64748b" />
        <Text style={[styles.champTexte, !value && styles.champVide]}>
          {value ? dateLisible(value) : 'Choisir une date'}
        </Text>
      </TouchableOpacity>

      <Modal visible={ouvert} transparent animationType="fade"
             onRequestClose={() => setOuvert(false)}>
        <TouchableOpacity style={styles.fond} activeOpacity={1}
                          onPress={() => setOuvert(false)}>
          <TouchableOpacity style={styles.calendrier} activeOpacity={1}>
            <View style={styles.entete}>
              <TouchableOpacity onPress={() => deplacer(-1)} hitSlop={12}>
                <Ionicons name="chevron-back" size={22} color="#0f172a" />
              </TouchableOpacity>
              <Text style={styles.moisTitre}>
                {MOIS[curseur.mois]} {curseur.annee}
              </Text>
              <TouchableOpacity onPress={() => deplacer(1)} hitSlop={12}>
                <Ionicons name="chevron-forward" size={22} color="#0f172a" />
              </TouchableOpacity>
            </View>

            <View style={styles.semaine}>
              {JOURS.map((j, i) => (
                <Text key={`${j}${i}`} style={styles.jourEntete}>{j}</Text>
              ))}
            </View>

            <View style={styles.grille}>
              {cases.map((iso, i) => {
                if (!iso) return <View key={`v${i}`} style={styles.case} />;
                const choisi = iso === value;
                const bloque = !!minDate && iso < minDate;
                return (
                  <TouchableOpacity
                    key={iso}
                    style={[styles.case, choisi && styles.caseChoisie]}
                    disabled={bloque}
                    onPress={() => choisir(iso)}
                  >
                    <Text style={[styles.caseTexte, choisi && styles.caseTexteChoisi,
                                  bloque && styles.caseTexteBloque]}>
                      {Number(iso.slice(8, 10))}
                    </Text>
                  </TouchableOpacity>
                );
              })}
            </View>

            <TouchableOpacity style={styles.aujourdhui}
                              onPress={() => choisir(toLocalISO(new Date()))}>
              <Text style={styles.aujourdhuiTexte}>Aujourd'hui</Text>
            </TouchableOpacity>
          </TouchableOpacity>
        </TouchableOpacity>
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  label: { fontSize: 12, color: '#64748b', marginTop: 12, marginBottom: 5 },
  champ: { flexDirection: 'row', alignItems: 'center', gap: 8, borderWidth: 1,
           borderColor: '#e2e8f0', borderRadius: 8, paddingHorizontal: 12,
           paddingVertical: 12 },
  champTexte: { fontSize: 15, color: '#0f172a', textTransform: 'capitalize' },
  champVide: { color: '#94a3b8', textTransform: 'none' },
  fond: { flex: 1, backgroundColor: 'rgba(0,0,0,0.4)', justifyContent: 'center',
          padding: 24 },
  calendrier: { backgroundColor: '#fff', borderRadius: 16, padding: 16 },
  entete: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
            marginBottom: 12 },
  moisTitre: { fontSize: 16, fontWeight: '600', color: '#0f172a',
               textTransform: 'capitalize' },
  semaine: { flexDirection: 'row' },
  jourEntete: { width: `${100 / 7}%`, textAlign: 'center', fontSize: 11,
                color: '#94a3b8', marginBottom: 6 },
  grille: { flexDirection: 'row', flexWrap: 'wrap' },
  case: { width: `${100 / 7}%`, aspectRatio: 1, alignItems: 'center',
          justifyContent: 'center' },
  caseChoisie: { backgroundColor: '#2563eb', borderRadius: 999 },
  caseTexte: { fontSize: 15, color: '#334155' },
  caseTexteChoisi: { color: '#fff', fontWeight: '700' },
  caseTexteBloque: { color: '#cbd5e1' },
  aujourdhui: { marginTop: 10, alignItems: 'center', paddingVertical: 10 },
  aujourdhuiTexte: { color: '#2563eb', fontSize: 14, fontWeight: '600' },
});

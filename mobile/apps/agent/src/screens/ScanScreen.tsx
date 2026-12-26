import React, { useCallback, useRef, useState } from 'react';
import { View, Text, StyleSheet, TouchableOpacity, ActivityIndicator, Alert } from 'react-native';
import { CameraView, useCameraPermissions } from 'expo-camera';
import { useFocusEffect } from '@react-navigation/native';

import { scanClient } from '@mizan/core';
import { getCurrentCoords } from '../location';
import { COLORS } from '@mizan/core';
import { formatDuration } from '@mizan/core';

/**
 * Passage : entrée et sortie CHEZ LE CLIENT, par scan du QR code du site.
 *
 * Ce n'est pas le pointage des heures de travail — celui-là vit dans l'onglet
 * « Pointage » et alimente la paie. Les deux se sont longtemps appelés
 * « pointage » dans l'application, ce qui poussait les agents à croire que
 * scanner un client suffisait à déclarer leur journée. Le vocabulaire est
 * séparé partout depuis ; les rappels à l'écran sont là pour que la
 * distinction survive à l'habitude.
 */
export default function ScanScreen({ navigation }: any) {
  const [permission, requestPermission] = useCameraPermissions();
  const [active, setActive] = useState(true);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<any>(null);
  const lockRef = useRef(false);

  // Réactive la caméra à chaque retour sur l'écran.
  useFocusEffect(useCallback(() => {
    setActive(true); setResult(null); lockRef.current = false;
    return () => setActive(false);
  }, []));

  const applyResult = (res: any) => {
    setResult({ ok: true, ...res });
    // À la sortie : on demande les produits utilisés puis on clôture.
    if (res.action === 'check_out' && res.appointment) {
      navigation.navigate('Products', { appointmentId: res.appointment.id, clientName: res.client_name });
    }
  };

  const onScanned = async ({ data }: { data: string }) => {
    if (lockRef.current || busy) return;
    lockRef.current = true;
    setActive(false);
    setBusy(true);
    const ident = data.trim();
    // Position du site relevée au pointage (piste B) — best-effort, ne bloque pas.
    const coords = await getCurrentCoords();
    try {
      const res = await scanClient(ident, false, coords);
      // Une autre visite est en cours -> demander confirmation avant de l'annuler.
      if (res.conflict) {
        setBusy(false);
        Alert.alert(
          'Visite en cours',
          `Une visite est en cours chez « ${res.in_progress_client} ».\n\nConfirmer va l'annuler et démarrer la visite chez « ${res.client_name} ».`,
          [
            { text: 'Annuler', style: 'cancel', onPress: rescan },
            {
              text: 'Confirmer',
              style: 'destructive',
              onPress: async () => {
                setBusy(true);
                try {
                  const forced = await scanClient(ident, true, coords);
                  applyResult(forced);
                } catch {
                  setResult({ ok: false, message: 'Erreur lors de la validation.' });
                } finally {
                  setBusy(false);
                }
              },
            },
          ],
        );
        return;
      }
      applyResult(res);
    } catch (e: any) {
      setResult({ ok: false, message: e?.response?.data?.error || 'Client introuvable ou erreur réseau.' });
    } finally {
      setBusy(false);
    }
  };

  const rescan = () => { setResult(null); lockRef.current = false; setActive(true); };

  if (!permission) {
    return <View style={styles.center}><ActivityIndicator color={COLORS.primary} /></View>;
  }
  if (!permission.granted) {
    return (
      <View style={styles.center}>
        <Text style={styles.info}>L'accès à la caméra est nécessaire pour scanner les QR codes clients.</Text>
        <TouchableOpacity style={styles.button} onPress={requestPermission}>
          <Text style={styles.buttonText}>Autoriser la caméra</Text>
        </TouchableOpacity>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      {active && !result ? (
        <CameraView
          style={StyleSheet.absoluteFill}
          facing="back"
          barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
          onBarcodeScanned={onScanned}
        />
      ) : null}

      {active && !result && (
        <View style={styles.overlay} pointerEvents="none">
          <View style={styles.frame} />
          <Text style={styles.hint}>Visez le QR code du client</Text>
          <Text style={styles.hintSecondaire}>
            Entrée et sortie chez le client{'\n'}
            Vos heures de travail se pointent dans l'onglet « Pointage »
          </Text>
        </View>
      )}

      {active && !result && (
        <TouchableOpacity style={styles.manualBtn} onPress={() => navigation.navigate('ManualPassage')}>
          <Text style={styles.manualText}>Responsable absent ? Demander une validation</Text>
        </TouchableOpacity>
      )}

      {busy && (
        <View style={styles.center}><ActivityIndicator size="large" color={COLORS.primary} /><Text style={styles.info}>Validation…</Text></View>
      )}

      {result && !busy && (
        <View style={styles.resultBox}>
          {result.ok ? (
            <>
              <Text style={[styles.resultTitle, { color: COLORS.green }]}>
                {result.action === 'check_in' ? '✓ Entrée enregistrée'
                  : result.action === 'check_out' ? '✓ Sortie enregistrée'
                  : 'Visite déjà clôturée'}
              </Text>
              <Text style={styles.resultClient}>{result.client_name}</Text>
              {result.action === 'check_out' && result.duration_minutes != null && (
                <Text style={styles.resultDuration}>Durée : {formatDuration(result.duration_minutes)}</Text>
              )}
              <Text style={styles.resultRappel}>
                Passage chez le client. Ce scan ne remplace pas votre pointage
                d'heures.
              </Text>
            </>
          ) : (
            <Text style={[styles.resultTitle, { color: COLORS.red }]}>✕ {result.message}</Text>
          )}
          <TouchableOpacity style={styles.button} onPress={rescan}>
            <Text style={styles.buttonText}>Scanner à nouveau</Text>
          </TouchableOpacity>
          {!result.ok && (
            <TouchableOpacity onPress={() => navigation.navigate('ManualPassage')}>
              <Text style={styles.manualLink}>Responsable absent ? Demander une validation</Text>
            </TouchableOpacity>
          )}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#000' },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24, backgroundColor: COLORS.white },
  overlay: { ...StyleSheet.absoluteFillObject, justifyContent: 'center', alignItems: 'center' },
  frame: { width: 240, height: 240, borderWidth: 3, borderColor: '#fff', borderRadius: 16, backgroundColor: 'transparent' },
  hint: { color: '#fff', marginTop: 16, fontSize: 16, backgroundColor: 'rgba(0,0,0,0.5)', paddingHorizontal: 12, paddingVertical: 6, borderRadius: 8 },
  hintSecondaire: { color: '#e2e8f0', marginTop: 10, fontSize: 13, textAlign: 'center',
                    lineHeight: 19, backgroundColor: 'rgba(0,0,0,0.5)',
                    paddingHorizontal: 12, paddingVertical: 8, borderRadius: 8 },
  info: { color: COLORS.text, textAlign: 'center', marginVertical: 12, fontSize: 15 },
  resultBox: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24, backgroundColor: COLORS.white },
  resultTitle: { fontSize: 22, fontWeight: '700', textAlign: 'center' },
  resultClient: { fontSize: 18, color: COLORS.text, marginTop: 8 },
  resultDuration: { fontSize: 15, color: COLORS.gray, marginTop: 6 },
  resultRappel: { fontSize: 13, color: COLORS.gray, marginTop: 14, textAlign: 'center',
                  lineHeight: 18, paddingHorizontal: 16 },
  button: { backgroundColor: COLORS.primary, borderRadius: 10, padding: 16, alignItems: 'center', marginTop: 24, alignSelf: 'stretch' },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  manualBtn: { position: 'absolute', bottom: 32, alignSelf: 'center', backgroundColor: 'rgba(0,0,0,0.6)', paddingHorizontal: 18, paddingVertical: 12, borderRadius: 24 },
  manualText: { color: '#fff', fontSize: 14, fontWeight: '600' },
  manualLink: { color: COLORS.primary, fontSize: 15, fontWeight: '600', marginTop: 16, textAlign: 'center' },
});

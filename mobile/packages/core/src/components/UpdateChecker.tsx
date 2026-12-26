import React from 'react';
import { Alert, AppState, Modal, Platform, StyleSheet, Text, View } from 'react-native';
import * as Application from 'expo-application';
import * as FileSystem from 'expo-file-system/legacy';
import * as IntentLauncher from 'expo-intent-launcher';
import { COLORS, SERVER_ROOT } from '../config';
import { getApp } from '../appConfig';

// Mise à jour de l'application depuis le serveur Pi (pas de Play Store) :
// au lancement (et au retour au premier plan, au plus une fois par heure),
// on compare le versionCode installé à celui publié dans le manifeste de
// l'app ; si une version plus récente existe, on propose de la télécharger
// puis on ouvre l'installateur Android.
// Publication côté serveur : scripts/publish_apk.sh <app>.
//
// Chaque app a son propre canal sous /app-releases/ (agent/, admin/). La racine
// reste figée : elle sert l'ancienne app ACME, qui ne peut plus être mise à jour
// par OTA depuis le changement d'identifiant Android (voir appConfig.ts).

type Manifest = {
  versionCode: number;
  versionName: string;
  apk: string; // nom du fichier dans /app-releases/
};

const CHECK_INTERVAL_MS = 60 * 60 * 1000; // au plus une vérification par heure

// Dossier des APK de l'app courante (racine pour l'agent, /admin pour l'admin).
const releasesUrl = () => {
  const channel = getApp().releaseChannel;
  return channel ? `${SERVER_ROOT}/app-releases/${channel}` : `${SERVER_ROOT}/app-releases`;
};

export default function UpdateChecker() {
  const [progress, setProgress] = React.useState<number | null>(null); // 0..1, null = pas de téléchargement
  const busy = React.useRef(false);
  const lastCheck = React.useRef(0);
  const declinedCode = React.useRef(0); // « Plus tard » : ne pas re-proposer la même version cette session

  const download = React.useCallback(async (manifest: Manifest) => {
    if (busy.current) return;
    busy.current = true;
    setProgress(0);
    try {
      const dest = `${FileSystem.cacheDirectory}mizan-update-${manifest.versionCode}.apk`;
      const task = FileSystem.createDownloadResumable(
        `${releasesUrl()}/${manifest.apk}`,
        dest,
        {},
        (p) => {
          if (p.totalBytesExpectedToWrite > 0) {
            setProgress(p.totalBytesWritten / p.totalBytesExpectedToWrite);
          }
        },
      );
      const result = await task.downloadAsync();
      if (!result) throw new Error('téléchargement interrompu');
      setProgress(null);
      // Ouvre l'installateur Android (l'utilisateur confirme ; au premier
      // usage Android demande d'autoriser l'installation depuis l'application).
      const contentUri = await FileSystem.getContentUriAsync(result.uri);
      await IntentLauncher.startActivityAsync('android.intent.action.INSTALL_PACKAGE', {
        data: contentUri,
        flags: 1, // FLAG_GRANT_READ_URI_PERMISSION
      });
    } catch (e) {
      setProgress(null);
      Alert.alert(
        'Mise à jour impossible',
        "Le téléchargement de la mise à jour a échoué. Vérifiez votre connexion puis réessayez depuis l'écran d'accueil.",
      );
    } finally {
      busy.current = false;
    }
  }, []);

  const check = React.useCallback(async () => {
    if (Platform.OS !== 'android' || busy.current) return;
    const now = Date.now();
    if (now - lastCheck.current < CHECK_INTERVAL_MS) return;
    lastCheck.current = now;
    try {
      const res = await fetch(`${releasesUrl()}/latest.json?t=${now}`);
      if (!res.ok) return;
      const manifest: Manifest = await res.json();
      const installed = parseInt(Application.nativeBuildVersion || '0', 10);
      if (!manifest.versionCode || !manifest.apk) return;
      if (manifest.versionCode <= installed || manifest.versionCode === declinedCode.current) return;
      Alert.alert(
        'Mise à jour disponible',
        `La version ${manifest.versionName} de ${getApp().label} est disponible (vous avez la ${Application.nativeApplicationVersion}). Installer maintenant ?`,
        [
          { text: 'Plus tard', style: 'cancel', onPress: () => { declinedCode.current = manifest.versionCode; } },
          { text: 'Mettre à jour', onPress: () => download(manifest) },
        ],
      );
    } catch {
      // Hors ligne / serveur injoignable : silencieux, on réessaiera plus tard.
    }
  }, [download]);

  React.useEffect(() => {
    check();
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') check();
    });
    return () => sub.remove();
  }, [check]);

  if (progress === null) return null;
  return (
    <Modal transparent animationType="fade">
      <View style={styles.backdrop}>
        <View style={styles.card}>
          <Text style={styles.title}>Téléchargement de la mise à jour…</Text>
          <View style={styles.track}>
            <View style={[styles.fill, { width: `${Math.round(progress * 100)}%` }]} />
          </View>
          <Text style={styles.percent}>{Math.round(progress * 100)} %</Text>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)', justifyContent: 'center', padding: 32 },
  card: { backgroundColor: COLORS.white, borderRadius: 12, padding: 20 },
  title: { fontSize: 16, fontWeight: '600', color: COLORS.text, marginBottom: 16 },
  track: { height: 8, borderRadius: 4, backgroundColor: COLORS.lightGray, overflow: 'hidden' },
  fill: { height: 8, borderRadius: 4, backgroundColor: COLORS.primary },
  percent: { marginTop: 8, textAlign: 'center', color: COLORS.gray },
});

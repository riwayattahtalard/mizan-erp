// Notifications push (Expo) : demande la permission, récupère le jeton de
// l'appareil et l'enregistre côté backend pour que l'équipe reçoive une
// notification (avec son) quand son planning du jour est mis à jour.
import { Platform } from 'react-native';
import * as Notifications from 'expo-notifications';
import * as Device from 'expo-device';

import { api } from './api/client';

// Affiche la notification (bannière + son) même quand l'app est au premier plan.
Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

let registeredToken: string | null = null;

/**
 * Demande la permission, récupère le jeton Expo et l'envoie au backend.
 * Idempotent : ne ré-enregistre pas le même jeton deux fois.
 */
export async function registerForPushNotifications(): Promise<void> {
  try {
    if (!Device.isDevice) return; // pas de push sur simulateur

    // Canal Android « planning » : doit exister pour le son + priorité haute.
    if (Platform.OS === 'android') {
      await Notifications.setNotificationChannelAsync('planning', {
        name: 'Planning',
        importance: Notifications.AndroidImportance.HIGH,
        sound: 'default',
        vibrationPattern: [0, 250, 250, 250],
        lightColor: '#E2001A',
      });
      // Canal « Appels » : priorité maximale (bandeau + écran verrouillé),
      // vibration longue. Le backend l'utilise pour les appels entrants.
      await Notifications.setNotificationChannelAsync('calls', {
        name: 'Appels',
        importance: Notifications.AndroidImportance.MAX,
        sound: 'default',
        vibrationPattern: [0, 800, 400, 800, 400, 800],
        lockscreenVisibility: Notifications.AndroidNotificationVisibility.PUBLIC,
        lightColor: '#E2001A',
      });
    }

    const existing = await Notifications.getPermissionsAsync();
    let status = existing.status;
    if (status !== 'granted') {
      const req = await Notifications.requestPermissionsAsync();
      status = req.status;
    }
    if (status !== 'granted') return;

    // Jeton FCM natif de l'appareil (envoi direct depuis notre backend via FCM,
    // sans dépendre du service push Expo). Nécessite google-services.json.
    const tokenResponse = await Notifications.getDevicePushTokenAsync();
    const token = typeof tokenResponse.data === 'string' ? tokenResponse.data : String(tokenResponse.data);
    if (!token || token === registeredToken) return;

    await api.post('/push-devices/', {
      token,
      platform: Platform.OS === 'ios' ? 'ios' : Platform.OS === 'android' ? 'android' : 'other',
    });
    registeredToken = token;
  } catch (e) {
    // Un échec d'enregistrement push ne doit pas bloquer l'utilisation de l'app.
    console.warn('Push registration failed:', e);
  }
}

/** Désenregistre le jeton courant (à la déconnexion). */
export async function unregisterPushNotifications(): Promise<void> {
  if (!registeredToken) return;
  try {
    await api.post('/push-devices/unregister/', { token: registeredToken });
  } catch {
    // ignore — le backend désactivera le jeton si invalide.
  } finally {
    registeredToken = null;
  }
}

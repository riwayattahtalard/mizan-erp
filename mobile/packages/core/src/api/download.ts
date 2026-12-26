// Téléchargement d'un document généré par l'API (PDF de facture, relevé…),
// puis ouverture dans l'application système.
//
// Un simple Linking.openURL ne suffit pas : ces endpoints exigent le jeton JWT
// et l'en-tête de société. On télécharge donc avec les en-têtes courants du
// client axios, dans le cache de l'app, avant de déléguer l'affichage à l'OS.
import { Platform } from 'react-native';
import * as FileSystem from 'expo-file-system/legacy';
import * as IntentLauncher from 'expo-intent-launcher';
import * as Sharing from 'expo-sharing';

import { api, tryRefreshSession } from './client';
import { API_BASE_URL } from '../config';

/** Nom de fichier sûr : l'API renvoie des numéros de facture avec des « / ». */
const safeName = (name: string) => name.replace(/[^\w.-]+/g, '-');

/**
 * Télécharge un document authentifié et l'ouvre.
 *
 * @param path    chemin relatif à l'API, ex. `/billing/invoices/42/pdf/`
 * @param name    nom de fichier proposé, sans extension
 * @param mime    type MIME (défaut : PDF)
 */
export async function openDocument(
  path: string,
  name: string,
  mime = 'application/pdf',
): Promise<void> {
  const headers: Record<string, string> = {};
  for (const [key, value] of Object.entries(api.defaults.headers.common || {})) {
    if (typeof value === 'string') headers[key] = value;
  }
  if (!headers.Authorization) {
    // Jeton absent en mémoire (app relancée) : on tente un refresh silencieux.
    const token = await tryRefreshSession();
    if (token) headers.Authorization = `Bearer ${token}`;
  }

  const extension = mime === 'application/pdf' ? 'pdf' : 'bin';
  const dest = `${FileSystem.cacheDirectory}${safeName(name)}.${extension}`;
  const result = await FileSystem.downloadAsync(`${API_BASE_URL}${path}`, dest, { headers });

  if (result.status !== 200) {
    throw new Error(`Téléchargement refusé par le serveur (${result.status}).`);
  }

  if (Platform.OS === 'android') {
    // Ouvre le lecteur PDF du téléphone. Le content URI est requis : un file://
    // déclenche une FileUriExposedException depuis Android 7.
    const contentUri = await FileSystem.getContentUriAsync(result.uri);
    await IntentLauncher.startActivityAsync('android.intent.action.VIEW', {
      data: contentUri,
      flags: 1, // FLAG_GRANT_READ_URI_PERMISSION
      type: mime,
    });
    return;
  }

  // iOS : pas d'équivalent d'intent VIEW, on passe par la feuille de partage
  // (« Aperçu rapide » y figure).
  if (await Sharing.isAvailableAsync()) {
    await Sharing.shareAsync(result.uri, { mimeType: mime, UTI: 'com.adobe.pdf' });
  }
}

// Identité de l'application cliente qui utilise le socle.
//
// Chaque app mobile (agent, admin) est un produit facturable à part : le
// backend s'appuie sur l'en-tête `X-App-ID` pour vérifier que la société a
// souscrit à l'app qui appelle (voir apps/companies/entitlements.py côté
// serveur). L'identité sert aussi à router les mises à jour OTA vers le bon
// manifeste.
//
// À appeler une seule fois, au tout début du point d'entrée de l'app, AVANT le
// premier appel réseau.
import { setAppId as setClientAppId } from './api/client';

export type AppId = 'agent' | 'admin';

export type AppIdentity = {
  id: AppId;
  /** Nom affiché à l'utilisateur (écran de connexion, à-propos). */
  label: string;
  /**
   * Sous-dossier des mises à jour OTA sous /app-releases/.
   *
   * La racine `/app-releases/` est **figée** : c'est le canal de l'ancienne app
   * `tn.acme.agent`, qui ne peut plus être mise à jour par OTA depuis le passage
   * à `tn.mizan.agent` (Android voit une application différente). On l'y laisse
   * pour ne pas casser les téléphones encore sous l'ancienne version.
   */
  releaseChannel: string;
};

const IDENTITIES: Record<AppId, AppIdentity> = {
  agent: { id: 'agent', label: 'Mizan Terrain', releaseChannel: 'agent' },
  admin: { id: 'admin', label: 'Mizan Direction', releaseChannel: 'admin' },
};

let current: AppIdentity = IDENTITIES.agent;

export function configureApp(id: AppId): AppIdentity {
  current = IDENTITIES[id];
  setClientAppId(id);
  return current;
}

export const getApp = (): AppIdentity => current;

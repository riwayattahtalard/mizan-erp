// Socle partagé des applications mobiles Mizan (Terrain et Direction).
//
// Règle d'architecture : ce package ne connaît AUCUN écran ni aucune des deux
// applications. Il expose des primitives (transport, session, push, OTA,
// thème, utilitaires) que chaque app compose à sa façon. Une dépendance de
// core vers un écran est le signe que le code est au mauvais endroit.

// Identité de l'app cliente (à configurer au démarrage, avant tout appel réseau).
export { configureApp, getApp } from './src/appConfig';
export type { AppId, AppIdentity } from './src/appConfig';

// Configuration serveur et thème.
export { API_BASE_URL, SERVER_ROOT, COLORS } from './src/config';

// Transport HTTP (client axios, refresh de token, état réseau).
export {
  api,
  setAuthToken,
  setCompanyId,
  setAppId,
  setOnAuthFailure,
  isOnline,
  subscribeNetwork,
  tryRefreshSession,
} from './src/api/client';

// Session utilisateur.
export { AuthProvider, useAuth } from './src/auth/AuthContext';

// Abonnement de la société aux applications, et lecture des erreurs DRF.
export * from './src/api/entitlements';

// Libre-service RH : pointage, congés, bulletins.
export * from './src/api/hr';
export { apiErrorMessage } from './src/api/errors';
export { openDocument } from './src/api/download';

// Domaines métier partagés par les deux apps.
export * from './src/api/account';
export * from './src/api/scheduling';
export * from './src/api/messaging';
export * from './src/api/chatSocket';

// Notifications push.
export { registerForPushNotifications, unregisterPushNotifications } from './src/notifications';

// Composants transverses.
export { default as OfflineBanner } from './src/components/OfflineBanner';
export { default as UpdateChecker } from './src/components/UpdateChecker';
export { default as LoginForm } from './src/components/LoginForm';

// Navigation globale (naviguer depuis un handler de notification).
export { navigationRef, navigate } from './src/navigationRef';

// Hooks et utilitaires.
export { useAutoRefresh } from './src/hooks/useAutoRefresh';
export * from './src/utils';

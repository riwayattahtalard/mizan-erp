import axios from 'axios';
import AsyncStorage from '@react-native-async-storage/async-storage';

import { API_BASE_URL } from '../config';

// Clés de stockage (alignées avec AuthContext).
const STORAGE = { token: 'mizan.token', refresh: 'mizan.refresh' };

// Client axios partagé. Le token et la société sont posés par l'AuthContext.
export const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 20000,
});

export const setAuthToken = (token: string | null) => {
  if (token) api.defaults.headers.common['Authorization'] = `Bearer ${token}`;
  else delete api.defaults.headers.common['Authorization'];
};

export const setCompanyId = (companyId: number | string | null) => {
  if (companyId != null) api.defaults.headers.common['X-Company-ID'] = String(companyId);
  else delete api.defaults.headers.common['X-Company-ID'];
};

// Identifie l'app cliente (agent/admin) auprès du backend, qui vérifie que la
// société a souscrit à cette application. Posé par configureApp().
export const setAppId = (appId: string) => {
  api.defaults.headers.common['X-App-ID'] = appId;
};

// Callback appelé quand la session ne peut plus être rafraîchie (refresh expiré).
let onAuthFailure: (() => void) | null = null;
export const setOnAuthFailure = (cb: (() => void) | null) => { onAuthFailure = cb; };

// --- État de connectivité (bannière hors-ligne) -----------------------------
// On considère l'app « hors-ligne » dès qu'une requête échoue sans réponse du
// serveur (pas de réseau / backend injoignable / timeout), et « en ligne » dès
// qu'une réponse (même une erreur HTTP) arrive. Évite une dépendance native.
type NetListener = (online: boolean) => void;
let netListeners: NetListener[] = [];
let networkOnline = true;
export const isOnline = () => networkOnline;
export const subscribeNetwork = (cb: NetListener): (() => void) => {
  netListeners.push(cb);
  return () => { netListeners = netListeners.filter((l) => l !== cb); };
};
const setOnline = (value: boolean) => {
  if (networkOnline === value) return;
  networkOnline = value;
  netListeners.forEach((l) => l(value));
};

// --- Rafraîchissement automatique du token (rester connecté) ----------------
// Quand l'access token (1 h) expire, on le renouvelle en silence via le refresh
// token (7 j, rotatif) sans redemander le mot de passe.

let isRefreshing = false;
let queue: { resolve: (t: string) => void; reject: (e: any) => void }[] = [];

async function refreshAccessToken(): Promise<string> {
  const refresh = await AsyncStorage.getItem(STORAGE.refresh);
  if (!refresh) throw new Error('no refresh token');
  // Instance axios "nue" pour ne pas repasser dans l'intercepteur ci-dessous.
  const res = await axios.post(`${API_BASE_URL}/auth/refresh/`, { refresh }, { timeout: 20000 });
  const { access, refresh: newRefresh } = res.data;
  await AsyncStorage.setItem(STORAGE.token, access);
  if (newRefresh) await AsyncStorage.setItem(STORAGE.refresh, newRefresh);
  setAuthToken(access);
  return access;
}

// Permet à l'AuthContext de tenter un refresh au démarrage si besoin.
export async function tryRefreshSession(): Promise<string | null> {
  try { return await refreshAccessToken(); } catch { return null; }
}

api.interceptors.response.use(
  (response) => {
    setOnline(true);
    return response;
  },
  async (error) => {
    // Pas de réponse => problème réseau/serveur injoignable => hors-ligne.
    // Une réponse HTTP (même 4xx/5xx) prouve qu'on est en ligne.
    setOnline(!!error.response);

    const original = error.config;
    const status = error.response?.status;
    const url: string = original?.url || '';
    const isAuthCall = url.includes('/auth/login') || url.includes('/auth/refresh');

    if (status === 401 && original && !original._retry && !isAuthCall) {
      original._retry = true;

      // Un refresh est déjà en cours : on met la requête en file d'attente.
      if (isRefreshing) {
        return new Promise((resolve, reject) => {
          queue.push({
            resolve: (token: string) => {
              original.headers['Authorization'] = `Bearer ${token}`;
              resolve(api(original));
            },
            reject,
          });
        });
      }

      isRefreshing = true;
      try {
        const token = await refreshAccessToken();
        queue.forEach((p) => p.resolve(token));
        queue = [];
        original.headers['Authorization'] = `Bearer ${token}`;
        return api(original);
      } catch (e) {
        queue.forEach((p) => p.reject(e));
        queue = [];
        // Refresh impossible (expiré/invalide) -> session terminée.
        if (onAuthFailure) onAuthFailure();
        return Promise.reject(e);
      } finally {
        isRefreshing = false;
      }
    }

    return Promise.reject(error);
  },
);

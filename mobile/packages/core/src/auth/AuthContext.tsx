import React, { createContext, useContext, useEffect, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';

import { api, setAuthToken, setCompanyId, setOnAuthFailure } from '../api/client';
import { registerForPushNotifications, unregisterPushNotifications } from '../notifications';

interface AuthUser {
  id: number;
  email: string;
  first_name?: string;
  last_name?: string;
  default_company?: number | null;
}

export interface AuthCompany {
  id: number;
  name: string;
}

interface AuthState {
  user: AuthUser | null;
  companyId: number | null;
  /** Sociétés accessibles à l'utilisateur depuis cette application. */
  companies: AuthCompany[];
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  /** Bascule la session sur une autre société (multi-sociétés). */
  switchCompany: (companyId: number) => Promise<void>;
  updateUser: (patch: Partial<AuthUser>) => void;
}

const AuthContext = createContext<AuthState>({} as AuthState);
export const useAuth = () => useContext(AuthContext);

const STORAGE = { token: 'mizan.token', refresh: 'mizan.refresh', company: 'mizan.company', lastEmail: 'mizan.lastEmail' };

/**
 * Sociétés accessibles depuis cette application.
 *
 * Le backend filtre déjà selon l'abonnement (`Company.enabled_apps`) : une
 * société non souscrite à l'app courante n'apparaît pas ici.
 */
async function fetchCompanies(): Promise<AuthCompany[]> {
  try {
    const res = await api.get('/companies/');
    const list = res.data?.results || res.data || [];
    return list.map((c: any) => ({ id: c.id, name: c.name }));
  } catch {
    return [];
  }
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [companyId, setCompany] = useState<number | null>(null);
  const [companies, setCompanies] = useState<AuthCompany[]>([]);
  const [loading, setLoading] = useState(true);

  const clearSession = async () => {
    await unregisterPushNotifications();
    await AsyncStorage.multiRemove([STORAGE.token, STORAGE.refresh, STORAGE.company]);
    setAuthToken(null);
    setCompanyId(null);
    setUser(null);
    setCompany(null);
    setCompanies([]);
  };

  /** Applique une société : en-tête axios, état React et persistance. */
  const applyCompany = async (id: number) => {
    setCompanyId(id);
    setCompany(id);
    await AsyncStorage.setItem(STORAGE.company, String(id));
  };

  /**
   * Charge la liste des sociétés et retient celle à utiliser.
   * `preferred` (société stockée ou société par défaut du profil) n'est gardée
   * que si elle est toujours accessible — un abonnement a pu être résilié.
   */
  const resolveCompanies = async (preferred?: number | null): Promise<void> => {
    const list = await fetchCompanies();
    setCompanies(list);
    if (!list.length) {
      // Liste vide = réseau dégradé (fetchCompanies avale l'erreur) ou compte
      // sans société. Dans le doute on garde la société connue : sans en-tête
      // X-Company-ID, tous les écrans s'afficheraient vides.
      if (preferred) await applyCompany(preferred);
      return;
    }
    const keep = preferred && list.some((c) => c.id === preferred) ? preferred : list[0].id;
    await applyCompany(keep);
  };

  // Si le refresh token est expiré/invalide, on revient proprement à l'écran de login.
  useEffect(() => {
    setOnAuthFailure(() => { clearSession(); });
    return () => setOnAuthFailure(null);
  }, []);

  // Restaure la session au démarrage. Si l'access token a expiré, l'intercepteur
  // axios le renouvelle automatiquement via le refresh token (rester connecté).
  useEffect(() => {
    (async () => {
      try {
        const token = await AsyncStorage.getItem(STORAGE.token);
        const company = await AsyncStorage.getItem(STORAGE.company);
        if (token) {
          setAuthToken(token);
          const profile = await api.get('/auth/users/profile/');

          // Applique la société AVANT setUser (qui monte les écrans authentifiés
          // et déclenche leur premier chargement) : sinon la 1re requête part
          // sans en-tête X-Company-ID et le backend renvoie une liste vide.
          const stored = company ? Number(company) : null;
          if (stored) {
            // Chemin rapide : on repart sur la société stockée sans attendre le
            // réseau, et on revalide la liste en arrière-plan (elle alimente le
            // sélecteur, et corrige le tir si cette société n'est plus accessible).
            await applyCompany(stored);
            resolveCompanies(stored);
          } else {
            await resolveCompanies(profile.data?.default_company);
          }

          setUser(profile.data);
          registerForPushNotifications();
        }
      } catch {
        await clearSession();
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const login = async (email: string, password: string) => {
    const res = await api.post('/auth/login/', { username: email, password });
    const { access, refresh } = res.data;
    await AsyncStorage.setItem(STORAGE.token, access);
    if (refresh) await AsyncStorage.setItem(STORAGE.refresh, refresh);
    await AsyncStorage.setItem(STORAGE.lastEmail, email);  // pré-rempli au prochain login
    setAuthToken(access);

    const profile = await api.get('/auth/users/profile/');

    // Résout et applique la société AVANT setUser (qui monte l'app authentifiée),
    // sinon le premier chargement (Accueil/Planning) part sans en-tête
    // X-Company-ID et le backend renvoie une liste vide (« aucune visite »).
    await resolveCompanies(profile.data?.default_company);

    setUser(profile.data);
    registerForPushNotifications();
  };

  const logout = clearSession;

  // Changement de société : les écrans se rechargent via la dépendance à
  // companyId, l'en-tête X-Company-ID étant déjà posé.
  const switchCompany = async (id: number) => {
    if (id === companyId) return;
    await applyCompany(id);
  };

  // Met à jour localement le profil en mémoire (après édition dans l'écran Profil)
  // pour rafraîchir immédiatement l'UI (ex. « Bonjour <prénom> » sur l'accueil).
  const updateUser = (patch: Partial<AuthUser>) =>
    setUser((prev) => (prev ? { ...prev, ...patch } : prev));

  return (
    <AuthContext.Provider
      value={{ user, companyId, companies, loading, login, logout, switchCompany, updateUser }}
    >
      {children}
    </AuthContext.Provider>
  );
};

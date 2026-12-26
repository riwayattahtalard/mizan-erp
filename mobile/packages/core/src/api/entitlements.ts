// Abonnement de la société aux applications clientes.
// Côté serveur : apps/companies/entitlements.py + Company.enabled_apps.
import { api } from './client';

export interface Entitlements {
  /** Clés des apps souscrites (web, agent, admin). */
  apps: string[];
  /** Libellé commercial par clé, pour l'affichage. */
  labels: Record<string, string>;
  /** App qui a émis l'appel (en-tête X-App-ID). */
  current_app: string;
  /** L'app courante fait-elle partie de l'abonnement ? */
  has_access: boolean;
}

/**
 * Relit l'abonnement en cours de session (résiliation, ajout d'une app) sans
 * forcer l'utilisateur à se reconnecter.
 */
export const getEntitlements = async (companyId: number): Promise<Entitlements> => {
  const res = await api.get(`/companies/${companyId}/entitlements/`);
  return res.data;
};

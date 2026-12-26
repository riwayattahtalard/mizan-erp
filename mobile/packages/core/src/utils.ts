import { Dimensions } from 'react-native';

import { COLORS } from './config';

// Responsive : sur tablette/grand écran on borne la largeur du contenu et on
// le centre, pour éviter des cartes/textes étirés sur toute la largeur.
const { width: SCREEN_W, height: SCREEN_H } = Dimensions.get('window');
export const IS_TABLET = Math.min(SCREEN_W, SCREEN_H) >= 600;
export const CONTENT_MAX_WIDTH = 640;
// À étaler dans un contentContainerStyle / style de conteneur scrollable.
export const centeredContent = { width: '100%' as const, maxWidth: CONTENT_MAX_WIDTH, alignSelf: 'center' as const };

// Formate une date en YYYY-MM-DD en heure LOCALE (et non UTC). Important :
// toISOString() convertit en UTC et décale d'un jour pour les fuseaux à offset
// positif (ex. Tunisie UTC+1), ce qui faisait disparaître le samedi du planning.
export const toLocalISO = (d: Date) => {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
};

export const todayISO = () => toLocalISO(new Date());

export const hhmm = (t?: string | null) => (t ? t.slice(0, 5) : '');

export const statusLabel: Record<string, string> = {
  planned: 'Planifié',
  in_progress: 'En cours',
  done: 'Terminé',
  cancelled: 'Annulé',
};

export const statusColor = (s: string) => {
  switch (s) {
    case 'in_progress': return COLORS.orange;
    case 'done': return COLORS.green;
    case 'cancelled': return COLORS.gray;
    default: return COLORS.primary;
  }
};

export const formatDuration = (min?: number | null) => {
  if (min == null) return '';
  const h = Math.floor(min / 60);
  const m = min % 60;
  return h > 0 ? `${h}h ${m}min` : `${m}min`;
};

export const addDays = (iso: string, days: number) => {
  const d = new Date(iso + 'T00:00:00');
  d.setDate(d.getDate() + days);
  return toLocalISO(d);
};

export const frDate = (iso: string) =>
  new Date(iso + 'T00:00:00').toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' });

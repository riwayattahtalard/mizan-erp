// URL publique du backend (Tailscale Funnel, HTTPS — requis pour la caméra).
// Modifiable ici si l'adresse change.
export const API_BASE_URL = 'https://mizan.example.com/api/v1';

// Racine du serveur (sans /api/v1) — sert notamment les mises à jour APK
// publiées sur /app-releases/ (voir scripts/publish_apk.sh côté serveur).
export const SERVER_ROOT = API_BASE_URL.replace(/\/api\/v1\/?$/, '');

// Palette Mizan. `primary` est l'accent de l'app Terrain ; l'app Direction
// surcharge le sien (bleu nuit) dans son propre thème, pour que les deux
// applications restent distinguables tout en partageant la même marque.
// Référence : brand/mizan-mark.svg (sarcelle #14B8A6 -> or #FFC94A).
export const COLORS = {
  primary: '#0D9488',       // sarcelle Mizan
  primaryDark: '#0B1220',   // bleu nuit de la marque
  accent: '#FFC94A',        // or
  green: '#16a34a',
  red: '#dc2626',
  orange: '#ea580c',
  gray: '#6b7280',
  lightGray: '#f3f4f6',
  border: '#e5e7eb',
  text: '#111827',
  white: '#ffffff',
};

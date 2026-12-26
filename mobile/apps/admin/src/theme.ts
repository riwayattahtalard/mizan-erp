// Identité visuelle propre à l'app Mizan Direction.
//
// Les couleurs sémantiques communes (succès, alerte, texte, bordures) restent
// dans COLORS de @mizan/core : seul l'accent distingue les deux applications, de
// façon qu'un dirigeant qui a les deux icônes sache immédiatement où il est.
// Direction = bleu nuit de la marque ; Terrain = sarcelle.
export const ADMIN = {
  primary: '#0B1220',      // bleu nuit Mizan (tuile de la marque)
  primaryLight: '#1E2A3D',
  accent: '#14B8A6',       // sarcelle
};

/** Formatte un montant renvoyé en chaîne par l'API (millimes préservés). */
export const formatAmount = (value: string | number, currency = 'TND') => {
  const n = typeof value === 'number' ? value : parseFloat(value || '0');
  if (Number.isNaN(n)) return `0,000 ${currency}`;
  return `${n.toLocaleString('fr-FR', { minimumFractionDigits: 3, maximumFractionDigits: 3 })} ${currency}`;
};

/** Version courte pour les tuiles (17 440,200 -> 17,4 k). */
export const formatCompact = (value: string | number, currency = 'TND') => {
  const n = typeof value === 'number' ? value : parseFloat(value || '0');
  if (Number.isNaN(n)) return `0 ${currency}`;
  if (Math.abs(n) >= 1000) {
    return `${(n / 1000).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} k${currency}`;
  }
  return `${n.toLocaleString('fr-FR', { maximumFractionDigits: 0 })} ${currency}`;
};

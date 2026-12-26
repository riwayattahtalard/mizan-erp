// Couleurs et libellés des passages (statuts) — partagés par le calendrier et l'affectation.
export const STATUS_COLORS: Record<string, string> = {
  planned: '#2563eb',      // bleu — Planifié
  in_progress: '#ea580c',  // orange — En cours
  done: '#16a34a',         // vert — Terminé
  cancelled: '#dc2626',    // rouge — Annulé
}

export const STATUS_LABELS: Record<string, string> = {
  planned: 'Planifié',
  in_progress: 'En cours',
  done: 'Terminé',
  cancelled: 'Annulé',
}

export const statusColor = (status?: string) => STATUS_COLORS[status || 'planned'] || '#6b7280'

// Ordre d'affichage pour la légende.
export const STATUS_ORDER = ['planned', 'in_progress', 'done', 'cancelled'] as const

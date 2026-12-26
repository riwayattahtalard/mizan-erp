// Extraction du message d'erreur d'une réponse DRF.
//
// Le backend répond selon les cas :
//   { detail: "..." }                     → permissions, 404, auth
//   { non_field_errors: ["..."] }         → ValidationError de sérialiseur
//   { champ: ["..."] }                    → erreur de champ
//   "texte brut"                          → rare (erreur serveur)
//
// Sans ce tri, un refus d'abonnement (ValidationError au login) s'afficherait
// derrière un « Identifiants incorrects » trompeur.

export function apiErrorMessage(error: any, fallback: string): string {
  if (!error?.response) {
    return 'Serveur injoignable. Vérifiez votre connexion.';
  }
  const data = error.response.data;
  if (!data) return fallback;
  if (typeof data === 'string') return data;
  if (typeof data.detail === 'string') return data.detail;

  const firstList = (value: unknown): string | null =>
    Array.isArray(value) && typeof value[0] === 'string' ? value[0] : null;

  const nonField = firstList(data.non_field_errors);
  if (nonField) return nonField;

  for (const value of Object.values(data)) {
    const message = firstList(value) || (typeof value === 'string' ? value : null);
    if (message) return message;
  }
  return fallback;
}

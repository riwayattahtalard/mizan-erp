// Formatage des dates selon la langue de l'application (i18n), pas celle du
// navigateur : toujours JJ/MM/AAAA (en-GB pour l'anglais, pas le format US
// 12/30/2026), noms de mois dans la langue. À utiliser partout à la place
// de `new Date(x).toLocaleDateString()`.
import i18n from '../i18n'

const localeFor = (lang?: string): string =>
  (lang || i18n.language || 'fr').startsWith('fr') ? 'fr-FR' : 'en-GB'

type DateInput = string | number | Date | null | undefined

const toDate = (value: DateInput): Date | null => {
  if (value === null || value === undefined || value === '') return null
  const d = value instanceof Date ? value : new Date(value)
  return isNaN(d.getTime()) ? null : d
}

/** Date courte : 30/12/2026, quelle que soit la langue. */
export const formatDate = (value: DateInput): string => {
  const d = toDate(value)
  return d ? d.toLocaleDateString(localeFor()) : ''
}

/** Date + heure selon la langue : 30/12/2026 14:05 (fr) ou 12/30/2026, 2:05 PM (en). */
export const formatDateTime = (value: DateInput): string => {
  const d = toDate(value)
  return d
    ? d.toLocaleString(localeFor(), {
        year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit',
      })
    : ''
}

/** Heure seule selon la langue : 14:05 (fr) ou 2:05 PM (en). */
export const formatTime = (value: DateInput): string => {
  const d = toDate(value)
  return d ? d.toLocaleTimeString(localeFor(), { hour: '2-digit', minute: '2-digit' }) : ''
}

/** Jour/mois court (fils de discussion) : 30/12 (fr) ou 12/30 (en). */
export const formatDayMonth = (value: DateInput): string => {
  const d = toDate(value)
  return d ? d.toLocaleDateString(localeFor(), { day: '2-digit', month: '2-digit' }) : ''
}

/** Date longue : 30 décembre 2026 (fr) ou December 30, 2026 (en). */
export const formatDateLong = (value: DateInput): string => {
  const d = toDate(value)
  return d
    ? d.toLocaleDateString(localeFor(), { year: 'numeric', month: 'long', day: 'numeric' })
    : ''
}

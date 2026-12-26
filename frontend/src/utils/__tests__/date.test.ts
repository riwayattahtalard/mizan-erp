/**
 * Les dates suivent la langue de l'application (i18n), pas celle du navigateur :
 * un compte en français doit lire 30/12/2026 même sur un poste configuré en
 * anglais. On pilote donc `i18n.language` et on vérifie les deux locales.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest'

// `utils/date` lit `i18n.language` à chaque appel : un objet mutable suffit.
// `vi.hoisted` est nécessaire car `vi.mock` est remonté en haut du fichier.
const i18nMock = vi.hoisted(() => ({ language: 'fr' }))
vi.mock('../../i18n', () => ({ default: i18nMock }))

import {
  formatDate,
  formatDateTime,
  formatTime,
  formatDayMonth,
  formatDateLong,
} from '../date'

const REFERENCE = new Date(2026, 11, 30, 14, 5)

beforeEach(() => {
  i18nMock.language = 'fr'
})

describe('formatDate', () => {
  it('utilise le format français par défaut', () => {
    expect(formatDate(REFERENCE)).toBe('30/12/2026')
  })

  it('garde JJ/MM/AAAA quand la langue est en', () => {
    i18nMock.language = 'en'
    expect(formatDate(REFERENCE)).toBe('30/12/2026')
  })

  it('accepte une date ISO renvoyée par l’API', () => {
    expect(formatDate('2026-12-30')).toBe('30/12/2026')
  })
})

describe('formatDateLong', () => {
  it('écrit le mois en toutes lettres dans la langue courante', () => {
    expect(formatDateLong(REFERENCE)).toBe('30 décembre 2026')
    i18nMock.language = 'en'
    expect(formatDateLong(REFERENCE)).toBe('30 December 2026')
  })
})

describe('formatDayMonth', () => {
  it('garde jour/mois dans toutes les langues', () => {
    expect(formatDayMonth(REFERENCE)).toBe('30/12')
    i18nMock.language = 'en'
    expect(formatDayMonth(REFERENCE)).toBe('30/12')
  })
})

describe('formatTime et formatDateTime', () => {
  it('affiche l’heure sur 24 h en français', () => {
    expect(formatTime(REFERENCE)).toBe('14:05')
    expect(formatDateTime(REFERENCE)).toContain('14:05')
    expect(formatDateTime(REFERENCE)).toContain('30/12/2026')
  })

  it('affiche l’heure sur 24 h en anglais aussi', () => {
    i18nMock.language = 'en'
    expect(formatTime(REFERENCE)).toBe('14:05')
  })
})

describe('valeurs vides ou invalides', () => {
  // Beaucoup de champs date sont nullables côté API (date d'échéance, date de
  // clôture…) : le rendu doit rester vide plutôt qu'afficher "Invalid Date".
  it.each([null, undefined, '', 'pas une date'])('rend une chaîne vide pour %s', (value) => {
    expect(formatDate(value as any)).toBe('')
    expect(formatDateTime(value as any)).toBe('')
    expect(formatTime(value as any)).toBe('')
    expect(formatDayMonth(value as any)).toBe('')
    expect(formatDateLong(value as any)).toBe('')
  })
})

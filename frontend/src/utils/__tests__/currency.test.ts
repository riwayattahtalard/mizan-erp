/**
 * Formatage du dinar tunisien. Le millime (3 décimales) est l'unité légale :
 * toute troncature à 2 décimales fausserait les totaux de facture.
 */
import { describe, it, expect } from 'vitest'

import { formatDT } from '../currency'

describe('formatDT', () => {
  it('affiche systématiquement les trois décimales (millimes)', () => {
    expect(formatDT(0)).toBe('0,000 DT')
    expect(formatDT(5)).toBe('5,000 DT')
    expect(formatDT(12.5)).toBe('12,500 DT')
    expect(formatDT(0.019)).toBe('0,019 DT')
  })

  it('sépare les milliers par une espace', () => {
    expect(formatDT(1234.567)).toBe('1 234,567 DT')
    expect(formatDT(1000000)).toBe('1 000 000,000 DT')
    expect(formatDT(999)).toBe('999,000 DT')
  })

  it('place le signe moins devant le montant, pas devant le séparateur', () => {
    expect(formatDT(-1234.567)).toBe('-1 234,567 DT')
    expect(formatDT(-0.5)).toBe('-0,500 DT')
  })

  it('accepte les montants sous forme de chaîne (réponses API en Decimal)', () => {
    expect(formatDT('1234.567')).toBe('1 234,567 DT')
    expect(formatDT('0.019')).toBe('0,019 DT')
  })

  it('retombe sur zéro pour les valeurs absentes ou non numériques', () => {
    expect(formatDT(null)).toBe('0,000 DT')
    expect(formatDT(undefined)).toBe('0,000 DT')
    expect(formatDT('pas un nombre')).toBe('0,000 DT')
    expect(formatDT(Infinity)).toBe('0,000 DT')
  })

  it('arrondit au millime le plus proche', () => {
    expect(formatDT(1.23456)).toBe('1,235 DT')
    expect(formatDT(1.23444)).toBe('1,234 DT')
  })
})

/**
 * Accès aux pages selon les sections : miroir de HasModuleAccess côté API.
 *
 * Une page autorisée ici mais refusée par l'API s'ouvre en erreur ; l'inverse
 * cache un écran auquel l'utilisateur a droit. Les cas ci-dessous sont ceux
 * où les deux côtés divergeaient.
 */
import { describe, it, expect } from 'vitest'
import { canAccessHref, hasModule, landingHref } from '../modules'

const restreint = (modules: string[], extra: Record<string, unknown> = {}) => ({
  allowed_modules: modules,
  is_module_admin: false,
  is_company_admin: false,
  ...extra,
})

describe('canAccessHref', () => {
  it("garde la page Activités par le tableau de bord, dont elle lit l'API", () => {
    expect(canAccessHref(restreint(['billing']), '/activities')).toBe(false)
    expect(canAccessHref(restreint(['dashboard']), '/activities')).toBe(true)
  })

  it('ouvre les contrats à la fiche client comme à la facturation', () => {
    for (const mod of ['contacts', 'companies', 'billing']) {
      expect(canAccessHref(restreint([mod]), '/contrats')).toBe(true)
    }
    expect(canAccessHref(restreint(['planning']), '/contrats')).toBe(false)
  })

  it('distingue Entreprises (personnes morales) de Contacts (tout le portefeuille)', () => {
    const entreprises = restreint(['companies'])
    expect(canAccessHref(entreprises, '/entreprises')).toBe(true)
    expect(canAccessHref(entreprises, '/entreprises/12')).toBe(true)
    expect(canAccessHref(entreprises, '/particuliers')).toBe(false)
    expect(canAccessHref(entreprises, '/contacts')).toBe(false)

    const contacts = restreint(['contacts'])
    expect(canAccessHref(contacts, '/entreprises')).toBe(true)
    expect(canAccessHref(contacts, '/particuliers')).toBe(true)
  })

  it('ouvre les rapports au tableau de bord comme aux analyses', () => {
    expect(canAccessHref(restreint(['dashboard']), '/rapports')).toBe(true)
    expect(canAccessHref(restreint(['analytics']), '/rapports')).toBe(true)
    expect(canAccessHref(restreint(['billing']), '/rapports')).toBe(false)
  })

  it('réserve le paramétrage aux administrateurs de la société', () => {
    // Compte non restreint mais pas administrateur : toutes les sections,
    // pas les écrans que l'API protège par IsCompanyAdmin.
    const libre = { allowed_modules: null, is_module_admin: true, is_company_admin: false }
    const admin = { allowed_modules: null, is_module_admin: true, is_company_admin: true }
    for (const href of ['/tarifs', '/champs-personnalises', '/automatisations']) {
      expect(canAccessHref(restreint(['billing']), href)).toBe(false)
      expect(canAccessHref(libre, href)).toBe(false)
      expect(canAccessHref(admin, href)).toBe(true)
    }
    expect(canAccessHref(libre, '/billing')).toBe(true)
  })

  it("laisse les pages personnelles ouvertes à tous", () => {
    expect(canAccessHref(restreint([]), '/profile')).toBe(true)
    expect(canAccessHref(restreint([]), '/mon-espace')).toBe(true)
  })
})

describe('hasModule', () => {
  it("suffit d'une section parmi celles demandées", () => {
    expect(hasModule(restreint(['crm']), 'billing', 'crm')).toBe(true)
    expect(hasModule(restreint(['crm']), 'billing')).toBe(false)
  })

  it('accorde tout à un compte non restreint', () => {
    expect(hasModule({ allowed_modules: null }, 'accounting')).toBe(true)
  })
})

describe('landingHref', () => {
  it("n'atterrit pas sur le tableau de bord quand il est interdit", () => {
    expect(landingHref(restreint(['companies']))).toBe('/entreprises')
    expect(landingHref(restreint([]))).toBe('/profile')
  })
})

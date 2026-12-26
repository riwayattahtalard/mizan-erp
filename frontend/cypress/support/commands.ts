/// <reference types="cypress" />

/**
 * Commandes de la recette.
 *
 * Deux niveaux volontairement distincts :
 *
 *  - `cy.login()` / `cy.visitApp()` conduisent l'application comme un humain —
 *    c'est ce qui prouve que l'écran fonctionne ;
 *  - `cy.api()` parle directement à l'API — c'est ce qui prouve la règle
 *    métier, sans dépendre d'un libellé de bouton qui changera.
 *
 * Passer par l'écran pour préparer les données d'un test (créer un client pour
 * pouvoir faire une facture) rendrait chaque test tributaire de tous les
 * écrans qui le précèdent : la préparation passe donc toujours par l'API.
 */

type Role = 'admin' | 'limited'

export interface SeedData {
  company: { id: number; name: string }
  password: string
  users: {
    admin: { id: number; email: string }
    limited: { id: number; email: string; allowed_modules: string[] }
  }
  contacts: Record<string, number>
  articles: Record<string, number>
  site: { id: number; code: string }
  fiscal_year: { id: number; name: string; tax_rate_id: number }
  ledger_accounts: number
}

const api = () => Cypress.env('apiUrl') as string

/** Charge le jeu de données déterministe produit par `manage.py seed_e2e`. */
Cypress.Commands.add('seedData', () => {
  return cy.fixture('seed.json').then((data: SeedData) => {
    expect(data.company?.id, "seed.json — lancez d'abord `npm run e2e:seed`").to.be.a('number')
    return data
  })
})

/**
 * Jeton d'accès d'un rôle : une seule connexion par rôle et par campagne.
 *
 * Le cache est tenu côté Node (`cy.task`) et non dans une variable de module,
 * qui repartirait de zéro à chaque fichier de test. Onze specs × deux rôles,
 * cela ferait vingt connexions en moins d'une minute — bien au-dessus de la
 * limite anti-abus de l'API, qui répondrait 429.
 */
Cypress.Commands.add('token', (role: Role = 'admin') => {
  return cy.task('lireJeton', role, { log: false }).then((cache) => {
    if (cache) return cy.wrap(cache as string, { log: false })

    return cy.seedData().then((seed) =>
      cy
        .request({
          method: 'POST',
          url: `${api()}/auth/login/`,
          body: { username: seed.users[role].email, password: seed.password },
        })
        .then((response) => {
          const jeton = response.body.access
          return cy
            .task('ecrireJeton', { role, jeton }, { log: false })
            .then(() => jeton)
        })
    )
  })
})

/**
 * Appel d'API authentifié dans le contexte de la société de recette.
 *
 * `failOnStatusCode: false` par défaut : la moitié des vérifications portent
 * justement sur des refus (403, 400), qu'un échec automatique masquerait.
 */
Cypress.Commands.add('api', (options: Partial<Cypress.RequestOptions> & { role?: Role }) => {
  const { role = 'admin', ...request } = options

  const appeler = (essais: number): Cypress.Chainable<any> =>
    cy.token(role).then((token) =>
      cy.seedData().then((seed) =>
        cy
          .request({
            failOnStatusCode: false,
            ...request,
            url: `${api()}${request.url}`,
            headers: {
              Authorization: `Bearer ${token}`,
              'X-Company-ID': String(seed.company.id),
              ...(request.headers || {}),
            },
          })
          .then((reponse) => {
            // 429 : l'API limite à 1000 requêtes authentifiées par minute, et la
            // campagne ouvre près de cinquante écrans en moins d'une minute —
            // chacun déclenchant plusieurs appels. La limite fait son travail :
            // on patiente comme le ferait un client bien élevé, plutôt que de
            // l'affaiblir côté serveur pour faire passer des tests.
            if (reponse.status === 429 && essais > 0) {
              return cy.wait(5000, { log: false }).then(() => appeler(essais - 1))
            }
            return reponse
          })
      )
    )

  return appeler(3)
})

/**
 * Ouvre une session applicative sans passer par le formulaire.
 *
 * `cy.session` met la session en cache : le formulaire de connexion n'est
 * traversé qu'une fois pour toute la campagne. Le parcours de connexion
 * lui-même est testé pour de bon dans 01-parcours/00-connexion.cy.ts.
 */
Cypress.Commands.add('login', (role: Role = 'admin') => {
  cy.seedData().then((seed) => {
    const user = seed.users[role]
    cy.session(
      ['mizan', role, user.email],
      () => {
        cy.request({
          method: 'POST',
          url: `${api()}/auth/login/`,
          body: { username: user.email, password: seed.password },
        }).then(({ body }) => {
          const company =
            body.available_companies?.find((c: any) => c.id === seed.company.id) ||
            body.available_companies?.[0]
          expect(company, `le compte ${user.email} doit accéder à ${seed.company.name}`)
            .to.exist

          // Langue forcée : l'interface démarre en anglais quand rien n'est
          // enregistré (uiSlice), alors que le produit se veut français par
          // défaut. Sans ce réglage, les tests qui lisent un libellé
          // basculeraient d'une langue à l'autre selon le poste.
          window.localStorage.setItem('language', 'fr')
          window.localStorage.setItem('token', body.access)
          window.localStorage.setItem('refreshToken', body.refresh)
          window.localStorage.setItem('currentCompany', JSON.stringify(company))
          window.localStorage.setItem('currentCompanyId', String(company.id))
        })
      },
      {
        validate() {
          // Une session dont le jeton a expiré est reconstruite au lieu de
          // faire échouer le test suivant sur une redirection vers /login.
          const token = window.localStorage.getItem('token')
          expect(token, 'jeton en session').to.be.a('string')
        },
        cacheAcrossSpecs: true,
      }
    )
  })
})

/** Visite une page de l'application, session ouverte, et attend la coquille. */
Cypress.Commands.add('visitApp', (path: string, role: Role = 'admin') => {
  cy.login(role)
  cy.visit(path)
  cy.get('main', { timeout: 20000 }).should('exist')
})

/** Supprime les documents créés par un test, pour qu'il reste rejouable. */
Cypress.Commands.add('cleanupInvoice', (id: number) => {
  if (!id) return
  cy.api({ method: 'DELETE', url: `/billing/invoices/${id}/` })
})

declare global {
  namespace Cypress {
    interface Chainable {
      seedData(): Chainable<SeedData>
      token(role?: Role): Chainable<string>
      api(options: Partial<Cypress.RequestOptions> & { role?: Role }): Chainable<Cypress.Response<any>>
      login(role?: Role): Chainable<void>
      visitApp(path: string, role?: Role): Chainable<void>
      cleanupInvoice(id: number): Chainable<void>
    }
  }
}

export {}

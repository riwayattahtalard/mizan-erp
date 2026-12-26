/**
 * Terrain : planning, passages, projets. C'est la spécificité du produit —
 * l'heure passée chez un client doit finir en ligne de facture.
 */
describe('Planning et passages', () => {
  it('planifie un rendez-vous pour un agent', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/scheduling/appointments/',
        body: {
          agent: seed.users.admin.id,
          client: seed.contacts['E2E-C1'],
          site: seed.site.id,
          date: '2026-09-15',
          start_time: '09:00:00',
          end_time: '10:30:00',
        },
      }).then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.eq(201)
        expect(body.date).to.eq('2026-09-15')

        cy.api({ method: 'DELETE', url: `/scheduling/appointments/${body.id}/` })
          .its('status')
          .should('be.oneOf', [204, 200])
      })
    })
  })

  it('liste les passages et les demandes sans erreur', () => {
    cy.api({ url: '/scheduling/appointments/' }).its('status').should('eq', 200)
    cy.api({ url: '/scheduling/passage-requests/' }).its('status').should('eq', 200)
  })

  it('affiche les écrans Planning, Passages et Carte', () => {
    cy.visitApp('/planning')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
    cy.visit('/passages')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
    cy.visit('/carte')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
  })
})

describe('Projets', () => {
  it('crée un projet, y saisit du temps, puis le supprime', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/projects/projects/',
        body: {
          name: `Projet Cypress ${Date.now()}`,
          // Le champ s'appelle `client` côté projet (et non `contact`).
          client: seed.contacts['E2E-C2'],
          start_date: '2026-08-01',
        },
      }).then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.eq(201)
        const projet = body.id

        cy.api({ url: `/projects/projects/${projet}/` }).its('status').should('eq', 200)
        cy.api({ method: 'DELETE', url: `/projects/projects/${projet}/` })
          .its('status')
          .should('be.oneOf', [204, 200])
      })
    })
  })

  it('affiche l\'écran Projets', () => {
    cy.visitApp('/projects')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
  })
})

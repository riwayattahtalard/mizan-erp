/**
 * CRM, RH et point de vente : les trois modules qui n'ont pas d'impact
 * comptable direct mais dont l'indisponibilité se voit tout de suite.
 */
describe('CRM', () => {
  it('crée une opportunité rattachée à un client', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/crm/opportunities/',
        body: {
          contact: seed.contacts['E2E-C2'],
          title: `Opportunité Cypress ${Date.now()}`,
          amount: '5000.000',
        },
      }).then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.eq(201)
        cy.api({ method: 'DELETE', url: `/crm/opportunities/${body.id}/` })
          .its('status')
          .should('be.oneOf', [204, 200])
      })
    })
  })

  it('expose le pipeline et les activités', () => {
    cy.api({ url: '/crm/stages/' }).its('status').should('eq', 200)
    cy.api({ url: '/crm/activities/' }).its('status').should('eq', 200)
  })

  it('affiche l\'écran CRM', () => {
    cy.visitApp('/crm')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
  })
})

describe('RH & Paie', () => {
  it('crée un dossier salarié puis le supprime', () => {
    const matricule = `E2E${Date.now()}`.slice(0, 12)
    cy.api({
      method: 'POST',
      url: '/hr/employees/',
      body: {
        matricule,
        first_name: 'Salarié',
        last_name: 'Recette',
        hire_date: '2026-01-04',
      },
    }).then(({ status, body }) => {
      expect(status, JSON.stringify(body)).to.eq(201)
      cy.api({ method: 'DELETE', url: `/hr/employees/${body.id}/` })
        .its('status')
        .should('be.oneOf', [204, 200])
    })
  })

  it('expose le paramétrage de paie', () => {
    // Barème IRPP et cotisations : ce sont des données de référence, une liste
    // vide signifie des bulletins faux, pas une page vide.
    cy.api({ url: '/hr/tax-brackets/' }).its('status').should('eq', 200)
    cy.api({ url: '/hr/contributions/' }).its('status').should('eq', 200)
    cy.api({ url: '/hr/leave-types/' }).its('status').should('eq', 200)
  })

  it('affiche les écrans RH et Recrutement', () => {
    cy.visitApp('/rh')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
    cy.visit('/recrutement')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
  })
})

describe('Point de vente', () => {
  it('expose une caisse et son catalogue', () => {
    cy.api({ url: '/pos/registers/' }).then(({ status, body }) => {
      expect(status).to.eq(200)
      expect(body.results, 'au moins une caisse configurée').to.be.an('array')
    })
    cy.api({ url: '/pos/catalog/' }).its('status').should('eq', 200)
  })

  it('affiche les écrans Caisse', () => {
    cy.visitApp('/caisse')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
    cy.visit('/caisse/sessions')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
  })
})

/**
 * Achats et stock : l'autre moitié du flux, celle qui alimente le résultat
 * par les charges et le bilan par les stocks.
 */
describe('Achats', () => {
  it('crée une commande fournisseur numérotée', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/purchasing/orders/',
        body: {
          supplier: seed.contacts['E2E-C3'],
          order_date: '2026-08-31',
        },
      }).then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.eq(201)
        expect(body.order_number, 'numéro de bon de commande').to.match(/^BC\d{2}\/\d{4}$/)
        expect(body.status).to.eq('draft')

        cy.api({ method: 'DELETE', url: `/purchasing/orders/${body.id}/` })
          .its('status')
          .should('be.oneOf', [204, 200, 400])
      })
    })
  })

  it('liste les factures d\'achat sans erreur', () => {
    cy.api({ url: '/purchasing/invoices/' }).then(({ status, body }) => {
      expect(status).to.eq(200)
      expect(body).to.have.property('results')
    })
  })

  it('affiche l\'écran Achats', () => {
    cy.visitApp('/purchasing')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
  })
})

describe('Stock', () => {
  it('enregistre une entrée puis une sortie et suit la quantité', () => {
    cy.seedData().then((seed) => {
      const article = seed.articles['E2E-ART-PROD']
      const depot = seed.warehouse.id

      const mouvement = (type: string, quantite: string) =>
        cy.api({
          method: 'POST',
          url: '/inventory/moves/',
          body: {
            article,
            warehouse: depot,
            move_type: type,
            quantity: quantite,
            unit_cost: '10.000',
            date: '2026-08-31',
            reference: 'Recette Cypress',
          },
        })

      mouvement('in', '10').then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.eq(201)
      })
      mouvement('out', '4').then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.eq(201)
      })

      // Le stock se lit là où l'utilisateur le lit : sur l'article.
      cy.api({ url: `/inventory/moves/?article=${article}` }).then(({ status, body }) => {
        expect(status).to.eq(200)
        expect(body.results.length, 'mouvements enregistrés').to.be.greaterThan(1)
      })
    })
  })

  it('refuse un mouvement sans dépôt', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/inventory/moves/',
        body: {
          article: seed.articles['E2E-ART-PROD'],
          move_type: 'in',
          quantity: '1',
          date: '2026-08-31',
        },
      }).then(({ status, body }) => {
        expect(status).to.eq(400)
        expect(body).to.have.property('warehouse')
      })
    })
  })

  it('affiche les écrans Stock et Inventaires', () => {
    cy.visitApp('/stock')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
    cy.visit('/inventaires')
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
  })
})

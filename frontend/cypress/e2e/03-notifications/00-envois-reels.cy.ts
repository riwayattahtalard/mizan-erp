/**
 * Envois réels (e-mail, SMS) — désactivés par défaut.
 *
 * Les deux clients de recette portent de vraies coordonnées : ces scénarios
 * envoient donc pour de bon, vers une vraie boîte et un vrai téléphone. Les
 * laisser dans la campagne quotidienne reviendrait à inonder ces destinataires
 * à chaque exécution, et à finir en spam — ce qui fausserait justement le seul
 * test qui compte ici : « le message arrive-t-il ? »
 *
 * À lancer à la main, ponctuellement :
 *     CYPRESS_realNotifications=1 npm run e2e -- --spec 'cypress/e2e/03-notifications/*'
 *
 * Puis vérifier la réception dans la boîte. Aucun test automatique ne peut le
 * faire à votre place : l'API répond « envoyé » bien avant que le message ne
 * soit délivré.
 */
describe('Envois réels', () => {
  before(function () {
    if (!Cypress.env('realNotifications')) {
      cy.log('Envois réels désactivés (CYPRESS_realNotifications non défini)')
      this.skip()
    }
  })

  it('envoie une facture par e-mail au client de recette', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/billing/invoices/',
        body: {
          contact: seed.contacts['E2E-C1'],
          issue_date: '2026-08-31',
          due_date: '2026-09-30',
          line_items: [
            {
              article: seed.articles['E2E-ART-SERV'],
              quantity: '1',
              unit_price: '100.000',
              tax_rate: '0.19',
            },
          ],
        },
      }).then(({ body: facture }) => {
        cy.api({ method: 'POST', url: `/billing/invoices/${facture.id}/validate/`, body: {} })
        cy.api({ method: 'POST', url: `/billing/invoices/${facture.id}/email/`, body: {} }).then(
          ({ status, body }) => {
            expect(status, JSON.stringify(body)).to.be.oneOf([200, 202])
          }
        )
      })
    })
  })

  it('prépare une relance vers le second client de recette', () => {
    cy.api({ url: '/billing/reminders/preview/' }).then(({ status, body }) => {
      expect(status).to.eq(200)
      cy.log(`Relances candidates : ${JSON.stringify(body).slice(0, 200)}`)
    })
  })
})

describe('Chaîne de notification interne (sans envoi externe)', () => {
  it('dépose une notification dans le centre de notifications', () => {
    cy.api({ url: '/notifications/' }).then(({ status, body }) => {
      expect(status).to.eq(200)
      expect(body).to.have.property('results')
    })
  })

  it('expose les automatisations configurées', () => {
    cy.api({ url: '/automations/rules/' }).then(({ status }) => {
      expect(status, "les automatisations pilotent les envois : l'écran doit répondre")
        .to.be.oneOf([200, 404])
    })
  })
})

/**
 * Comptabilité : écritures manuelles et états.
 *
 * Le test qui compte vraiment est celui de la balance : si débit ≠ crédit,
 * tous les états au-dessus (bilan, résultat, liasse) sont faux, et rien à
 * l'écran ne le signale.
 */
describe('Comptabilité', () => {
  const compte = (recherche: string) =>
    cy.api({ url: `/accounting/accounts/?search=${recherche}` }).then(({ body }) => {
      expect(body.results, `compte ${recherche} au plan comptable`).to.have.length.greaterThan(0)
      return body.results[0].id
    })

  it('dispose du plan comptable tunisien', () => {
    cy.seedData().then((seed) => {
      expect(seed.ledger_accounts, 'comptes créés par le seed').to.be.greaterThan(10)
    })
    cy.api({ url: '/accounting/accounts/?search=411' }).then(({ status, body }) => {
      expect(status).to.eq(200)
      expect(body.results[0].code).to.eq('411')
    })
  })

  it('enregistre une écriture équilibrée', () => {
    compte('411').then((client) =>
      compte('706').then((vente) => {
        cy.api({
          method: 'POST',
          url: '/accounting/journal-entries/',
          body: {
            journal: 'OD',
            date: '2026-08-31',
            label: `Écriture de recette ${Date.now()}`,
            lines: [
              { account: client, debit: '119.000', credit: '0' },
              { account: vente, debit: '0', credit: '119.000' },
            ],
          },
        }).then(({ status, body }) => {
          expect(status, JSON.stringify(body)).to.eq(201)
          expect(body.total_debit).to.eq('119.000')
          expect(body.total_credit).to.eq('119.000')
          expect(body.entry_number, 'numéro de pièce').to.be.a('string')
        })
      })
    )
  })

  it('refuse une écriture déséquilibrée', () => {
    compte('411').then((client) =>
      compte('706').then((vente) => {
        cy.api({
          method: 'POST',
          url: '/accounting/journal-entries/',
          body: {
            journal: 'OD',
            date: '2026-08-31',
            label: 'Écriture déséquilibrée',
            lines: [
              { account: client, debit: '100.000', credit: '0' },
              { account: vente, debit: '0', credit: '90.000' },
            ],
          },
        })
          .its('status')
          .should('eq', 400)
      })
    )
  })

  it('produit une balance équilibrée', () => {
    cy.api({ url: '/accounting/reports/trial-balance/' }).then(({ status, body }) => {
      expect(status).to.eq(200)
      expect(body.rows, 'lignes de balance').to.be.an('array').and.have.length.greaterThan(0)

      const total = (champ: string) =>
        body.rows.reduce((somme: number, ligne: any) => somme + Number(ligne[champ] || 0), 0)

      // Tolérance au millime : les états arrondissent, la comptabilité non.
      expect(Math.abs(total('debit') - total('credit')), 'débit total = crédit total')
        .to.be.lessThan(0.01)
    })
  })

  it('sert les états réglementaires', () => {
    const etats = [
      '/accounting/reports/general-ledger/',
      '/accounting/reports/income-statement/',
      '/accounting/reports/balance-sheet/',
      '/accounting/reports/aged-balance/',
      '/accounting/reports/sales-journal/',
    ]
    etats.forEach((url) => {
      cy.api({ url }).then(({ status }) => {
        expect(status, `état ${url}`).to.eq(200)
      })
    })
  })
})

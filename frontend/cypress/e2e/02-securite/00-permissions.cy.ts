/**
 * Permissions par section.
 *
 * Le compte restreint n'a que « Tableau de bord » et « Clients ». Deux
 * vérifications distinctes, et les deux comptent : le menu ne doit pas
 * proposer ce qui est interdit, et l'API doit refuser même si l'on tape l'URL
 * à la main. Cacher sans refuser n'est pas une permission, c'est un décor.
 */
describe('Compte restreint', () => {
  it('ne voit dans le menu que ses sections', () => {
    cy.visitApp('/contacts', 'limited')

    cy.get('nav').first().within(() => {
      cy.contains('Clients').should('exist')
      // Sections interdites : absentes du menu.
      cy.contains('Comptabilité').should('not.exist')
      cy.contains('RH & Paie').should('not.exist')
      cy.contains('Achats').should('not.exist')
    })
  })

  it('est redirigé s\'il ouvre une section interdite à l\'URL', () => {
    cy.login('limited')
    cy.visit('/accounting')
    cy.location('pathname', { timeout: 15000 }).should('not.eq', '/accounting')
  })

  it('se voit refuser l\'API des sections interdites', () => {
    const interdits = [
      '/accounting/accounts/',
      '/hr/employees/',
      '/purchasing/orders/',
      '/billing/invoices/',
    ]
    interdits.forEach((url) => {
      cy.api({ url, role: 'limited' }).then(({ status }) => {
        expect(status, `${url} doit être refusé au compte restreint`).to.eq(403)
      })
    })
  })

  it('ne voit que les clients qui lui sont assignés', () => {
    // Le rôle « user » ne donne pas accès à tout le répertoire : il ne voit que
    // les fiches qui lui sont assignées ou qu'il a créées. Le jeu de données
    // lui en assigne exactement une — les deux autres doivent rester
    // invisibles, y compris à l'unité.
    cy.seedData().then((seed) => {
      cy.api({ url: '/contacts/', role: 'limited' }).then(({ status, body }) => {
        expect(status).to.eq(200)
        const ids = body.results.map((c: any) => c.id)
        expect(ids, 'son client assigné').to.include(seed.contacts['E2E-C1'])
        expect(ids, 'client non assigné').to.not.include(seed.contacts['E2E-C2'])
        expect(ids, 'client non assigné').to.not.include(seed.contacts['E2E-C3'])
      })

      cy.api({ url: `/contacts/${seed.contacts['E2E-C3']}/`, role: 'limited' })
        .its('status')
        .should('be.oneOf', [403, 404])
    })
  })

  it('ne peut pas supprimer un client hors de son périmètre', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'DELETE',
        url: `/contacts/${seed.contacts['E2E-C3']}/`,
        role: 'limited',
      }).then(({ status }) => {
        // 404 autant que 403 : la fiche n'existe pas *pour lui*. L'essentiel
        // est qu'elle soit toujours là après coup.
        expect(status, 'suppression refusée').to.be.oneOf([403, 404, 405])
      })

      cy.api({ url: `/contacts/${seed.contacts['E2E-C3']}/` })
        .its('status')
        .should('eq', 200)
    })
  })
})

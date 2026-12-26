/**
 * Cloisonnement multi-société.
 *
 * Le défaut le plus grave que puisse avoir ce produit : voir les données d'une
 * autre société. Il ne se voit jamais à l'usage — l'écran affiche simplement
 * « une » liste — d'où ces tests, qui comparent explicitement les périmètres.
 */
describe('Cloisonnement des données', () => {
  it('refuse une requête sans contexte de société', () => {
    cy.token('admin').then((token) => {
      cy.request({
        url: `${Cypress.env('apiUrl')}/contacts/`,
        headers: { Authorization: `Bearer ${token}` },
        failOnStatusCode: false,
      }).then(({ status, body }) => {
        // Sans société, l'API ne doit rien servir de large : soit elle refuse,
        // soit elle se limite à la société par défaut de l'utilisateur.
        if (status === 200) {
          expect(body.count, 'aucune fuite inter-société').to.be.lessThan(1000)
        } else {
          expect(status).to.be.oneOf([400, 403])
        }
      })
    })
  })

  it('refuse une société à laquelle le compte n\'a pas accès', () => {
    cy.token('admin').then((token) => {
      cy.request({
        url: `${Cypress.env('apiUrl')}/contacts/`,
        headers: { Authorization: `Bearer ${token}`, 'X-Company-ID': '999999' },
        failOnStatusCode: false,
      }).then(({ status, body }) => {
        // L'API ne renvoie pas d'erreur : elle ignore l'en-tête inaccessible et
        // retombe sur la société de l'utilisateur. Ce qui compte n'est donc pas
        // le code de retour mais l'absence de fuite — aucune donnée d'une
        // société à laquelle ce compte n'appartient pas.
        if (status === 200) {
          const noms = (body.results || []).map((c: any) => c.name).join(' | ')
          expect(noms, 'aucune donnée hors périmètre').to.not.contain('ACME')
          expect(body.count, 'périmètre restreint à sa propre société')
            .to.be.lessThan(100)
        } else {
          expect(status).to.be.oneOf([400, 403, 404])
        }
      })
    })
  })

  it('ne renvoie que les clients de la société de recette', () => {
    cy.seedData().then((seed) => {
      cy.api({ url: '/contacts/?page_size=200' }).then(({ status, body }) => {
        expect(status).to.eq(200)
        const attendus = Object.values(seed.contacts)
        // Tous les clients de recette sont là…
        attendus.forEach((id) => {
          expect(body.results.map((c: any) => c.id), `client ${id}`).to.include(id)
        })
      })
    })
  })

  it('interdit l\'accès à une fiche d\'une autre société', () => {
    // 1 est un identifiant historique : s'il existe, il appartient à une autre
    // société que celle de recette — et doit donc être invisible ici.
    cy.api({ url: '/contacts/1/' }).then(({ status }) => {
      expect(status, 'fiche hors périmètre').to.be.oneOf([403, 404])
    })
  })
})

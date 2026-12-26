/**
 * Répertoire clients : la première brique dont dépendent la facturation, les
 * sites, le CRM et la comptabilité auxiliaire.
 */
describe('Clients', () => {
  beforeEach(() => {
    cy.login('admin')
  })

  it('affiche les clients de la société de recette', () => {
    cy.visit('/contacts')
    // On cherche, comme le ferait l'utilisateur, au lieu de compter sur la
    // position dans la liste : le répertoire grossit à chaque campagne et la
    // fiche attendue finissait hors de la zone visible d'un conteneur à
    // défilement — un échec qui ne disait rien du produit.
    cy.get('main input[type="text"]', { timeout: 20000 }).first().type('Utilisateur Demo')
    cy.contains('Utilisateur Demo', { timeout: 20000 }).should('exist')

    cy.get('main input[type="text"]').first().clear().type('Recette Automatisée')
    cy.contains('Recette Automatisée', { timeout: 20000 }).should('exist')
  })

  it('crée, retrouve puis supprime un client', () => {
    const marqueur = Date.now()
    const nom = `Client Cypress ${marqueur}`

    cy.api({
      method: 'POST',
      url: '/contacts/',
      body: {
        name: nom,
        client_type: 'particulier',
        is_customer: true,
        // L'adresse est unique par société : la réutiliser ferait échouer la
        // deuxième exécution avec un doublon, pas avec un vrai défaut.
        email: `cypress-${marqueur}@rockstar.test`,
        phone: '+21620000001',
        city: 'Tunis',
      },
    }).then((creation) => {
      expect(creation.status, JSON.stringify(creation.body)).to.eq(201)
      const id = creation.body.id

      // Le client créé par l'API doit être visible à l'écran : c'est ce
      // chaînon — recherche côté serveur, rendu côté client — qui casse.
      cy.visit('/contacts')
      // Premier champ texte de la page : la barre de recherche. Cibler le
      // placeholder rendrait le test dépendant de la langue de l'interface.
      cy.get('main input[type="text"]').first().type(nom)
      cy.contains(nom, { timeout: 20000 }).should('be.visible')

      cy.api({ method: 'DELETE', url: `/contacts/${id}/` }).its('status').should('be.oneOf', [204, 200])
    })
  })

  it('refuse un client sans nom', () => {
    cy.api({ method: 'POST', url: '/contacts/', body: { client_type: 'particulier' } })
      .then((reponse) => {
        expect(reponse.status).to.eq(400)
        expect(reponse.body).to.have.property('name')
      })
  })

  it('conserve les coordonnées réelles des clients de recette', () => {
    // Ces deux fiches servent aux tests d'envoi (e-mail, SMS) : si leurs
    // coordonnées bougent, les scénarios de notification testent dans le vide.
    cy.seedData().then((seed) => {
      cy.api({ url: `/contacts/${seed.contacts['E2E-C1']}/` }).then(({ status, body }) => {
        expect(status).to.eq(200)
        expect(body.email).to.eq('client1@exemple.tn')
        expect(body.phone).to.contain('27435305')
      })
      cy.api({ url: `/contacts/${seed.contacts['E2E-C2']}/` }).then(({ status, body }) => {
        expect(status).to.eq(200)
        expect(body.email).to.eq('client2@exemple.tn')
        expect(body.phone).to.contain('96843894')
      })
    })
  })
})

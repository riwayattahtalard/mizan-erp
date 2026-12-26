/**
 * Écrans issus du dédoublonnage : contrats (qui n'avaient pas d'écran),
 * saisie des comptes de trésorerie (la prévision la réclamait sans formulaire)
 * et préférences de notification (deux sources qui se contredisaient).
 *
 * Tout se passe sur le client fictif E2E-C3 : aucun envoi, aucune donnée réelle.
 */
describe('Contrats, trésorerie et notifications', () => {
  it('affiche un contrat et ses prestations, dans la liste et sur la fiche client', () => {
    cy.seedData().then((seed) => {
      const client = seed.contacts['E2E-C3']
      const objet = `Contrat Cypress ${Date.now()}`

      cy.api({
        method: 'POST',
        url: '/contracts/',
        body: {
          contact: client,
          title: objet,
          start_date: '2026-01-01',
          end_date: '2026-12-31',
          lines: [{ article: seed.articles['E2E-ART-SERV'], quantity: '3', unit_price: '100.500' }],
        },
      }).then((creation) => {
        expect(creation.status, JSON.stringify(creation.body)).to.eq(201)
        // Référence attribuée et total calculé depuis les lignes.
        expect(creation.body.contract_number).to.match(/^CTR\d{2}\/\d{4}$/)
        expect(parseFloat(creation.body.total_value)).to.eq(301.5)
        const id = creation.body.id

        cy.visitApp('/contrats')
        cy.contains('h1', 'Contrats').should('be.visible')
        cy.get('main input[placeholder^="Rechercher"]').type(objet)
        cy.contains('tr', objet, { timeout: 20000 }).should('be.visible').click()
        // L'éditeur s'ouvre sur la ligne de prestation enregistrée.
        cy.contains('Prestations').should('be.visible')
        cy.contains('Total HT').should('contain.text', '301')

        cy.visit(`/contacts/${client}`)
        cy.contains('h3', 'Contrats', { timeout: 20000 }).should('be.visible')
        cy.contains(objet).should('be.visible')

        cy.api({ method: 'DELETE', url: `/contracts/${id}/` }).its('status').should('eq', 204)
      })
    })
  })

  it('saisit un compte de trésorerie depuis la prévision', () => {
    const libelle = `Compte Cypress ${Date.now()}`
    cy.visitApp('/accounting?tab=cashflow')
    cy.contains('h3', 'Comptes de trésorerie', { timeout: 30000 }).should('be.visible')
    cy.get('input[placeholder^="Libellé (BIAT"]').type(libelle)
    cy.get('input[placeholder="Solde"]').type('12500')
    cy.contains('button', 'Ajouter le compte').click()
    cy.contains('li', libelle, { timeout: 20000 }).scrollIntoView().should('be.visible')

    cy.api({ method: 'GET', url: '/accounting/cash-accounts/' }).then((r) => {
      const comptes = r.body.results ?? r.body
      const compte = comptes.find((c: any) => c.name === libelle)
      expect(compte, 'compte créé').to.exist
      cy.api({ method: 'DELETE', url: `/accounting/cash-accounts/${compte.id}/` })
        .its('status').should('eq', 204)
    })
  })

  it('règle les notifications : canaux pour la personne, sujets pour la société', () => {
    cy.visitApp('/settings')
    cy.get('input[name="email_notifications"]', { timeout: 20000 }).should('exist')
    // Plus de réglage factice : ni SMS ni fréquence de digest.
    cy.get('input[name="sms_notifications"]').should('not.exist')
    cy.get('select[name="notification_frequency"]').should('not.exist')
    cy.contains('h2', 'Notifications de Rock Star Games').should('be.visible')

    cy.api({ method: 'GET', url: '/notification-settings/my_settings/' }).then((r) => {
      expect(r.status).to.eq(200)
      expect(r.body).to.not.have.property('email_enabled')
      expect(r.body).to.have.property('quiet_hours_enabled')
    })
  })
})

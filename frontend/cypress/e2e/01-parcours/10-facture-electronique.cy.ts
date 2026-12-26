/**
 * Facture électronique El Fatoora, en mode simulation (aucun envoi à TTN).
 *
 * Le parcours complet passe par l'écran : aperçu relu depuis le XML,
 * confirmation, signature, dépôt, verdict, documents archivés. Les règles qui
 * ne dépendent pas d'un bouton (empreinte exigée, PDF signé) sont vérifiées
 * par l'API.
 */
describe('Facture électronique (simulation)', () => {
  let invoiceId: number

  before(() => {
    cy.api({ method: 'PATCH', url: '/billing/einvoice/config/', body: {
      is_enabled: true, environment: 'simulation', signer_type: 'pkcs12',
      signature_level: 'B', archive_level: 'B',
    } }).its('status').should('eq', 200)
    cy.api({ method: 'POST', url: '/billing/einvoice/config/certificate/', body: { demo: true } })
      .its('status').should('eq', 200)

    cy.seedData().then((seed) => {
      cy.api({ method: 'POST', url: '/billing/invoices/', body: {
        contact: seed.contacts['E2E-C1'], issue_date: '2026-09-01', due_date: '2026-10-01',
        line_items: [{ description: 'Contrat de maintenance — septembre', quantity: '1.000',
          unit_price: '250.000', tax_rate: '0.19' }],
      } }).then((created) => {
        expect(created.status, JSON.stringify(created.body)).to.eq(201)
        invoiceId = created.body.id
        cy.api({ method: 'POST', url: `/billing/invoices/${invoiceId}/validate/` })
          .its('status').should('eq', 200)
      })
    })
  })

  it('refuse un dépôt sans aperçu confirmé (empreinte manquante)', () => {
    cy.api({ method: 'POST', url: `/billing/einvoice/invoices/${invoiceId}/submit/`, body: {} })
      .its('status').should('eq', 400)
  })

  it('signe et dépose depuis la fiche facture, puis obtient le verdict', () => {
    cy.login()
    cy.visitApp(`/billing/invoices/${invoiceId}`)
    cy.contains('Facture électronique').should('be.visible')
    cy.contains('Mode simulation').should('be.visible')

    cy.contains('button', 'Déposer sur El Fatoora').click()
    cy.contains('Vérifier avant de signer').should('be.visible')
    cy.contains('SHA-256').should('be.visible')
    cy.contains('Contrat de maintenance — septembre').should('be.visible')
    cy.contains('button', 'Signer et déposer').should('be.disabled')
    cy.contains('label', 'J’ai vérifié ce document').find('input[type=checkbox]').check()
    cy.contains('button', 'Signer et déposer').click()

    cy.contains('En attente TTN', { timeout: 30000 }).should('be.visible')
    cy.contains('button', 'Interroger TTN').click()
    cy.contains('Validée TTN', { timeout: 30000 }).should('be.visible')
    cy.contains(/SIMULATION-\d+/).should('be.visible')
    cy.contains('Documents archivés').should('be.visible')

    cy.get('button[title="Vérifier la signature"]').first().click()
    cy.contains('Signature valide', { timeout: 30000 }).should('be.visible')
  })

  it('verrouille la facture déposée et fournit un PDF signé', () => {
    cy.api({ url: `/billing/einvoice/invoices/${invoiceId}/` }).then((r) => {
      expect(r.body.status).to.eq('validated')
      expect(r.body.reference).to.match(/^SIMULATION-/)
      expect(r.body.events.map((e: any) => e.kind)).to.include.members(['signed', 'submitted', 'validated'])
    })
    cy.api({ url: `/billing/einvoice/invoices/${invoiceId}/signed-pdf/`, encoding: 'binary' }).then((r) => {
      expect(r.status).to.eq(200)
      expect(r.body.slice(0, 4)).to.eq('%PDF')
      expect(r.body).to.contain('/ByteRange')
    })
    cy.api({ method: 'POST', url: `/billing/einvoice/invoices/${invoiceId}/submit/`, body: { document_hash: 'x' } })
      .its('status').should('eq', 400)
  })
})

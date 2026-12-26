/**
 * Exports Excel et PDF de toutes les interfaces.
 *
 * Ces exports partagent un angle mort : le navigateur reçoit un fichier
 * binaire, et quand la génération échoue côté serveur, l'écran ne peut afficher
 * qu'un message générique — « rien ne se passe ». Rien ne dit lequel des trente
 * exports est cassé, ni pourquoi.
 *
 * D'où la forme de ces tests : pour chaque export on vérifie la *signature du
 * fichier* (%PDF, PK pour un ZIP ou un xlsx), pas seulement le code HTTP. Un
 * JSON d'erreur ne commence pas par %PDF, et un PDF vide non plus.
 *
 * Le cas qui a motivé la campagne : l'onglet Impayés de la comptabilité, dont
 * l'export PDF dépassait le délai d'attente dès que l'encours devenait réel
 * (plusieurs milliers de factures à mettre en page). Le test « tous les
 * rapports » ci-dessous l'aurait attrapé.
 */
describe('Exports', () => {
  /** Télécharge en binaire : `body` est alors une chaîne latin-1, octet à octet. */
  const telecharger = (url: string, options: Record<string, any> = {}) =>
    cy.api({ url, encoding: 'binary', ...options })

  const estPdf = (reponse: any, quoi: string) => {
    expect(reponse.status, `${quoi} — statut`).to.eq(200)
    expect(reponse.headers['content-type'], `${quoi} — type`).to.contain('application/pdf')
    expect(reponse.body.slice(0, 4), `${quoi} — signature de fichier`).to.eq('%PDF')
    expect(reponse.body.length, `${quoi} — taille`).to.be.greaterThan(1000)
  }

  const estClasseur = (reponse: any, quoi: string) => {
    expect(reponse.status, `${quoi} — statut`).to.eq(200)
    expect(reponse.headers['content-type'], `${quoi} — type`).to.contain('spreadsheetml')
    // Un .xlsx est un ZIP : « PK\x03\x04 ».
    expect(reponse.body.slice(0, 2), `${quoi} — signature de fichier`).to.eq('PK')
    expect(reponse.body.length, `${quoi} — taille`).to.be.greaterThan(1000)
  }

  const estArchive = (reponse: any, quoi: string) => {
    expect(reponse.status, `${quoi} — statut`).to.eq(200)
    expect(reponse.body.slice(0, 2), `${quoi} — signature de fichier`).to.eq('PK')
  }

  // ----------------------------------------------------------------------- #
  // Comptabilité : le point de rupture historique.
  // ----------------------------------------------------------------------- #
  describe('Rapports comptables', () => {
    // Les clés servies par /accounting/reports/export/, c'est-à-dire tous les
    // onglets de la comptabilité qui affichent les boutons Excel et PDF. Les
    // paramètres reproduisent ce que l'écran envoie (voir currentParams() dans
    // AccountingPage.tsx) sur une période large — celle qui fait mal.
    const periode = { date_from: '2020-01-01', date_to: '2026-12-31' }
    const rapports: { cle: string; params: Record<string, any> }[] = [
      { cle: 'vat', params: { year: 2026, month: 1 } },
      { cle: 'sales', params: periode },
      { cle: 'balance', params: periode },
      { cle: 'ledger', params: periode },
      { cle: 'entries', params: periode },
      { cle: 'income', params: periode },
      { cle: 'resultat_sce', params: periode },
      { cle: 'bilan', params: { as_of: '2026-12-31' } },
      { cle: 'aged', params: { as_of: '2026-12-31' } },
      { cle: 'partners', params: periode },
      { cle: 'tax', params: periode },
      { cle: 'rev_client', params: periode },
      { cle: 'rev_month', params: { year: 2026 } },
      // Sans période : c'est ainsi que l'écran l'appelle par défaut, et c'est
      // exactement le cas qui tombait en production.
      { cle: 'unpaid', params: {} },
    ]

    rapports.forEach(({ cle, params }) => {
      it(`exporte le rapport « ${cle} » en PDF`, () => {
        telecharger('/accounting/reports/export/', {
          qs: { report: cle, fmt: 'pdf', ...params },
        }).then((r) => estPdf(r, `rapport ${cle} en PDF`))
      })

      it(`exporte le rapport « ${cle} » en Excel`, () => {
        telecharger('/accounting/reports/export/', {
          qs: { report: cle, fmt: 'xlsx', ...params },
        }).then((r) => estClasseur(r, `rapport ${cle} en Excel`))
      })
    })

    it('refuse proprement un rapport inconnu au lieu de servir un fichier vide', () => {
      cy.api({ url: '/accounting/reports/export/', qs: { report: 'inexistant', fmt: 'pdf' } })
        .then(({ status, body }) => {
          expect(status).to.eq(400)
          expect(JSON.stringify(body)).to.contain('inexistant')
        })
    })
  })

  // ----------------------------------------------------------------------- #
  // États fiscaux et outils du cabinet.
  // ----------------------------------------------------------------------- #
  describe('États fiscaux et cabinet', () => {
    it('exporte la déclaration mensuelle en PDF', () => {
      telecharger('/accounting/reports/monthly-tax/pdf/', { qs: { year: 2026, month: 1 } })
        .then((r) => estPdf(r, 'déclaration mensuelle'))
    })

    it('exporte le fichier des écritures comptables (FEC)', () => {
      telecharger('/accounting/reports/fec/', {
        qs: { date_from: '2026-01-01', date_to: '2026-12-31' },
      }).then(({ status, body }) => {
        expect(status).to.eq(200)
        // Le FEC est un texte à colonnes tabulées, dont l'en-tête est normalisé.
        expect(body.split('\n')[0]).to.contain('JournalCode')
      })
    })

    it('exporte la liasse fiscale en archive', () => {
      telecharger('/accounting/reports/liasse/export/', { qs: { year: 2026 } })
        .then((r) => estArchive(r, 'liasse fiscale'))
    })

    it('exporte le dossier de période en archive', () => {
      telecharger('/accounting/reports/batch-export/', {
        qs: { date_from: '2026-01-01', date_to: '2026-12-31', fmt: 'pdf' },
      }).then((r) => estArchive(r, 'dossier de période'))
    })
  })

  // ----------------------------------------------------------------------- #
  // Documents de vente : ceux que le client reçoit vraiment.
  // ----------------------------------------------------------------------- #
  describe('Documents de vente', () => {
    let facture: number
    let devis: number

    before(() => {
      cy.seedData().then((seed) => {
        const ligne = {
          article: seed.articles['E2E-ART-SERV'],
          quantity: '2',
          tax_rate: '0.19',
          unit_price: '100.000',
        }
        cy.api({
          method: 'POST',
          url: '/billing/invoices/',
          body: {
            contact: seed.contacts['E2E-C3'],
            issue_date: '2026-08-31',
            due_date: '2026-09-30',
            line_items: [ligne],
          },
        }).then(({ status, body }) => {
          expect(status, JSON.stringify(body)).to.eq(201)
          facture = body.id
          // Une facture validée porte un numéro légal : c'est ce PDF-là que le
          // client reçoit, donc celui qu'il faut tester.
          cy.api({ method: 'POST', url: `/billing/invoices/${facture}/validate/`, body: {} })
            .its('status').should('eq', 200)
        })

        cy.api({
          method: 'POST',
          url: '/billing/sales-orders/',
          body: {
            contact: seed.contacts['E2E-C3'],
            order_date: '2026-08-31',
            validity_date: '2026-09-30',
            line_items: [ligne],
          },
        }).then(({ status, body }) => {
          expect(status, JSON.stringify(body)).to.eq(201)
          devis = body.id
        })
      })
    })

    after(() => {
      if (devis) cy.api({ method: 'DELETE', url: `/billing/sales-orders/${devis}/` })
      if (facture) cy.cleanupInvoice(facture)
    })

    it('exporte la facture en PDF', () => {
      telecharger(`/billing/invoices/${facture}/pdf/`).then((r) => estPdf(r, 'facture'))
    })

    it('nomme le fichier de la facture pour qu\'il soit archivable', () => {
      // Le nom du fichier n'est pas cosmétique : c'est ce que le client range
      // dans ses dossiers, et un « invoice.pdf » de plus y est perdu.
      telecharger(`/billing/invoices/${facture}/pdf/`).then(({ headers }) => {
        expect(headers['content-disposition']).to.match(/filename=/)
      })
    })

    it('exporte le devis en PDF', () => {
      telecharger(`/billing/sales-orders/${devis}/pdf/`).then((r) => estPdf(r, 'devis'))
    })

    it('exporte le relevé de compte client en PDF', () => {
      cy.seedData().then((seed) => {
        telecharger(`/billing/contacts/${seed.contacts['E2E-C3']}/statement/`, {
          qs: { from: '2020-01-01', to: '2026-12-31' },
        }).then((r) => estPdf(r, 'relevé de compte client'))
      })
    })

    it('exporte le bon de livraison en PDF', () => {
      cy.api({
        method: 'POST',
        url: '/billing/delivery-notes/from_invoice/',
        body: { invoice: facture, delivery_date: '2026-09-01' },
      }).then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.be.oneOf([200, 201])
        telecharger(`/billing/delivery-notes/${body.id}/pdf/`)
          .then((r) => estPdf(r, 'bon de livraison'))
        cy.api({ method: 'DELETE', url: `/billing/delivery-notes/${body.id}/` })
      })
    })

    it("rend l'aperçu du configurateur de facture en PDF", () => {
      // Le panneau de personnalisation rejoue la dernière facture réelle de la
      // société avec des réglages non enregistrés : c'est le seul export dont
      // l'entrée vient de l'écran et non de la base, donc le plus fragile.
      cy.seedData().then((seed) => {
        telecharger(`/companies/${seed.company.id}/pdf-preview/`, {
          method: 'POST',
          body: { doc_type: 'invoice', settings: { accent_color: '#123456' } },
        }).then((r) => estPdf(r, 'aperçu du configurateur'))
      })
    })

    it('exporte le certificat de retenue à la source en PDF', () => {
      cy.seedData().then((seed) => {
        cy.api({
          method: 'POST',
          url: '/billing/payments/',
          body: {
            contact: seed.contacts['E2E-C3'],
            invoice: facture,
            amount: '239.000',
            payment_date: '2026-09-05',
            payment_method: 'bank_transfer',
            // Sans retenue, le certificat n'a pas lieu d'être : le serveur
            // refuse en 400, et c'est le bon comportement.
            withholding_rate: '0.01',
            withholding_amount: '2.390',
          },
        }).then(({ status, body }) => {
          expect(status, JSON.stringify(body)).to.eq(201)
          telecharger(`/billing/payments/${body.id}/download_certificate/`)
            .then((r) => estPdf(r, 'certificat de retenue à la source'))
          cy.api({ method: 'DELETE', url: `/billing/payments/${body.id}/` })
        })
      })
    })
  })

  // ----------------------------------------------------------------------- #
  // Rapports personnalisés (module Reporting) : export tableur uniquement.
  // ----------------------------------------------------------------------- #
  describe('Rapports personnalisés', () => {
    it('exporte un rapport construit à la demande en Excel', () => {
      // Le jeu de données est découvert plutôt que codé en dur : le registre
      // évolue, et un test qui nomme une clé disparue échoue pour la mauvaise
      // raison.
      cy.api({ url: '/reporting/reports/datasets/' }).then(({ status, body }) => {
        expect(status).to.eq(200)
        const jeux = body.results || body
        expect(jeux, 'jeux de données disponibles').to.have.length.greaterThan(0)
        const jeu = jeux[0]

        cy.api({
          method: 'POST',
          url: '/reporting/reports/',
          body: {
            name: `Recette export ${Date.now()}`,
            dataset: jeu.key,
            columns: (jeu.default_columns || jeu.columns || []).slice(0, 3)
              .map((c: any) => (typeof c === 'string' ? c : c.key)),
          },
        }).then(({ status: creation, body: rapport }) => {
          expect(creation, JSON.stringify(rapport)).to.eq(201)
          telecharger(`/reporting/reports/${rapport.id}/export/`)
            .then((r) => estClasseur(r, 'rapport personnalisé'))
          cy.api({ method: 'DELETE', url: `/reporting/reports/${rapport.id}/` })
        })
      })
    })
  })

  // ----------------------------------------------------------------------- #
  // Terrain.
  // ----------------------------------------------------------------------- #
  describe('Terrain', () => {
    it('exporte la fiche agent en PDF', () => {
      cy.seedData().then((seed) => {
        telecharger('/scheduling/agent-report/', {
          qs: {
            agent: seed.users.admin.id,
            date_from: '2026-01-01',
            date_to: '2026-12-31',
          },
        }).then((r) => estPdf(r, 'fiche agent'))
      })
    })
  })

  // ----------------------------------------------------------------------- #
  // L'écran lui-même : le bouton doit rendre la main et signaler ses erreurs.
  // ----------------------------------------------------------------------- #
  describe("Boutons d'export de la comptabilité", () => {
    const depuisLongletImpayes = (format: 'pdf' | 'xlsx') => {
      cy.intercept('GET', '**/accounting/reports/export/*').as('export')
      cy.visitApp('/accounting?tab=unpaid')

      cy.get(`[data-testid="export-${format}"]`).should('be.enabled').click()
      cy.wait('@export', { timeout: 120000 }).then(({ request, response }) => {
        expect(request.query.report, 'rapport demandé').to.eq('unpaid')
        expect(request.query.fmt, 'format demandé').to.eq(format)
        expect(response?.statusCode, 'réponse du serveur').to.eq(200)
      })
      // Le bouton se réactive : sans quoi l'utilisateur croit l'écran figé et
      // reclique, ce qui relance un calcul déjà lourd.
      cy.get(`[data-testid="export-${format}"]`).should('be.enabled')
    }

    it("télécharge l'encours clients en PDF depuis l'onglet Impayés", () => {
      depuisLongletImpayes('pdf')
      cy.get('.bg-red-50').should('not.exist')
    })

    it("télécharge l'encours clients en Excel depuis l'onglet Impayés", () => {
      depuisLongletImpayes('xlsx')
    })
  })
})

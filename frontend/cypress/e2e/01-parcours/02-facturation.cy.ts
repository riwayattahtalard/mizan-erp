/**
 * Facturation : le cœur réglementaire du produit.
 *
 * Ce que ces tests protègent, ce n'est pas « le bouton fonctionne » mais la
 * conformité : une facture validée reçoit un numéro légal, et plus personne ne
 * peut en changer la date ni les montants. Une régression ici ne se voit pas à
 * l'écran — elle se voit à un contrôle fiscal.
 */
// Dates relatives au jour du run : des dates en dur faisaient passer la
// facture validée « en retard » une fois l'échéance dépassée, et le test
// échouait avec le calendrier, pas avec le produit.
const jour = (decalage = 0) => {
  const d = new Date()
  d.setDate(d.getDate() + decalage)
  return d.toISOString().slice(0, 10)
}

describe('Facturation', () => {
  let facture: number | null = null

  const nouvelleFacture = (seed: any, quantite = 2) => ({
    contact: seed.contacts['E2E-C3'],
    issue_date: jour(),
    due_date: jour(30),
    line_items: [
      {
        article: seed.articles['E2E-ART-SERV'],
        quantity: String(quantite),
        // Le taux de TVA se transmet en décimal (0.19), pas en pourcentage.
        tax_rate: '0.19',
        unit_price: '100.000',
      },
    ],
  })

  it('calcule les totaux d\'une facture brouillon', () => {
    cy.seedData().then((seed) => {
      cy.api({ method: 'POST', url: '/billing/invoices/', body: nouvelleFacture(seed) }).then(
        ({ status, body }) => {
          expect(status, JSON.stringify(body)).to.eq(201)
          facture = body.id

          // 2 × 100,000 = 200,000 HT ; 19 % = 38,000 ; + 1,000 de timbre.
          expect(body.subtotal_ht).to.eq('200.000')
          expect(body.total_tax).to.eq('38.000')
          expect(body.stamp_duty).to.eq('1.000')
          expect(body.total_amount).to.eq('239.000')

          // Un brouillon ne consomme pas de numéro : la séquence légale ne
          // doit comporter aucun trou.
          expect(body.invoice_number).to.be.null
          expect(body.status).to.eq('draft')
        }
      )
    })
  })

  it('attribue un numéro légal à la validation', () => {
    expect(facture, 'facture créée par le test précédent').to.be.a('number')
    cy.api({ method: 'POST', url: `/billing/invoices/${facture}/validate/`, body: {} }).then(
      ({ status, body }) => {
        expect(status, JSON.stringify(body)).to.eq(200)
        expect(body.invoice_number, 'numéro légal').to.match(/^\d{2}\/\d{6}$/)
      }
    )

    cy.api({ url: `/billing/invoices/${facture}/` }).then(({ body }) => {
      expect(body.status).to.eq('open')
      expect(body.invoice_number).to.match(/^\d{2}\/\d{6}$/)
    })
  })

  it('ne renumérote jamais une facture déjà numérotée', () => {
    // Attention à la règle réelle : une facture validée mais non envoyée reste
    // modifiable (le flux « passages » ajoute des lignes aux factures ouvertes
    // du mois — voir Invoice.is_locked). Le verrou complet ne tombe qu'à
    // l'envoi ou au règlement. Ce qui ne doit *jamais* bouger, en revanche,
    // c'est le numéro : il est déjà sorti, la série ne se réécrit pas.
    cy.api({ url: `/billing/invoices/${facture}/` }).then(({ body: avant }) => {
      cy.api({
        method: 'PATCH',
        url: `/billing/invoices/${facture}/`,
        body: { notes: `Modification de recette ${Date.now()}` },
      })

      cy.api({ url: `/billing/invoices/${facture}/` }).then(({ body: apres }) => {
        expect(apres.invoice_number, 'numéro inchangé').to.eq(avant.invoice_number)
      })
    })
  })

  it('encaisse un règlement et verrouille alors la facture', () => {
    // Ce test couvre une régression déjà vécue : `Payment.payment_number`
    // était unique pour toute la base alors qu'il est généré par société, si
    // bien qu'aucune société neuve ne pouvait encaisser son premier règlement
    // (migration billing.0019). Le 201 ci-dessous est ce qui le prouve.
    cy.api({
      method: 'POST',
      url: '/billing/payments/',
      body: {
        invoice: facture,
        amount: '239.000',
        payment_date: jour(),
        payment_method: 'cash',
        reference: `CY-${Date.now()}`,
      },
    }).then(({ status, body }) => {
      expect(status, JSON.stringify(body)).to.eq(201)

      // Une fois réglée, la facture est verrouillée pour de bon.
      cy.api({
        method: 'PATCH',
        url: `/billing/invoices/${facture}/`,
        body: { issue_date: '2026-01-15' },
      }).then((refus) => {
        expect(refus.status, 'facture réglée : date figée').to.eq(400)
        expect(JSON.stringify(refus.body)).to.match(/verrouill/i)
      })
    })
  })

  it('interdit la suppression d\'une facture validée', () => {
    cy.api({ method: 'DELETE', url: `/billing/invoices/${facture}/` }).then(({ status, body }) => {
      expect(status).to.eq(400)
      // La continuité de la numérotation est le motif du refus : le message
      // doit l'expliquer, sinon l'utilisateur croit à une panne.
      expect(JSON.stringify(body)).to.match(/numérotation|avoir/i)
    })
  })

  it('corrige une facture validée par un avoir', () => {
    cy.api({
      method: 'POST',
      url: `/billing/invoices/${facture}/create_credit_note/`,
      body: {},
    }).then(({ status, body }) => {
      expect(status, JSON.stringify(body)).to.eq(201)
      expect(body.document_type).to.eq('credit_note')
      expect(body.reversed_invoice).to.eq(facture)
      // Séquence d'avoirs distincte de celle des factures (AVaa/xxxxxx).
      expect(body.invoice_number).to.match(/^AV\d{2}\/\d{6}$/)
    })
  })

  it('émet un devis avec le premier numéro de la série de la société', () => {
    // Régression : le numéro de devis est engendré par société, mais son
    // unicité était globale — une société nouvellement créée ne pouvait pas
    // émettre son premier devis, DEV26/000001 étant déjà pris ailleurs
    // (migration billing.0020).
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/billing/sales-orders/',
        body: {
          contact: seed.contacts['E2E-C3'],
          order_date: jour(),
          validity_date: jour(30),
        },
      }).then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.eq(201)

        // Le sérialiseur de création ne renvoie pas le numéro : il est attribué
        // à l'enregistrement, on le lit donc sur la fiche.
        cy.api({ url: `/billing/sales-orders/${body.id}/` }).then((devis) => {
          expect(devis.body.order_number, 'numéro de devis')
            .to.match(/^DEV\d{2}\/\d{6}$/)
        })

        cy.api({ method: 'DELETE', url: `/billing/sales-orders/${body.id}/` })
          .its('status')
          .should('be.oneOf', [204, 200, 400])
      })
    })
  })

  it('affiche la facture dans l\'écran Facturation', () => {
    cy.api({ url: `/billing/invoices/${facture}/` }).then(({ body }) => {
      cy.visitApp('/billing')
      cy.contains(body.invoice_number, { timeout: 20000 }).should('exist')
    })
  })
})

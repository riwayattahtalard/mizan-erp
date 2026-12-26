/**
 * Les écrans que le menu ne montre pas.
 *
 * Le premier smoke ouvre les 44 pages du menu — mais l'essentiel du produit vit
 * *à l'intérieur* : vingt et un rapports comptables derrière des onglets, six
 * sous-listes de facturation, les formulaires de création, les fiches de
 * détail, et les trois pages que voient les clients (portail, signature,
 * formulaire de demande) qui n'existent qu'au bout d'un jeton.
 *
 * Sans ce fichier, un rapport comptable pouvait tomber en panne sans qu'aucun
 * test ne s'en aperçoive : la page « Comptabilité » s'ouvrait, et c'est tout ce
 * qu'on vérifiait.
 */

const contenuRendu = () => {
  cy.get('main', { timeout: 20000 }).should('exist')
  cy.get('main').invoke('text').should('have.length.greaterThan', 20)
}

// Les vingt et un rapports, dans l'ordre des onglets (AccountingPage.TAB_KEYS).
const ONGLETS_COMPTA = [
  'vat', 'monthly', 'sales', 'entries', 'balance', 'ledger', 'income',
  'resultat_sce', 'bilan', 'notes', 'assets', 'partners', 'aged', 'tax',
  'rev_client', 'rev_month', 'unpaid', 'bank', 'cashflow', 'budgets', 'liasse',
]

describe('Comptabilité — les 21 rapports', () => {
  beforeEach(() => cy.login('admin'))

  ONGLETS_COMPTA.forEach((onglet) => {
    it(`rapport « ${onglet} »`, () => {
      // L'onglet s'ouvre par l'URL (?tab=), ce dont se servent déjà les liens
      // du tableau de bord : le test emprunte le même chemin que l'utilisateur.
      cy.visit(`/accounting?tab=${onglet}`)
      contenuRendu()
      cy.location('pathname').should('eq', '/accounting')
    })
  })
})

describe('Facturation — les sous-listes', () => {
  beforeEach(() => cy.login('admin'))

  const LISTES = [
    ['/billing/invoices', 'Factures'],
    ['/billing/sales-orders', 'Devis'],
    ['/billing/delivery-notes', 'Bons de livraison'],
    ['/billing/payments', 'Règlements'],
    ['/billing/recurring', 'Facturation récurrente'],
    ['/billing/settings', 'Réglages de facturation'],
  ]

  LISTES.forEach(([chemin, libelle]) => {
    it(`${libelle} (${chemin})`, () => {
      cy.visit(chemin)
      contenuRendu()
      cy.location('pathname').should('eq', chemin)
    })
  })
})

describe('Formulaires de création', () => {
  beforeEach(() => cy.login('admin'))

  const CREATIONS = [
    ['/contacts/new', 'Nouveau client'],
    ['/articles/new', 'Nouvel article'],
    ['/sites/new', 'Nouveau site'],
    ['/users/new', 'Nouvel utilisateur'],
    ['/companies/new', 'Nouvelle société'],
    ['/entreprises/new', 'Nouvelle entreprise'],
    ['/billing/invoices/new', 'Nouvelle facture'],
    ['/billing/sales-orders/new', 'Nouveau devis'],
    ['/billing/payments/new', 'Nouveau règlement'],
  ]

  CREATIONS.forEach(([chemin, libelle]) => {
    it(`${libelle} (${chemin})`, () => {
      cy.visit(chemin)
      contenuRendu()
      // Un formulaire sans champ de saisie est un formulaire cassé.
      cy.get('main').find('input, select, textarea').should('have.length.greaterThan', 0)
    })
  })
})

describe('Fiches de détail', () => {
  beforeEach(() => cy.login('admin'))

  it('fiche client', () => {
    cy.seedData().then((seed) => {
      cy.visit(`/contacts/${seed.contacts['E2E-C1']}`)
      cy.contains('Utilisateur Demo', { timeout: 20000 }).should('exist')
    })
  })

  it("modification d'un client", () => {
    cy.seedData().then((seed) => {
      cy.visit(`/contacts/${seed.contacts['E2E-C1']}/edit`)
      contenuRendu()
      cy.get('main').find('input').should('have.length.greaterThan', 0)
    })
  })

  it('fiche article', () => {
    cy.seedData().then((seed) => {
      cy.visit(`/articles/${seed.articles['E2E-ART-SERV']}`)
      contenuRendu()
    })
  })

  it('fiche site', () => {
    cy.seedData().then((seed) => {
      cy.visit(`/sites/${seed.site.id}`)
      contenuRendu()
    })
  })

  it('fiche facture', () => {
    cy.api({ url: '/billing/invoices/?ordering=-id' }).then(({ status, body }) => {
      // Le statut d'abord : sans lui, un refus de l'API se lisait « Target
      // cannot be null or undefined », ce qui n'aide personne.
      expect(status, JSON.stringify(body).slice(0, 200)).to.eq(200)
      expect(body.results, 'au moins une facture').to.have.length.greaterThan(0)
      cy.visit(`/billing/invoices/${body.results[0].id}`)
      contenuRendu()
    })
  })

  it('fiche projet', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/projects/projects/',
        body: {
          name: `Projet écran ${Date.now()}`,
          client: seed.contacts['E2E-C2'],
          start_date: '2026-08-01',
        },
      }).then(({ body }) => {
        cy.visit(`/projects/${body.id}`)
        contenuRendu()
        cy.api({ method: 'DELETE', url: `/projects/projects/${body.id}/` })
      })
    })
  })

  it('fiche agent', () => {
    // Seule page du routeur qu'aucun test n'ouvrait : elle n'est atteignable
    // qu'en cliquant un agent depuis les passages, donc jamais par le smoke
    // des routes du menu. Elle enchaîne trois appels d'API et un graphique —
    // exactement le genre d'écran qui casse sans que personne ne le voie.
    cy.seedData().then((seed) => {
      cy.visit(`/passages/agent/${seed.users.admin.id}`)
      contenuRendu()
    })
  })
})

describe('Achats — les onglets', () => {
  // Ici l'onglet ne passe pas par l'URL mais par l'état du composant : le test
  // clique, comme l'utilisateur, faute de lien à ouvrir directement.
  beforeEach(() => {
    cy.login('admin')
    cy.visit('/purchasing')
  })

  // Libellés réels (i18n fr : purchasing.tabs) — « Commandes » ne correspond
  // à rien, l'onglet s'appelle « Bons de commande ».
  const ONGLETS = [
    /Coûts fournisseurs/i,
    /Bons de commande/i,
    /Factures d'achat/i,
    /Impayés fournisseurs/i,
  ]

  ONGLETS.forEach((libelle) => {
    it(`onglet ${libelle.source}`, () => {
      cy.contains('button', libelle).click()
      contenuRendu()
    })
  })
})

describe('Les pages que voient les clients', () => {
  // Trois écrans publics, sans compte, ouverts par un jeton. Ce sont les seules
  // pages du produit qu'un client regarde vraiment : elles méritent mieux
  // qu'une confiance aveugle.

  it('portail client : factures et documents', () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: `/billing/contacts/${seed.contacts['E2E-C1']}/portal-link/`,
        body: {},
      }).then(({ status, body }) => {
        expect(status, JSON.stringify(body)).to.be.oneOf([200, 201])
        cy.clearLocalStorage()
        cy.visit(`/portal/${body.token}`)
        cy.get('body').invoke('text').should('have.length.greaterThan', 40)
      })
    })
  })

  it("lien de signature d'un devis", () => {
    cy.seedData().then((seed) => {
      cy.api({
        method: 'POST',
        url: '/billing/sales-orders/',
        body: {
          contact: seed.contacts['E2E-C3'],
          order_date: '2026-08-31',
          validity_date: '2026-09-30',
        },
      }).then(({ body: devis }) => {
        cy.api({
          method: 'POST',
          url: `/billing/sales-orders/${devis.id}/signature-link/`,
          body: {},
        }).then(({ status, body }) => {
          expect(status, JSON.stringify(body)).to.be.oneOf([200, 201])
          cy.clearLocalStorage()
          cy.visit(`/signature/${body.token}`)
          cy.get('body').invoke('text').should('have.length.greaterThan', 40)
        })
      })
    })
  })

  it('formulaire public de demande de devis', () => {
    cy.api({
      method: 'POST',
      url: '/crm/lead-forms/',
      body: { name: `Formulaire recette ${Date.now()}` },
    }).then(({ status, body }) => {
      expect(status, JSON.stringify(body)).to.eq(201)
      cy.clearLocalStorage()
      cy.visit(`/lead/${body.token}`)
      cy.get('body').find('input, textarea').should('have.length.greaterThan', 0)
    })
  })
})

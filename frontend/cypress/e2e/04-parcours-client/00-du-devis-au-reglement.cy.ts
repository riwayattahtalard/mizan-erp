/**
 * Le parcours d'un vrai client, du devis au règlement — entièrement à l'écran.
 *
 * Tous les autres fichiers préparent leurs données par l'API : c'est ce qui les
 * rend rapides et indépendants les uns des autres. Celui-ci fait exactement
 * l'inverse, et c'est sa raison d'être. Il n'appelle l'API que pour *vérifier*
 * ce que l'écran prétend avoir fait.
 *
 * Il suit la journée type décrite dans PLAN_DE_TEST.md :
 *
 *     un client entre au répertoire
 *       → une prestation entre au catalogue
 *         → un devis part
 *           → le devis devient facture
 *             → la facture est validée (numéro légal)
 *               → le client règle
 *                 → la comptabilité enregistre la vente
 *                   → le client consulte son portail
 *
 * Les étapes s'enchaînent : chacune consomme ce que la précédente a produit,
 * comme dans la vraie vie. Un fichier de test ordonné se paie d'un défaut — si
 * l'étape 3 casse, les suivantes cassent aussi — mais c'est le prix à payer
 * pour tester un *parcours* plutôt qu'une collection de gestes isolés.
 *
 * Montants choisis pour tomber juste, comme dans le plan de recette :
 *   2 × 150,000 = 300,000 HT · TVA 19 % = 57,000 · timbre 1,000 · TTC 358,000
 */

const REFERENCE = Date.now()
const CLIENT = `Client Parcours ${REFERENCE}`
const PRESTATION = `Prestation Parcours ${REFERENCE}`
const PRIX = '150'
const QUANTITE = '2'

// Ce que chaque étape transmet à la suivante.
const dossier: {
  client?: number
  article?: number
  devis?: number
  facture?: number
  numero?: string
} = {}

const champ = (libelle: string | RegExp) =>
  cy.contains('main label', libelle).parent().find('input, textarea, select').first()

/**
 * Saisit une valeur en remplaçant ce qu'il y avait.
 *
 * `.clear()` ne suffit pas sur les champs numériques : ce sont des champs
 * contrôlés qui se remplissent aussitôt de « 0 », si bien que taper « 2 »
 * après un `clear()` donne « 20 ». `{selectall}` remplace la sélection, ce que
 * fait n'importe quel utilisateur avec Ctrl+A.
 */
const saisir = (libelle: string | RegExp, valeur: string) =>
  champ(libelle).type(`{selectall}${valeur}`).should('have.value', valeur)

/**
 * Clic normal, sans `{ force: true }` : il vérifie du même coup que le bouton
 * principal n'est recouvert par rien — le lanceur de l'assistant le masquait
 * avant que le contenu ne reçoive sa marge basse.
 */
const enregistrer = () => cy.get('main button[type="submit"]').click()

/** Choisit une option dans une liste déroulante à recherche (Headless UI). */
const choisirDansListe = (libelle: string | RegExp, texte: string) => {
  champ(libelle).clear().type(texte.slice(0, 20))
  cy.get('[role="option"]', { timeout: 15000 }).contains(texte).click()
}

const attendreFormulaire = (chemin: string) => {
  cy.visit(chemin)
  cy.get('main form', { timeout: 20000 }).should('exist')
}

/**
 * Clique un bouton seulement s'il est là.
 *
 * Indispensable dans un scénario ordonné : quand une étape échoue, Cypress la
 * rejoue — mais le devis est déjà converti et la facture déjà validée, donc le
 * bouton a disparu. Sans cette précaution, la deuxième tentative échouait sur
 * un bouton manquant et masquait la vraie cause du premier échec.
 */
const cliquerSiPresent = (libelle: RegExp, essais = 20): Cypress.Chainable<any> =>
  cy.get('main').then(($main) => {
    const bouton = $main.find('button').filter((_, el) => libelle.test(el.textContent || ''))
    if (bouton.length) return cy.wrap(bouton.first()).click({ force: true })
    // La coquille de page existe avant ses données : le bouton peut n'arriver
    // qu'après. On patiente — puis on renonce en silence, car son absence
    // définitive signifie le plus souvent que l'action est déjà faite. C'est
    // l'attente de la donnée, juste après, qui tranchera.
    if (essais <= 0) return cy.wrap(null, { log: false })
    return cy.wait(500, { log: false }).then(() => cliquerSiPresent(libelle, essais - 1))
  })

/**
 * Attend qu'une donnée apparaisse côté serveur.
 *
 * `cy.api()` ne réessaie pas : interroger l'API juste après un clic revient à
 * chercher une facture qui n'existe pas encore. On redemande, à intervalle
 * régulier, jusqu'à ce que la condition tienne.
 */
const attendreDonnee = (
  lecture: () => Cypress.Chainable<any>,
  condition: (valeur: any) => boolean,
  quoi: string,
  essais = 20
): Cypress.Chainable<any> =>
  lecture().then((valeur) => {
    if (condition(valeur)) return valeur
    if (essais <= 0) throw new Error(`${quoi} : jamais arrivé côté serveur`)
    return cy.wait(500, { log: false }).then(() => attendreDonnee(lecture, condition, quoi, essais - 1))
  })

/**
 * La facture du client de parcours, telle que le serveur la connaît.
 *
 * `?? null` n'est pas une coquetterie : dans un `.then()`, Cypress traite un
 * retour `undefined` comme « je ne change pas de sujet » et propage la valeur
 * précédente — ici la réponse HTTP entière. Le test croyait alors tenir une
 * facture, lisait un `id` inexistant, et finissait par ouvrir
 * « /billing/invoices/undefined ». Retourner `null` dit explicitement
 * « rien trouvé ».
 */
const factureDuClient = () =>
  cy.api({ url: '/billing/invoices/?ordering=-id' }).then(
    ({ body }) => body.results.find((f: any) => f.contact === dossier.client) ?? null
  )

describe("Le parcours d'un client, de bout en bout", () => {
  beforeEach(() => cy.login('admin'))

  it('1. le client entre au répertoire', () => {
    attendreFormulaire('/contacts/new')
    saisir(/^Nom/, CLIENT)
    enregistrer()

    cy.location('pathname', { timeout: 20000 }).should('not.eq', '/contacts/new')

    cy.api({ url: `/contacts/?search=${encodeURIComponent(CLIENT)}` }).then(({ body }) => {
      // `at.least(1)` et non `eq(1)` : si l'étape est rejouée, un second
      // client du même nom existe — ce n'est pas ce qu'on teste ici.
      expect(body.count, 'client créé').to.be.at.least(1)
      dossier.client = body.results[0].id
    })
  })

  it('2. la prestation entre au catalogue', () => {
    attendreFormulaire('/articles/new')
    saisir(/^Nom/, PRESTATION)
    saisir(/Prix de vente/i, PRIX)
    enregistrer()

    cy.location('pathname', { timeout: 20000 }).should('not.eq', '/articles/new')

    cy.api({ url: `/articles/articles/?search=${encodeURIComponent(PRESTATION)}` }).then(({ body }) => {
      expect(body.count, 'article créé').to.be.greaterThan(0)
      dossier.article = body.results[0].id
      expect(Number(body.results[0].sale_price)).to.eq(150)
    })
  })

  it('3. un devis part chez le client', () => {
    attendreFormulaire('/billing/sales-orders/new')

    choisirDansListe(/^Contact/, CLIENT)
    // Le formulaire ouvre déjà une première ligne : cliquer « Ajouter un
    // Article » en créerait une seconde, vide, que la validation refuserait.
    choisirDansListe(/^Article/, PRESTATION)
    saisir(/^Quantité/, QUANTITE)

    enregistrer()
    cy.location('pathname', { timeout: 20000 }).should('not.contain', '/new')

    cy.api({ url: '/billing/sales-orders/?ordering=-id' }).then(({ body }) => {
      const devis = body.results.find((d: any) => d.contact === dossier.client) ?? null
      expect(devis, 'devis enregistré pour ce client').to.exist
      dossier.devis = devis.id
      expect(devis.order_number, 'numéro de devis').to.match(/^DEV\d{2}\/\d{6}$/)
    })
  })

  it('4. le devis devient une facture brouillon', () => {
    cy.visit(`/billing/sales-orders/${dossier.devis}`)
    // La conversion demande confirmation : Cypress accepte les `confirm` par
    // défaut. L'application ne redirige pas vers la facture — elle affiche un
    // message et met à jour le statut du devis sur place.
    cliquerSiPresent(/Convertir en Facture/i)

    attendreDonnee(factureDuClient, (f) => Boolean(f), 'facture issue du devis').then(
      (facture: any) => {
        dossier.facture = facture.id

        // Un brouillon : la conversion ne consomme pas de numéro légal. Le
        // document est relu, corrigé si besoin, puis validé — et c'est cette
        // validation seule qui l'inscrit dans la série légale.
        expect(facture.status, 'facture créée en brouillon').to.eq('draft')
        expect(facture.invoice_number, 'pas encore de numéro')
          .to.be.oneOf([null, ''])
      }
    )
  })

  it('5. la facture affiche les bons montants', () => {
    cy.visit(`/billing/invoices/${dossier.facture}`)
    cy.get('main', { timeout: 20000 }).should('exist')

    // 2 × 150,000 = 300,000 HT · 19 % = 57,000 · timbre 1,000 · 358,000 TTC.
    cy.api({ url: `/billing/invoices/${dossier.facture}/` }).then(({ body }) => {
      expect(body.subtotal_ht, 'total HT').to.eq('300.000')
      expect(body.total_tax, 'TVA').to.eq('57.000')
      expect(body.total_amount, 'TTC').to.eq('358.000')
    })

    // Et le montant doit être lisible à l'écran, pas seulement en base.
    cy.get('main').invoke('text').should('match', /358[.,]\d{3}|358/)
  })

  it('6. la validation attribue le numéro légal et l\'affiche', () => {
    cy.visit(`/billing/invoices/${dossier.facture}`)
    cliquerSiPresent(/Confirmer et ouvrir/i)

    attendreDonnee(
      () => cy.api({ url: `/billing/invoices/${dossier.facture}/` }).then((r) => r.body),
      (facture) => Boolean(facture.invoice_number),
      'numéro légal'
    ).then((facture: any) => {
      expect(facture.invoice_number, 'numéro légal attribué').to.match(/^\d{2}\/\d{6}$/)
      expect(facture.status).to.eq('open')
      dossier.numero = facture.invoice_number

      // Un numéro correct en base mais absent du document ne vaut rien, ni
      // pour le client ni pour un contrôle : il doit être lisible à l'écran.
      cy.visit(`/billing/invoices/${dossier.facture}`)
      cy.contains(facture.invoice_number, { timeout: 20000 }).should('exist')
    })
  })

  it('7. le client règle sa facture', () => {
    cy.api({ url: `/billing/invoices/${dossier.facture}/` }).then(({ body }) => {
      if (Number(body.paid_amount) >= 358) return // déjà réglée : étape rejouée

      attendreFormulaire(`/billing/payments/new?invoice=${dossier.facture}`)
      // La facture étant passée en paramètre, le client et le montant restant
      // sont déjà connus : il ne reste que le montant à confirmer.
      saisir(/^Montant/, '358')
      enregistrer()
      cy.location('pathname', { timeout: 20000 }).should('not.contain', '/new')
    })

    attendreDonnee(
      () => cy.api({ url: `/billing/invoices/${dossier.facture}/` }).then((r) => r.body),
      (facture) => Number(facture.paid_amount) >= 358,
      'encaissement'
    ).then((facture: any) => {
      expect(Number(facture.paid_amount), 'montant encaissé').to.eq(358)
      expect(facture.status, 'facture soldée').to.eq('paid')
    })
  })

  it('8. la vente apparaît au journal des ventes', () => {
    // Le numéro est relu depuis le serveur plutôt que repris de l'étape 6 :
    // une étape rejouée ne doit pas laisser les suivantes sans repère.
    cy.api({ url: `/billing/invoices/${dossier.facture}/` }).then(({ body }) => {
      cy.visit('/accounting?tab=sales')
      cy.get('main', { timeout: 20000 }).should('exist')
      cy.contains(body.invoice_number, { timeout: 20000 }).should('exist')
    })
  })

  it('9. la balance reste équilibrée', () => {
    cy.api({ url: '/accounting/reports/trial-balance/' }).then(({ body }) => {
      const total = (champ: string) =>
        body.rows.reduce((somme: number, ligne: any) => somme + Number(ligne[champ] || 0), 0)
      expect(Math.abs(total('debit') - total('credit')), 'débit = crédit').to.be.lessThan(0.01)
    })
  })

  it('10. le client consulte son dossier depuis le portail', () => {
    cy.api({
      method: 'POST',
      url: `/billing/contacts/${dossier.client}/portal-link/`,
      body: {},
    }).then(({ body }) => {
      const jeton = body.token
      cy.api({ url: `/billing/invoices/${dossier.facture}/` }).then((facture) => {
        cy.clearLocalStorage()
        cy.visit(`/portal/${jeton}`)
        // Il doit y retrouver sa facture, avec son numéro légal.
        cy.contains(facture.body.invoice_number, { timeout: 20000 }).should('exist')
      })
    })
  })

  after(() => {
    // On ne supprime ni la facture validée ni son règlement : la loi l'interdit
    // et le produit aussi. Le client et l'article de parcours, en revanche, ne
    // servent plus à rien — mais le client porte désormais une facture, donc
    // seule la fiche article s'en va proprement.
    if (dossier.article) {
      cy.api({ method: 'DELETE', url: `/articles/articles/${dossier.article}/` })
    }
  })
})

/**
 * Saisie réelle à l'écran : remplir un formulaire et enregistrer.
 *
 * Partout ailleurs, la campagne prépare ses données par l'API — sinon un champ
 * déplacé dans le formulaire client ferait échouer les tests de comptabilité.
 * Mais ce choix laissait un angle mort : les formulaires étaient *ouverts*,
 * jamais *soumis*. Un bouton « Enregistrer » qui n'envoie rien, un champ
 * obligatoire mal câblé, une erreur de validation jamais affichée — rien de
 * cela n'était détecté.
 *
 * Ce fichier est le seul qui crée de la donnée comme le fait un utilisateur :
 * en tapant. Il vérifie ensuite en base, par l'API, que ce qui a été saisi est
 * bien ce qui a été enregistré — l'écran peut afficher un succès sans que rien
 * ne soit parti.
 */

const marqueur = () => `Cypress ${Date.now()}`

/**
 * Champ de formulaire repéré par son libellé.
 *
 * Ni la position ni le type ne conviennent : le composant `Input` maison ne
 * pose pas d'attribut `type`, si bien que `input[type="text"]` ne trouve
 * jamais un champ texte. Le libellé, lui, est ce que l'utilisateur lit — un
 * test qui s'y accroche casse quand l'écran change vraiment, et seulement
 * alors.
 */
const champ = (libelle: string | RegExp) =>
  cy.contains('main label', libelle).parent().find('input, textarea, select').first()

/**
 * Ouvre un formulaire et attend qu'il ait fini de se peupler.
 *
 * Sans cette attente, le test tapait dans un champ que l'application
 * remontait aussitôt après (listes d'entreprises, d'articles et de champs
 * personnalisés chargées en parallèle) : la saisie disparaissait, et le test
 * ne passait qu'à la troisième tentative. Un test qu'on rejoue trois fois
 * n'est pas un test, c'est un tirage au sort.
 */
const ouvrirFormulaire = (chemin: string) => {
  cy.intercept('GET', '**/custom-fields/definitions/**').as('champsPerso')
  cy.visit(chemin)
  cy.wait('@champsPerso')
  // Le rendu qui suit la dernière réponse doit être passé avant la frappe.
  cy.get('main form', { timeout: 20000 }).should('exist')
}

/**
 * Clique sur le bouton d'enregistrement du formulaire.
 *
 * Clic normal, sans `{ force: true }` : Cypress refuse de cliquer sur un
 * élément recouvert, et c'est précisément ce qui arrivait quand le bouton
 * passait sous le lanceur de l'assistant IA. Depuis que le contenu porte une
 * marge basse (`pb-24` dans DashboardLayout), ce clic vérifie donc aussi que
 * le bouton principal reste atteignable — une régression de mise en page le
 * ferait échouer.
 */
const enregistrer = () => cy.get('main button[type="submit"]').click()

/** Saisit une valeur et vérifie qu'elle a tenu — un remount l'effacerait. */
const saisir = (libelle: string | RegExp, valeur: string) =>
  champ(libelle).clear().type(valeur).should('have.value', valeur)

describe("Création d'un client par le formulaire", () => {
  beforeEach(() => cy.login('admin'))

  it('enregistre le client saisi et le retrouve dans la liste', () => {
    const nom = marqueur()

    ouvrirFormulaire('/contacts/new')
    saisir(/^Nom/, nom)
    enregistrer()

    // L'écran doit quitter le formulaire : rester dessus, c'est un échec
    // silencieux — l'utilisateur croit avoir enregistré.
    cy.location('pathname', { timeout: 20000 }).should('not.eq', '/contacts/new')

    // Puis vérifier en base : un écran peut afficher un succès sans avoir rien
    // envoyé, et c'est précisément le défaut qu'on cherche.
    cy.api({ url: `/contacts/?search=${encodeURIComponent(nom)}` }).then(({ body }) => {
      expect(body.count, 'client enregistré en base').to.eq(1)
      expect(body.results[0].name).to.eq(nom)

      cy.api({ method: 'DELETE', url: `/contacts/${body.results[0].id}/` })
        .its('status')
        .should('be.oneOf', [204, 200])
    })
  })

  it('refuse un formulaire vide sans rien enregistrer', () => {
    ouvrirFormulaire('/contacts/new')
    cy.api({ url: '/contacts/?page_size=1' }).then(({ body }) => {
      const avant = body.count

      enregistrer()

      // On reste sur le formulaire…
      cy.location('pathname').should('eq', '/contacts/new')

      // …et le champ obligatoire est signalé. Attention au signal : le champ
      // porte l'attribut HTML `required`, donc c'est le **navigateur** qui
      // bloque l'envoi et affiche sa bulle native — `handleSubmit` n'est
      // jamais appelé et le message React « Le nom est requis » ne s'affiche
      // pas. Chercher ce texte à l'écran ne prouverait donc rien.
      champ(/^Nom/).then(($champ) => {
        const element = $champ[0] as HTMLInputElement
        expect(element.validity.valueMissing, 'champ obligatoire vide signalé').to.be.true
      })

      // Et surtout : rien n'a été enregistré.
      cy.api({ url: '/contacts/?page_size=1' })
        .its('body.count')
        .should('eq', avant)
    })
  })
})

describe("Modification d'un client par le formulaire", () => {
  beforeEach(() => cy.login('admin'))

  it('enregistre la modification saisie', () => {
    const ville = `Sousse ${Date.now()}`.slice(0, 40)

    cy.seedData().then((seed) => {
      const client = seed.contacts['E2E-C3']

      ouvrirFormulaire(`/contacts/${client}/edit`)
      // Le champ Ville est repéré par son libellé, pas par sa position : la
      // mise en page du formulaire peut changer sans casser le test.
      saisir(/^Ville|^City/i, ville)
      enregistrer()

      cy.location('pathname', { timeout: 20000 }).should('not.contain', '/edit')

      cy.api({ url: `/contacts/${client}/` }).then(({ body }) => {
        expect(body.city, 'ville modifiée en base').to.eq(ville)
      })

      // Remettre la valeur du jeu de données : les tests suivants comptent
      // dessus, et la commande de seed ne tourne qu'en début de campagne.
      cy.api({ method: 'PATCH', url: `/contacts/${client}/`, body: { city: 'Sousse' } })
    })
  })
})

describe("Création d'un article par le formulaire", () => {
  beforeEach(() => cy.login('admin'))

  it('enregistre l\'article saisi avec son prix', () => {
    const nom = `Article ${marqueur()}`

    ouvrirFormulaire('/articles/new')
    saisir(/^Nom/, nom)
    saisir(/Prix de vente/i, '42')
    enregistrer()

    cy.location('pathname', { timeout: 20000 }).should('not.eq', '/articles/new')

    cy.api({ url: `/articles/articles/?search=${encodeURIComponent(nom)}` }).then(({ body }) => {
      expect(body.count, 'article enregistré en base').to.be.greaterThan(0)
      const article = body.results[0]
      expect(article.name).to.eq(nom)
      expect(Number(article.sale_price), 'prix saisi').to.eq(42)

      cy.api({ method: 'DELETE', url: `/articles/articles/${article.id}/` })
        .its('status')
        .should('be.oneOf', [204, 200])
    })
  })
})

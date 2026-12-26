/**
 * Connexion, déconnexion, garde de session.
 *
 * Seul fichier qui traverse réellement le formulaire : partout ailleurs la
 * session est ouverte par l'API (cy.login), sinon chaque test paierait le prix
 * d'une connexion complète.
 */
describe('Connexion', () => {
  beforeEach(() => {
    cy.visit('/login')
  })

  it('refuse un identifiant inconnu et reste sur la page', () => {
    // Volontairement une adresse qui n'existe pas, jamais celle d'un compte de
    // recette : django-axes bloque un compte après six échecs (15 minutes), et
    // quelques campagnes suffiraient à verrouiller l'administrateur — toute la
    // suite tomberait alors en 429 sans qu'aucun test ne soit en cause.
    cy.seedData().then(() => {
      cy.get('input[type="email"]').type('inconnu.recette@rockstar.test')
      cy.get('input[type="password"]').type('mauvais-mot-de-passe')
      cy.get('button[type="submit"]').click()

      cy.location('pathname').should('eq', '/login')
      // Le message d'erreur passe par un toast : il doit être visible, sinon
      // l'utilisateur croit que rien ne s'est passé.
      cy.contains(/incorrect|invalide|identifiants|No active account/i, { timeout: 10000 })
        .should('be.visible')
    })
  })

  it('ouvre la session et arrive sur une page de l\'application', () => {
    cy.seedData().then((seed) => {
      cy.get('input[type="email"]').type(seed.users.admin.email)
      cy.get('input[type="password"]').type(seed.password)
      cy.get('button[type="submit"]').click()

      cy.location('pathname', { timeout: 20000 }).should('not.eq', '/login')
      cy.get('main').should('exist')

      // La société de recette est bien celle du contexte : sans elle, toutes
      // les requêtes suivantes porteraient sur une autre société.
      cy.window().its('localStorage.currentCompanyId').should('eq', String(seed.company.id))
    })
  })

  it('renvoie vers la connexion quand aucune session n\'est ouverte', () => {
    cy.clearLocalStorage()
    cy.visit('/dashboard')
    cy.location('pathname', { timeout: 15000 }).should('eq', '/login')
  })
})

describe('Déconnexion', () => {
  it('ferme la session et interdit le retour en arrière', () => {
    cy.login('admin')
    cy.visit('/dashboard')

    // Deux pièges ici. Le menu utilisateur s'ouvre au survol, en CSS pur
    // (`group-hover`) : Cypress ne peut pas déclencher un `:hover` CSS, d'où le
    // clic forcé — l'entrée est bien dans le DOM, seulement masquée. Et le
    // libellé suit la langue de l'interface, qui n'est pas toujours le
    // français : on cible donc les deux.
    cy.contains('button', /Déconnexion|Logout|Sign ?out/i).click({ force: true })

    cy.location('pathname', { timeout: 15000 }).should('eq', '/login')
    // `cy.its('localStorage.token')` échouerait ici : la propriété n'existe
    // plus du tout après `removeItem`, ce qui est précisément le résultat
    // attendu — on lit donc la valeur au lieu de naviguer jusqu'à elle.
    cy.window().then((fenetre) => {
      expect(fenetre.localStorage.getItem('token'), 'jeton effacé').to.be.null
    })

    cy.visit('/dashboard')
    cy.location('pathname', { timeout: 15000 }).should('eq', '/login')
  })
})

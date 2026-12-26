/**
 * Toutes les pages s'ouvrent.
 *
 * Le test le plus rentable de la campagne : il ne vérifie aucune règle métier,
 * mais il attrape ce qui casse le plus souvent — un import renommé, un `map`
 * sur une réponse d'API dont la forme a changé, une route retirée du menu et
 * oubliée dans le routeur. Une exception non rattrapée fait échouer le test
 * (voir support/e2e.ts) : c'est exactement l'écran blanc que verrait le client.
 */

const PAGES: Array<[string, string]> = [
  ['/dashboard', 'Tableau de bord'],
  ['/analytics', 'Analyses'],
  ['/companies', 'Mes sociétés'],
  ['/entreprises', 'Entreprises'],
  ['/contrats', 'Contrats'],
  ['/contacts', 'Clients'],
  ['/articles', 'Catalogue'],
  ['/sites', 'Sites'],
  ['/carte', 'Carte des sites'],
  ['/projects', 'Projets'],
  ['/notes-de-frais', 'Notes de frais'],
  ['/planning', 'Planning'],
  ['/passages', 'Passages'],
  ['/scan', 'Pointage QR'],
  ['/crm', 'CRM'],
  ['/billing', 'Facturation'],
  ['/facturation', 'Facturation des passages'],
  ['/purchasing', 'Achats'],
  ['/accounting', 'Comptabilité'],
  ['/stock', 'Stock'],
  ['/inventaires', 'Inventaires'],
  ['/rh', 'RH & Paie'],
  ['/recrutement', 'Recrutement'],
  ['/parc', 'Parc automobile'],
  ['/caisse', 'Point de vente'],
  ['/caisse/sessions', 'Sessions de caisse'],
  ['/caisse/reglages', 'Réglages de caisse'],
  ['/documents', 'Documents'],
  ['/assistance', 'Assistance'],
  ['/rapports', 'Rapports'],
  ['/activities', 'Activités'],
  ['/notifications', 'Notifications'],
  ['/validations', 'Validations'],
  ['/champs-personnalises', 'Champs personnalisés'],
  ['/automatisations', 'Automatisations'],
  ['/tarifs', 'Grilles tarifaires'],
  ['/users', 'Utilisateurs'],
  ['/api', "Clés d'API"],
  ['/cabinet', 'Espace cabinet'],
  ['/mon-espace', 'Mon espace'],
  ['/messaging', 'Messagerie'],
  ['/profile', 'Profil'],
  ['/settings', 'Paramètres'],
  ['/whats-new', 'Nouveautés'],
  ['/guide', 'Guide'],
]

describe("Ouverture de toutes les pages", () => {
  beforeEach(() => {
    cy.login('admin')
  })

  PAGES.forEach(([chemin, libelle]) => {
    it(`${libelle} (${chemin})`, () => {
      cy.visit(chemin)

      // La coquille applicative est rendue…
      cy.get('main', { timeout: 20000 }).should('exist')

      // …et on n'a pas été renvoyé vers la connexion (jeton refusé) ni vers
      // une autre section (permission manquante alors qu'on est admin).
      cy.location('pathname').should('eq', chemin)

      // …avec quelque chose dedans : une page qui rend un conteneur vide est
      // un échec silencieux qu'un simple `should('exist')` laisserait passer.
      cy.get('main').invoke('text').should('have.length.greaterThan', 20)
    })
  })
})

describe('Pages publiques', () => {
  it('la connexion est accessible sans session', () => {
    cy.visit('/login')
    cy.get('input[type="email"]').should('be.visible')
    cy.get('input[type="password"]').should('be.visible')
  })

  it('les outils publics sont accessibles sans session', () => {
    cy.visit('/outils')
    cy.get('body').invoke('text').should('have.length.greaterThan', 20)
  })
})

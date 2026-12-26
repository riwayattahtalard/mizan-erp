import { defineConfig } from 'cypress'

/**
 * Recette automatisée de l'application web.
 *
 * Elle tourne contre la vraie pile (Django + Postgres + front Vite), pas contre
 * des bouchons : c'est le seul moyen de vérifier que l'écran, l'API, les
 * permissions et la base s'accordent. Les données viennent de la commande
 * `python manage.py seed_e2e` — voir cypress/README.md.
 */
export default defineConfig({
  e2e: {
    /**
     * Cache de jetons partagé par toute la campagne.
     *
     * Il vit côté Node, donc il survit d'un fichier de test à l'autre —
     * contrairement à une variable de module, réinitialisée à chaque spec.
     * Sans lui, chaque spec rouvrait une session : au-delà de dix connexions
     * par minute, l'API applique sa limite anti-abus et toute la campagne
     * tombe en 429. Deux connexions par campagne suffisent.
     */
    setupNodeEvents(on) {
      const jetons: Record<string, string> = {}
      on('task', {
        lireJeton: (role: string) => jetons[role] ?? null,
        ecrireJeton: ({ role, jeton }: { role: string; jeton: string }) => {
          jetons[role] = jeton
          return null
        },
      })
    },
    baseUrl: process.env.CYPRESS_BASE_URL || 'http://localhost:3000',
    specPattern: 'cypress/e2e/**/*.cy.ts',
    supportFile: 'cypress/support/e2e.ts',
    fixturesFolder: 'cypress/fixtures',
    viewportWidth: 1440,
    viewportHeight: 900,
    video: false,
    screenshotOnRunFailure: true,
    // Les écrans de l'ERP chargent plusieurs requêtes avant d'afficher quoi que
    // ce soit ; 4 s (défaut) suffit en local mais pas sur une machine chargée.
    defaultCommandTimeout: 12000,
    requestTimeout: 20000,
    responseTimeout: 30000,
    // Un test rouge doit signaler une régression, pas un aléa de rendu. Deux
    // tentatives en mode « run » ; aucune en mode interactif, où l'on veut voir
    // l'échec immédiatement.
    retries: { runMode: 2, openMode: 0 },
    env: {
      apiUrl: process.env.CYPRESS_API_URL || 'http://localhost:8000/api/v1',
      // Les envois réels (e-mail, SMS) partent vers de vraies adresses : gardés
      // hors du parcours par défaut pour ne pas inonder les boîtes à chaque run.
      // Activer ponctuellement : CYPRESS_realNotifications=1 npm run e2e
      realNotifications: false,
    },
  },
})

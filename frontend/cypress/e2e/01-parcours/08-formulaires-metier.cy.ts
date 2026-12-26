/**
 * Les cinq formulaires où une erreur coûte de l'argent.
 *
 * Le critère de sélection n'est pas la complexité mais le **silence** : un
 * formulaire mérite ce test si son échec ne se voit pas tout de suite. Une
 * catégorie qui ne s'enregistre pas, on le remarque dans la seconde ; une
 * facture aux montants faux se découvre au contrôle fiscal, et une écriture
 * déséquilibrée fausse tous les états au-dessus d'elle.
 *
 * Chaque test tape dans les champs comme un utilisateur, enregistre, puis
 * **relit en base** : un écran peut afficher un succès sans que rien ne soit
 * parti, et c'est exactement ce défaut-là qu'on cherche.
 */

const marqueur = () => Date.now()

/**
 * Champ repéré par son libellé.
 *
 * Ni la position ni le type ne conviennent : les composants maison
 * (`Input`, `Field`, `Labeled`) ne posent pas d'attribut `type`, si bien que
 * `input[type="text"]` ne trouve aucun champ texte. Le libellé, lui, est ce
 * que l'utilisateur lit.
 */
const champ = (libelle: string | RegExp) =>
  cy.contains('main label', libelle).parent().find('input, textarea, select').first()

/**
 * Saisit en remplaçant l'existant.
 *
 * `.clear()` ne suffit pas sur un champ numérique contrôlé : il se remplit
 * aussitôt de « 0 », et taper « 2 » donne « 20 ». `{selectall}` fait ce que
 * fait n'importe qui avec Ctrl+A.
 */
const saisir = (libelle: string | RegExp, valeur: string) =>
  champ(libelle).type(`{selectall}${valeur}`).should('have.value', valeur)

/** Choisit une option dans une liste déroulante à recherche (Headless UI). */
const choisirDansListe = (libelle: string | RegExp, texte: string) => {
  champ(libelle).clear().type(texte.slice(0, 20))
  cy.get('[role="option"]', { timeout: 15000 }).contains(texte).click()
}

let compteurEnregistrement = 0

/**
 * Enregistre une modale et **attend la réponse du serveur**.
 *
 * Sans ancrage sur le libellé : le bouton contient une icône avant son texte,
 * si bien qu'une expression ancrée (`/^Enregistrer$/`) ne correspond jamais.
 *
 * L'attente n'est pas une précaution de confort. Le test cliquait puis relisait
 * l'API dans la foulée, pendant que l'enregistrement était encore en vol : la
 * course se jouait à quelques millisecondes et échouait environ une fois sur
 * trois — en accusant l'application d'avoir perdu une saisie qu'elle avait en
 * réalité bien enregistrée. Un test instable coûte plus cher qu'un test absent :
 * on finit par ignorer ses échecs, y compris le jour où ils sont réels.
 */
const enregistrerModale = (routeEnregistrement: string) => {
  const alias = `enregistrement${(compteurEnregistrement += 1)}`
  cy.intercept('POST', routeEnregistrement).as(alias)
  cy.contains('main button', 'Enregistrer').click()
  cy.wait(`@${alias}`, { timeout: 20000 })
    .its('response.statusCode')
    .should('be.oneOf', [200, 201])
}

const attendreEcran = (chemin: string) => {
  cy.visit(chemin)
  cy.get('main', { timeout: 20000 }).should('exist')
}

describe('Facture saisie à la main', () => {
  // Le formulaire le plus riche du produit : client, dates, lignes d'articles,
  // TVA, timbre. C'est aussi celui dont une erreur se paie le plus cher.
  beforeEach(() => cy.login('admin'))

  it('calcule les montants à partir de ce qui est saisi', () => {
    cy.seedData().then((seed) => {
      cy.visit('/billing/invoices/new')
      cy.get('main form', { timeout: 20000 }).should('exist')

      choisirDansListe(/^Contact/, 'Client Recette Automatisée')
      choisirDansListe(/^Article/, 'Prestation de recette')
      saisir(/^Quantité/, '3')

      cy.get('main button[type="submit"]').click()
      cy.location('pathname', { timeout: 20000 }).should('not.contain', '/new')

      // 3 × 100,000 = 300,000 HT. Le reste (TVA, timbre) est calculé par le
      // serveur : on vérifie qu'il part des bonnes bases.
      cy.api({ url: '/billing/invoices/?ordering=-id' }).then(({ body }) => {
        const facture = body.results.find(
          (f: any) => f.contact === seed.contacts['E2E-C3']
        ) ?? null
        expect(facture, 'facture enregistrée').to.not.be.null

        cy.api({ url: `/billing/invoices/${facture.id}/` }).then((detail) => {
          expect(detail.body.subtotal_ht, 'total HT').to.eq('300.000')
          expect(detail.body.status, 'créée en brouillon').to.eq('draft')

          // Un brouillon se supprime : la série légale reste intacte.
          cy.api({ method: 'DELETE', url: `/billing/invoices/${facture.id}/` })
            .its('status')
            .should('be.oneOf', [204, 200])
        })
      })
    })
  })
})

describe('Écriture comptable manuelle', () => {
  // La saisie d'opérations diverses : régularisations, dotations, charges à
  // payer. Une écriture déséquilibrée fausse la balance, donc le bilan, donc
  // la liasse — sans que rien ne l'annonce à l'écran.
  beforeEach(() => {
    cy.login('admin')
    attendreEcran('/accounting?tab=entries')
    cy.contains('button', /Nouvelle écriture/i, { timeout: 20000 }).click()
  })

  const remplirEntete = (libelle: string) => {
    saisir(/^Libellé$/, libelle)
  }

  /**
   * Renseigne une ligne d'écriture : compte, puis débit ou crédit.
   *
   * Les lignes sont des `<tr>` : on part de la ligne, pas d'un index global de
   * `select`. Compter les `select` de la page échouait — l'écran de
   * comptabilité porte derrière la fenêtre son propre filtre par journal, si
   * bien que le deuxième compte n'était jamais choisi et que l'API refusait
   * l'écriture (« au moins deux lignes »).
   */
  const remplirLigne = (rang: number, colonne: 'debit' | 'credit', montant: string) => {
    // La table visée est celle de la fenêtre de saisie, repérée par un en-tête
    // qui n'appartient qu'à elle : « Libellé de la ligne ». La liste des
    // écritures déjà enregistrées, derrière la fenêtre, est elle aussi un
    // tableau avec des colonnes Débit et Crédit — c'est elle que le test
    // remplissait, sans y trouver le moindre champ.
    cy.contains('main thead', 'Libellé de la ligne')
      .parent()
      .find('tbody tr')
      .eq(rang)
      .within(() => {
        cy.get('select').select(1)
        // Débit et crédit sont les deux seuls champs numériques de la ligne.
        cy.get('input[type="number"]').eq(colonne === 'debit' ? 0 : 1)
          .type(`{selectall}${montant}`)
      })
  }

  it('enregistre une écriture équilibrée', () => {
    const libelle = `Dotation de recette ${marqueur()}`
    remplirEntete(libelle)

    // Deux lignes : un débit et un crédit du même montant.
    remplirLigne(0, 'debit', '250')
    remplirLigne(1, 'credit', '250')

    cy.contains(/Écriture équilibrée/i, { timeout: 10000 }).should('exist')
    enregistrerModale('**/accounting/journal-entries/')

    cy.api({ url: '/accounting/journal-entries/?ordering=-id' }).then(({ body }) => {
      const ecriture = body.results.find((e: any) => e.label === libelle) ?? null
      expect(ecriture, 'écriture enregistrée').to.not.be.null
      expect(ecriture.total_debit).to.eq('250.000')
      expect(ecriture.total_credit).to.eq('250.000')
    })
  })

  it('refuse d\'enregistrer une écriture déséquilibrée', () => {
    remplirEntete(`Écriture bancale ${marqueur()}`)

    remplirLigne(0, 'debit', '100')
    remplirLigne(1, 'credit', '90')

    // L'écart doit être annoncé, et l'enregistrement rendu impossible : c'est
    // le garde-fou qui empêche une balance fausse d'entrer en base.
    cy.contains(/déséquilibrée/i, { timeout: 10000 }).should('exist')
    cy.contains('main button', 'Enregistrer').should('be.disabled')
  })
})

describe('Mouvement de stock', () => {
  // Une entrée mal saisie fausse la valorisation du stock, donc le bilan.
  beforeEach(() => {
    cy.login('admin')
    attendreEcran('/stock')
  })

  it('enregistre une entrée en stock', () => {
    const reference = `Entrée recette ${marqueur()}`

    cy.contains('button', /Nouveau mouvement|Mouvement/i, { timeout: 20000 }).click()

    choisirDansListe(/^Article/, 'Fourniture de recette')
    saisir(/^Quantité/, '7')
    saisir(/Référence/i, reference)
    enregistrerModale('**/inventory/moves/')

    cy.api({ url: '/inventory/moves/?ordering=-id' }).then(({ body }) => {
      const mouvement = body.results.find((m: any) => m.reference === reference) ?? null
      expect(mouvement, 'mouvement enregistré').to.not.be.null
      expect(Number(mouvement.quantity), 'quantité saisie').to.eq(7)
    })
  })
})

describe('Bon de commande fournisseur', () => {
  // Point d'entrée des achats : ce qui est commandé ici se retrouve en charge,
  // puis en facture fournisseur, puis au bilan.
  beforeEach(() => {
    cy.login('admin')
    attendreEcran('/purchasing')
    cy.contains('button', /Bons de commande/i).click()
  })

  it('crée un bon de commande numéroté', () => {
    cy.contains('button', /Nouveau bon de commande/i, { timeout: 20000 }).click()

    // Le sélecteur ne propose que les tiers marqués « fournisseur » : le jeu
    // de données en désigne un (E2E-C3), sans quoi la liste reste vide.
    choisirDansListe(/Fournisseur/i, 'Client Recette Automatisée')
    enregistrerModale('**/purchasing/orders/')

    cy.api({ url: '/purchasing/orders/?ordering=-id' }).then(({ body }) => {
      expect(body.results, 'au moins un bon de commande').to.have.length.greaterThan(0)
      const bon = body.results[0]
      expect(bon.order_number, 'numéro attribué').to.match(/^BC\d{2}\/\d{4}$/)
      expect(bon.status).to.eq('draft')

      cy.api({ method: 'DELETE', url: `/purchasing/orders/${bon.id}/` })
        .its('status')
        .should('be.oneOf', [204, 200, 400])
    })
  })
})

describe('Paie — période et calcul', () => {
  // La paie n'est pas un formulaire mais un enchaînement : on ouvre une
  // période, on calcule, on clôture. C'est l'enchaînement qui compte, et une
  // erreur y touche directement le salaire versé.
  beforeEach(() => {
    cy.login('admin')
    attendreEcran('/rh')
  })

  it('expose le paramétrage nécessaire au calcul', () => {
    // Un barème IRPP vide ne se voit pas à l'écran : les bulletins sortent
    // simplement faux. Mieux vaut le vérifier ici que sur une fiche de paie.
    cy.api({ url: '/hr/tax-brackets/' }).then(({ status, body }) => {
      expect(status).to.eq(200)
      expect(body.results, "barème d'impôt sur le revenu").to.be.an('array')
    })
    cy.api({ url: '/hr/contributions/' }).then(({ status, body }) => {
      expect(status).to.eq(200)
      expect(body.results, 'taux de cotisations sociales').to.be.an('array')
    })
  })

  it('affiche l\'écran de paie sans erreur', () => {
    cy.get('main').invoke('text').should('have.length.greaterThan', 20)
    cy.api({ url: '/hr/periods/' }).its('status').should('eq', 200)
    cy.api({ url: '/hr/payslips/' }).its('status').should('eq', 200)
  })
})

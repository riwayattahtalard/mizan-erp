# Recette automatisée (Cypress)

Cette campagne rejoue, sans intervention humaine, l'essentiel du parcours décrit
dans `PLAN_DE_TEST.md` — la recette manuelle de deux journées. Elle ne remplace
pas ce document (certains contrôles se font à l'œil : mise en page d'un PDF,
lisibilité d'un état), mais elle en couvre la partie mécanique, celle qu'on ne
rejoue jamais assez souvent.

Elle tourne contre la **vraie pile** (Django + Postgres + front Vite). Rien
n'est bouchonné : c'est le seul moyen de vérifier que l'écran, l'API, les
permissions et la base s'accordent.

## Intégration continue

`.github/workflows/tests.yml` rejoue tout à chaque poussée et sur chaque pull
request, en trois étages : tests unitaires du front, suite Django, puis cette
campagne contre la pile complète. Un étage qui tombe arrête les suivants — nul
besoin de lancer Cypress si le backend est déjà cassé. Les captures d'écran des
échecs sont conservées comme artefacts : c'est le seul moyen de comprendre ce
qui s'est passé sur une machine à laquelle personne n'a accès.

## Lancer

```bash
make up            # la pile doit tourner
make e2e           # jeu de données + campagne complète (~2 min)
make e2e-open      # mode interactif, pour écrire ou déboguer un test
```

Ou depuis `frontend/` : `npm run e2e`, `npm run e2e:open`, `npm run e2e:seed`.

Un seul spec :

```bash
cd frontend
npm run e2e:seed
npx cypress run --spec 'cypress/e2e/01-parcours/02-facturation.cy.ts'
```

> **Terminal VS Code** : Cypress hérite de `ELECTRON_RUN_AS_NODE=1` et son
> binaire démarre alors en simple Node (« bad option: --no-sandbox »). Les
> scripts npm neutralisent la variable ; en appel direct, préfixez par
> `env -u ELECTRON_RUN_AS_NODE`.

## Les données

Tout part de `python manage.py seed_e2e`, exécutée automatiquement par
`npm run e2e:seed`, qui écrit `cypress/fixtures/seed.json` (identifiants du jeu
de données, lu par les tests via `cy.seedData()`).

La commande est **idempotente** : elle repère ses objets par des codes stables
(`E2E-…`) et ne touche à rien d'autre. Elle travaille sur la société
**Rock Star Games**, et sur elle seule.

| Élément | Repère | Détail |
|---|---|---|
| Société | Rock Star Games | activée, plan le plus élevé (toutes les fonctionnalités) |
| Compte admin | `e2e.admin@rockstar.test` | `E2ePassw0rd!`, toutes les sections |
| Compte restreint | `e2e.limite@rockstar.test` | `E2ePassw0rd!`, sections « Tableau de bord » et « Clients » |
| Client 1 | `E2E-C1` | Utilisateur Demo — **vraie adresse e-mail et vrai numéro** |
| Client 2 | `E2E-C2` | Demo Utilisateur GTA — **vraie adresse e-mail et vrai numéro** |
| Client 3 | `E2E-C3` | fictif, réservé aux scénarios destructifs |
| Articles | `E2E-ART-SERV` (100,000) et `E2E-ART-PROD` (25,000) | prix choisis pour tomber juste |
| Site | `E2E-S1` | rattaché au client 1 |
| Dépôt | Dépôt de recette | pour les mouvements de stock |

Le compte restreint n'est pas un détail : sans lui, aucun test ne prouve qu'une
permission **refuse** réellement quelque chose.

### ⚠ Les coordonnées réelles

Les clients 1 et 2 portent les adresses e-mail et les numéros de téléphone
fournis pour tester les envois de bout en bout. Conséquence : tout scénario qui
envoie pour de bon écrit à de vraies personnes.

Ces scénarios sont donc **isolés dans `03-notifications/` et désactivés par
défaut**. Pour les jouer ponctuellement :

```bash
CYPRESS_realNotifications=1 npx cypress run --spec 'cypress/e2e/03-notifications/*'
```

Ne les activez jamais dans une boucle d'intégration continue : quelques dizaines
d'exécutions suffisent à faire classer l'expéditeur en spam — et le seul test
qui compte ici (« le message arrive-t-il ? ») deviendrait faux.

## Organisation

```
04-parcours-client/ le parcours d'un vrai client, de bout en bout et
                   entièrement à l'écran : devis → facture → règlement →
                   comptabilité → portail
00-smoke/          toutes les pages s'ouvrent : 46 routes du menu,
                   puis 50 écrans internes (rapports, sous-listes,
                   formulaires, fiches, pages publiques à jeton)
01-parcours/       connexion, clients, facturation, comptabilité,
                   achats/stock, terrain, CRM/RH/caisse, exports
02-securite/       permissions par section, cloisonnement multi-société
03-notifications/  envois réels — opt-in
```

Le second smoke est le moins spectaculaire et le plus rentable : le menu ne
montre qu'une entrée « Comptabilité », derrière laquelle vivent **vingt et un
rapports** — bilan, liasse, balance âgée, résultat SCE. Sans lui, un état
pouvait tomber en panne sans qu'aucun test ne s'en aperçoive. Il couvre aussi
les trois pages qu'un client voit sans compte (portail, signature de devis,
formulaire de demande) : le test génère un vrai jeton par l'API, vide la
session, puis ouvre la page comme le ferait le client.

Le fichier `01-parcours/09-exports.cy.ts` mérite sa propre mention : il
vérifie **chaque bouton Excel ou PDF du produit** — les quatorze rapports
comptables dans les deux formats, la déclaration mensuelle, le FEC, la liasse,
le dossier de période, la facture, le devis, le bon de livraison, le relevé de
compte, le certificat de retenue à la source, l'aperçu du configurateur, un
rapport personnalisé et la fiche agent.

Il ne se contente pas du code HTTP : il lit la **signature du fichier**
(`%PDF`, `PK` pour un ZIP ou un `.xlsx`). C'est ce qui distingue un vrai export
d'un JSON d'erreur renvoyé avec les mêmes en-têtes — la panne exacte qui a
motivé ce fichier, sur l'onglet Impayés de la comptabilité.

Le volume, lui, se teste sans navigateur : `apps/accounting/tests/
test_export_rapports.py` vérifie qu'un rapport de plusieurs milliers de lignes
bascule bien sur sa synthèse. La recette tourne sur un jeu de données réduit et
ne peut pas atteindre ce seuil.

Deux niveaux, volontairement distincts :

- **par l'écran** (`cy.visitApp`) pour ce qui doit être vu : la page s'affiche,
  la donnée y apparaît, le menu masque ce qui est interdit ;
- **par l'API** (`cy.api`) pour les règles métier : numérotation légale,
  verrouillage, équilibre d'une écriture, refus d'un compte restreint.

Préparer les données d'un test en passant par l'écran rendrait chaque test
tributaire de tous les écrans qui le précèdent : la préparation passe donc
toujours par l'API.

**Une exception, et elle compte** : `01-parcours/07-saisie-ecran.cy.ts` crée de
la donnée comme le fait un utilisateur — en tapant dans le formulaire et en
cliquant sur « Enregistrer » — puis relit en base pour vérifier que ce qui a
été saisi est bien ce qui a été enregistré. Un écran peut afficher un succès
sans rien envoyer ; c'est exactement ce défaut-là qu'on cherche. Sans ce
fichier, les formulaires étaient *ouverts* par le smoke mais jamais *soumis*.

## Ce que la campagne ne couvre pas

À dire clairement, pour ne pas se croire couvert :

- les **applications mobiles** (React Native) — hors de portée de Cypress ;
- **TTN / TunTrust** — dépend d'un tiers et d'un certificat ;
- les **appels WebRTC** et les **notifications push** ;
- l'**OCR** et l'import Odoo ;
- l'**exactitude comptable fine** (ventilation ligne à ligne) : mieux testée
  côté Django, dans `backend/apps/accounting/tests/` ;
- le **rendu des PDF** : la campagne vérifie que le document est produit, pas
  qu'il est beau.

## Couverture des formulaires

Les 21 formulaires de l'application sont **ouverts** par le smoke (les champs
s'affichent, aucune erreur JavaScript). Dix d'entre eux sont en plus **remplis
et enregistrés**, puis relus en base — le seul moyen de détecter un
enregistrement qui échoue en silence.

Le critère de choix n'est pas la complexité mais le silence de la panne : une
catégorie qui ne s'enregistre pas se remarque dans la seconde, une facture aux
montants faux se découvre au contrôle fiscal.

| Formulaire | Fichier |
|---|---|
| Client (création, modification), article | `01-parcours/07-saisie-ecran` |
| Facture, écriture comptable, mouvement de stock, bon de commande, paie | `01-parcours/08-formulaires-metier` |
| Devis, règlement | `04-parcours-client` |

## Défauts que la campagne a déjà mis au jour

Trois, dès la première exécution — c'est à cela qu'elle sert.

1. **Règlement impossible dans une société neuve** *(bloquant, corrigé)*.
   `Payment.payment_number` était unique pour toute la base alors qu'il est
   généré par société (`PAY-26-000001` recommence à 1 pour chacune) : dès
   qu'une deuxième société enregistrait son premier règlement, le numéro
   entrait en collision et l'API répondait 400. L'unicité est désormais portée
   par le couple `(société, numéro)` — migration `billing.0019`. Le test
   `01-parcours/02-facturation.cy.ts › encaisse un règlement` couvre le cas.

2. **Un compte restreint ne peut pas démarrer l'application** *(non corrigé)*.
   Au démarrage, le front appelle `/companies/` et
   `/companies/<id>/entitlements/`, deux routes rattachées à la section « Mes
   sociétés ». Un utilisateur dont les sections ne l'incluent pas reçoit deux
   403 et se retrouve à l'écran de connexion. Contourné dans le jeu de données
   (la section est accordée au compte restreint) ; le correctif propre serait
   d'exempter ces deux routes du cloisonnement par section, comme le fait déjà
   `UserViewSet` pour les actions personnelles.

3. **Le numéro légal n'apparaissait pas sur la facture** *(corrigé)*.
   `InvoiceDetail` lisait `invoice.number`, un champ que l'API n'expose pas
   (elle sert `invoice_number`) : l'en-tête affichait « Facture » tout court, le
   document imprimable sortait sans référence, et la confirmation de
   suppression demandait de supprimer « la facture  ». Pour un ERP tunisien,
   c'est l'identité légale du document qui manquait à l'écran. Trois lignes
   corrigées ; l'étape 6 du parcours client le vérifie désormais.

4. **La conversion d'un devis consommait aussitôt un numéro légal**
   *(corrigé)*. `SalesOrder.convert_to_invoice()` créait la facture avec
   `status='open'`, ce qui déclenchait la numérotation sans relecture — alors
   qu'une facture ouverte non envoyée reste modifiable (`is_locked`) : un
   numéro de la série légale se trouvait posé sur des montants encore
   susceptibles de changer, et un devis converti puis abandonné laissait un
   trou dans la série. La conversion produit désormais un **brouillon**, que
   l'utilisateur valide par « Confirmer et ouvrir » — le même geste que pour
   une facture saisie à la main. Couvert par trois tests dans
   `backend/apps/billing/tests_numbering.py` et par l'étape 6 du parcours
   client.

5. **Le bouton d'enregistrement des formulaires était recouvert** *(corrigé)*.
   Le lanceur de l'assistant IA est en `fixed bottom-6 right-6 z-30` et les
   actions des formulaires sont alignées à droite en bas de page : « Créer »
   passait sous le rond de l'assistant, et l'utilisateur qui le visait ouvrait
   le chat. Le contenu porte désormais une marge basse (`pb-24` sur le
   `<main>` de `DashboardLayout`). Les tests cliquent sans `{ force: true }` :
   une régression de mise en page les ferait donc échouer.

6. **Un compte aux sections restreintes ne pouvait pas démarrer l'application**
   *(corrigé)*. Le front appelle `/companies/` et `/companies/<id>/entitlements/`
   au démarrage ; ces routes étaient rattachées à la section « Mes sociétés »,
   si bien qu'un utilisateur qui ne l'avait pas recevait deux 403 et se
   retrouvait à l'écran de connexion — la fonctionnalité de permissions par
   section était inutilisable en pratique. `CompanyViewSet` exempte désormais
   ses actions de démarrage (`list`, `retrieve`, `entitlements`, `switch`), à
   la manière de `UserViewSet` pour les actions personnelles. Le cloisonnement
   reste entier : on ne voit que ses propres sociétés, et l'écriture demeure
   soumise aux sections.

7. **L'interface démarrait en anglais** *(corrigé)* *(non corrigé, mineur)*. `uiSlice` prend
   `'en'` par défaut quand rien n'est enregistré, alors que la configuration
   i18n annonce « l'app démarre en français par défaut ». Un nouveau poste voit
   donc l'application en anglais jusqu'au premier choix de langue. La session
   Cypress force `language=fr` pour rendre les libellés déterministes.

8. **Le dépôt d'un mouvement de stock n'était pas réellement sélectionné**
   *(corrigé)*. La fenêtre s'initialise avec le premier dépôt, mais la liste
   arrive après son ouverture : la valeur restait vide tandis que le `<select>`
   affichait le premier dépôt, faute d'option neutre. L'utilisateur voyait un
   dépôt choisi, l'API recevait `null` et répondait « Ce champ ne peut être
   nul » — sans même nommer le champ fautif. Le dépôt est désormais posé dès
   l'arrivée de la liste, et le bouton reste inactif tant qu'il manque.

9. **Une écriture manuelle n'était pas enregistrée en une seule transaction**
   *(corrigé)*. `ATOMIC_REQUESTS` n'est pas activé : chaque écriture ORM était
   validée séparément, si bien que l'en-tête de l'écriture arrivait en base
   avant ses lignes. Le grand livre exposait donc, le temps que les lignes
   suivent, une écriture **déséquilibrée** — une balance fausse, ce que la
   partie double est précisément censée rendre impossible. À la modification
   c'était pire : les lignes étaient supprimées puis réécrites, et un incident
   entre les deux laissait l'écriture vide pour de bon. `create` et `update` de
   `JournalEntrySerializer` sont désormais `@transaction.atomic`, et
   `apps/accounting/tests/test_posting_extended.py` vérifie qu'un incident
   pendant l'écriture des lignes ne laisse rien derrière lui.

   C'est la campagne qui l'a révélé, mais **par accident** : le test lisait
   l'API sans attendre la fin de l'enregistrement, et tombait une fois sur
   trois sur l'état intermédiaire. Les deux défauts ont été corrigés — celui de
   l'application, et celui du test (voir ci-dessous).

9. **La page « API et webhooks » était injoignable en développement**
   *(corrigé)*. Le proxy Vite interceptait `/api`, préfixe qui est aussi une
   route de l'application : ouverture directe et rechargement répondaient 404.
   Le proxy cible désormais `/api/v1`.

### Numérotation : chaque société est indépendante *(corrigé)*

Le même défaut courait sur six numérotations, dans les deux sens : soit la
suite était engendrée pour toute la base (facture, bon de livraison), soit elle
était engendrée par société mais portait une unicité globale (devis,
règlement), soit elle n'avait aucune unicité (bon de commande, ticket).
Conséquences constatées : une société nouvellement créée ne pouvait émettre ni
devis ni règlement, et les séries de factures se renvoyaient des trous.

| Document | Avant | Après |
|---|---|---|
| Facture / avoir | suite commune à toute la base | par société |
| Devis `DEV` | engendré par société, unicité globale | par société |
| Bon de livraison `BL` | suite commune | par société |
| Contrat `CTR` | référence unique dans toute la base | par société |
| Bon de commande `BC` | aucune unicité | par société |
| Ticket `TK` | aucune unicité | par société |
| Règlement `PAY` | engendré par société, unicité globale | par société |

Migrations `billing.0019`, `billing.0020`, `contracts.0011`, `helpdesk.0003`,
`purchasing.0005`. **L'historique n'a pas été renuméroté** — une facture émise
ne se réécrit pas : chaque société repart de son propre maximum et sa suite est
continue à partir de là. Couvert par `backend/apps/billing/tests_numbering.py`
(8 tests) et par le parcours facturation de cette campagne.

## Écrire un test

```ts
it('refuse une écriture déséquilibrée', () => {
  cy.api({
    method: 'POST',
    url: '/accounting/journal-entries/',
    body: { /* … */ },
  }).its('status').should('eq', 400)
})
```

Quelques règles apprises en construisant cette campagne :

- **Ne jamais faire échouer la connexion d'un compte réel.** django-axes bloque
  un compte après six échecs, quinze minutes durant : le test « mauvais mot de
  passe » utilise donc une adresse inexistante. `seed_e2e` purge en plus le
  verrou des deux comptes de recette à chaque lancement, pour qu'un blocage
  accidentel ne fasse pas tomber toute la campagne en 429.

- `cy.api()` ne fait **pas** échouer le test sur un statut d'erreur : la moitié
  des vérifications portent justement sur des refus (400, 403).
- Le taux de TVA se transmet **en décimal** (`0.19`), jamais en pourcentage.
- Une facture validée ne peut plus être supprimée : les tests qui en créent en
  laissent derrière eux, c'est normal, la société de recette est faite pour ça.
- Une exception JavaScript non rattrapée fait échouer le test : c'est voulu,
  c'est l'écran blanc que verrait le client.
- **Après avoir enregistré, attendez la réponse avant de relire.** Cliquer puis
  interroger l'API dans la foulée lance une course : `08-formulaires-metier`
  échouait ainsi une fois sur trois, en accusant l'application d'avoir perdu
  une saisie qu'elle avait bien enregistrée. Le helper `enregistrerModale()`
  prend donc la route attendue, pose un `cy.intercept` et attend la réponse.
  Un test instable coûte plus cher qu'un test absent : on finit par ignorer ses
  échecs, y compris le jour où ils sont réels.

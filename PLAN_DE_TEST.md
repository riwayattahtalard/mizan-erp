# Plan de recette — de la société vide au bilan

> Parcours complet à suivre **avant de livrer au client**. Il part d'une base
> neuve et traverse tous les modules dans l'ordre où une entreprise les
> rencontre réellement, pas dans l'ordre du menu.
>
> Chaque étape donne **ce qu'on fait**, **ce qu'on vérifie**, et — c'est le plus
> utile — **ce qui doit clocher**. Un test qui ne dit pas à quoi ressemble
> l'échec ne se rate jamais : on regarde l'écran, ça s'affiche, on coche.
>
> Rédigé le 27/08/2026. Durée réaliste : **deux journées**, en deux sessions.
> Les montants sont choisis pour tomber juste : ne les changez pas, ils servent
> de repères de contrôle.

---

## Comment s'en servir

- **Sur une base neuve.** Pas sur la base de démonstration, pas sur la copie de
  production. Une base déjà remplie masque exactement ce qu'on teste : les
  écrans vides, les séquences qui démarrent à 1, les alertes qui n'ont encore
  rien à signaler.
- **Dans l'ordre.** Les phases dépendent les unes des autres : la facturation a
  besoin du catalogue, la comptabilité des factures, la clôture de tout.
- **En notant les écarts, pas en réparant.** Ouvrez un fichier à côté, notez
  « étape 4.3 : le total affiche 0 ». On corrige ensuite, à froid. Réparer en
  cours de route fait perdre le fil et laisse la moitié du parcours non testée.
- **Deux comptes ouverts.** Un administrateur, et un compte restreint créé en
  phase 2. La moitié des défauts de cloisonnement ne se voient qu'en basculant
  de l'un à l'autre.

### Légende

| Marque | Sens |
|---|---|
| ▸ | action à faire |
| ✓ | résultat attendu |
| ⚠ | ce qui doit clocher — si ça passe, il y a un défaut |

---

## Phase 0 — Mise en route

**0.1 Base neuve**

- ▸ Repartir d'une base vide (`reset_database` ou base fraîche), lancer les
  migrations, créer le super-utilisateur.
- ✓ La connexion aboutit, le tableau de bord s'ouvre vide.
- ⚠ Un tableau de bord qui affiche des chiffres sur une base neuve : les
  données viennent d'ailleurs, tout le reste du parcours est faussé.

**0.2 Société**

- ▸ Créer la société **« Atelier Ben Salah »**, matricule fiscal renseigné,
  adresse complète, logo chargé.
- ▸ Choisir l'offre **Mizan Entreprise** (toutes les fonctionnalités), sinon la
  moitié des sections resteront invisibles et vous croirez à un bug.
- ✓ Le nom et le logo apparaissent en haut de l'écran.

**0.3 Plan comptable**

- ▸ Lancer le semis du plan comptable tunisien pour la société.
- ✓ La liste des comptes contient 411, 401, 4367, 707, 54, 532, 65, 75.
- ⚠ Si le semis est oublié, la première facture ne produira aucune écriture et
  le diagnostic du journal l'indiquera. C'est le piège n° 1 d'une base neuve.

---

## Phase 1 — Référentiels

**1.1 Catalogue**

- ▸ Créer deux catégories : *Fournitures* (compte de produit 707) et
  *Prestations* (706).
- ▸ Créer quatre articles :

| Nom | Type | Prix | TVA | TTC ? |
|---|---|---|---|---|
| Filtre à air | Produit stockable | 25,000 | 19 % | non (HT) |
| Vidange complète | Service | 80,000 | 19 % | non (HT) |
| Café | Produit stockable | 2,380 | 19 % | **oui** (TTC) |
| Contrat entretien | Service, au mois | 150,000 | 19 % | non |

- ✓ Le café affiche 2,380 en caisse et 2,000 HT en facture. C'est le test du
  drapeau « prix TTC » : s'il est ignoré, on vend 19 % à côté sans que rien ne
  le signale.

**1.2 Clients et sites**

- ▸ Créer trois contacts : **Société Gamma** (entreprise, matricule fiscal),
  **Karim Exemple** (particulier), **Fournitures Sud** (fournisseur).
- ▸ Créer deux sites rattachés à Société Gamma, avec adresses distinctes.
- ✓ Les sites apparaissent sur la fiche du client.

**1.3 Dépôt et stock initial**

- ▸ Créer le dépôt *Magasin*.
- ▸ Entrer 50 filtres à air à 15,000 de coût, et 200 cafés à 1,200.
- ✓ L'état du stock affiche 50 et 200.

---

## Phase 2 — Comptes et cloisonnement

C'est la phase que l'on saute et que l'on regrette. Un défaut de cloisonnement
ne se voit jamais depuis un compte administrateur.

**2.1 Comptes**

- ▸ Créer **Karim** (rôle agent, sections : passages et planning uniquement).
- ▸ Créer **Nadia** (rôle comptable, sections : comptabilité, facturation,
  achats).

**2.2 Vérifications de cloisonnement**

- ▸ Se connecter en Karim.
- ✓ Le menu ne montre ni Facturation, ni Comptabilité, ni RH.
- ▸ Coller dans la barre d'adresse l'URL d'une facture.
- ⚠ **Si la page s'ouvre, c'est un défaut grave.** Cacher une entrée de menu
  n'est pas une permission ; c'est le serveur qui doit refuser.
- ▸ Se connecter en Nadia, ouvrir la comptabilité.
- ✓ Accès complet à la comptabilité, aucun accès aux ressources humaines.

**2.3 Cloisonnement entre sociétés**

- ▸ Créer une seconde société **« Témoin »** avec un client dedans.
- ▸ Depuis Atelier Ben Salah, chercher ce client.
- ⚠ S'il apparaît, arrêtez tout le reste : plus rien n'a de valeur tant que ce
  point n'est pas corrigé.

---

## Phase 3 — Cycle de vente

**3.1 Devis**

- ▸ Devis pour Société Gamma : 4 filtres + 2 vidanges.
- ✓ Total HT 260,000 · TVA 49,400 · TTC 309,400 (le devis ne porte pas de
  timbre).
- ▸ Envoyer le devis par courriel, puis le faire signer par le lien de
  signature.
- ✓ Le devis passe en signé, la trace de signature est conservée.

**3.2 Facture**

- ▸ Transformer le devis en facture, puis **valider**.
- ✓ Le numéro devient `26/000001` — la première de la série.
- ✓ Le total passe à **310,400** : le timbre de 1,000 s'ajoute à la facture,
  pas au devis.
- ⚠ Un numéro attribué **avant** validation : les brouillons supprimés
  feraient des trous dans la série.
- ▸ Essayer de modifier la date de la facture validée.
- ⚠ Si la modification passe, l'inaltérabilité n'est pas tenue.

**3.3 Écriture automatique**

- ▸ Ouvrir la comptabilité, journal des ventes.
- ✓ Une écriture équilibrée : 411 débit 310,400 ; 706 ou 707 crédit 260,000
  selon la nature des articles ; 4367 crédit 49,400 ; 4369 crédit 1,000.

**3.4 Règlement**

- ▸ Encaisser 310,400 par virement.
- ✓ La facture passe à *payée*, une écriture 532 / 411 apparaît.
- ▸ Encaisser une seconde facture avec **retenue à la source à 1 %**.
- ✓ Le compte 4364 porte la retenue, le 411 est soldé du montant **total** et
  non du net reçu.

**3.5 Avoir**

- ▸ Émettre un avoir sur la facture 26/000001, pour un filtre.
- ✓ Numéro `AV26/000001`, écriture en sens inverse, le montant avoiré sort des
  impayés.
- ⚠ Un avoir qui modifie la facture d'origine au lieu de la contrepasser.

**3.6 Reste du cycle**

- ▸ Bon de livraison depuis une facture, PDF généré.
- ▸ Facture récurrente mensuelle sur le contrat d'entretien, échéance
  déclenchée à la main.
- ▸ Relance d'impayé sur une facture échue (activer les relances d'abord).
- ▸ Portail client : ouvrir le lien, vérifier que le client voit **ses**
  factures et rien d'autre.

---

## Phase 4 — Achats

- ▸ Commande fournisseur à Fournitures Sud : 20 filtres à 15,000.
- ▸ Réceptionner la commande.
- ✓ Le stock passe de 50 à 70.
- ▸ Enregistrer la facture d'achat correspondante.
- ✓ Écriture : 607 débit 300,000 ; 4366 débit 57,000 ; 401 crédit 357,000.
- ▸ Régler le fournisseur **avec retenue à la source**.
- ✓ Le 4362 porte la retenue à reverser, la trésorerie ne sort que le net.

---

## Phase 5 — Terrain

**5.1 Planning et passages**

- ▸ Planifier trois passages sur les sites de Société Gamma, sur trois jours.
- ▸ Assigner Karim.
- ▸ Se connecter en Karim (ou sur l'application mobile) et pointer un passage
  par **scan du QR du site**.
- ✓ Le passage bascule en réalisé, avec l'heure et la position.
- ⚠ Un passage pointable sans être sur place, ou pointable deux fois.

**5.2 Facturation des passages**

- ▸ Générer la facture du mois depuis les passages réalisés.
- ✓ Une facture par client, une ligne par passage.

**5.3 Carte et tournée**

- ▸ Ouvrir la carte, optimiser la tournée du jour.
- ✓ Un ordre de visite est proposé, avec des distances.

---

## Phase 6 — Point de vente

**6.1 Réglages**

- ▸ Créer la caisse **Comptoir** (mode commerce, dépôt *Magasin*).
- ▸ Ouvrir la session avec un fond de **100,000**.

**6.2 Vente**

- ▸ Ticket : 2 cafés. ✓ Total **4,760**, dont 0,760 de TVA.
- ▸ Encaisser en espèces, toucher « 5 DT ».
- ✓ L'écran affiche **À rendre 0,240**.
- ✓ Le stock de café passe de 200 à 198.
- ▸ Refaire un ticket, régler moitié espèces moitié carte.
- ▸ Essayer d'encaisser un ticket avec un montant inférieur au total.
- ⚠ S'il passe, un ticket à moitié réglé serait compté comme payé.

**6.3 Remboursement**

- ▸ Rembourser un ticket de 2 cafés.
- ✓ Un **ticket inverse** apparaît, l'original reste intact, le stock remonte.
- ▸ Tenter de rembourser une seconde fois le même ticket.
- ⚠ S'il passe, le même article se rembourse indéfiniment.

**6.4 Facture depuis un ticket**

- ▸ Sur un ticket encaissé, cliquer « Émettre une facture », client Société
  Gamma.
- ✓ Numéro légal attribué, **pas de timbre**, facture marquée réglée.
- ⚠ Une facture qui reste en impayé partirait en relance chez un client qui a
  payé au comptoir.

**6.5 Mouvements et clôture**

- ▸ Enregistrer un retrait de **50,000**, motif « dépôt en banque ».
- ▸ Clôturer en comptant **54,760**.
- ✓ L'écran ne montre l'attendu **qu'après** la saisie du comptage.
- ✓ Écart 0,000. Une écriture de recette apparaît au journal de caisse — **une
  seule**, pas une par ticket.
- ✓ Le ticket facturé en 6.4 **n'est pas** dans cette recette.
- ▸ Refaire une session et clôturer avec 5,000 manquants.
- ✓ L'écart part au compte 65, pas dans le chiffre d'affaires.

**6.6 Restauration**

- ▸ Créer une caisse *Salle*, une zone, quatre tables.
- ▸ Ouvrir un ticket sur la table 2, ajouter deux plats, envoyer en cuisine.
- ▸ Réappuyer sur « Envoyer ». ⚠ Si les plats repartent, ils seront refaits.
- ▸ Déplacer le ticket vers la table 4, partager l'addition en deux.
- ✓ Deux tickets sur la même table, réglables séparément.

---

## Phase 7 — Projets et temps

- ▸ Créer le projet **Rénovation Gamma**, budget 5 000 DT, client Société Gamma.
- ▸ Trois tâches, une assignée à Karim.
- ▸ Saisir 6 h de temps sur deux jours.
- ▸ Enregistrer une note de frais de 45,000 avancée par le salarié.
- ✓ L'écriture porte le 4257 (à rembourser), pas la trésorerie.
- ▸ Rattacher une facture au projet.
- ✓ La rentabilité affiche produits, coût du temps et marge.

---

## Phase 8 — Ressources humaines

- ▸ Créer deux employés, dont Karim, avec contrat et salaire.
- ▸ Pointage d'entrée et de sortie sur une journée.
- ⚠ Vérifier que le temps de travail vient **du pointage** et jamais des
  passages : un passage n'est pas une heure travaillée.
- ▸ Demande de congé, validation par le responsable.
- ▸ Lancer une période de paie, générer les bulletins.
- ✓ Écriture de paie : 64 débit ; 425, 432 et 4362 crédit.
- ▸ Ouvrir un poste au recrutement, copier le lien public, postuler depuis une
  fenêtre privée.
- ▸ Recruter le candidat.
- ✓ La fiche employé est créée **sans ressaisie**, le parcours d'intégration
  démarre, le poste se ferme.

---

## Phase 9 — Parc, assistance, CRM

**9.1 Parc**

- ▸ Créer un véhicule avec une assurance expirant dans 15 jours.
- ✓ L'alerte apparaît en tête d'écran.
- ▸ Saisir la prime d'assurance **avec sa date de validité**.
- ✓ L'alerte repasse au vert. ⚠ Sans la date, elle reste rouge après paiement.
- ▸ Deux pleins avec relevés de kilométrage.
- ✓ Le coût au kilomètre apparaît. Avec un seul relevé, il doit rester vide.

**9.2 Assistance**

- ▸ Politique de SLA, puis ticket urgent pour Société Gamma.
- ✓ Les échéances de réponse et de résolution sont calculées.
- ▸ Répondre, résoudre, clore, rouvrir.
- ▸ Ouvrir un ticket **depuis le portail client**.

**9.3 CRM**

- ▸ Opportunité, déplacement dans le pipeline, gain.
- ▸ Formulaire public de prospect, soumission depuis une fenêtre privée.

---

## Phase 10 — Plateforme

**10.1 Champs personnalisés**

- ▸ Ajouter un champ *Numéro de client historique* sur les contacts.
- ✓ Il apparaît sur la fiche, se saisit, se retrouve en rapport.

**10.2 Validations**

- ▸ Circuit : toute commande fournisseur de plus de 1 000 DT passe par le
  gérant.
- ▸ Créer une commande de 1 500 DT.
- ✓ Elle part en validation au lieu d'être émise.
- ▸ En administrateur, essayer de la passer outre.
- ⚠ Un administrateur qui court-circuite le circuit sans laisser de trace.

**10.3 Automatisations**

- ▸ Règle : ticket urgent → prévenir le responsable.
- ✓ La notification arrive, et **une seule fois**.

**10.4 Rapports**

- ▸ Rapport « Factures par client sur le trimestre », enregistré et exporté.
- ▸ Rapport « Ventes par article (caisse) ».
- ▸ Se connecter en Karim et ouvrir un rapport de facturation partagé.
- ⚠ S'il l'exécute, la restriction porte sur l'écran et non sur la donnée.

**10.5 API et webhooks**

- ▸ Émettre une clé en **lecture seule**, restreinte aux contacts.
- ▸ Appeler `GET /api/v1/contacts/` avec la clé. ✓ 200.
- ▸ Appeler `POST /api/v1/contacts/`. ⚠ Doit être refusé.
- ▸ Appeler `GET /api/v1/billing/invoices/`. ⚠ Doit être refusé.
- ▸ Révoquer la clé, rappeler. ✓ Refusé.
- ▸ Webhook sur `invoice.validated` vers un service d'essai (webhook.site ou
  équivalent), bouton « Essai », puis valider une vraie facture.
- ✓ Les deux envois arrivent, signés, et figurent au journal.

**10.6 Documents et discussions**

- ▸ Déposer un document dans un dossier, en charger une seconde version.
- ✓ L'historique des versions est conservé.
- ▸ Commenter une facture en interne, puis en visible client.
- ✓ Le portail montre le second et pas le premier.

---

## Phase 11 — Comptabilité et clôture

C'est ici que tout ce qui précède se vérifie d'un coup : si une seule opération
a mal été comptabilisée, la balance le dira.

**11.1 Contrôles**

- ▸ Ouvrir le diagnostic du journal.
- ✓ Aucun document en échec de comptabilisation.
- ▸ Balance générale.
- ✓ Total débit = total crédit.
- ▸ Grand livre du compte 411, puis balance âgée.
- ✓ Les soldes par client correspondent aux impayés.

**11.2 Banque**

- ▸ Importer un relevé bancaire (fichier CSV), rapprocher les lignes.
- ✓ Les règlements se rapprochent, les lignes non pointées restent visibles.

**11.3 Budgets**

- ▸ Budget 2026 sur le poste 60, doté de 3 000 DT.
- ✓ Le consommé reprend les achats de la phase 4, l'engagé les commandes non
  facturées.
- ▸ Passer une commande qui fait dépasser.
- ✓ L'écran passe en orange puis en rouge.

**11.4 Immobilisations et trésorerie**

- ▸ Immobiliser le véhicule, lancer l'amortissement du mois.
- ▸ Ouvrir le tableau de flux de trésorerie.
- ✓ La trésorerie de clôture correspond au solde des comptes 54 et 532.

**11.5 États**

- ▸ Bilan (NC 01), état de résultat, notes.
- ▸ Générer la **liasse fiscale** et le **FEC**.
- ✓ Les fichiers se téléchargent. La liasse indique qu'elle n'est **pas**
  validée contre un schéma officiel — c'est attendu, voir
  [VALIDATIONS_EXTERNES.md](VALIDATIONS_EXTERNES.md) § 1.

**11.6 Verrou de période**

- ▸ Verrouiller les périodes jusqu'à la fin du mois précédent.
- ▸ Essayer d'antidater une facture dans la période verrouillée.
- ⚠ Si elle passe, le verrou ne protège rien.
- ▸ Vérifier qu'une opération **du mois en cours** reste possible.
- ⚠ Un verrou qui bloque aussi le mois ouvert empêcherait de travailler.

---

## Phase 12 — Mobile et notifications

- ▸ Installer l'APK **Mizan Terrain**, se connecter en Karim.
- ✓ Les passages du jour apparaissent, le scan QR fonctionne hors ligne puis
  synchronise.
- ▸ Installer **Mizan Direction**, se connecter en administrateur.
- ⚠ Vérifier qu'un compte terrain **ne peut pas** se connecter à l'application
  direction : le refus doit venir du serveur.
- ▸ Déclencher une notification (nouveau ticket urgent).
- ✓ Elle arrive en push sur le téléphone.

---

## Phase 13 — Relecture finale

- ▸ Ouvrir le **guide** dans l'application : chaque section testée doit avoir sa
  fiche.
- ▸ Ouvrir le **changelog** : la dernière entrée doit correspondre à ce qui
  vient d'être testé.
- ▸ Relire les écrans en **thème sombre** — les tableaux et les badges sont ce
  qui casse en premier.
- ▸ Relire sur un **téléphone** : caisse, passages, tickets.
- ▸ Exporter les données de la société (export complet), vérifier que l'archive
  s'ouvre.

---

## Après la recette

**Ce qui part chez le client.** Les phases 1 à 9 correspondent à son usage
quotidien. Les phases 10 et 11 sont pour vous et pour son expert-comptable.

**Ce qu'on lui demande.** Pas « est-ce que ça marche » — il répondra oui par
politesse. Demandez : *qu'avez-vous essayé de faire que vous n'avez pas
trouvé ?* et *qu'avez-vous refait à la main après l'avoir saisi ici ?* Les deux
questions donnent des réponses utilisables ; la première ne donne rien.

**Ce qu'on demande à l'expert-comptable.** Trois choses seulement, dans cet
ordre : la balance est-elle exploitable telle quelle, le FEC s'importe-t-il dans
son logiciel, et la liasse correspond-elle à ce qu'il dépose. S'il répond oui
aux trois, le reste se négocie.

**Ce qui reste à valider hors du produit.** Voir
[VALIDATIONS_EXTERNES.md](VALIDATIONS_EXTERNES.md) — en particulier le § 9 sur
le droit de timbre des tickets de caisse, à poser **avant** le premier client
commerçant.

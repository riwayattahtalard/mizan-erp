# Étape 6 (suite) — Paiement en ligne & Facture électronique TTN

> Feuille de route des deux chantiers restants. Le portail client est déjà livré ;
> ces deux sujets nécessitent des démarches administratives côté ACME avant tout code.
> Rédigé le 11/07/2026.

---

## 1. Paiement en ligne (Paymee ou Konnect)

**Objectif** : ajouter un bouton « Payer cette facture » sur le portail client →
le client paie par carte bancaire / e-dinar, le paiement est enregistré
automatiquement dans l'application.

### 1.1 Choisir le prestataire

| | Paymee (paymee.tn) | Konnect (konnect.network) |
|---|---|---|
| Cartes acceptées | CB tunisiennes + e-Dinar | CB tunisiennes + internationales + wallet |
| Frais indicatifs | ~1,5 % + frais fixes | ~2 % (à confirmer au contrat) |
| API | REST simple (création lien de paiement + webhook) | REST + widgets |
| Virement des fonds | Compte bancaire tunisien | Compte bancaire tunisien |

Les deux conviennent. Konnect est souvent plus rapide à l'onboarding ;
Paymee est bien établi côté e-Dinar.

### 1.2 Démarches (côté ACME — avant tout développement)

1. Créer un compte marchand sur le site du prestataire choisi.
2. Fournir le dossier entreprise : **RNE/registre de commerce, matricule fiscal,
   CIN du gérant, RIB** de la société qui encaisse (⚠️ un compte par société :
   si BETA encaisse aussi, prévoir un second compte marchand).
3. Signer le contrat marchand ; délai d'activation habituel : quelques jours.
4. Récupérer dans l'espace marchand : **clé API (token)** + configurer
   l'**URL de webhook** (à définir avec moi au moment de l'intégration).

### 1.3 Intégration dans l'application (côté développement, ~1-2 jours)

- `Company.payment_settings` (JSON) : prestataire + clé API par société.
- Endpoint `POST /portal/<token>/invoices/<id>/pay/` : crée un lien de paiement
  chez le prestataire (montant = reste dû) et redirige le client.
- **Webhook** `POST /api/v1/payments/webhook/<provider>/` : à la confirmation,
  création automatique du `Payment` (méthode « en ligne »), la facture passe à
  payée, écriture comptable au prochain sync.
- Portail : bouton « Payer » sur les factures avec reste dû ; page de retour
  succès/échec.
- Prérequis technique : **l'application doit être joignable publiquement en HTTPS**
  (webhook + client) → activer Tailscale Funnel ou un nom de domaine (cf. §3).

**Ce qu'il faut me donner pour démarrer** : nom du prestataire retenu + clé API
(sandbox d'abord si disponible) + RIB confirmé par société.

---

## 2. Facture électronique TTN « El Fatoora » ⚠️ OBLIGATION LÉGALE

### 2.1 Contexte légal — pourquoi c'est urgent

- Cadre : art. 22 loi de finances 2016, loi 2020-53, décret 2022-451.
- Depuis **juillet 2025** : obligatoire pour les grandes entreprises + secteurs
  pharma/énergie.
- Depuis le **1er janvier 2026** : obligatoire pour **tous les prestataires de
  services assujettis à la TVA** — **ACME et BETA sont concernées** (B2B/B2G ;
  le B2C reste exempté).
- Sanctions prévues (pas encore appliquées à ce jour, mais rétroactivité
  possible) : 100-500 DT par facture papier (plafond 50 000 DT/an),
  250-10 000 DT par facture électronique non conforme ; risque côté client de
  rejet de la déduction TVA.

### 2.2 Comment ça marche (modèle CTC)

La Tunisie utilise un modèle de **contrôle continu des transactions** : chaque
facture doit passer par la plateforme d'État **avant** d'être remise au client.

```
Notre app          TTN (El Fatoora)           Client
   │  1. facture au format TEIF (XML)  │
   │  2. signée électroniquement       │
   ├──────────────────────────────────►│
   │  3. TTN valide et retourne une    │
   │     référence unique + horodatage │
   │◄──────────────────────────────────┤
   │  4. PDF final avec QR code        │
   ├──────────────────────────────────────────────────►│
```

### 2.3 Les 5 étapes d'adhésion (démarches côté ACME)

1. **Certificat de signature électronique** auprès de **TunTrust** (ANCE)
   — le « cachet électronique » de la société.
   - Dossier : RNE, matricule fiscal, CIN du représentant légal.
   - Délai : 5 à 15 jours · Coût : ~50-150 DT pour 2 ans.
   - ⚠️ Un certificat **par société émettrice** (ACME + BETA = 2 certificats).
2. **Inscription gratuite** sur **adhesion.elfatoora.tn** (récépissé immédiat,
   validation TTN sous quelques jours ouvrés).
3. **Souscrire le service El Fatoora** auprès de TTN (contrat d'abonnement ;
   TTN facture généralement à la transaction ou au forfait — à confirmer au
   contrat).
4. **Phase de tests** en environnement de pré-production TTN : notre application
   doit générer des factures TEIF conformes et réussir les tests de validation.
5. **Bascule en production** + **déclaration de la date de passage** à
   l'administration fiscale.

### 2.4 Avancement technique et plan de tests

Tenu à jour dans **[TUNTRUST_TTN.md](TUNTRUST_TTN.md)** (seule source : TEIF,
signature XAdES, archivage, client TTN, plan de tests, ce qui reste bloqué).
Cette section, rédigée le 11/07, décrivait un état antérieur — signature et
client TTN « bloqués » — qui ne l'est plus depuis le 26/09 : seule la partie
administrative (certificats TunTrust, compte TTN, pré-production) reste à
faire.

### 2.5 Sources

- [Guide conformité El Fatoora 2026 — eFactureTN](https://efacturetn.com/fr/blog/facturation-electronique-tunisie-2026-guide-conformite-el-fatoora)
- [Qui est concerné et quand — eFactureTN](https://efacturetn.com/fr/blog/el-fatoora-2026-qui-est-concerne)
- [État des lieux Tunisie — EDICOM](https://edicomgroup.com/blog/status-electronic-invoicing-tunisia)
- [TTN mode d'emploi — Qwerty](https://qwerty.tn/blog/ttn-facturation-electronique)
- [Cadre légal TEIF — fatoora.tn](http://fatoora.tn/electronic-invoice/)

---

## 3. Prérequis commun : exposition publique de l'application

Le portail client, les webhooks de paiement et (selon l'architecture) les
échanges TTN supposent que l'application soit joignable **publiquement en
HTTPS** (aujourd'hui : Tailscale privé uniquement).

Options, de la plus simple à la plus robuste :
1. **Tailscale Funnel** (gratuit) : expose l'HTTPS existant publiquement sur
   `mizan.example.com` — le plus rapide à activer.
2. **Nom de domaine + reverse proxy** (ex. `app.example.com` → la Pi via
   Cloudflare Tunnel, token déjà prévu dans la config) — plus professionnel
   pour des liens envoyés aux clients.

À décider avant de lancer le paiement en ligne.


---

## 4. Vision SaaS 🚀

> Le produit appartient à son développeur ; ACME est le client pilote (accès aux
> données pour l'usage du produit) et un actionnariat ACME est envisagé pour son
> réseau commercial. Objectif : commercialiser l'application en SaaS multi-clients.

### 4.1 Répartition des rôles El Fatoora en mode SaaS

| Acteur | Responsabilité |
|---|---|
| **Éditeur (la future société)** | Homologation technique de l'app auprès de TTN — une fois |
| **Chaque client abonné** | Son certificat TunTrust + son inscription elfatoora.tn + son contrat TTN |
| **L'application** | Assistant d'adhésion intégré : checklist guidée, upload du certificat client, test de connexion TTN — argument commercial « conformité El Fatoora incluse » |

⚠️ TunTrust ≠ TTN : TunTrust certifie les **entreprises** (rien à leur présenter
côté logiciel) ; c'est **TTN** qui valide la conformité technique de l'application
(contacter TTN en tant qu'éditeur pour l'accès pré-production et le cahier des charges).

### 4.2 Démarches de création

1. **Accord écrit avec ACME** sur la propriété du produit et les conditions
   (licence d'usage ACME, ou ACME actionnaire de la société éditrice).
2. **Créer la société** (SUARL/SARL via RNE).
3. **Label Startup Act** (startup.gov.tn) : exonération IS pendant le label
   (jusqu'à 8 ans), bourse de salaire fondateur, compte spécial en devises.
   Un SaaS de gestion conforme El Fatoora coche les critères (innovant, scalable).
4. Compte marchand Paymee/Konnect au nom de la société éditrice (encaissement
   des abonnements).

### 4.3 Chantiers techniques de la transformation SaaS

Déjà en place (bonne base) : multi-tenant par société (`Company` + isolation
des données via `get_request_company_id`), permissions par module, champ `plan`
(starter/professional/enterprise), configuration par société (PDF, email, logo).

À construire :
- **Inscription self-service** : création de compte + société en ligne
  (le modèle `CompanyInvitation` existe déjà), onboarding guidé.
- **Abonnements & facturation éditeur** : brancher `plan`/`CompanySubscription`
  (modèles déjà présents) sur un paiement récurrent.
- **Hébergement pro** : quitter la Raspberry Pi → VPS/cloud (sauvegardes
  automatiques, TLS, domaine, monitoring, SLA).
- **Assistant El Fatoora** par client (cf. 4.1) + stockage sécurisé des
  certificats.
- Emails transactionnels de la plateforme (le mode « serveur de la plateforme »
  existe déjà — il suffira d'un compte d'envoi type Brevo).
- Mentions légales SaaS : CGU/CGV, protection des données (INPDP tunisienne).


---

## 5. Conformité tunisienne — check-list complète (11/07/2026)

| Obligation | Base légale | État | Action |
|---|---|---|---|
| Facture électronique El Fatoora | LF n°53, décret 2022-451 | 🟡 TEIF fait, signature/soumission en attente | Certificats TunTrust + compte TTN |
| **Autorisation INPDP** (données personnelles) | Loi organique 2004-63 | 🔴 À faire — indispensable pour le SaaS | Dossier INPDP (inpdp.tn) au nom de la société éditrice ; autorisation spécifique si transfert de données hors Tunisie |
| Archivage 10 ans (factures + comptabilité) | Code de commerce | 🟡 Données conservées ; sauvegardes automatisées à industrialiser | Avec l'hébergement pro |
| Mentions obligatoires factures (matricule, RC, timbre, numérotation continue, avoirs) | Code TVA | ✅ Conforme | — |
| Signature électronique | Loi 2000-83 | 🟡 Via TunTrust (ID-Trust/DigiGo) | Incluse démarche TTN |
| CGU/CGV SaaS | Droit commercial | 🔴 À rédiger | Avocat à la création de société |

## 6. Concurrence (veille 11/07/2026)

- **Swiver** (~14k clients) : light-ERP, homologué TTN, **INPDP depuis 2020**, POS, outils paie.
- **Iberis** : facturation + trésorerie temps réel, **relances clients automatiques**.
- **Hesabi** : import de documents par IA.
- **Billown / Qwerty** : entrée de gamme, simplicité freelances/TPE.
- **Fatoora.tn / TEIF Manager (BTB Labs)** : spécialistes pure conformité TEIF.
- Internationaux (Zoho, Sage, Pennylane) : non conformes TEIF → barrière protectrice du marché tunisien.

**Notre différenciation** : gestion terrain (planning/passages/pointage QR/app mobile),
messagerie+appels internes, comptabilité complète (12 rapports), portail client,
multi-société. Positionnement : « l'ERP des sociétés de services avec équipes terrain ».

**À ajouter à la roadmap (inspiré de la concurrence)** :
1. Relances automatiques d'impayés (J+7/J+15/J+30, configurables par société) — quick win.
2. Trésorerie prévisionnelle (encaissements attendus vs échéances fournisseurs).
3. Import IA de pièces comptables — plus tard.

Sources : noqta.tn (comparatif 2026), swiver.io, dpo-consulting.com (loi 2004-63),
inpdp.tn, finances.gov.tn (conservation 10 ans).

<div align="center">

<img src="frontend/src/assets/mizan-mark.svg" alt="Mizan" width="72" />

# Mizan

**L'ERP des entreprises de services terrain en Tunisie**

Clients, contrats, planning des équipes, facturation conforme, comptabilité SCE, stock, RH & paie —
dans une seule application web, avec deux applications mobiles dédiées.

</div>

---

## À propos de ce projet

Conçu et développé **seul, de bout en bout** — analyse métier, architecture, backend,
web, mobile, déploiement et exploitation — pour une PME tunisienne de services terrain,
où il est **en production**. Il a remplacé un Odoo 11 dont j'ai migré l'historique
complet (factures, règlements, comptabilité, pièces jointes, historique).

| | |
|---|---|
| Modules métier (Django) | 32 |
| Code backend (hors tests / migrations) | ~67 000 lignes Python |
| Application web | ~54 000 lignes TypeScript / React |
| Applications mobiles | 2 apps Expo sur un socle partagé |
| Tests automatisés | ~1 700 tests backend, Vitest, recette Cypress |

### Points techniques marquants

- **Multi-sociétés strictement cloisonné** : société courante résolue par requête,
  permissions par module et par rôle, moteur d'abonnement par clés de fonctionnalités.
- **Comptabilité en partie double** au système comptable tunisien : écritures générées
  automatiquement par les documents (signaux), lettrage automatique, verrou de période,
  TVA / droit de timbre / retenue à la source, balance âgée, liasse, export FEC.
- **Facturation conforme** : numéro légal attribué à la validation, pièces inaltérables,
  avoirs, facture électronique (format TEIF, signature XAdES).
- **Temps réel** : Django Channels (WebSocket) pour la messagerie, appels audio WebRTC
  (serveur TURN), notifications push FCM et notifications navigateur.
- **Sécurité des données** : chiffrement AES-GCM au niveau colonne avec index aveugle pour
  la recherche, journal d'audit automatique, effacement RGPD, limitation de débit.
- **Migration depuis Odoo 11** (XML-RPC) : import incrémental et idempotent, audit
  enregistrement par enregistrement, réparation en place, archive brute de l'ancien système.
- **Mobile** : deux applications Expo / React Native dans un monorepo npm, mises à jour OTA.
- **Auto-hébergement** : Docker Compose sur Raspberry Pi 5, sauvegardes chiffrées (GPG),
  accès distant via Tailscale.
- **Assistant IA auto-hébergé** : questions en langage naturel sur les données, actions
  proposées par l'IA et toujours confirmées par un humain.


![Tableau de bord](docs/screenshots/dashboard.jpg)

## Aperçu

| CRM — pipeline commercial | Facturation |
|---|---|
| ![CRM](docs/screenshots/crm.jpg) | ![Factures](docs/screenshots/factures.jpg) |
| **Comptabilité (SCE tunisien)** | **Gestion de stock** |
| ![Comptabilité](docs/screenshots/comptabilite.jpg) | ![Stock](docs/screenshots/stock.jpg) |
| **RH & Paie** | **Messagerie interne** |
| ![RH](docs/screenshots/rh.jpg) | ![Messagerie](docs/screenshots/messagerie.jpg) |

> Les captures montrent la société de démonstration fictive *Meridian Facility Services*
> (`python manage.py seed_showcase_demo`).

## Fonctionnalités

**Clients & ventes**
- Entreprises, particuliers, contacts et sites d'intervention
- Contrats et conventions de facturation
- CRM : pipeline, relances, séquences d'e-mails, formulaires de prospection, objectifs
- Devis, bons de commande, bons de livraison, factures récurrentes, relances d'impayés
- Facturation conforme : numérotation légale à la validation, factures verrouillées, avoirs, retenue à la source, format TEIF (El Fatoora)
- Point de vente (caisse) et portail client

**Terrain & projets**
- Planning des équipes, passages réalisés (pointage QR / GPS), facturation des passages
- Carte des sites et optimisation des tournées
- Projets : temps passé, coûts réels et rentabilité
- Assistance (helpdesk), parc automobile, notes de frais

**Achats, stock & finance**
- Achats fournisseurs, stock multi-dépôts, lots et péremptions, valorisation CUMP, inventaires
- Comptabilité au système comptable tunisien : grand livre, balance, bilan, état de résultat, déclaration TVA, liasse fiscale, rapprochement bancaire, immobilisations
- Exports PDF / Excel, échéances légales (CNSS, TVA, dépôt TEJ)

**RH & organisation**
- Dossiers du personnel, pointage, congés, bulletins de paie
- Recrutement, validations, automatisations, champs personnalisés
- Messagerie interne temps réel : texte, vocaux, pièces jointes, groupes, appels
- Assistant IA auto-hébergé : questions sur les données, briefing, détection d'anomalies

**Plateforme**
- Multi-sociétés avec cloisonnement strict des données
- Permissions par module et par rôle
- Chiffrement des données sensibles en base
- Interface bilingue français / anglais, thème clair / sombre

## Applications mobiles

Deux applications **Expo / React Native**, vendues séparément, sur un socle partagé — voir [mobile/README.md](mobile/README.md).

| Application | Pour qui |
|---|---|
| **Mizan Terrain** | agents sur le terrain : planning, scan QR des passages, pointage, messagerie, espace RH |
| **Mizan Direction** | dirigeants : tableau de bord, factures, supervision des équipes, RH |

## Stack technique

| Couche | Technologies |
|---|---|
| Backend | Django 5.2, Django REST Framework, Channels (WebSocket), Celery |
| Données | PostgreSQL 15, Redis 7 |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, React Query, i18next |
| Mobile | Expo / React Native (workspace npm, 2 apps) |
| Infra | Docker Compose, Nginx |
| Tests | Tests Django, Vitest, recette Cypress |

## Démarrage rapide

### Avec Docker (recommandé)

```bash
git clone https://github.com/riwayattahtalard/mizan-erp.git
cd mizan-erp
docker compose up -d
```

| Service | URL |
|---|---|
| Application web | http://localhost:3000 |
| API | http://localhost:8000/api/v1/ |
| Administration Django | http://localhost:8000/admin/ |
| Documentation API (dev) | http://localhost:8000/swagger/ · http://localhost:8000/redoc/ |

Créer un super-utilisateur et la société de démonstration :

```bash
docker compose exec backend python manage.py createsuperuser
docker compose exec backend python manage.py seed_showcase_demo
```

La démo crée la société fictive *Meridian Facility Services* et ses comptes
(`demo_manager`, `demo_commercial`, `demo_agent1`… — mot de passe `demo123456`).

### En local, sans Docker

**Backend**

```bash
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements/development.txt
docker compose up postgres redis -d     # PostgreSQL exposé sur le port 5433
cp .env.development.example .env.development
python manage.py migrate
python manage.py runserver 8000
```

**Frontend**

```bash
cd frontend
npm install
npm run dev
```

## Structure du projet

```
mizan/
├── backend/            API Django
│   ├── apps/           un module par domaine (billing, accounting, crm, hr, scheduling…)
│   ├── config/         réglages Django
│   └── requirements/   dépendances Python
├── frontend/           application web React
│   ├── src/            pages, composants, services API, i18n
│   └── cypress/        recette automatisée
├── mobile/             apps Mizan Terrain et Mizan Direction
├── docker/             configuration Nginx / PostgreSQL
├── scripts/            sauvegarde, déploiement, publication des APK
└── docker-compose*.yml
```

## Tests

```bash
make test     # tests backend + frontend
make e2e      # recette Cypress (la pile doit tourner)
```

## Documentation

| Guide | Sujet |
|---|---|
| [INSTALLATION.md](INSTALLATION.md) | Installation détaillée |
| [DEPLOY_RASPBERRY_PI.md](DEPLOY_RASPBERRY_PI.md) | Déploiement sur Raspberry Pi |
| [MIGRATION_ODOO.md](MIGRATION_ODOO.md) | Migration des données depuis Odoo |
| [ASSISTANT_IA.md](ASSISTANT_IA.md) | Assistant IA auto-hébergé |
| [MESSAGERIE.md](MESSAGERIE.md) | Messagerie temps réel (WebSocket, appels) |
| [CHIFFREMENT_DONNEES.md](CHIFFREMENT_DONNEES.md) | Chiffrement des données en base |
| [PAIEMENT_EN_LIGNE_ET_TTN.md](PAIEMENT_EN_LIGNE_ET_TTN.md) | Paiement en ligne et facture électronique TTN |
| [PLAN_DE_TEST.md](PLAN_DE_TEST.md) | Plan de test |

## Licence

Code publié **à titre de démonstration** (portfolio). Logiciel propriétaire — tous droits
réservés : pas de réutilisation sans accord écrit. Les données affichées dans les captures
et la démo sont fictives.

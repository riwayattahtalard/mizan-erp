# Installation de ACME ERP

Guide pour installer une **nouvelle instance** de ACME ERP — en développement
(local) ou en production — puis l'initialiser (société, admin, plan comptable).

- Migration depuis Odoo : voir **`MIGRATION_ODOO.md`**.
- Déploiement Raspberry Pi : voir **`DEPLOY_RASPBERRY_PI.md`**.

---

## 1. Prérequis

- **Docker** + **Docker Compose** (le plus simple), ou
- Installation manuelle : Python 3.11, PostgreSQL 15, Redis 7.

Le projet contient :
- `docker-compose.yml` → environnement **développement** (hot-reload).
- `docker-compose.pi.yml` → **production** (voir le guide Raspberry Pi).

---

## 2. Récupérer le code

```bash
git clone <votre-repo> mizan     # ou copiez le dossier
cd mizan
```

---

## 3. Installation — Développement (local)

L'environnement de dev est préconfiguré (variables dans `docker-compose.yml`).

```bash
docker compose up -d --build
```

Ça démarre : PostgreSQL, Redis, le backend Django (port **8000**, migrations
appliquées automatiquement), le frontend React (port **3000**), et Celery.

Vérifiez :
```bash
curl http://localhost:8000/api/v1/health/     # {"status":"healthy"}
```
- Frontend : http://localhost:3000
- API : http://localhost:8000/api/v1
- Admin Django : http://localhost:8000/admin
- Doc API (Swagger) : http://localhost:8000/swagger/

> Les commandes `manage.py` se lancent dans le conteneur :
> `docker compose exec backend python manage.py <commande>`

---

## 4. Installation — Production

- **Raspberry Pi** : suivez **`DEPLOY_RASPBERRY_PI.md`** (config `docker-compose.pi.yml`,
  réglages `config.settings.pi`, Nginx, URL publique gratuite via Tailscale).
- **Autre serveur** : même principe — utilisez `docker-compose.pi.yml` (ou
  `docker-compose.prod.yml`) en adaptant `backend/.env.pi` :
  `SECRET_KEY`, `ALLOWED_HOSTS`, `DB_PASSWORD`, `CORS_ALLOWED_ORIGINS`,
  `CSRF_TRUSTED_ORIGINS`, et `SECURE_SSL_REDIRECT=True` si HTTPS en façade.

Génération d'une clé secrète :
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
```

---

## 5. Initialiser une instance VIERGE (sans données Odoo)

### a) Créer l'utilisateur administrateur
```bash
docker compose exec backend python manage.py createsuperuser
```

### b) Créer une société + devise TND + plan comptable + accès admin
Soit **via l'interface** : connectez-vous, page **Entreprises → Nouvelle**, puis
lancez le seed du plan comptable pour l'id créé :
```bash
docker compose exec backend python manage.py seed_tunisian_accounts --company <ID>
```

Soit **en une commande** (crée tout d'un coup) :
```bash
docker compose exec backend python manage.py shell -c "
from apps.companies.models import Company
from apps.users.models import UserCompanyRole
from apps.core.money import get_tnd_currency
from django.contrib.auth import get_user_model
U = get_user_model()
tnd = get_tnd_currency()
c = Company.objects.create(name='Ma Société', legal_name='Ma Société SARL',
    registration_number='RC-001', tax_id='MF-001', default_currency=tnd)
admin = U.objects.filter(is_superuser=True).first()
admin.default_company = c; admin.save()
UserCompanyRole.objects.create(user=admin, company=c, role='super_admin', is_active=True)
print('Société créée, id =', c.id)
"
# puis :
docker compose exec backend python manage.py seed_tunisian_accounts --company <ID>
```

Vous pouvez maintenant vous connecter et utiliser l'application (Contacts,
Articles, Sites, Contrats, Facturation, Comptabilité).

---

## 6. (Optionnel) Importer vos données depuis Odoo

Si vous migrez depuis Odoo, **ne faites pas l'étape 5** : suivez directement
**`MIGRATION_ODOO.md`** (`reset_database` crée une société propre, puis les
commandes d'import remplissent tout).

---

## 7. Commandes utiles

```bash
# Migrations
docker compose exec backend python manage.py migrate

# Tests (réglages de test SQLite)
docker compose exec backend python manage.py test --settings=config.settings.test

# Plan comptable tunisien pour une société
docker compose exec backend python manage.py seed_tunisian_accounts --company <ID>

# Générer les écritures comptables depuis factures/paiements (si pas d'import Odoo)
docker compose exec backend python manage.py post_company_journal --company <ID>

# Arrêter / relancer
docker compose down
docker compose up -d
```

---

## 8. Structure du projet (repère)

```
backend/                 Django + DRF
  apps/
    companies, users, contacts, sites, contracts, articles, billing   # métier
    fiscal                # données fiscales (matricule)
    accounting            # comptabilité tunisienne (plan, écritures, 11 rapports)
    odoo_import           # commandes d'import depuis Odoo
    core                  # utilitaires (tenant, money TND, permissions…)
  config/settings/        base, development, production, pi, test
frontend/                 React + Vite + Tailwind
docker-compose.yml        dev   |  docker-compose.pi.yml  prod (Pi)
```

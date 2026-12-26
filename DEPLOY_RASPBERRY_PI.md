# Déploiement du backend ACME ERP sur Raspberry Pi 3 B+

Guide pour faire tourner le **backend** (Django API + PostgreSQL + Redis + Nginx)
sur un Raspberry Pi 3 B+. La contrainte principale est la **RAM (1 Go)** — la
config fournie est tunée pour ça.

> ⚠️ **Le Pi 3 B+ est petit.** Ça convient très bien à un usage interne
> (quelques utilisateurs, consultation, factures, rapports). Pour beaucoup
> d'utilisateurs simultanés ou de gros exports fréquents, prévoyez un Pi 4/5
> (4–8 Go) ou un mini-PC.

---

## 0. Ce que vous allez obtenir

```
[Navigateur] → Nginx (:80) ─┬─ /api , /admin , /swagger → gunicorn (Django)
                            └─ /static , /media          → fichiers
                                   │
                          PostgreSQL 15 + Redis 7 (réseau interne Docker)
```

Pile : `postgres` + `redis` + `backend` (gunicorn) + `nginx`. Celery est
**optionnel** (trop juste en RAM par défaut).

---

## 1. Système : Raspberry Pi OS **64-bit**

Installez **Raspberry Pi OS Lite (64-bit)** (avec Raspberry Pi Imager).
> Le 64-bit est important : les images Docker officielles (postgres, redis,
> python) existent en **arm64**, pas toujours en 32-bit (armv7).

Vérifiez après le 1er démarrage :
```bash
uname -m        # doit afficher : aarch64
```

Mettez à jour :
```bash
sudo apt update && sudo apt full-upgrade -y && sudo reboot
```

---

## 2. Installer Docker + Compose

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
sudo apt install -y docker-compose-plugin
# déconnectez/reconnectez-vous (ou: newgrp docker), puis vérifiez :
docker --version && docker compose version
```

---

## 3. Swap (indispensable avec 1 Go de RAM)

Augmentez le swap à 2 Go pour absorber les pics (build, génération PDF) :
```bash
sudo dphys-swapfile swapoff
sudo sed -i 's/^CONF_SWAPSIZE=.*/CONF_SWAPSIZE=2048/' /etc/dphys-swapfile
sudo dphys-swapfile setup
sudo dphys-swapfile swapon
free -h          # vérifiez ~2 Go de swap
```
> 💡 Idéalement, faites tourner le système et la base depuis un **SSD USB**
> plutôt qu'une carte microSD (bien plus rapide et durable pour PostgreSQL).

---

## 4. Récupérer le code et configurer

```bash
git clone <votre-repo> mizan        # ou copiez le dossier via scp/rsync
cd mizan

cp backend/.env.pi.example backend/.env.pi
nano backend/.env.pi
```
Remplissez au minimum :
- `SECRET_KEY` → `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`
- `ALLOWED_HOSTS` → l'IP LAN du Pi (ex. `192.168.1.50`) + `localhost`
- `DB_PASSWORD` → un mot de passe fort
- `CORS_ALLOWED_ORIGINS` → l'origine du frontend (ex. `http://192.168.1.50`)

---

## 5. Construire et démarrer

```bash
docker compose -f docker-compose.pi.yml --env-file backend/.env.pi up -d --build
```
> ⏱️ Le **build est lent** sur un Pi (5–15 min : compilation des dépendances).
> S'il échoue par manque de mémoire, vérifiez le swap (étape 3). Astuce :
> on peut aussi construire l'image sur un PC en `arm64` (`docker buildx build
> --platform linux/arm64`) et la transférer, pour éviter de builder sur le Pi.

Le conteneur backend lance automatiquement `migrate` + `collectstatic` au
démarrage. Suivez les logs :
```bash
docker compose -f docker-compose.pi.yml logs -f backend
curl http://localhost/api/v1/health/      # -> {"status":"healthy"}
```

---

## 6. Transférer VOS données (les 107 921 écritures, factures, clients…)

Vos données sont dans la base de dev (`mizan_erp`, 149 Mo). On la copie sur le Pi.

**Sur votre Mac (machine de dev)** — créez un dump compressé :
```bash
docker exec mizan_erp_postgres pg_dump -U postgres -Fc mizan_erp > mizan_backup.dump
# puis copiez-le sur le Pi :
scp mizan_backup.dump pi@192.168.1.50:~/mizan/
```

**Sur le Pi** — restaurez dans la base du conteneur :
```bash
cd ~/mizan
# nom du conteneur postgres (souvent mizan-postgres-1) :
PG=$(docker compose -f docker-compose.pi.yml ps -q postgres)
# (DB_USER/DB_NAME = ceux de votre .env.pi)
docker exec -i "$PG" pg_restore -U mizan -d mizan_erp --clean --if-exists --no-owner < mizan_backup.dump
```
> `--no-owner` évite les erreurs de propriétaire (le dump vient de l'utilisateur
> `postgres`, on restaure sous `mizan`). Quelques warnings sont normaux.

Vérifiez :
```bash
docker compose -f docker-compose.pi.yml exec backend \
  python manage.py shell -c "from apps.accounting.models import JournalEntryLine; print(JournalEntryLine.objects.count(), 'lignes')"
```

---

## 7. Compte admin et vérification

Si vous n'avez pas migré l'utilisateur via le dump, créez-en un :
```bash
docker compose -f docker-compose.pi.yml exec backend python manage.py createsuperuser
```
Testez depuis un autre poste du réseau : `http://<IP_DU_PI>/api/v1/health/` et
`http://<IP_DU_PI>/admin/`.

---

## 8. Frontend (React) sur le Pi

Le frontend est servi par le **même Nginx** que l'API (même origine → marche
derrière n'importe quelle URL publique sans rebuild).

**Buildez-le sur votre PC** (le build Node est trop lourd pour le Pi). Le point
clé : `VITE_API_URL=/api/v1` (chemin **relatif**) pour que ça marche derrière
n'importe quel domaine/tunnel :
```bash
cd frontend
VITE_API_URL=/api/v1 npm run build      # produit frontend/dist/
# copiez le build vers le Pi (dans le dossier attendu par la compose) :
scp -r dist pi@192.168.1.50:~/mizan/frontend/dist
```
Le service `nginx` monte déjà `./frontend/dist`. Redémarrez-le :
```bash
docker compose -f docker-compose.pi.yml restart nginx
```
Vous accédez alors à toute l'app sur `http://<IP_DU_PI>/`.

---

## 9. URL publique **gratuite** (accès depuis Internet)

> ⚠️ N'ouvrez **pas** le port 80 de votre box directement (IP maison exposée,
> pas de HTTPS). Les options ci-dessous sont gratuites, en HTTPS, et **sans
> redirection de port**.

### Option A — Cloudflare Tunnel (recommandé, gratuit, HTTPS)
Donne `https://app.votredomaine.com`. Nécessite un **domaine** ajouté à
Cloudflare (le tunnel est gratuit ; un domaine coûte ~10 $/an).

1. Compte gratuit sur **Cloudflare** → ajoutez votre domaine.
2. **Zero Trust → Networks → Tunnels → Create a tunnel** (Cloudflared).
3. Copiez le **token** du tunnel → mettez-le dans `backend/.env.pi` :
   `CLOUDFLARE_TUNNEL_TOKEN=...`
4. Dans la config du tunnel (Public Hostname), routez votre sous-domaine vers
   `http://nginx:80` (service interne) ou `http://localhost:80`.
5. Lancez le tunnel (service déjà dans la compose) :
   ```bash
   docker compose -f docker-compose.pi.yml --env-file backend/.env.pi --profile tunnel up -d
   ```
6. Dans `.env.pi`, ajustez pour le public puis redémarrez le backend :
   ```
   ALLOWED_HOSTS=app.votredomaine.com,localhost
   CORS_ALLOWED_ORIGINS=https://app.votredomaine.com
   CSRF_TRUSTED_ORIGINS=https://app.votredomaine.com
   SECURE_SSL_REDIRECT=True
   SESSION_COOKIE_SECURE=True
   CSRF_COOKIE_SECURE=True
   ```

### Option B — Tailscale Funnel (gratuit, **sans domaine**, HTTPS)
Donne une URL stable `https://<pi>.<votre-tailnet>.ts.net`, sans acheter de
domaine. Idéal pour démarrer.
```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale funnel 80           # expose le port 80 (Nginx) publiquement en HTTPS
tailscale funnel status            # affiche votre URL publique .ts.net
```
Mettez ensuite cette URL `.ts.net` dans `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS`
(comme ci-dessus) et activez les cookies sécurisés.

### Option C — Test rapide / éphémère (gratuit, sans compte)
URL temporaire (change à chaque redémarrage) pour essayer :
```bash
docker run --rm --network host cloudflare/cloudflared:latest \
  tunnel --url http://localhost:80
# affiche une URL https://xxxx.trycloudflare.com
```

| Option | Coût | URL | Domaine requis | Stable |
|---|---|---|---|---|
| Cloudflare Tunnel | Gratuit | `app.votredomaine.com` | Oui (~10 $/an) | ✅ |
| Tailscale Funnel | Gratuit | `pi.tailnet.ts.net` | Non | ✅ |
| Quick Tunnel | Gratuit | `xxxx.trycloudflare.com` | Non | ❌ (test) |

---

## 10. (Optionnel) Celery

Tâches asynchrones (notifications différées). Seulement si nécessaire — c'est
juste en RAM sur 1 Go :
```bash
docker compose -f docker-compose.pi.yml --env-file backend/.env.pi --profile workers up -d
```
Sans Celery, l'app marche ; seules les tâches de fond ne s'exécutent pas.

---

## 11. Exploitation & dépannage

| Besoin | Commande |
|---|---|
| Voir l'état / RAM par conteneur | `docker stats` |
| Logs backend | `docker compose -f docker-compose.pi.yml logs -f backend` |
| Redémarrer | `docker compose -f docker-compose.pi.yml restart backend` |
| Tout arrêter | `docker compose -f docker-compose.pi.yml down` |
| Sauvegarde DB (régulière !) | `docker exec $(docker compose -f docker-compose.pi.yml ps -q postgres) pg_dump -U mizan -Fc mizan_erp > backup_$(date +%F).dump` |

**Problèmes courants :**
- **Le conteneur backend redémarre en boucle** → souvent OOM (mémoire). Vérifiez
  le swap (étape 3), gardez Celery désactivé, et `GUNICORN_WORKERS=2` (déjà réglé).
- **Build qui plante** → manque de RAM/swap pendant `pip install`. Augmentez le
  swap, ou buildez l'image sur un PC (buildx arm64) et transférez-la.
- **PDF/exports lents** → normal sur un Pi ; le `timeout` Nginx est déjà à 180 s.
  Pour le Grand livre complet, filtrez par compte/période ou exportez en Excel.
- **Image postgres/redis introuvable** → vous êtes en OS 32-bit. Réinstallez en
  **64-bit** (étape 1).

---

## Récapitulatif des fichiers ajoutés
- `docker-compose.pi.yml` — pile tunée Pi (limites mémoire, Celery optionnel).
- `backend/config/settings/pi.py` — réglages Django pour le Pi (pas de SSL forcé, Sentry optionnel).
- `backend/.env.pi.example` — modèle de configuration.
- `docker/nginx/pi.conf` — Nginx (static/media + proxy API).
- `backend/Dockerfile` — corrigé (libs WeasyPrint pour les PDF, workers sync configurables).

## 10. Sécurité (à appliquer après chaque mise à jour majeure)

### Migration & plan comptable
Après un `git pull` + rebuild, les migrations s'appliquent au démarrage du
conteneur. Deux nouveautés à connaître :

```bash
# Nouveaux comptes RS (4362/4364) — idempotent, à lancer une fois :
docker compose -f docker-compose.pi.yml exec backend python manage.py seed_tunisian_accounts
```

### Rotation des secrets
Si un secret a fuité (ou par précaution périodique) :

```bash
# 1. Générer une nouvelle clé
python3 -c "import secrets; print(secrets.token_urlsafe(64))"
# 2. La mettre dans backend/.env.pi (SECRET_KEY=...) — idem DB_PASSWORD si besoin
# 3. Redémarrer :
docker compose -f docker-compose.pi.yml --env-file backend/.env.pi up -d
```
⚠️ Changer SECRET_KEY déconnecte tous les utilisateurs (tokens invalidés) —
c'est le but. Pour la clé Firebase : régénérer le compte de service dans la
console Firebase et remplacer le fichier JSON sur le Pi.

### Ce qui est désormais en place côté application
- `/media/` (documents fiscaux, CIN, contrats) servi uniquement via l'API
  authentifiée `/api/v1/media/<chemin>` ; seuls avatars et logos restent publics.
- `/admin/` accessible uniquement depuis le LAN (bloqué via le tunnel).
- swagger/redoc désactivés en production (`ENABLE_API_DOCS=True` pour réactiver).
- Blacklist des refresh tokens JWT (déconnexion réelle à la rotation).
- django-axes : compte bloqué 15 min après 6 échecs de connexion (par
  utilisateur + IP).
- Conteneurs lancés avec `no-new-privileges`.

### Durcissement du Pi lui-même (une fois)
```bash
# SSH par clé uniquement
sudo sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
sudo systemctl restart ssh

# Pare-feu : n'ouvrir que SSH (LAN) et HTTP
sudo apt install -y ufw fail2ban unattended-upgrades
sudo ufw allow from 192.168.0.0/16 to any port 22 proto tcp
sudo ufw allow 80/tcp
sudo ufw enable

# Mises à jour de sécurité automatiques
sudo dpkg-reconfigure -plow unattended-upgrades
```

### Sauvegardes
`scripts/backup_pi.sh` fait un `pg_dump -Fc`. Recommandé en plus :
- **Chiffrer** : `gpg -c backup.dump` (ou `age`) avant toute copie hors du Pi.
- **Copie hors-site** : `rclone copy` vers un cloud (Drive, B2…) en cron.
- **Tester le restore** une fois par trimestre (`scripts/restore_pi.sh`).
- Ne jamais mettre un dump dans le dépôt git.

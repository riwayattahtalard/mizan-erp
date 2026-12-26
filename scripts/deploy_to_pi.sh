#!/usr/bin/env bash
# Déploiement des changements (frontend + backend) vers le Raspberry Pi.
# À lancer DEPUIS LE MAC :  ./scripts/deploy_to_pi.sh
#
# Fait tout, dans l'ordre :
#   0. vérification du .env.pi du Pi (SECRET_KEY/ALLOWED_HOSTS obligatoires)
#   1. build du frontend (API en relatif /api/v1)
#   2. copie du projet vers le Pi (rsync)
#   3. rebuild de l'image backend (inclut qrcode, weasyprint…)
#   4. migrations base de données + plan comptable (comptes RS 4362/4364)
#   5. reload nginx sur le Pi
set -euo pipefail

# Un `./deploy_to_pi.sh | tail` renvoie le code de sortie de `tail`, pas celui
# du script : un échec passe alors pour un succès. Ce piège a masqué deux
# déploiements ratés. Le trap rend l'échec visible dans la sortie elle-même.
trap 'echo ""; echo "❌ ÉCHEC du déploiement (ligne $LINENO). La production peut être dans un état intermédiaire."; echo "   Vérifiez : ssh $PI_HOST \"cd ~/mizan && docker compose -f $COMPOSE --env-file $ENV_FILE ps\""' ERR

# --- Configuration (à adapter si besoin) ---
PI_HOST="${PI_HOST:-pi@192.168.1.50}"     # si l'IP change : PI_HOST=pi@raspberrypi.local ./scripts/deploy_to_pi.sh
PROJECT_DIR="$HOME/mizan"
COMPOSE="docker-compose.pi.yml"
ENV_FILE="backend/.env.pi"
FRONTEND_CONTAINER="mizan_erp_frontend"
PUBLIC_URL="https://mizan.example.com/"

cd "$PROJECT_DIR"

echo "==> 0/5  Vérification du .env.pi sur le Pi…"
# Les settings pi.py exigent désormais SECRET_KEY et ALLOWED_HOSTS sans
# valeur par défaut : on refuse de déployer si le .env.pi du Pi est incomplet,
# sinon le backend ne redémarrerait pas.
if ! ssh "$PI_HOST" "grep -q '^SECRET_KEY=..*' ~/mizan/$ENV_FILE && grep -q '^ALLOWED_HOSTS=..*' ~/mizan/$ENV_FILE"; then
    echo "❌ ~/mizan/$ENV_FILE sur le Pi doit définir SECRET_KEY et ALLOWED_HOSTS."
    echo "   Exemple : ALLOWED_HOSTS=192.168.1.50,mizan-pi.local,mizan.example.com,localhost"
    echo "   Clé     : python3 -c \"import secrets; print(secrets.token_urlsafe(64))\""
    exit 1
fi

echo "==> 1/5  Build du frontend (VITE_API_URL=/api/v1)…"
if docker ps --format '{{.Names}}' | grep -q "^${FRONTEND_CONTAINER}$"; then
    # Le conteneur dev possède déjà toutes les dépendances (FullCalendar, html5-qrcode…).
    docker exec -e VITE_API_URL=/api/v1 "$FRONTEND_CONTAINER" npm run build
else
    echo "    (conteneur dev '$FRONTEND_CONTAINER' non démarré → build local via npm)"
    # S'assure que les dépendances (dont les nouvelles) sont présentes localement.
    ( cd frontend && npm install --no-audit --no-fund && VITE_API_URL=/api/v1 npm run build )
fi

echo "==> 2/5  Copie vers le Pi ($PI_HOST)…"
# Le Pi n'a pas besoin des artefacts de build mobile (Gradle : des centaines
# de Mo régénérés à chaque build d'APK, qui rendraient le rsync interminable).
# Le .env local est propre au poste de développement (moteur d'IA sur
# host.docker.internal, base sur localhost) : le Pi a son backend/.env.pi.
rsync -avz --exclude node_modules --exclude 'backend/venv' --exclude '.git' \
    --exclude '.env' \
    --exclude 'mobile/android/build' --exclude 'mobile/android/app/build' \
    --exclude 'mobile/android/.gradle' --exclude 'mobile/.expo' \
    --exclude 'mobile/apps/*/android' --exclude 'mobile/apps/*/.expo' \
    "$PROJECT_DIR/"  "$PI_HOST:~/mizan/"

echo "==> 3/5  Rebuild de l'image backend sur le Pi (réinstalle requirements: qrcode…)…"
ssh "$PI_HOST" "cd ~/mizan && \
    docker compose -f $COMPOSE --env-file $ENV_FILE up -d --build backend"

echo "==> 4/5  Attente du démarrage, puis plan comptable…"
# Le `command:` du service backend lance DÉJÀ `migrate` au démarrage. Lancer un
# second `migrate` par `exec` juste après crée une course : les deux tentent la
# même migration et l'une échoue sur « column already exists ». On attend donc
# que le conteneur soit sain (healthcheck = /api/v1/health/) avant toute
# commande de gestion.
ssh "$PI_HOST" "cd ~/mizan && \
    for i in \$(seq 1 60); do \
        if docker compose -f $COMPOSE --env-file $ENV_FILE exec -T backend \
             curl -sf http://localhost:8000/api/v1/health/ >/dev/null 2>&1; then \
            echo '    backend prêt (migrations du démarrage terminées)'; break; \
        fi; \
        [ \$i -eq 60 ] && { echo '    ❌ backend non démarré après 5 min'; exit 1; }; \
        sleep 5; \
    done && \
    docker compose -f $COMPOSE --env-file $ENV_FILE exec -T backend python manage.py migrate --noinput && \
    docker compose -f $COMPOSE --env-file $ENV_FILE exec -T backend python manage.py seed_tunisian_accounts"

echo "==> 5/5  Reload nginx…"
ssh "$PI_HOST" "cd ~/mizan && \
    docker compose -f $COMPOSE --env-file $ENV_FILE restart nginx"

echo ""
echo "✅ Déploiement terminé."
echo "   - Sécurité : /media/ protégé, /admin/ LAN uniquement, swagger désactivé,"
echo "     blocage anti-brute-force (django-axes), blacklist JWT."
echo "   - Compta : retenue à la source, avoirs, verrouillage/numérotation des factures."
echo "   - Si vous changez SECRET_KEY dans $ENV_FILE : tous les utilisateurs"
echo "     devront se reconnecter (normal)."
echo "   Rechargez $PUBLIC_URL avec Cmd+Shift+R."

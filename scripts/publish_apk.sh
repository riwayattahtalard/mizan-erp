#!/usr/bin/env bash
# Publication d'une mise à jour d'une application mobile sur le Raspberry Pi.
# À lancer DEPUIS LE MAC :  ./scripts/publish_apk.sh <agent|admin> [--bump]
#
# L'application vérifie le latest.json de SON canal au démarrage et propose le
# téléchargement/l'installation du nouvel APK : plus besoin de copier l'APK sur
# chaque téléphone.
#
# Canaux (voir aussi docker/nginx/pi.conf et packages/core/src/appConfig.ts) :
#   agent -> /app-releases/agent/
#   admin -> /app-releases/admin/
#
# La RACINE /app-releases/ est figée : c'est le canal de l'ancienne application
# `tn.acme.agent`. Depuis le passage à Mizan (`tn.mizan.agent`), Android considère
# qu'il s'agit d'une autre application : elle ne peut plus être mise à jour par
# OTA, l'APK Mizan doit être installé à la main une fois sur chaque téléphone.
# Ne rien publier à la racine : les anciens téléphones téléchargeraient un APK
# qu'ils ne peuvent pas installer par-dessus.
#
# Fait tout, dans l'ordre :
#   1. (--bump) incrémente versionCode + patch de versionName
#      dans android/app/build.gradle ET app.json de l'app visée
#   2. build de l'APK release (arm64 uniquement — jamais de clean, voir README)
#   3. copie dans app-releases/<canal> + écriture de latest.json
#   4. rsync vers le Pi + recréation du conteneur nginx (monte /app-releases)
set -euo pipefail

APP="${1:-}"
case "$APP" in
    agent|admin) CHANNEL_DIR="$APP" ;;
    *)
        echo "Usage : ./scripts/publish_apk.sh <agent|admin> [--bump]"
        exit 1
        ;;
esac
shift

PI_HOST="${PI_HOST:-pi@192.168.1.50}"   # à distance : PI_HOST=pi@mizan.example.com
PROJECT_DIR="$HOME/mizan"
COMPOSE="docker-compose.pi.yml"
ENV_FILE="backend/.env.pi"
APP_DIR="mobile/apps/$APP"
GRADLE_FILE="$APP_DIR/android/app/build.gradle"
APP_JSON="$APP_DIR/app.json"
RELEASES_DIR="app-releases"
# Dossier local/distant du canal (racine pour l'agent).
CHANNEL_PATH="$RELEASES_DIR${CHANNEL_DIR:+/$CHANNEL_DIR}"
KEEP_RELEASES=3   # nombre d'anciens APK conservés, par canal

cd "$PROJECT_DIR"

[[ -f "$GRADLE_FILE" ]] || { echo "❌ Introuvable : $GRADLE_FILE"; exit 1; }

version_code() { grep -Eo 'versionCode [0-9]+' "$GRADLE_FILE" | grep -Eo '[0-9]+'; }
version_name() { grep -Eo 'versionName "[^"]+"' "$GRADLE_FILE" | sed 's/versionName "\(.*\)"/\1/'; }

# --- 1. Bump de version (optionnel) --------------------------------------
if [[ "${1:-}" == "--bump" ]]; then
    OLD_CODE=$(version_code)
    OLD_NAME=$(version_name)
    NEW_CODE=$((OLD_CODE + 1))
    # 1.5.1 -> 1.5.2 (incrémente le dernier segment)
    NEW_NAME=$(echo "$OLD_NAME" | awk -F. '{ $NF = $NF + 1; print }' OFS=.)
    sed -i '' "s/versionCode $OLD_CODE/versionCode $NEW_CODE/" "$GRADLE_FILE"
    sed -i '' "s/versionName \"$OLD_NAME\"/versionName \"$NEW_NAME\"/" "$GRADLE_FILE"
    sed -i '' "s/\"version\": \"$OLD_NAME\"/\"version\": \"$NEW_NAME\"/" "$APP_JSON"
    # app.json porte aussi le versionCode : android/ est gitignoré, c'est donc
    # la SEULE trace versionnée. Sans cette ligne, un futur `expo prebuild`
    # régénérerait build.gradle avec un versionCode périmé (voire 1).
    sed -i '' "s/\"versionCode\": $OLD_CODE/\"versionCode\": $NEW_CODE/" "$APP_JSON"
    echo "==> [$APP] Version : $OLD_NAME (code $OLD_CODE) -> $NEW_NAME (code $NEW_CODE)"
fi

CODE=$(version_code)
NAME=$(version_name)
APK_NAME="mizan-${APP}-v${CODE}.apk"

# Refuse de publier deux fois le même versionCode : l'app ne verrait pas la
# mise à jour (elle compare les versionCode). Relancer avec --bump.
if ssh "$PI_HOST" "grep -q '\"versionCode\": $CODE,' ~/mizan/$CHANNEL_PATH/latest.json" 2>/dev/null; then
    echo "❌ Le versionCode $CODE est déjà publié sur le canal « $APP »."
    echo "   Relancez avec :  ./scripts/publish_apk.sh $APP --bump"
    exit 1
fi

# --- 2. Build (arm64 uniquement, incrémental — surtout pas de clean) ------
echo "==> [$APP] Build de l'APK release v$NAME (code $CODE, arm64)…"
( cd "$APP_DIR/android" && ./gradlew assembleRelease -PreactNativeArchitectures=arm64-v8a )

APK_SRC="$APP_DIR/android/app/build/outputs/apk/release/app-release.apk"
[[ -f "$APK_SRC" ]] || { echo "❌ APK introuvable : $APK_SRC"; exit 1; }

# --- 3. app-releases/<canal> + latest.json ---------------------------------
mkdir -p "$CHANNEL_PATH"
cp "$APK_SRC" "$CHANNEL_PATH/$APK_NAME"
cat > "$CHANNEL_PATH/latest.json" <<EOF
{
  "versionCode": $CODE,
  "versionName": "$NAME",
  "apk": "$APK_NAME",
  "publishedAt": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}
EOF

# Ne garde que les $KEEP_RELEASES APK les plus récents DE CE CANAL (rsync
# --delete supprimera les mêmes sur le Pi). Le motif est préfixé par l'app pour
# ne jamais toucher aux APK de l'autre application.
ls -1t "$CHANNEL_PATH"/mizan-${APP}-v*.apk 2>/dev/null | tail -n +$((KEEP_RELEASES + 1)) | xargs rm -f || true

# --- 4. Envoi vers le Pi ---------------------------------------------------
# On synchronise TOUT app-releases/ (tous canaux) : le Mac est la source de
# vérité, --delete ne doit donc jamais tourner sur un canal isolé.
echo "==> Copie vers le Pi ($PI_HOST)…"
rsync -avz --delete "$RELEASES_DIR/" "$PI_HOST:~/mizan/$RELEASES_DIR/"
# La conf nginx et le compose doivent connaître /app-releases (idempotent).
rsync -avz docker/nginx/pi.conf "$PI_HOST:~/mizan/docker/nginx/pi.conf"
rsync -avz "$COMPOSE" "$PI_HOST:~/mizan/$COMPOSE"

echo "==> Recréation de nginx (montage app-releases + conf)…"
ssh "$PI_HOST" "cd ~/mizan && \
    docker compose -f $COMPOSE --env-file $ENV_FILE up -d nginx"

# Vérification : le manifeste du canal doit répondre en HTTP.
echo "==> Vérification…"
MANIFEST_URL="/app-releases${CHANNEL_DIR:+/$CHANNEL_DIR}/latest.json"
ssh "$PI_HOST" "curl -fsS http://localhost$MANIFEST_URL" \
    && echo "" \
    || { echo "❌ $MANIFEST_URL inaccessible via nginx."; exit 1; }

echo ""
echo "✅ [$APP] Version $NAME (code $CODE) publiée sur $MANIFEST_URL."
echo "   Les téléphones proposeront la mise à jour au prochain lancement de"
echo "   l'application (ou à son retour au premier plan, max 1 vérif/heure)."

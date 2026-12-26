#!/usr/bin/env bash
# Restauration d'une sauvegarde ACME ERP (Raspberry Pi), chiffrée ou non.
#
# Une sauvegarde qu'on n'a jamais restaurée n'est pas une sauvegarde : lancez ce
# script au moins une fois sur une base jetable, avant d'en avoir besoin.
#
# Usage :
#   ./scripts/restore_pi.sh mizan_2026-08-15_0300.dump.age ~/mizan-backup.key
#   ./scripts/restore_pi.sh mizan_2026-08-15_0300.dump           # dump en clair
#
# La clé privée age NE DOIT PAS vivre sur le Pi : copiez le dump vers votre
# poste pour le déchiffrer, ou apportez la clé le temps de la restauration puis
# effacez-la. Le mot de passe de la base et les clés de chiffrement des colonnes
# (DATA_ENCRYPTION_KEYS) sont nécessaires en plus du dump : sans elles, les
# colonnes chiffrées restent illisibles même après restauration.
set -euo pipefail

DUMP="${1:-}"
AGE_KEY="${2:-}"

if [ -z "$DUMP" ]; then
    echo "Usage : $0 <fichier.dump[.age]> [clé-privée-age]" >&2
    exit 1
fi
if [ ! -f "$DUMP" ]; then
    echo "ERREUR : « $DUMP » introuvable." >&2
    exit 1
fi

PROJECT_DIR="${PROJECT_DIR:-/home/safra/mizan}"
COMPOSE_FILE="$PROJECT_DIR/docker-compose.pi.yml"
ENV_FILE="$PROJECT_DIR/backend/.env.pi"
DB_USER="${DB_USER:-mizan}"
DB_NAME="${DB_NAME:-mizan_erp}"

PG=$(docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" ps -q postgres 2>/dev/null)
if [ -z "$PG" ]; then
    echo "ERREUR : conteneur postgres introuvable (pile démarrée ?)" >&2
    exit 1
fi

echo "⚠  La base « $DB_NAME » va être ÉCRASÉE par « $DUMP »."
read -r -p "Tapez le nom de la base pour confirmer : " CONFIRM
if [ "$CONFIRM" != "$DB_NAME" ]; then
    echo "Annulé."
    exit 1
fi

umask 077
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT   # le clair déchiffré ne survit pas au script

case "$DUMP" in
    *.age)
        if [ -z "$AGE_KEY" ]; then
            echo "ERREUR : sauvegarde chiffrée — indiquez la clé privée age en 2e argument." >&2
            exit 1
        fi
        command -v age >/dev/null 2>&1 || { echo "ERREUR : « age » introuvable." >&2; exit 1; }
        echo "🔓 Déchiffrement (age)…"
        age -d -i "$AGE_KEY" "$DUMP" > "$TMP/restore.dump"
        ;;
    *.gpg)
        command -v gpg >/dev/null 2>&1 || { echo "ERREUR : « gpg » introuvable." >&2; exit 1; }
        # La clé privée doit être importée dans le trousseau de la machine qui
        # restaure (gpg --import mizan-backup.sec) — pas sur le Pi de production.
        echo "🔓 Déchiffrement (gpg)…"
        gpg --batch --decrypt --output "$TMP/restore.dump" "$DUMP"
        ;;
    *)
        cp "$DUMP" "$TMP/restore.dump"
        ;;
esac

if [ ! -s "$TMP/restore.dump" ]; then
    echo "ERREUR : dump vide après déchiffrement." >&2
    exit 1
fi

echo "🔄 Restauration…"
# --clean --if-exists : la base est remise à plat sans être supprimée (les
# connexions ouvertes empêcheraient un DROP DATABASE).
docker exec -i "$PG" pg_restore -U "$DB_USER" -d "$DB_NAME" --clean --if-exists --no-owner \
    < "$TMP/restore.dump"

echo "✅ Restauration terminée."
echo "   Vérifiez maintenant qu'une colonne chiffrée se relit bien :"
echo "   docker compose -f $COMPOSE_FILE exec backend python manage.py shell -c \\"
echo "     \"from apps.companies.models import Company; print(Company.objects.first().payment_settings)\""
echo "   Si cela échoue, DATA_ENCRYPTION_KEYS ne correspond pas à cette sauvegarde."

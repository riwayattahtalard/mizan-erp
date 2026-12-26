#!/usr/bin/env bash
# Sauvegarde automatique de la base ACME ERP (Raspberry Pi).
# - dump PostgreSQL compressé (format custom)
# - CHIFFRÉ par clé publique : un dump en clair contient tout, y compris ce que
#   le chiffrement de colonnes protège en base
# - nom horodaté
# - rotation : supprime les sauvegardes plus vieilles que RETENTION_DAYS
#
# Usage manuel :   ./scripts/backup_pi.sh
# Via cron (voir DEPLOY_RASPBERRY_PI.md) : tourne tout seul chaque jour.
#
# ── Chiffrement (deux outils au choix, tous deux libres et gratuits) ──────────
# Le principe est le même : le Pi ne connaît que la clé PUBLIQUE, il peut donc
# chiffrer mais pas déchiffrer. La clé privée reste sur votre poste. Qui vole le
# Pi repart avec des sauvegardes illisibles.
#
# Option A — age (le plus simple ; sudo apt install age) :
#   Sur votre poste :  age-keygen -o mizan-backup.key      # à garder au coffre
#                      grep 'public key' mizan-backup.key  # -> age1xxxx...
#   Sur le Pi :        BACKUP_AGE_RECIPIENT=age1xxxx...    (dans .env.pi)
#   Restauration :     ./scripts/restore_pi.sh dump.age mizan-backup.key
#
# Option B — GnuPG (déjà installé sur Raspberry Pi OS, rien à ajouter) :
#   Sur votre poste :  gpg --quick-generate-key "Mizan Backup" rsa4096 encr never
#                      gpg --export --armor "Mizan Backup" > mizan-backup.pub
#                      gpg --export-secret-keys --armor "Mizan Backup" > mizan-backup.sec
#                      # mizan-backup.sec part au coffre, JAMAIS sur le Pi
#   Sur le Pi :        scp mizan-backup.pub pi: ; gpg --import mizan-backup.pub
#                      BACKUP_GPG_RECIPIENT="Mizan Backup"    (dans .env.pi)
#   Restauration :     ./scripts/restore_pi.sh dump.gpg      (clé privée importée)
#
# Sans destinataire configuré, le script s'arrête : refuser de sauvegarder est
# moins grave que semer des copies lisibles de toute la base.
# Pour un usage jetable (recette locale), ALLOW_PLAINTEXT_BACKUP=1 lève le garde-fou.
set -euo pipefail

PROJECT_DIR="/home/safra/mizan"
COMPOSE_FILE="$PROJECT_DIR/docker-compose.pi.yml"
ENV_FILE="$PROJECT_DIR/backend/.env.pi"

# 👉 Idéalement, pointez ceci vers un AUTRE disque (clé/SSD USB, futur NVMe de backup),
#    pas la même carte SD que la prod. Ex : BACKUP_DIR=/mnt/backup
BACKUP_DIR="${BACKUP_DIR:-/home/safra/backups}"

DB_USER="mizan"
DB_NAME="mizan_erp"
RETENTION_DAYS=14

BACKUP_AGE_RECIPIENT="${BACKUP_AGE_RECIPIENT:-}"
BACKUP_GPG_RECIPIENT="${BACKUP_GPG_RECIPIENT:-}"
ALLOW_PLAINTEXT_BACKUP="${ALLOW_PLAINTEXT_BACKUP:-0}"

# Les destinataires peuvent être déclarés dans .env.pi plutôt qu'exportés.
read_env() {
    [ -f "$ENV_FILE" ] || return 0
    grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"'"'"' ' || true
}
[ -z "$BACKUP_AGE_RECIPIENT" ] && BACKUP_AGE_RECIPIENT=$(read_env BACKUP_AGE_RECIPIENT)
[ -z "$BACKUP_GPG_RECIPIENT" ] && BACKUP_GPG_RECIPIENT=$(read_env BACKUP_GPG_RECIPIENT)

# Choix de l'outil : age s'il est configuré ET installé, sinon gpg.
METHOD=none
if [ -n "$BACKUP_AGE_RECIPIENT" ] && command -v age >/dev/null 2>&1; then
    METHOD=age
elif [ -n "$BACKUP_GPG_RECIPIENT" ] && command -v gpg >/dev/null 2>&1; then
    METHOD=gpg
elif [ -n "$BACKUP_AGE_RECIPIENT" ]; then
    echo "$(date '+%F %T') ERREUR : BACKUP_AGE_RECIPIENT est défini mais « age » n'est pas installé." >&2
    echo "  Installez-le (sudo apt install age) ou passez à GnuPG (BACKUP_GPG_RECIPIENT)." >&2
    exit 1
fi

if [ "$METHOD" = "none" ]; then
    if [ "$ALLOW_PLAINTEXT_BACKUP" = "1" ]; then
        echo "$(date '+%F %T') ATTENTION : sauvegarde NON chiffrée (ALLOW_PLAINTEXT_BACKUP=1)." >&2
    else
        echo "$(date '+%F %T') ERREUR : aucun destinataire de chiffrement — sauvegarde refusée." >&2
        echo "  Un dump en clair contient tout : salaires, CIN, jetons, identifiants." >&2
        echo "  Renseignez BACKUP_AGE_RECIPIENT ou BACKUP_GPG_RECIPIENT dans .env.pi." >&2
        echo "  Voir l'en-tête de ce script, ou CHIFFREMENT_DONNEES.md §2." >&2
        exit 1
    fi
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
STAMP=$(date +%F_%H%M)
case "$METHOD" in
    age)  OUT="$BACKUP_DIR/mizan_${STAMP}.dump.age" ;;
    gpg)  OUT="$BACKUP_DIR/mizan_${STAMP}.dump.gpg" ;;
    none) OUT="$BACKUP_DIR/mizan_${STAMP}.dump" ;;
esac

PG=$(docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" ps -q postgres 2>/dev/null)
if [ -z "$PG" ]; then
    echo "$(date '+%F %T') ERREUR : conteneur postgres introuvable (pile démarrée ?)" >&2
    exit 1
fi

# Dump chiffré à la volée : le clair ne touche jamais le disque.
# pipefail est actif : un échec de pg_dump fait échouer toute la chaîne.
umask 077
case "$METHOD" in
    age)
        docker exec "$PG" pg_dump -U "$DB_USER" -Fc "$DB_NAME" \
            | age -r "$BACKUP_AGE_RECIPIENT" > "$OUT"
        ;;
    gpg)
        docker exec "$PG" pg_dump -U "$DB_USER" -Fc "$DB_NAME" \
            | gpg --batch --yes --trust-model always --encrypt \
                  --recipient "$BACKUP_GPG_RECIPIENT" --output "$OUT"
        ;;
    none)
        docker exec "$PG" pg_dump -U "$DB_USER" -Fc "$DB_NAME" > "$OUT"
        ;;
esac

# Vérifie que le dump n'est pas vide/corrompu
if [ ! -s "$OUT" ]; then
    echo "$(date '+%F %T') ERREUR : dump vide, suppression" >&2
    rm -f "$OUT"
    exit 1
fi

# Rotation : supprime les sauvegardes plus anciennes que RETENTION_DAYS jours
find "$BACKUP_DIR" -maxdepth 1 \
    \( -name 'mizan_*.dump' -o -name 'mizan_*.dump.age' -o -name 'mizan_*.dump.gpg' \) \
    -type f -mtime +"$RETENTION_DAYS" -delete

COUNT=$(find "$BACKUP_DIR" -maxdepth 1 \
    \( -name 'mizan_*.dump' -o -name 'mizan_*.dump.age' -o -name 'mizan_*.dump.gpg' \) \
    -type f | wc -l | tr -d ' ')
echo "$(date '+%F %T') OK : $OUT ($(du -h "$OUT" | cut -f1)) — $COUNT sauvegarde(s) conservée(s)"

#!/bin/bash
# Restauration d'une sauvegarde faite par scripts/backup.sh (pile de dev).
# Pour le Raspberry Pi, voir scripts/restore_pi.sh.
set -euo pipefail

if [ -z "${1:-}" ]; then
    echo "Usage: ./scripts/restore.sh <dossier_de_sauvegarde>"
    exit 1
fi

BACKUP_DIR=$1
DB_NAME="${DB_NAME:-mizan_erp}"

echo "🔄 Restauration de la base $DB_NAME..."
docker compose exec -T postgres psql -U postgres -c "DROP DATABASE IF EXISTS $DB_NAME;"
docker compose exec -T postgres psql -U postgres -c "CREATE DATABASE $DB_NAME;"
docker compose exec -T postgres psql -U postgres "$DB_NAME" < "$BACKUP_DIR/database.sql"

echo "📁 Restauration des médias..."
docker cp "$BACKUP_DIR/media" "$(docker compose ps -q backend)":/app/

echo "✅ Restauration terminée"

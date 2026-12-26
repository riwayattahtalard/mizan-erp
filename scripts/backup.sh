#!/bin/bash
# Sauvegarde de la pile de DÉVELOPPEMENT (docker-compose.yml) : base + médias.
# Pour le Raspberry Pi (chiffrement, rotation), voir scripts/backup_pi.sh.
set -euo pipefail

DB_NAME="${DB_NAME:-mizan_erp}"
BACKUP_DIR="./backups/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

echo "🗄️ Sauvegarde de la base $DB_NAME..."
docker compose exec -T postgres pg_dump -U postgres "$DB_NAME" > "$BACKUP_DIR/database.sql"

echo "📁 Sauvegarde des médias..."
docker cp "$(docker compose ps -q backend)":/app/media "$BACKUP_DIR/"

echo "✅ Sauvegarde terminée : $BACKUP_DIR"

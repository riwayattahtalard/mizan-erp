#!/usr/bin/env bash
# Bascule des phases 1 à 5 sur le Raspberry Pi.
#
# Malgré son nom, ce script couvre désormais toutes les migrations de
# structure : fusion des catalogues (phase 1), suppression des modèles en
# double — visites de site, calendriers de passages, quatre modèles de
# documents (phases 2 et 3), et les colonnes d'effacement RGPD (phase 5).
# Django applique tout ce qui est en attente ; les contrôles ci-dessous
# vérifient le résultat.
#
# À lancer DEPUIS LE MAC, une seule fois, quand la bascule est validée :
#
#     ./scripts/merge_catalog_pi.sh              # bascule réelle
#     ./scripts/merge_catalog_pi.sh --simulation # ne migre pas, montre l'état
#
# Ce que fait le script, dans l'ordre :
#   1. refuse de commencer si le code du Pi n'est pas à jour ;
#   2. affiche l'état AVANT (ce qui va bouger, et les fusions attendues) ;
#   3. arrête le service — une migration de référentiel sous trafic laisserait
#      des requêtes en vol pointer vers des tables en train de disparaître ;
#   4. prend une sauvegarde complète, chiffrée, et VÉRIFIE qu'elle existe ;
#   5. migre ;
#   6. vérifie les invariants, et remet le service en ligne seulement s'ils
#      passent tous.
#
# En cas d'échec à l'étape 5 ou 6, le service reste arrêté et le script affiche
# la commande de restauration exacte. C'est volontaire : un service en ligne sur
# une base à moitié migrée fabrique de la donnée fausse pendant qu'on cherche.
#
# La migration elle-même est transactionnelle (PostgreSQL) : une erreur à
# l'intérieur d'une des six migrations annule cette migration-là. Les migrations
# déjà passées, elles, restent appliquées — d'où la sauvegarde.
set -euo pipefail

PI_HOST="${PI_HOST:-pi@mizan.example.com}"
PROJECT_DIR="$HOME/mizan"
PI_DIR="~/mizan"
COMPOSE="docker-compose.pi.yml"
ENV_FILE="backend/.env.pi"
SIMULATION=0

[[ "${1:-}" == "--simulation" ]] && SIMULATION=1

trap 'echo ""; echo "❌ ÉCHEC (ligne $LINENO)."; echo "   Le service peut être arrêté et la base dans un état intermédiaire."; echo "   Sauvegarde : $PI_DIR/backups (voir scripts/restore_pi.sh)"' ERR

pi() { ssh "$PI_HOST" "cd $PI_DIR && $*"; }
dc() { pi "docker compose -f $COMPOSE --env-file $ENV_FILE $*"; }
manage() { dc "exec -T backend python manage.py $*"; }

cd "$PROJECT_DIR"

echo "╭──────────────────────────────────────────────────────────────╮"
echo "│  Fusion des catalogues — produits → articles                 │"
echo "╰──────────────────────────────────────────────────────────────╯"
echo ""

# ── 1. Le code du Pi doit contenir les migrations ────────────────────────────
echo "==> 1/6  Le Pi a-t-il le code de la fusion ?"
if ! pi "test -f backend/apps/core/migrations/0008_merge_documents.py"; then
    echo ""
    echo "❌ Les migrations de la fusion ne sont pas sur le Pi."
    echo "   Déployez d'abord le code :  ./scripts/deploy_to_pi.sh"
    echo "   (ce script ne fait QUE la bascule de données, pas le déploiement)"
    exit 1
fi
echo "    ✓ code présent"

EN_ATTENTE=$(manage "showmigrations --plan" 2>/dev/null | grep -c '^\[ \]' || true)
echo "    ${EN_ATTENTE} migration(s) en attente"
if [[ "$EN_ATTENTE" == "0" ]]; then
    echo ""
    echo "ℹ️  Aucune migration en attente : la fusion a déjà été appliquée."
    echo "   Contrôle d'intégrité seul :"
    manage "verify_catalog_merge"
    exit 0
fi

# ── 2. État avant ────────────────────────────────────────────────────────────
echo ""
echo "==> 2/6  État AVANT migration"
manage "verify_catalog_merge --avant"

if [[ "$SIMULATION" == "1" ]]; then
    echo ""
    echo "🔎 Mode simulation : rien n'a été modifié."
    echo "   Relancez sans --simulation pour appliquer."
    exit 0
fi

echo ""
read -r -p "Appliquer la fusion sur la PRODUCTION du Pi ? [tapez OUI] " reponse
if [[ "$reponse" != "OUI" ]]; then
    echo "Abandon. Rien n'a été modifié."
    exit 0
fi

# ── 3. Arrêt du service ──────────────────────────────────────────────────────
echo ""
echo "==> 3/6  Arrêt du backend (la base reste debout pour la sauvegarde)…"
dc "stop backend celery" || true
echo "    ✓ service arrêté"

# ── 4. Sauvegarde, et preuve qu'elle existe ──────────────────────────────────
echo ""
echo "==> 4/6  Sauvegarde complète…"
AVANT=$(pi "ls -1 ~/backups 2>/dev/null | wc -l" || echo 0)
pi "./scripts/backup_pi.sh"
APRES=$(pi "ls -1 ~/backups 2>/dev/null | wc -l" || echo 0)

if [[ "$APRES" -le "$AVANT" ]]; then
    echo ""
    echo "❌ Aucune nouvelle sauvegarde n'est apparue dans ~/backups."
    echo "   On ne migre pas un référentiel sans filet. Le backend est resté arrêté :"
    echo "   ssh $PI_HOST 'cd $PI_DIR && docker compose -f $COMPOSE --env-file $ENV_FILE start backend celery'"
    exit 1
fi
DERNIERE=$(pi "ls -1t ~/backups | head -1")
echo "    ✓ sauvegarde : ~/backups/$DERNIERE"

# ── 5. Migration ─────────────────────────────────────────────────────────────
echo ""
echo "==> 5/6  Migration…"
dc "run --rm backend python manage.py migrate"

# ── 6. Contrôle d'intégrité ──────────────────────────────────────────────────
echo ""
echo "==> 6/6  Contrôle d'intégrité…"
if ! dc "run --rm backend python manage.py verify_catalog_merge"; then
    echo ""
    echo "❌ La base n'est pas dans l'état attendu. Le backend reste ARRÊTÉ."
    echo ""
    echo "   Restauration :"
    echo "     ssh $PI_HOST"
    echo "     cd ~/mizan && ./scripts/restore_pi.sh ~/backups/$DERNIERE"
    echo ""
    exit 1
fi

echo ""
echo "==> Remise en ligne…"
dc "start backend celery"
sleep 5
dc "ps" | grep -E "backend|celery" || true

echo ""
echo "✅ Fusion appliquée et vérifiée."
echo "   Sauvegarde de secours : ~/backups/$DERNIERE"
echo ""
echo "   À contrôler dans l'interface :"
echo "     • Articles — les prestations sous contrat (codes PRD-xxx) y figurent"
echo "     • Contrats — les lignes affichent bien leur article"
echo "     • Articles ▸ Catégories — les comptes proposés viennent du plan SCE"
echo "     • Contacts — la liste montre tout le portefeuille, onglet « Entreprises » à droite"
echo "     • Fiche client ▸ Documents — les pièces déposées sont toujours là"
echo "     • Menu — 16 entrées au lieu de 21 ; « Mes sociétés » est passé dans le menu du profil"

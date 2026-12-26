#!/bin/bash
#
# Suites automatisées du projet, dans l'ordre du plus rapide au plus lent.
#
# `set -e` : un étage qui tombe arrête tout. Sans lui, le script affichait
# « ✅ Tests completed » même quand la moitié des tests avaient échoué — le
# genre de faux vert qui coûte cher.
#
# La recette Cypress n'est pas incluse : elle exige la pile complète et son
# jeu de données. Voir `make e2e` et frontend/cypress/README.md.
set -e

echo "🧪 Backend — suite Django"
# DJANGO_SETTINGS_MODULE est indispensable : avec les réglages de
# développement, les contrôles système (clé secrète d'exemple, clés de
# chiffrement absentes) refusent de lancer les tests.
docker compose exec -T -e DJANGO_SETTINGS_MODULE=config.settings.test \
  backend python manage.py test apps

echo
echo "🧪 Front — tests unitaires"
docker compose exec -T frontend npm test

echo
echo "🧪 Front — vérification des types"
docker compose exec -T frontend npm run type-check

echo
echo "✅ Toutes les suites sont passées."
echo "   La recette Cypress se lance à part : make e2e"

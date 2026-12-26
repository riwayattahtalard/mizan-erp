# Mizan Terrain — Application mobile (Android)

Application **Expo / React Native** destinée aux **ouvriers sur le terrain**. Elle consomme
le backend Mizan (ce dépôt). Produit distinct de l'[app Mizan Direction](../admin), et
facturé séparément.

## Fonctionnalités

- **Connexion** de l'agent (mêmes identifiants que l'ERP).
- **Accueil** : planning du **jour** (visites prévues, statut, durée réelle).
- **Planning** : vue **jour / semaine / mois** (agenda) de ses propres visites.
- **Pointage** : scan du **QR code client** à l'**entrée** puis à la **sortie**.
- À la **sortie**, sélection des **produits utilisés** puis **validation** de l'intervention.

L'agent ne voit que **ses propres** rendez-vous (filtrage côté serveur sur le rôle `agent`).

## Prérequis

- Node.js 18+
- L'app **Expo Go** sur le téléphone Android (Play Store) pour les tests.
- Un utilisateur avec le rôle **Agent** dans l'ERP.

## Configuration

L'URL du backend est partagée par les deux applications, dans
[`packages/core/src/config.ts`](../../packages/core/src/config.ts) :

```ts
export const API_BASE_URL = 'https://mizan.example.com/api/v1';
```

> ⚠️ La caméra exige **HTTPS** — l'URL Tailscale Funnel convient. En réseau local HTTP,
> le scan caméra ne fonctionnera pas (limitation navigateur/OS).

## Lancer en développement

```bash
cd mobile          # racine du workspace, PAS ce dossier
npm install
npm run agent      # équivalent : npx expo start dans apps/agent
```

Scannez le QR avec **Expo Go** (Android) → l'app se lance sur le téléphone.

## Générer et publier l'APK

```bash
./scripts/publish_apk.sh agent --bump
```

Build local en **arm64**, publication sur `/app-releases/agent/` et mise à jour proposée
automatiquement aux téléphones. Voir les pièges dans le
[README du workspace](../../README.md).

## Parcours type d'un agent

1. **Connexion** avec son email + mot de passe.
2. **Accueil** : il voit ses visites du jour.
3. Sur place, onglet **Pointage** → **scan du QR client** → « Entrée enregistrée ».
4. En fin d'intervention → **scan du même QR** → « Sortie enregistrée » →
   l'écran **Produits utilisés** s'ouvre.
5. Il **sélectionne les produits** (catalogue ou saisie libre) + quantités →
   **Valider** → la durée réelle est calculée et la visite passe à « Terminé ».

## Structure

```
apps/agent/
  App.tsx           navigation (Login / onglets / écrans secondaires)
  src/screens/      Login, Home, Planning, Scan, Products, Messages, Chat…
  src/call/         appels vocaux WebRTC (overlay + gestionnaire)
  src/location.ts   relevé de position au pointage
```

Le transport HTTP, la session, le planning, la messagerie, les notifications et la
mise à jour OTA viennent de [`@mizan/core`](../../packages/core) — partagés avec l'app
Direction. Voir le [README du workspace](../../README.md) pour la règle de découpage.

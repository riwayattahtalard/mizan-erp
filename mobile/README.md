# Applications mobiles Mizan

Deux applications **Expo / React Native**, vendues séparément, sur un socle partagé.

| Application | Package Android | Pour qui | Canal OTA |
|---|---|---|---|
| [`apps/agent`](apps/agent) — **Mizan Terrain** | `tn.mizan.agent` | ouvriers sur le terrain | `/app-releases/agent/` |
| [`apps/admin`](apps/admin) — **Mizan Direction** | `tn.mizan.admin` | dirigeants, commerciaux | `/app-releases/admin/` |

> Le produit s'appelle **Mizan**. ACME est le client pilote, jamais le nom du produit.
>
> - Migration depuis l'ancienne marque : [MIGRATION-MIZAN.md](MIGRATION-MIZAN.md)
> - Notifications push et compte Google : [FIREBASE.md](FIREBASE.md)

## Architecture

```
mobile/                         workspace npm (dépendances hoistées ici)
├── packages/core/              @mizan/core — socle partagé, AUCUN écran
│   ├── index.ts                surface publique du package
│   └── src/
│       ├── appConfig.ts        identité de l'app (X-App-ID, canal OTA)
│       ├── config.ts           URL backend + palette commune
│       ├── api/client.ts       axios : token, refresh, X-Company-ID, état réseau
│       ├── api/errors.ts       lecture des erreurs DRF
│       ├── api/entitlements.ts abonnement de la société aux apps
│       ├── api/download.ts     téléchargement authentifié + ouverture (PDF)
│       ├── auth/               session : login, multi-sociétés, déconnexion
│       ├── components/         OfflineBanner, UpdateChecker (OTA)
│       └── utils.ts            dates, statuts, responsive
└── apps/
    ├── agent/                  écrans terrain + appels WebRTC + géoloc
    └── admin/                  écrans pilotage, factures, supervision, RH
```

**Règle** : `core` ne connaît aucun écran ni aucune des deux applications. Il expose
des primitives ; chaque app compose ses écrans. Un `import` de `core` vers un écran
signifie que le code est au mauvais endroit.

Un module métier ne monte dans `core` que **le jour où les deux apps l'utilisent** :
`scheduling` y est (planning côté agent, supervision côté direction), `billing` reste
dans `apps/admin` (l'app Agent n'a aucun accès à la facturation).

## Abonnement par application

Chaque app est un produit facturable. Le backend refuse la connexion si la société
n'y a pas souscrit — la vérification n'est **jamais** côté app :

- `Company.enabled_apps` (`null` = toutes les apps) — modifiable dans l'admin Django,
  jamais via l'API par le client lui-même ;
- l'app se déclare via l'en-tête `X-App-ID`, posé par `configureApp()` ;
- côté serveur : `backend/apps/companies/entitlements.py` et la permission
  `HasAppAccess`.

À distinguer des **permissions par section** (`UserCompanyRole.allowed_modules`) qui,
elles, restreignent ce qu'un *utilisateur* voit à l'intérieur d'une app.

## Développement

```bash
cd mobile
npm install                 # une seule fois, à la racine du workspace
npm run agent               # ou : npm run admin
npm run typecheck           # les trois workspaces
npm run assets:admin        # régénère icônes/splash (ou assets:agent)
```

L'URL du backend est dans [`packages/core/src/config.ts`](packages/core/src/config.ts).
La caméra (scan QR de l'app Agent) exige **HTTPS** : l'URL Tailscale Funnel convient,
un réseau local en HTTP non.

## Publier une mise à jour

```bash
./scripts/publish_apk.sh agent --bump      # ou : admin
```

Le script bump la version, construit l'APK **arm64** (jamais de `clean`, voir plus bas),
publie sur le canal de l'app et recrée nginx sur le Pi. Les téléphones proposent
l'installation au lancement suivant.

### Pièges à connaître

- **arm64 uniquement** : le NDK 27 casse la compilation `armeabi-v7a`.
- Le `versionCode` est déclaré dans `app.json` (`android.versionCode`) et recopié dans
  `build.gradle` par le script de publication. `android/` étant gitignoré, c'est la
  **seule trace versionnée** : sans elle, un `expo prebuild` le remettrait à 1 et
  priverait tous les téléphones de mises à jour.
- La **racine** `/app-releases/` est figée : elle sert l'ancienne app `tn.acme.agent`,
  qui ne peut plus recevoir d'OTA depuis le changement d'identifiant. Ne rien y publier.
- **Changer l'identifiant Android** (`android.package`) invalide le
  `google-services.json` et laisse des artefacts périmés : il faut alors supprimer
  `android/.gradle`, `android/build` et `android/app/build`, sans quoi le build échoue
  sur `package tn.<ancien> does not exist`.
- Les APK sont signés avec le keystore de **debug** (défaut du gabarit Expo) : suffisant
  pour l'installation directe, à remplacer avant tout dépôt sur le Play Store — et avant
  toute distribution large, car en changer ensuite impose une réinstallation.

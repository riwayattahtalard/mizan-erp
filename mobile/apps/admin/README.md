# Mizan Direction — Application mobile

Application **Expo / React Native** destinée aux **dirigeants et commerciaux**. Produit
distinct de l'[app Mizan Terrain](../agent), **facturé séparément** : le backend refuse la
connexion si la société n'a pas souscrit (voir [README du workspace](../../README.md)).

## Écrans

| Onglet | Contenu |
|---|---|
| **Pilotage** | CA facturé du mois (+ évolution vs mois précédent), encaissé, impayés, factures à valider |
| **Factures** | recherche, filtres (toutes / à valider / en retard), ouverture du PDF, validation |
| **Équipes** | par jour et par agent : avancement de la tournée, présence sur site, détail des passages |
| **Compte** | société active (si plusieurs), notifications, abonnement, version, déconnexion |

Le tableau de bord tape un endpoint dédié, `GET /billing/mobile-dashboard/`, qui renvoie
tous les indicateurs en **un seul appel** — sur un Raspberry Pi derrière une connexion
mobile, trois allers-retours se voient à l'usage.

## Ce que l'app ne fait volontairement pas

Pas de saisie de facture, pas de comptabilité, pas de paramétrage. Ces écrans restent sur
le web : personne ne monte un bilan SCE sur un téléphone. L'app couvre les gestes qu'on
fait **debout, entre deux rendez-vous** — consulter, valider, relancer.

## Points d'attention

- **La validation d'une facture est irréversible** (numéro légal + verrouillage) :
  l'écran demande toujours confirmation, et n'envoie aucun email (action séparée, web).
- Les montants transitent en **chaînes de caractères** et non en nombres : les millimes
  tunisiens (3 décimales) ne survivent pas à un `float` JSON.
- Même marque Mizan que l'app Terrain, mais tuile **bleu nuit** au lieu de sarcelle : sur
  un téléphone qui a les deux, les icônes doivent être distinguables sans casser la
  famille visuelle. Régénération : `npm run assets:admin`.

## Développement

```bash
cd mobile        # racine du workspace, PAS ce dossier
npm install
npm run admin
```

## Publier

```bash
./scripts/publish_apk.sh admin --bump
```

Canal OTA : `/app-releases/admin/`. Voir les pièges de build dans le
[README du workspace](../../README.md).

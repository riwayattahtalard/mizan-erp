# Racines de confiance

Certificats racines utilisés par `xades.verify` (et la vérification CAdES /
PAdES) pour valider la chaîne du signataire. Tout fichier `*.pem` de ce dossier
est chargé ; un dossier supplémentaire peut être ajouté par
`EINVOICE_TRUSTED_ROOTS_DIR`.

| Fichier | Certificat | Empreinte SHA-256 | Validité | Provenance |
|---|---|---|---|---|
| `tunisia-national-root-ca.pem` | CN=Tunisia National Root CA | `4fba9f8b2bf70d947ff847c15fba65133884018a9bb2b2e209b833c93f57b67c` | 2016-11-29 → 2037-05-29 | Chaîne de l'exemple signé TTN ; empreinte identique à celle publiée dans la demande Mozilla 1402889 ; l'intermédiaire *TnTrust Qualified Gov CA* de cette chaîne est identique octet pour octet à celui publié sur `tuntrust.tn/pub/TnTrustQualifiedGovCA.crt`. |
| `tuntrust-root-ca.pem` | CN=TunTrust Root CA | `2e44102ab58cb85419451c8e19d9acf3662cafbc614b6a53960a30f7d0e2eb41` | 2019-04-26 → 2044-04-26 | Téléchargé sur `http://www.tuntrust.tn/pub/TnTrustRootCA.pem` ; empreinte identique à celle publiée par Mozilla (bug 1728394). |

Vérifié le 26/09/2026. Les certificats de signature de facture actuels
remontent à *Tunisia National Root CA* via *TnTrust Qualified Gov CA*, qui
**expire le 29/12/2026** : TunTrust émettra les nouveaux certificats sous une
autre autorité, à ajouter ici dès qu'elle est publiée si elle ne remonte pas à
l'une de ces deux racines.

# Schémas TEIF 1.8.8

| Fichier | Origine |
|---|---|
| `teif-1.8.8-withoutSig.xsd` | Schéma TTN (facture non signée), ramené en XSD 1.0 |
| `teif-1.8.8-withSig.xsd` | Schéma TTN (facture signée), ramené en XSD 1.0 |
| `xmldsig-core-schema.xsd` | Schéma W3C XML-DSig, importé par le schéma signé |

TTN publie ses schémas en XSD 1.1, que libxml (donc lxml) ne sait pas lire. Ces
versions 1.0 viennent du dépôt MIT `ayoubgaouet/tn-einvoice-validator`
(commit `1eae691`, 29/08/2026), qui retire les quatre constructions XSD 1.1 et
réimplémente leurs assertions en règles métier. Les deux assertions qui nous
concernent sont reprises dans `apps/billing/einvoice/validation.py` :
format du matricule fiscal du fournisseur, et contrôle de cohérence des montants.

**Ne pas modifier ces fichiers à la main.** À remplacer par la version officielle
remise par TTN lors de l'accès à la pré-production (point A9 de TUNTRUST_TTN.md).

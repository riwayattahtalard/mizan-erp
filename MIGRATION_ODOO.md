# Migration des données depuis Odoo vers ACME ERP

Procédure complète pour récupérer **toutes** les données d'une instance **Odoo 11**
(clients, données fiscales, articles, conventions, sites, factures, paiements, et
le **vrai grand livre comptable**) vers la base de ACME ERP.

Toutes les commandes sont **idempotentes** (relançables sans créer de doublons,
grâce à la table de correspondance `OdooRef`).

---

## 1. Prérequis

- L'application ACME ERP installée et lancée (voir `INSTALLATION.md`).
- Accès à l'instance Odoo source :
  - **URL** (ex. `https://odoo.example.com`)
  - **Base de données** Odoo (ex. `ma-base`)
  - **Login + mot de passe** d'un utilisateur Odoo (admin de préférence)
- L'API XML-RPC d'Odoo accessible (port 443/HTTPS). Aucune installation côté Odoo.

> Les commandes ci-dessous se lancent **dans le conteneur backend**. En dev :
> `docker compose exec backend python manage.py <commande>`
> En prod (Pi) :
> `docker compose -f docker-compose.pi.yml --env-file backend/.env.pi exec backend python manage.py <commande>`
>
> Dans ce guide on note simplement `python manage.py <commande>`.

---

## 2. (Optionnel) Découvrir les champs personnalisés d'Odoo

Si votre Odoo a des champs sur-mesure (matricule fiscal, sites, conventions…),
inspectez d'abord la structure pour confirmer les noms :

```bash
python manage.py inspect_odoo \
  --url https://VOTRE-ODOO --db VOTRE_DB --user LOGIN --password 'MDP' \
  --partner 1748          # id d'un client connu à inspecter

# Inspecter des modèles précis :
python manage.py inspect_odoo --url ... --db ... --user ... --password '...' \
  --models partner.site,passage.mois,product.product
```

L'importateur est déjà câblé pour le module tunisien (`cnss_matricule`,
`partner.site`, `passage.mois`). Cette étape sert surtout au diagnostic.

---

## 3. Préparer une société cible propre

`reset_database` **efface toutes les données** et recrée une société vierge
(« ACME Services ») avec le plan comptable tunisien, en **conservant l'utilisateur
admin**. Notez l'**id de société** affiché à la fin.

```bash
python manage.py reset_database --confirm
# => ">>> Utilisez --company <ID> pour l'import Odoo. <<<"  (ex. 39)
```

> ⚠️ Destructif. À n'utiliser que pour repartir de zéro. Pour importer dans une
> société **existante**, sautez cette étape et utilisez son id. Si la société n'a
> pas de plan comptable : `python manage.py seed_tunisian_accounts --company <ID>`.

---

## 4. Importer clients, fiscal, articles, conventions, sites, factures, paiements

```bash
python manage.py import_from_odoo \
  --url https://VOTRE-ODOO --db VOTRE_DB --user LOGIN --password 'MDP' \
  --company <ID> \
  --undated-date 1999-01-01 \
  --orphan-payments
```

Ce que ça importe (idempotent, par lots) :

| Odoo | → ACME ERP |
|---|---|
| `product.product` | Articles |
| `res.partner` (client/fournisseur) | Contacts |
| `cnss_matricule/cle/tva/categorie/num_etab` | Données fiscales (matricule complet) |
| `passage.mois` | Conventions (valeurs mensuelles + article) |
| `partner.site` | Sites (code Odoo conservé dans la description) |
| `account.invoice` (ventes + avoirs) | Factures + lignes |
| `account.payment` (entrants) | Paiements |

Options utiles :
- `--undated-date 1999-01-01` : importe les factures **sans date** en les datant
  de 1999 (repérables facilement) au lieu de les ignorer.
- `--orphan-payments` : pour les paiements **sans facture liée**, crée une facture
  placeholder marquée `ACME-…` datée 1999.
- `--dry-run` : lecture seule, n'écrit rien (pour tester le mapping).
- `--limit 2000` : limite le nombre d'enregistrements (pour un test rapide).
- `--only invoices,payments` : n'importe que certaines catégories.
- `--verify-ssl` : active la vérification du certificat SSL (off par défaut).

> N'utilisez **pas** `--post` ici : les écritures comptables seront récupérées
> telles quelles depuis Odoo à l'étape 6 (plus complètes).

---

## 5. Marquer les enregistrements archivés / annulés

Relit le flag `active` d'Odoo et marque correctement les factures/clients archivés
(ils sont **conservés** mais **exclus** des rapports, comme dans Odoo) :

```bash
python manage.py sync_archived \
  --url https://VOTRE-ODOO --db VOTRE_DB --user LOGIN --password 'MDP' \
  --company <ID>
```

---

## 6. Importer le VRAI grand livre comptable

Récupère la comptabilité réelle d'Odoo (au lieu d'écritures générées) :
journaux, plan de comptes détaillé (sous-comptes `411100xxx`…), écritures
(`account.move`) et lignes (`account.move.line`) avec partenaire, échéance et
lettrage. **Supprime d'abord** les écritures générées pour éviter le double comptage.

```bash
python manage.py import_odoo_accounting \
  --url https://VOTRE-ODOO --db VOTRE_DB --user LOGIN --password 'MDP' \
  --company <ID>
```

> C'est le plus gros volume (souvent 100 000+ lignes) — plusieurs minutes.
> Idempotent : relançable si interrompu.

---

## 7. Vérification

```bash
python manage.py shell -c "
from apps.contacts.models import Contact, Convention
from apps.fiscal.models import FiscalData
from apps.sites.models import Site
from apps.billing.models import Invoice, Payment
from apps.accounting.models import JournalEntryLine
from django.db.models import Sum
c = <ID>
print('Clients     :', Contact.objects.filter(company_id=c).count())
print('Fiscal      :', FiscalData.objects.filter(company_id=c).count())
print('Conventions :', Convention.objects.filter(company_id=c).count())
print('Sites       :', Site.objects.filter(company_id=c).count())
print('Factures    :', Invoice.objects.filter(company_id=c).count())
print('Paiements   :', Payment.objects.filter(company_id=c).count())
agg = JournalEntryLine.objects.filter(entry__company_id=c).aggregate(d=Sum('debit'), cr=Sum('credit'))
print('Lignes compta:', JournalEntryLine.objects.filter(entry__company_id=c).count())
print('Grand livre equilibre:', agg['d'] == agg['cr'], '(debit==credit)')
"
```

Recoupement utile : le total **HT** d'un client dans ACME ERP doit correspondre au
champ « Facturé » affiché par Odoo sur sa fiche (Odoo affiche le HT, hors
brouillons/archivés).

---

## 8. Ordre récapitulatif

```
reset_database --confirm                # (option) société vierge -> note l'ID
import_from_odoo ... --company ID --undated-date 1999-01-01 --orphan-payments
sync_archived ... --company ID
import_odoo_accounting ... --company ID
```

## Notes
- Tous les imports lisent **aussi les enregistrements archivés** d'Odoo
  (`active_test=False`) pour ne rien perdre.
- Les montants sont en **dinars (millimes, 3 décimales)**.
- Pour réimporter après des modifications dans Odoo : relancez simplement les
  mêmes commandes (les nouveaux enregistrements sont ajoutés, les existants mis à jour).

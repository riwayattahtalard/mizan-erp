# Chiffrement des données sensibles — plan et état

> Référence unique pour le chiffrement applicatif des colonnes PostgreSQL de
> Mizan. Décrit **ce qu'on chiffre**, **ce qu'on ne chiffre surtout pas**, la
> mécanique cryptographique, et la procédure de déploiement.

## État d'avancement

| Lot | Contenu | État |
|---|---|---|
| **L0.1** | Masquage des secrets dans l'API société | ✅ fait |
| **L0.2** | Sauvegardes `pg_dump` chiffrées + procédure de restauration | ✅ fait |
| **L0.4** | Contrôles de démarrage (SECRET_KEY, mot de passe DB, clés) | ✅ fait |
| **L1** | Socle : AES-256-GCM, champs chiffrés, blind index, rotation | ✅ fait |
| **L2** | Secrets société (`*_settings`, webhooks) | ✅ fait |
| **L3** | Jetons de capacité (portail, signature, invitations, push) | ✅ fait |
| **L0.3** | Destruction des anciennes sauvegardes en clair | ⬜ à faire sur le Pi |
| **L0.5** | Chiffrement du support (LUKS / volume chiffré) | ⬜ à faire sur le Pi |
| **L4** | Données personnelles RH (CIN, CNSS, RIB, adresse, naissance) | ⬜ à faire |
| **L5** | `Contact.cin_number`, `Company.bank_rib`, `Payment.reference` | ⬜ à faire |
| **L6** | GPS de pointage, journal d'activité | ⬜ à faire |

**Rien n'est encore déployé** : la production Pi est gelée (ACME teste). Voir le
mode opératoire §7 avant toute bascule.

---

## 1. Modèle de menace — à lire avant tout

Le chiffrement de colonnes au niveau applicatif protège contre :

| Menace | Couvert |
|---|---|
| Vol du dump `pg_dump` | ✅ |
| Vol physique de la carte SD / du SSD du Raspberry Pi | ✅ |
| Accès lecture seule à la base (psql, pgAdmin, réplique, prestataire) | ✅ |
| Fuite via les WAL, les tuples morts, les fichiers temporaires PostgreSQL | ✅ (après `VACUUM FULL`) |
| Compromission du serveur applicatif (le processus Django détient la clé) | ❌ |
| Utilisateur authentifié qui lit des données via l'API | ❌ — c'est le rôle des permissions |
| Sauvegardes déjà existantes | ❌ — elles restent en clair, à détruire |

**Conséquence pratique :** le chiffrement de colonnes est une **deuxième
couche**. Les deux failles les plus graves n'étaient pas des failles de
chiffrement, et ont été traitées en premier.

### 1.1 Fuite de secrets par l'API ✅ corrigé

`CompanySerializer` exposait `email_settings`, `payment_settings` et
`sms_settings`, et `CompanySettingsSerializer` utilisait `fields = '__all__'`,
derrière la seule permission `IsAuthenticated, HasModuleAccess`. **Tout
utilisateur authentifié de la société recevait en clair** le mot de passe SMTP,
la clé API Konnect/Paymee, l'URL SMS porteuse d'une clé et les webhooks.
Chiffrer ces colonnes n'y aurait rien changé : le serializer déchiffre avant
d'envoyer.

Correctif (`backend/apps/companies/secrets.py`, `serializers.py`) :

* l'administrateur de la société voit un **masque** (`••••••••`) plus un drapeau
  `<clé>_set` disant seulement si la valeur existe ;
* les autres utilisateurs ne reçoivent pas du tout ces réglages ;
* en écriture, recevoir le masque signifie « ne change pas » — sans quoi le
  formulaire écraserait le vrai secret par le masque au premier enregistrement ;
* un non-administrateur ne peut plus effacer la configuration en renvoyant des
  blobs vides ;
* `POST /companies/<id>/email-test/` est réservé aux administrateurs : tester
  une configuration SMTP arbitraire, c'est se servir du serveur comme relais et
  sonder des hôtes.

Tests : `backend/apps/companies/tests_secrets.py`.

### 1.2 Sauvegardes et disque

- `scripts/backup_pi.sh` ✅ chiffre désormais le dump à la volée par clé
  publique — `age` ou GnuPG au choix, les deux libres et gratuits, GnuPG étant
  déjà présent sur Raspberry Pi OS. La clé privée ne va jamais sur le serveur :
  qui vole le Pi repart avec des sauvegardes illisibles. Le script refuse de
  tourner sans destinataire configuré ; `scripts/restore_pi.sh` fait le chemin
  retour et gère les deux formats.
- `docker-compose.prod.yml:11` ⬜ volume `postgres_data` sur système de fichiers
  non chiffré.
- `SECRET_KEY` ✅ `production.py` et `pi.py` l'exigeaient déjà ; un contrôle de
  démarrage refuse en plus les valeurs d'exemple et les clés trop courtes.

---

## 2. Palier 0 — prérequis infrastructure

| # | Action | État |
|---|---|---|
| 0.1 | Masquer les secrets dans l'API | ✅ |
| 0.2 | Chiffrer les dumps (`age`) + script de restauration | ✅ |
| 0.3 | Détruire les sauvegardes en clair existantes | ⬜ sur le Pi |
| 0.4 | Refuser le démarrage sur `SECRET_KEY` / mot de passe DB par défaut | ✅ |
| 0.5 | LUKS sur le disque du Pi, ou volume chiffré pour `postgres_data` et `backend_media` | ⬜ |
| 0.6 | Test de restauration documenté | ✅ script, ⬜ à exécuter une fois |

---

## 3. Inventaire des champs

Trois techniques :

- **HASH** — empreinte irréversible, pour ce qu'on ne relit jamais.
- **CHIFFRE** — réversible (AES-256-GCM), pour ce que l'application doit relire.
- **CHIFFRE + BIDX** — chiffré, plus un *blind index* `HMAC-SHA256(poivre, valeur)`
  indexé, qui conserve la recherche par égalité exacte.

### P0 — Secrets et jetons de capacité ✅ fait

Un jeton de capacité vaut mot de passe : celui qui le détient accède au portail
client ou signe un devis, sans authentification.

| Modèle · champ | Technique | Note |
|---|---|---|
| `Company.email_settings` | CHIFFRE | mot de passe SMTP |
| `Company.payment_settings` | CHIFFRE | `api_key` Konnect/Paymee |
| `Company.sms_settings` | CHIFFRE | gabarit d'URL contenant la clé |
| `Contact.portal_token` | CHIFFRE + BIDX | **pas de hash** : `apps/billing/services.py:48-50` reconstruit le lien du portail à chaque envoi de facture |
| `SalesOrder.signature_token` | CHIFFRE + BIDX | même raison (`ensure_signature_token()`) |
| `UserInvitation.token` | CHIFFRE + BIDX | l'unicité migre sur l'empreinte |
| `CompanyInvitation.token` | CHIFFRE + BIDX | idem |
| `PushDevice.token` | CHIFFRE + BIDX | credential d'envoi FCM/Expo ; `__str__` n'imprime plus le jeton |

**Écartés sciemment**, après examen de ce qu'ils exposent réellement :

| Champ | Pourquoi non |
|---|---|
| `LeadForm.token` (`apps/crm/models.py:304`) | URL publique d'un formulaire de capture : ne donne accès à **aucune** donnée, seulement au droit de déposer un lead. Volé dans un dump, il permet au mieux du spam sur le formulaire. |
| `Activity.email_token` (`apps/crm/models.py:157`) | Identifiant d'un pixel de suivi d'ouverture. N'expose rien et ne donne aucun accès. |

Les chiffrer aurait ajouté deux colonnes, deux migrations et un point de panne
pour un gain nul. À revoir si ces jetons deviennent porteurs de données.

### P1 — Données personnelles identifiantes (loi 2004-63 / INPDP) ⬜ lot L4

| Modèle · champ | Emplacement | Technique | Impact |
|---|---|---|---|
| `Employee.cin` | `apps/hr/models.py:137` | CHIFFRE + BIDX | ⚠ casse `search_fields` (`apps/hr/views.py:67`) — retirer du search ou router vers le bidx en égalité exacte |
| `Employee.cnss_number` | `apps/hr/models.py:148` | CHIFFRE + BIDX | même remarque ; `apps/hr/declarations.py:69` teste la vacuité en Python → compatible |
| `Employee.bank_rib` | `apps/hr/models.py:177` | CHIFFRE | aucun filtre SQL |
| `Employee.address` | `apps/hr/models.py:143` | CHIFFRE | |
| `Employee.phone` / `email` | `apps/hr/models.py:144-145` | CHIFFRE + BIDX | vérifier l'absence de `icontains` avant |
| `Employee.birth_date` | `apps/hr/models.py:138` | CHIFFRE | ⚠ devient du texte : perte des filtres par date. L'ancienneté utilise `hire_date` → sans impact connu |
| `Employee.base_salary` | `apps/hr/models.py:173` | CHIFFRE | aucun `Sum()` détecté ; à faire en dernier du lot |
| `Contact.cin_number` | `apps/contacts/models.py:71` | CHIFFRE + BIDX | |
| `Company.bank_rib` | `apps/companies/models.py:59` | CHIFFRE | imprimé sur les PDF (accès objet, OK) |
| `Message.content` | `apps/messaging/models.py:73` | CHIFFRE | fort volume — à trancher, cf. §8 |

### P2 — Traçage et localisation ⬜ lot L6

| Modèle · champ | Technique | Note |
|---|---|---|
| `AttendancePunch.latitude` / `longitude` | CHIFFRE | géolocalisation salarié = donnée sensible INPDP ; vérifier au préalable qu'aucune vue carte ne filtre par bounding box |
| `ActivityLog.ip_address` / `user_agent` | CHIFFRE ou purge | plus simple : réduire `activity_log_retention_days` |
| `Payment.reference` | CHIFFRE | numéros de chèque / références bancaires |

### Ne PAS chiffrer — et pourquoi

| Champs | Raison |
|---|---|
| `Payslip.gross_salary`, `net_salary`, `income_tax`, `employee_contributions`, `employer_contributions`, `total_cost` | Agrégés en SQL : `Sum()` dans `apps/hr/declarations.py:41-43` et `:102-103`, `apps/hr/views.py:433-436`. Chiffrer casse les déclarations CNSS et employeur. Protection = RBAC + PDF sur volume chiffré. |
| Montants comptables (`accounting`, `billing`) | Tous les rapports agrègent en base. |
| `Contact.email`, `phone`, `mobile` | Recherche `icontains` (`apps/contacts/views.py:39`) — un blind index ne fait pas de recherche partielle. |
| `Employee.first_name`, `last_name`, `matricule` | Recherche et tri. |
| `search_vector` (contacts, sites) | Index GIN plein texte, incompatible par nature. |
| Clés étrangères, dates de filtrage, statuts | Cassent tout le requêtage pour un gain nul. |

### Hors colonnes — fichiers sur disque ⬜

Le chiffrement de colonnes ne couvre pas `MEDIA_ROOT` :

- `LeaveRequest.certificate` (`apps/hr/models.py:552`) — **certificats médicaux,
  donnée de santé, la classe la plus sensible du projet** ;
- `Contact.cin_document` — copies de CIN ;
- `Message.attachment` — pièces jointes et vocaux ;
- bulletins de paie PDF, factures fournisseurs OCR.

→ Volume chiffré (0.5) + service protégé de `/media/` (déjà en place) + rétention.

---

## 4. Conception technique (implémentée)

### 4.1 Format du chiffré

```
v<version>:<base64url(nonce ‖ chiffré ‖ tag)>
```

- **AES-256-GCM**, nonce 12 octets aléatoire à chaque écriture — deux chiffrés
  du même clair ne se ressemblent pas.
- **AAD** = `"<table>.<colonne>"` : un chiffré recopié d'une colonne vers une
  autre ne se déchiffre pas.
- Le **préfixe de version** permet la rotation sans interruption.
- Une valeur **en clair traverse le déchiffrement inchangée** : c'est ce qui
  rend les migrations rejouables et non bloquantes.
- Colonne cible : `text` (un CIN de 8 caractères occupe ~60 octets chiffré).

### 4.2 Gestion des clés

Pas de KMS cloud (auto-hébergement assumé) :

```bash
# backend/.env.pi — fichier 0600
DATA_ENCRYPTION_KEYS='{"1":"<32 octets base64>"}'
DATA_ENCRYPTION_ACTIVE_VERSION=1
BLIND_INDEX_PEPPER='<32 octets base64>'
DATA_ENCRYPTION_KEYS_BACKED_UP=True   # une fois la copie hors serveur faite
```

Génération : `python manage.py generate_encryption_key`

Règles appliquées :

1. Clés jamais en base, jamais dans git, jamais dans une image Docker.
2. `BLIND_INDEX_PEPPER` distinct des clés de chiffrement.
3. La clé n'est **jamais** dérivée de `SECRET_KEY` en production — sinon faire
   tourner `SECRET_KEY` rendrait toute la base illisible. Un repli dérivé
   existe en développement/test uniquement, et `core.E006` le refuse ailleurs.
4. Les contrôles `core.E001`–`E006` refusent le démarrage sur une clé absente,
   d'exemple, mal encodée ou trop courte ; `core.W001` rappelle la sauvegarde
   des clés tant que `DATA_ENCRYPTION_KEYS_BACKED_UP` n'est pas posé.
5. **Perdre les clés, c'est perdre les données.** C'est le risque n°1 du
   dispositif, devant toute menace externe : copie dans un gestionnaire de mots
   de passe **et** copie hors ligne.

### 4.3 Fichiers

```
backend/apps/core/crypto.py                    # encrypt/decrypt, blind_index, rotation
backend/apps/core/fields.py                    # EncryptedCharField/TextField/JSONField,
                                               # BlindIndexField, lookup()
backend/apps/core/crypto_ops.py                # backfill et rotation en masse
backend/apps/core/checks.py                    # contrôles de démarrage
backend/apps/core/management/commands/generate_encryption_key.py
backend/apps/core/management/commands/encrypt_backfill.py
backend/apps/core/management/commands/rotate_encryption_key.py
backend/apps/core/tests/test_crypto.py         # 24 tests
backend/apps/core/tests/test_encrypted_tokens.py  # 12 tests
backend/apps/companies/secrets.py              # masquage API des secrets
backend/apps/companies/tests_secrets.py
```

Dépendance ajoutée : `cryptography==49.0.0` (déjà présente indirectement,
désormais épinglée puisqu'utilisée directement).

### 4.4 Blind index

```python
blind_index(value) = HMAC-SHA256(poivre, value.strip().casefold())[:32]
```

- Colonne `<champ>_bidx`, indexée, `unique=True` là où l'original l'était
  (l'unicité ne peut plus porter sur la valeur chiffrée, qui change à chaque
  écriture). Nullable quand le champ est optionnel, pour que des milliers de
  lignes sans jeton n'entrent pas en collision.
- Recalculée dans `pre_save()` : **toute sauvegarde ciblée doit inclure la
  colonne `_bidx` dans `update_fields`**, sinon le jeton devient introuvable et
  le lien envoyé au client cesse de fonctionner sans le moindre message.
- Jamais exposée par l'API : sur un domaine étroit (un CIN à 8 chiffres) elle se
  force par recherche exhaustive si le poivre fuit.
- Recherche : `apps.core.fields.lookup(Contact.objects, 'portal_token', valeur)`
  remplace `filter(portal_token=valeur)`, qui ne peut plus fonctionner.

---

## 5. Ce que font les migrations

Volume faible (un client pilote, un Raspberry Pi) : chiffrement **en place**,
dans la migration elle-même, plutôt qu'une bascule double-écriture.

Chaque migration suit le même ordre, et il compte :

1. `AddField` de l'empreinte **sans** contrainte d'unicité — appliquée tout de
   suite, elle buterait sur les empreintes vides des lignes existantes ;
2. `AlterField` de la colonne vers son type chiffré ;
3. `RunPython` : relecture puis réécriture de chaque ligne (le champ chiffre à
   l'enregistrement), empreintes comprises ;
4. `AlterField` de l'empreinte en `unique=True`.

Rejouable et sans risque si interrompue : une valeur déjà chiffrée est
simplement réécrite. Migrations concernées :

```
companies/0016_encrypt_company_secrets.py
companies/0017_..._companyinvitation_token
contacts/0009_..._contact_portal_token
billing/0017_..._salesorder_signature_token
users/0008_..._userinvitation_token
notifications/0006_..._pushdevice_token
```

### 5.1 `VACUUM FULL` — l'étape qu'on oublie

Après application en production :

```sql
VACUUM FULL companies, company_settings, contacts, sales_orders,
            user_invitations, company_invitations, push_devices;
```

Chiffrer une ligne la réécrit ; **l'ancienne version reste physiquement dans le
fichier de données** (tuple mort) jusqu'au `VACUUM FULL`.

Vérifié localement, sur PostgreSQL 15 :

| Étape | Le clair est-il dans le fichier heap ? |
|---|---|
| après l'INSERT initial | oui |
| après l'UPDATE qui chiffre | **oui — toujours là** |
| après `VACUUM FULL` | non (le fichier est réécrit) |

Précision qui compte pour bien juger du risque : un `pg_dump` n'exporte que les
lignes vivantes et sera **propre même sans VACUUM FULL** (vérifié : 0 occurrence
des secrets témoins dans un dump complet). Le tuple mort se relit en revanche
sur le **disque** : carte SD volée, image du volume, copie du répertoire de
données, instantané de système de fichiers. C'est précisément la menace contre
laquelle on chiffre sur un Raspberry Pi — donc l'étape reste obligatoire.

### 5.2 Vérification

```bash
# Aucune valeur sensible connue ne doit apparaître dans un dump frais
pg_dump -Fp mizan_erp | grep -c "<un secret de test connu>"   # doit valoir 0
```

C'est le seul contrôle qui prouve le résultat. Il est automatisé pour les
colonnes déjà traitées : `test_encrypted_tokens.py` et `tests_secrets.py`
relisent la colonne en SQL brut et vérifient l'absence du clair.

---

## 6. Commandes d'exploitation

```bash
# Générer des clés (affichées une seule fois)
python manage.py generate_encryption_key

# Chiffrer des lignes restées en clair (relançable, idempotent)
python manage.py encrypt_backfill --dry-run
python manage.py encrypt_backfill --model hr.Employee --batch 500

# Rotation : ajouter la v2 À CÔTÉ de la v1 dans DATA_ENCRYPTION_KEYS,
# poser ACTIVE_VERSION=2, puis
python manage.py rotate_encryption_key
# … vérifier l'application, ensuite seulement retirer la v1, puis VACUUM FULL.
```

---

## 7. Mode opératoire de déploiement (Pi)

La production est **gelée**. Rien de ce qui suit ne doit être lancé sans
décision explicite. L'ordre compte : chaque étape protège la suivante.

### Étape 0 — Coût : rien à acheter

Tout le dispositif est libre et gratuit, sans service tiers ni abonnement :
`cryptography` (Python), `age` **ou** GnuPG (déjà présent sur Raspberry Pi OS),
`cryptsetup`/LUKS, PostgreSQL. Aucun KMS, aucun HSM, aucune passerelle payante.
Le chiffrement ne dépend d'aucun réseau : il fonctionne hors ligne.

### Étape 1 — Générer les clés (sur votre poste, PAS sur le Pi)

```bash
# Clés de chiffrement des colonnes (à exécuter dans le backend)
python manage.py generate_encryption_key
```

Trois valeurs sortent : `DATA_ENCRYPTION_KEYS`,
`DATA_ENCRYPTION_ACTIVE_VERSION`, `BLIND_INDEX_PEPPER`.

**Copiez-les d'abord dans un coffre hors serveur** (gestionnaire de mots de
passe + copie hors ligne), *ensuite* seulement sur le Pi. Les perdre rend les
colonnes chiffrées définitivement illisibles : aucune sauvegarde de base ne les
récupère. C'est le risque n°1 du dispositif, devant toute menace externe.

Puis la clé de sauvegarde, au choix :

```bash
# Option A — age
age-keygen -o mizan-backup.key            # privée : au coffre, jamais sur le Pi
grep 'public key' mizan-backup.key        # publique : age1xxxx...

# Option B — GnuPG (rien à installer sur le Pi)
gpg --quick-generate-key "Mizan Backup" rsa4096 encr never
gpg --export --armor "Mizan Backup" > mizan-backup.pub
gpg --export-secret-keys --armor "Mizan Backup" > mizan-backup.sec   # au coffre
```

### Étape 2 — Renseigner `.env.pi`

```bash
DATA_ENCRYPTION_KEYS='{"1":"…"}'
DATA_ENCRYPTION_ACTIVE_VERSION=1
BLIND_INDEX_PEPPER='…'
DATA_ENCRYPTION_KEYS_BACKED_UP=True      # seulement après la copie au coffre
BACKUP_AGE_RECIPIENT=age1xxxx            # ou BACKUP_GPG_RECIPIENT="Mizan Backup"
```

```bash
chmod 600 backend/.env.pi
```

Vérifiez aussi que `SECRET_KEY` et `DB_PASSWORD` ne sont pas des valeurs
d'exemple : les contrôles `core.E001` et `core.E003` refuseront le démarrage.

### Étape 3 — Sauvegarder AVANT toute migration

```bash
./scripts/backup_pi.sh
```

C'est le point de retour arrière. Le script refuse de tourner si aucun
destinataire de chiffrement n'est configuré.

### Étape 4 — Vérifier que la sauvegarde est restaurable

Une sauvegarde jamais restaurée n'est pas une sauvegarde — et une sauvegarde
chiffrée qu'on ne sait pas déchiffrer est une perte totale. À faire **avant** de
migrer, sur une base jetable :

```bash
DB_NAME=mizan_test ./scripts/restore_pi.sh ~/backups/mizan_xxx.dump.age ~/mizan-backup.key
```

### Étape 5 — Déployer et migrer

```bash
./scripts/deploy_to_pi.sh
docker compose -f docker-compose.pi.yml exec backend python manage.py migrate
```

Les migrations chiffrent elles-mêmes les lignes existantes : aucune commande de
backfill à lancer à la main pour les colonnes des lots L2 et L3.

### Étape 6 — `VACUUM FULL` (obligatoire, sinon tout ceci est cosmétique)

```sql
VACUUM FULL companies, company_settings, contacts, sales_orders,
            user_invitations, company_invitations, push_devices;
```

Sans lui, les anciennes lignes en clair restent physiquement dans le fichier de
données (tuples morts) et se relisent sur un disque volé — cf. §5.1.

### Étape 7 — Contrôler les quatre chemins que traversent les jetons

1. ouvrir un **lien de portail client** existant (envoyé avant la migration) ;
2. **envoyer une facture par email** (le lien du portail est reconstruit) ;
3. **régénérer et ouvrir un lien de signature** de devis ;
4. **enregistrer un appareil** depuis l'app mobile et envoyer une notification.

Si l'un échoue, le blind index correspondant n'a pas été calculé : restaurer la
sauvegarde de l'étape 3 plutôt que de bricoler en production.

### Étape 8 — Nettoyer

```bash
# Anciennes sauvegardes en clair : elles contiennent tout ce qu'on vient de chiffrer
shred -u ~/backups/mizan_*.dump      # ou rm si shred indisponible
```

Vérifier enfin qu'un dump frais ne contient plus de secret connu :

```bash
docker exec <postgres> pg_dump -Fp mizan_erp | grep -c "<un secret de test>"   # -> 0
```

En cas d'échec à n'importe quelle étape : restaurer la sauvegarde de l'étape 3.
Les migrations sont réversibles, mais restaurer est plus rapide et plus sûr.

---

## 8. Points à trancher

1. **`Message.content`** — chiffrer coûte un déchiffrement par message affiché,
   sur un Raspberry Pi, à chaque ouverture de conversation. Alternative moins
   coûteuse : rétention agressive plutôt que chiffrement. À mesurer.
2. **`Employee.base_salary`** — si une évolution ajoute un `Sum('base_salary')`
   (masse salariale prévisionnelle), la colonne chiffrée devra être annulée.
3. **TDE côté PostgreSQL** — non retenu : pas de TDE natif, `pgcrypto` déplace
   la clé dans les requêtes SQL (donc dans les logs), et une extension tierce
   n'est pas maintenable sur un Pi.
4. **Erreur de déchiffrement** — tranché : `DecryptionError` est levée, jamais
   de `None` silencieux. Une perte de données ne doit pas passer pour un champ
   vide (et un backfill l'effacerait définitivement).

---

## 9. Hygiène qui accompagne le chiffrement

- Aucune valeur sensible dans les `__str__`, les logs, Sentry ou l'admin
  (fait pour `PushDevice`).
- `list_display` / `search_fields` de l'admin à auditer pour les champs des
  lots L4 à L6.
- Exports Excel/CSV (`apps/accounting/services/export.py`) : ils déchiffrent par
  construction. Restreindre par `can_export_data`, journaliser chaque export.
- Journaliser tout accès à un champ P0/P1 (qui, quand, quel employé) — c'est ce
  que demandera l'INPDP en cas de contrôle.
- Les tests de non-régression `test_crypto.py` / `test_encrypted_tokens.py` /
  `tests_secrets.py` échouent si un futur refactor retire le chiffrement d'une
  colonne déjà traitée.

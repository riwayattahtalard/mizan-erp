# Messagerie interne — Documentation

Messagerie temps réel intégrée à l'ERP (web + mobile) : conversations directes
et de groupe, messages texte, vocaux et pièces jointes (images, documents),
accusés de lecture, badges de non-lus, notifications push. 100 % auto-hébergée
et open source (aucun service payant).

Fonctionnalités : messages texte/vocaux/images/documents, groupes complets,
suppression (« pour tous ») et édition de ses messages, recherche plein texte,
accusés « Vu », présence en ligne, badges de non-lus, deep-link depuis les
notifications push mobiles, et **appels vocaux WebRTC 1-à-1** (web + mobile).
Vidéo : non prévue.

---

## 1. Vue d'ensemble

```
   Web (React)                    Mobile (React Native / Expo)
   ├─ REST /api/v1/messaging/…    ├─ REST (mêmes endpoints)
   └─ WS  /ws/chat/?token=JWT     └─ WS (header Origin explicite)
              │                                │
              ▼                                ▼
        nginx  ── /api/ ──►  daphne (ASGI : HTTP + WebSocket)
               ── /ws/  ──►     │
                                ├─ Django REST (envoi, historique, groupes)
                                ├─ Channels + Redis (diffusion temps réel)
                                └─ FCM (push mobile si hors-ligne)
```

Principes de conception :

- **L'envoi passe par REST, jamais par WebSocket.** Le WS ne sert qu'à
  *recevoir* les événements (nouveau message, lu, « écrit… », groupe modifié)
  et à émettre l'indicateur de frappe. Fiabilité : un envoi raté est une
  erreur HTTP claire, réessayable, avec les permissions DRF habituelles.
- **Isolation multi-tenant** : toute requête est doublement filtrée — société
  validée (`get_request_company_id`) **et** participation à la conversation.
- **Un groupe Channels par utilisateur et par société**
  (`chat_user_<user_id>_c<company_id>`) : tous les onglets/appareils d'un
  utilisateur reçoivent les mêmes événements.

## 2. Backend — `backend/apps/messaging/`

### Modèles (`models.py`, tables `chat_*`)

| Modèle | Rôle |
|---|---|
| `Conversation` | Directe (2 participants, dédupliquée) ou groupe (`is_group`, `name`). Triée par `last_message_at`. |
| `ConversationParticipant` | Lien utilisateur↔conversation + `last_read_at` (suivi de lecture). |
| `Message` | Texte (`content`) et/ou pièce jointe (`attachment`, `attachment_type` audio/image/file, `duration_seconds` pour les vocaux). |

Un message est « non lu » s'il est plus récent que le `last_read_at` du
participant et émis par quelqu'un d'autre.

### API REST — `/api/v1/messaging/conversations/`

| Méthode / URL | Description |
|---|---|
| `GET /` | Mes conversations (participants, dernier message, non-lus). |
| `POST /` | Crée une conversation. `{participant_ids, name?, is_group?}`. Une paire déjà existante en directe renvoie **200 + l'existante** (déduplication). |
| `GET /{id}/messages/` | Historique paginé du plus récent au plus ancien : `?before=<message_id>`, 50 par page, réponse `{results, has_more}`. |
| `POST /{id}/messages/` | Envoi. JSON `{content}` **ou** multipart `{attachment, content?, duration_seconds?}` (vocal/image/document, 15 Mo max). Le type est déduit du content-type d'upload (`audio/*` → audio, `image/*` → image, sinon fichier). |
| `POST /{id}/read/` | Marque tout lu pour moi. |
| `PATCH /{id}/messages/{msg_id}/` | Édite un de SES messages (texte uniquement, pose `edited_at`). |
| `DELETE /{id}/messages/{msg_id}/` | Supprime un de SES messages pour tous (soft delete : bulle « Message supprimé », fichier joint effacé). |
| `GET /search/?q=` | Recherche plein texte dans mes conversations (30 résultats max, 2 caractères min). |
| `GET /online/` | Ids des membres de la société actuellement connectés au chat. |
| `POST /{id}/rename/` | Renomme un groupe (tout membre). |
| `POST /{id}/participants/` | `{add_ids?, remove_ids?}` — voir règles ci-dessous. |
| `GET /unread-count/` | Total de non-lus (badge du menu). |

**Règles des groupes** : tout membre peut renommer et ajouter ; **seul le
créateur peut retirer un membre** ; chacun peut se retirer soi-même
(= quitter, réponse `{status: 'left'}`) ; le créateur ne peut pas être retiré.

**Permissions** : `HasCompanyAccess` + `HasModuleAccess` (module `messaging`,
ajouté à `APP_MODULES`, `_PREFIX_MODULES` et `frontend/src/config/modules.ts`).
Un utilisateur restreint sans ce module reçoit 403 et ne voit pas le menu.

### WebSocket — `/ws/chat/?token=<JWT>&company_id=<id>`

- **Auth** : `apps/core/ws_auth.JWTAuthMiddleware` valide le jeton simplejwt
  passé en query string (pas de header Authorization possible sur un WS
  navigateur). L'appartenance à la société est revérifiée à la connexion.
- **Événements reçus par le client** :

| `type` | Contenu | Réaction attendue du client |
|---|---|---|
| `chat_message` | `conversation_id`, `message` (sérialisé complet) | Ajouter au fil / bump de la liste / +1 non-lu |
| `chat_read` | `conversation_id`, `user_id`, `read_at` | (accusés de lecture) |
| `chat_typing` | `conversation_id`, `user_id`, `user_name` | « X est en train d'écrire… » (3 s) |
| `chat_conversation_created` | `conversation` | Recharger la liste |
| `chat_conversation_updated` | `conversation_id` | Recharger la liste (renommage, membres) |
| `chat_message_deleted` | `conversation_id`, `message_id` | Remplacer la bulle par « Message supprimé » |
| `chat_message_updated` | `conversation_id`, `message` | Remplacer le contenu de la bulle (édition) |
| `chat_presence` | `user_id`, `online` | Mettre à jour la pastille en ligne/hors ligne |

- **Messages émis par le client** : `{"type": "typing", "conversation_id": N}`
  (throttlé à 1/2 s côté client) et `{"type": "ping"}` → `pong`.

### Infrastructure Channels

- `channels` + `daphne` activés dans `config/settings/base.py`
  (**daphne avant `staticfiles`** pour que `runserver` serve l'ASGI en dev).
- `CHANNEL_LAYERS` : Redis via `CHANNELS_REDIS_URL` (Pi : `redis://redis:6379/2`,
  base dédiée), `InMemoryChannelLayer` dans les tests.
- ⚠️ `config/settings/test.py` a sa **propre liste `INSTALLED_APPS`** : toute
  nouvelle app doit y être ajoutée aussi.
- `config/asgi.py` : `ProtocolTypeRouter` → `AllowedHostsOriginValidator` →
  `JWTAuthMiddleware` → routing notifications + messaging.

### Pièces jointes (vocaux, images, documents) et sécurité

Les fichiers vont dans `media/chat/AAAA/MM/`. Ce répertoire est **bloqué
publiquement** par nginx ; le serializer renvoie `attachment_url =
/api/v1/media/chat/…` (+ `attachment_name`, `attachment_size`), servie par la
vue authentifiée `serve_protected_media` (JWT obligatoire, X-Accel-Redirect en
prod). Personne ne peut lire une pièce jointe sans être connecté.

### Notifications push (FCM)

À chaque message, les autres participants reçoivent un push via l'infra
existante (`apps/notifications/push.py`). Titre = expéditeur (ou nom du
groupe), corps = texte ou « 🎤 Message vocal », `data = {type: chat_message,
conversation_id, message_id}` (prêt pour le deep-linking).

### Tests — `apps/messaging/tests.py` (18 tests)

CRUD + déduplication, pagination, non-lus/lecture, vocal (multipart + aperçu),
groupes (rename, add/remove, règles créateur, quitter), isolation
(non-participant → 404, autre société → 404, module manquant → 403), et
consumer WS (anonyme refusé, mauvaise société refusée, réception d'un
broadcast). Les uploads de test vont dans un répertoire temporaire.

```bash
cd backend && venv/bin/python manage.py test apps.messaging --settings=config.settings.test
```

## 3. Frontend web

| Fichier | Rôle |
|---|---|
| `src/pages/messaging/MessagingPage.tsx` | Page 2 volets : liste + fil. Modals « nouvelle conversation » et « paramètres du groupe ». Enregistrement vocal (MediaRecorder, webm/opus — mp4 sur Safari), lecture avec barre de progression. Pièces jointes : bouton trombone, images affichées inline (blob authentifié), fichiers téléchargeables (nom + taille). |
| `src/services/chatSocket.ts` | Client WS singleton : reconnexion backoff (1 s → 30 s), re-lecture du token à chaque tentative, URL dérivée de `VITE_API_URL` (**supporte l'URL relative `/api/v1` de production** via `window.location.origin`). |
| `src/services/api.ts` | Méthodes `getConversations`, `sendMessage`, `sendVoiceMessage` (FormData), `renameConversation`, `updateConversationParticipants`, `getUnreadMessagesCount`, `fetchProtectedMedia` (blob authentifié → object URL). |
| `src/components/layouts/DashboardLayout.tsx` | **Propriétaire de la connexion WS** pour toute la session : alimente le badge où qu'on soit, filet de sécurité par poll 60 s. |
| `src/store/slices/messagingSlice.ts` | `unreadCount` global (Redux). |
| `src/components/navigation/Sidebar.tsx` | Entrée « Messagerie » + pastille rouge (99+ plafonné), visible aussi en sidebar repliée. |

La conversation ouverte est marquée lue automatiquement à l'arrivée d'un
message ; l'indicateur de frappe est émis au plus toutes les 2 s.

## 4. Mobile (React Native / Expo SDK 54)

| Fichier | Rôle |
|---|---|
| `src/screens/MessagesScreen.tsx` | Liste des conversations (pull-to-refresh, badges), FAB nouvelle conversation. Possède la connexion WS tant que l'onglet vit. |
| `src/screens/ChatScreen.tsx` | Fil inversé, envoi texte/vocal, indicateur de frappe, réglages de groupe (bouton dans l'en-tête). |
| `src/api/messaging.ts` | Appels REST (upload RN : `FormData` avec `{uri, name, type}`). |
| `src/api/chatSocket.ts` | Client WS avec reconnexion. |
| `App.tsx` | Onglet « Messages » + `tabBarBadge` (poll 60 s), écran `Chat` dans la stack. |

**Vocaux** : `expo-audio` (enregistrement m4a/AAC, permission micro configurée
dans `app.json`) ; la lecture streame l'URL protégée avec le header
`Authorization` directement dans la source audio.

**Pièces jointes** : bouton trombone → photo (`expo-image-picker`) ou document
(`expo-document-picker`). Les images s'affichent inline (`<Image>` avec header
JWT) ; images et fichiers s'ouvrent via téléchargement authentifié dans le
cache (`expo-file-system/legacy`) puis feuille de partage (`expo-sharing`).

**Pièges React Native contournés** (à retenir) :
- pas de `new URL()` (implémentation Hermes partielle) → parsing par regex ;
- le WS doit envoyer un header **`Origin` explicite**, sinon
  `AllowedHostsOriginValidator` refuse la connexion (RN n'en envoie pas).

⚠️ `expo-audio` est un **module natif** : tout déploiement mobile exige un
rebuild de l'APK (arm64 via Gradle local, cf. procédure habituelle).

## 5. Appels vocaux (WebRTC)

### Architecture

- **Signalisation** : sur le WebSocket du chat. Le client émet `call_invite`
  (offre SDP), `call_answer`, `call_ice`, `call_end` ; le serveur vérifie que
  l'émetteur et le destinataire sont bien les deux participants de la
  conversation **directe**, puis relaie l'événement `call_signal`
  (`kind = invite|answer|ice|end`) — il ne voit jamais l'audio.
- **Audio** : pair-à-pair via WebRTC dans ~80-90 % des cas (STUN public
  gratuit) ; sinon relais **coturn** auto-hébergé (identifiants éphémères
  HMAC générés par `GET /conversations/ice-servers/`, secret jamais exposé).
- **Sonnerie hors app (mobile)** : push FCM « Appel entrant » à l'invitation.
  L'invitation (et les candidats ICE émis entre-temps) est **mémorisée côté
  serveur pendant la sonnerie** (cache Redis, ~45 s) et **rejouée à la
  connexion WebSocket** : même app fermée, ouvrir l'app depuis la notification
  fait sonner l'écran d'appel dès la fin du chargement. Une invitation annulée
  (raccroché, refusé, répondu ailleurs) n'est jamais rejouée.
- **Occupé / sans réponse** : un destinataire déjà en ligne répond `busy` ;
  45 s sans réponse → `timeout` (appelant) / « appel manqué » (appelé).

### Implémentation

| Côté | Fichiers |
|---|---|
| Backend | `consumers.py` (`_relay_call`, validation des participants), `turn.py` (identifiants TURN éphémères), action `ice-servers` |
| Web | `services/callManager.ts` (machine d'état + RTCPeerConnection), `components/messaging/CallOverlay.tsx` (sonnerie WebAudio, minuteur, muet), bouton 📞 dans l'en-tête des conversations directes |
| Mobile | `react-native-webrtc` (+ plugin Expo), `src/call/callManager.ts`, `src/call/CallOverlay.tsx` (plein écran, vibration), bouton 📞 dans l'en-tête du chat. La connexion WebSocket vit désormais dans `App.tsx` (les écrans ne font que s'abonner) pour que l'appel sonne partout |

### Activer le relais TURN sur le Pi (optionnel mais recommandé)

Sans TURN, les appels fonctionnent en pair-à-pair (même réseau local, et la
plupart des connexions Internet). Pour couvrir les NAT stricts/4G :

1. Dans `backend/.env.pi` :
   `TURN_SECRET=<secret aléatoire>` et `TURN_URL=turn:<ip-ou-domaine-public>:3478`
2. Sur la box : rediriger **3478 (udp+tcp)** et **49160-49200 (udp)** vers le Pi.
3. Démarrer : `docker compose -f docker-compose.pi.yml --profile turn up -d coturn`
   puis redémarrer le backend (il lit `TURN_URL`/`TURN_SECRET`).

⚠️ Le tunnel Cloudflare/Tailscale ne relaie pas l'UDP de TURN : il faut une
vraie redirection de ports (ou un micro-VPS pour coturn si la box ne le
permet pas).

### Historique des appels

Chaque appel est journalisé **côté serveur** pendant la signalisation
(modèle `CallLog`, table `chat_calls`) : appelant, appelé, statut
(répondu / manqué / refusé / annulé / occupé), horodatages et **durée**
(comptée à partir du décroché). À la fin de l'appel, un **résumé est posté
dans le fil de conversation** — « 📞 Appel vocal · 3 min 24 »,
« 📞 Appel manqué »… — visible par les deux participants (un appel manqué
compte comme non-lu chez l'appelé). Ces entrées (`attachment_type = call`)
ne sont pas modifiables.

Endpoints : `GET /{id}/calls/` (historique d'une conversation) et
`GET /call-history/` (mes 50 derniers appels dans la société) ; consultable
aussi dans l'admin Django.

### Limites v1

- Appels **1-à-1** uniquement (pas d'appel de groupe — nécessiterait un SFU).
- Mobile : app fermée = notification push classique (pas d'écran d'appel natif
  type CallKit) ; ouvrir l'app depuis la notification fait sonner l'appel tant
  que l'appelant n'a pas raccroché (45 s).
- Mobile : routage audio par défaut (pas de bascule écouteur/haut-parleur).

## 6. Déploiement

Changements d'infrastructure (déjà en place, redéployés par
`./scripts/deploy_to_pi.sh`) :

- **`backend/Dockerfile` + `docker-compose.pi.yml`** : gunicorn (WSGI) remplacé
  par **daphne** (`daphne -b 0.0.0.0 -p 8000 config.asgi:application`) — un
  seul serveur pour HTTP **et** WebSocket. Les vues synchrones tournent dans le
  threadpool asgiref.
- **compose Pi** : `CHANNELS_REDIS_URL=redis://redis:6379/2` sur le backend.
- **nginx** (`docker/nginx/pi.conf`, `default.conf`, `default.prod.conf`) :
  bloc `location /ws/` avec `Upgrade`/`Connection: upgrade` et timeouts 1 h.
- **requirements** : `daphne==4.1.2` ajouté (channels/channels-redis y étaient déjà).

Checklist après déploiement :
1. Recharger le site (Cmd+Shift+R), ouvrir Messagerie.
2. DevTools → Réseau → WS : connexion `wss://…/ws/chat/` en **101**.
3. Message entre 2 comptes → apparition instantanée + badge chez l'autre.
4. En cas de souci : `docker compose -f docker-compose.pi.yml logs backend`.

## 7. Historique des choix (pourquoi)

- **REST pour l'envoi, WS pour la réception** : simplicité, fiabilité
  hors-ligne, réutilisation des permissions — le WS reste un canal jetable.
- **Daphne plutôt que gunicorn+uvicorn** : un seul process suffit sur un Pi
  1 Go pour une PME ; moins de pièces mobiles.
- **Token JWT en query string pour le WS** : seule option portable navigateur ;
  le jeton n'est jamais journalisé et la connexion est en TLS de bout en bout.
- **Déduplication des conversations directes** : une seule conversation par
  paire d'utilisateurs, l'API renvoie l'existante (200) au lieu d'un doublon.
- **`last_read_at` par participant** plutôt qu'un statut par message : compteur
  de non-lus en une requête agrégée, pas de table d'accusés volumineuse.

import environ
from pathlib import Path

env = environ.Env()

# Build paths
BASE_DIR = Path(__file__).resolve().parent.parent.parent
ROOT_DIR = BASE_DIR.parent

# Security
SECRET_KEY = env('SECRET_KEY', default='your-secret-key-here')
DEBUG = env.bool('DEBUG', default=False)
ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=[])

# Chiffrement des colonnes sensibles (apps.core.crypto, CHIFFREMENT_DONNEES.md).
# Objet JSON {version: clé base64 de 32 octets} : plusieurs versions coexistent
# le temps d'une rotation. Vide en développement — une clé est alors dérivée de
# SECRET_KEY, ce que apps.core.checks refuse en production.
DATA_ENCRYPTION_KEYS = env('DATA_ENCRYPTION_KEYS', default='')
DATA_ENCRYPTION_ACTIVE_VERSION = env.int('DATA_ENCRYPTION_ACTIVE_VERSION', default=0)
# Poivre du blind index : distinct des clés de chiffrement, il ne chiffre rien
# mais rend les empreintes de recherche inattaquables hors du serveur.
BLIND_INDEX_PEPPER = env('BLIND_INDEX_PEPPER', default='')
# À poser une fois les clés copiées hors du serveur (voir apps.core.checks).
DATA_ENCRYPTION_KEYS_BACKED_UP = env.bool('DATA_ENCRYPTION_KEYS_BACKED_UP', default=False)

# Application definition
DJANGO_APPS = [
    # Daphne doit précéder django.contrib.staticfiles dans INSTALLED_APPS pour
    # que runserver serve l'ASGI (HTTP + WebSocket) en développement (daphne.E001).
    'daphne',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

THIRD_PARTY_APPS = [
    'channels',
    'drf_yasg',
    'rest_framework',
    'rest_framework_simplejwt',
    # Requis pour que BLACKLIST_AFTER_ROTATION révoque réellement les refresh
    # tokens tournés (sans cette app, simplejwt ignore l'option en silence).
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'django_filters',
    'django_extensions',
    # Verrouillage de compte après échecs de connexion répétés (anti-brute-force).
    'axes',
    # 'django_ratelimit',  # Temporarily disabled for testing
]

LOCAL_APPS = [
    'apps.core',
    'apps.companies',
    'apps.users',
    'apps.contacts',
    'apps.fiscal',
    'apps.sites',
    'apps.contracts',
    'apps.billing',
    'apps.articles',
    'apps.notifications',
    'apps.approvals',
    'apps.customfields',
    'apps.automations',
    'apps.pricing',
    'apps.comments',
    'apps.helpdesk',
    'apps.fleet',
    'apps.recruitment',
    'apps.reporting',
    'apps.pos',
    'apps.publicapi',
    'apps.portal',
    'apps.accounting',
    'apps.inventory',
    'apps.odoo_import',
    'apps.scheduling',
    'apps.projects',
    'apps.purchasing',
    'apps.messaging',
    'apps.crm',
    'apps.ai',
    'apps.hr',
]

# Assistant IA — moteur d'inférence auto-hébergé, parlant l'API OpenAI
# (Ollama, vLLM, llama.cpp). Désactivé par défaut : tant qu'AI_BASE_URL pointe
# sur une machine à nous, aucune donnée client ne sort de l'infrastructure.
AI_ENABLED = env.bool('AI_ENABLED', default=False)
AI_BASE_URL = env('AI_BASE_URL', default='http://localhost:11434/v1')
# Modèle de rédaction : c'est lui qui restitue les montants, l'exactitude prime.
AI_MODEL = env('AI_MODEL', default='qwen3:4b')
# Optionnel — modèle rapide pour le conversationnel et la sélection d'outils.
# Vide = un seul modèle pour tout. Voir apps.ai.agent pour le routage.
AI_MODEL_FAST = env('AI_MODEL_FAST', default='')
AI_API_KEY = env('AI_API_KEY', default='')
AI_TIMEOUT = env.int('AI_TIMEOUT', default=120)

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'apps.core.middleware.ApiSecurityHeadersMiddleware',
    # 'whitenoise.middleware.WhiteNoiseMiddleware',  # Disabled for development
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'apps.core.middleware.CompanyMiddleware',
    # Retient la requête courante pour que la traçabilité automatique
    # (apps.core.audit) sache qui écrit. Après CompanyMiddleware :
    # la société doit être résolue avant qu'on journalise.
    'apps.core.audit.AuditRequestMiddleware',
    # Doit rester en dernier : intercepte les réponses d'échec d'authentification.
    'axes.middleware.AxesMiddleware',
]

# django-axes : blocage temporaire après échecs répétés. Le couple
# (utilisateur, IP) évite qu'un attaquant bloque un compte pour tout le monde.
AUTHENTICATION_BACKENDS = [
    'axes.backends.AxesStandaloneBackend',
    'django.contrib.auth.backends.ModelBackend',
]
AXES_FAILURE_LIMIT = 6
AXES_COOLOFF_TIME = 0.25            # heures → 15 minutes de blocage
AXES_LOCKOUT_PARAMETERS = [['username', 'ip_address']]
AXES_RESET_ON_SUCCESS = True

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

# Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env('DB_NAME', default='mizan_erp'),
        'USER': env('DB_USER', default='postgres'),
        'PASSWORD': env('DB_PASSWORD', default='postgres'),
        'HOST': env('DB_HOST', default='localhost'),
        'PORT': env('DB_PORT', default='5432'),
        'OPTIONS': {
            'connect_timeout': 10,
        },
    }
}

# Custom User Model
AUTH_USER_MODEL = 'users.User'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'fr-fr'
TIME_ZONE = 'Africa/Tunis'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']

# Media files
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# REST Framework
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        # En premier : les deux mécanismes utilisent l'en-tête « Bearer », et
        # JWT rejetterait une clé d'API avant qu'elle ait sa chance. La classe
        # rend la main (``None``) dès que le jeton ne porte pas son préfixe.
        'apps.publicapi.auth.ApiKeyAuthentication',
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
        'apps.core.permissions.HasModuleAccess',
        'apps.core.permissions.HasAppAccess',
        'apps.core.permissions.HasFeatureAccess',
        'apps.core.permissions.ApiKeyScope',
    ],
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    'DEFAULT_PAGINATION_CLASS': 'apps.core.exceptions.StandardPagination',
    # Refus de suppression (pièce conservée, objet référencé) : 409, pas 500.
    'EXCEPTION_HANDLER': 'apps.core.exceptions.custom_exception_handler',
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
    # Limitation de débit (anti-abus / anti-brute-force).
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '60/min',     # requêtes non authentifiées
        'user': '1000/min',   # requêtes authentifiées
        'login': '10/min',    # tentatives de connexion (anti-brute-force)
        # Écritures du portail client (ouvrir un ticket, répondre). Le jeton
        # n'est pas un mot de passe : quiconque le détient écrit. Un lien qui
        # fuite doit pouvoir faire du bruit, pas noyer la file d'assistance.
        'portal_write': '20/min',
        # Formulaire public de candidature : ouvert sans limite, il se
        # remplit de robots en une nuit et le vivier devient inexploitable.
        'public_apply': '10/min',
    },
}

# JWT Settings
from datetime import timedelta
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=1),
    # Fenêtre longue + rotation : tant que l'app est ouverte dans cette fenêtre,
    # le refresh token est renouvelé et l'utilisateur reste connecté (mobile).
    'REFRESH_TOKEN_LIFETIME': timedelta(days=30),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    # SimpleJWT n'actualise pas last_login par défaut (pas de auth.login()).
    # Sans ça, last_login reste NULL et l'UI affiche « Never logged in ».
    'UPDATE_LAST_LOGIN': True,
}

# CORS Settings
CORS_ALLOWED_ORIGINS = env.list('CORS_ALLOWED_ORIGINS', default=[
    'http://localhost:3000',
    'http://127.0.0.1:3000',
])

CORS_ALLOW_HEADERS = [
    'accept',
    'accept-encoding',
    'authorization',
    'content-type',
    'dnt',
    'origin',
    'user-agent',
    'x-csrftoken',
    'x-requested-with',
    'x-company-id',  # Custom header for company context
]

# Expose Content-Disposition so the frontend can read the server-set download
# filename (e.g. for invoice PDFs).
CORS_EXPOSE_HEADERS = [
    'content-disposition',
    'x-client-identifier',
]

# Cache
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': env('REDIS_URL', default='redis://localhost:6379/1'),
    }
}

# Celery
CELERY_BROKER_URL = env('CELERY_BROKER_URL', default='redis://localhost:6379/0')
CELERY_RESULT_BACKEND = env('CELERY_RESULT_BACKEND', default='redis://localhost:6379/0')

from celery.schedules import crontab  # noqa: E402

CELERY_BEAT_SCHEDULE = {
    # Filet des webhooks : relance les envois en attente dont l'heure est
    # passée. Sans lui, un événement perdu au redémarrage d'un worker
    # resterait « en attente » pour toujours, sans que personne le sache.
    'retry-stuck-webhooks': {
        'task': 'apps.publicapi.tasks.retry_stuck_deliveries',
        'schedule': crontab(minute='*/15'),
    },
    # Annule chaque jour les passages dont la date est dépassée (non pointés).
    'cancel-overdue-passages': {
        'task': 'apps.scheduling.tasks.cancel_overdue_appointments',
        'schedule': crontab(hour=1, minute=0),
    },
    # Planning du mois suivant envoyé aux clients (sociétés qui l'ont ACTIVÉ,
    # à partir du jour du mois qu'elles ont choisi — 29 par défaut).
    'send-monthly-client-plannings': {
        'task': 'apps.scheduling.tasks.send_monthly_client_plannings',
        'schedule': crontab(hour=7, minute=0),
    },
    # Relances d'impayés (uniquement pour les sociétés qui les ont ACTIVÉES).
    'send-payment-reminders': {
        'task': 'apps.billing.tasks.send_payment_reminders',
        'schedule': crontab(hour=8, minute=0),
    },
    # Factures récurrentes (abonnements) arrivées à échéance.
    'generate-recurring-invoices': {
        'task': 'apps.billing.tasks.generate_recurring_invoices',
        'schedule': crontab(hour=6, minute=0),
    },
    # Séquences de relance commerciale (CRM) : emails auto + rappels du jour.
    'run-crm-sequences': {
        'task': 'apps.crm.tasks.run_crm_sequences',
        'schedule': crontab(hour=7, minute=30),
    },
    # Briefing IA du matin. Tôt, et avant les autres tâches du jour : un modèle
    # auto-hébergé met plusieurs secondes par société, et le tableau de bord
    # doit l'afficher sans attendre à la première connexion.
    'generate-ai-briefings': {
        'task': 'apps.ai.tasks.generate_daily_briefings',
        'schedule': crontab(hour=5, minute=30),
    },
    # Règles d'automatisation à déclencheur de date (échéance de contrat,
    # livraison en retard). Après le briefing, avant l'arrivée des équipes :
    # c'est le seul déclencheur dont l'oubli ne provoque aucune erreur, juste
    # un silence — d'où sa place explicite ici.
    'run-date-automations': {
        'task': 'apps.automations.tasks.run_date_automations',
        'schedule': crontab(hour=6, minute=30),
    },
    # Facture électronique : verdicts TTN en attente et dépôts à relancer.
    'einvoice-poll': {
        'task': 'apps.billing.tasks.einvoice_poll',
        'schedule': crontab(minute='*/10'),
    },
    # Archives XAdES-LTA : nouvel horodatage d'archive avant que l'ancien vieillisse.
    'einvoice-renew-archives': {
        'task': 'apps.billing.tasks.einvoice_renew_archives',
        'schedule': crontab(day_of_month=1, hour=3, minute=0),
    },
}

# Facture électronique TTN (apps/billing/einvoice). L'adresse de production est
# celle du WSDL publié par TTN ; celle de la pré-production est remise par TTN
# avec le compte de test.
EINVOICE_TTN_ENDPOINTS = {
    'production': env('EINVOICE_TTN_ENDPOINT',
                      default='http://elfatoura.tradenet.com.tn:80/ElfatouraServices/EfactService'),
    'test': env('EINVOICE_TTN_TEST_ENDPOINT', default=''),
}
EINVOICE_TTN_TIMEOUT = env.int('EINVOICE_TTN_TIMEOUT', default=60)
# Contrôle OCSP/CRL du certificat avant chaque signature (refus si révoqué).
EINVOICE_CHECK_REVOCATION = env.bool('EINVOICE_CHECK_REVOCATION', default=True)
EINVOICE_ARCHIVE_RENEW_DAYS = env.int('EINVOICE_ARCHIVE_RENEW_DAYS', default=730)

# URL publique du backend (nginx), utilisée dans les emails sortants pour le
# pixel de suivi d'ouverture (CRM). Vide => emails envoyés sans pixel.
PUBLIC_BACKEND_URL = env('PUBLIC_BACKEND_URL', default='')

# URL publique du frontend, utilisée dans les documents sortants (QR de la
# facture PDF -> portail client). Vide => QR en texte (repli).
PUBLIC_FRONTEND_URL = env('PUBLIC_FRONTEND_URL', default='')

# Optimisation de tournées : URL d'un service OSRM auto-hébergé pour des distances
# routières réelles. Vide => repli sur le vol d'oiseau (haversine). Ex :
# OSRM_URL=http://osrm:5000  (voir INNOVATION_STARTUP_ACT.md pour le setup).
OSRM_URL = env('OSRM_URL', default='')

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'file': {
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': 'logs/django.log',
            'formatter': 'verbose',
        },
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console', 'file'],
        'level': 'INFO',
    },
}

# Swagger/OpenAPI Settings
SWAGGER_SETTINGS = {
    'SECURITY_DEFINITIONS': {
        'Bearer': {
            'type': 'apiKey',
            'name': 'Authorization',
            'in': 'header'
        }
    },
    'USE_SESSION_AUTH': False,
    'JSON_EDITOR': True,
    'SUPPORTED_SUBMIT_METHODS': [
        'get',
        'post',
        'put',
        'delete',
        'patch'
    ],
    'OPERATIONS_SORTER': 'alpha',
    'TAGS_SORTER': 'alpha',
    'DOC_EXPANSION': 'none',
    'DEEP_LINKING': True,
    'SHOW_EXTENSIONS': False,  # Disable extensions to avoid conflicts
    'SHOW_COMMON_EXTENSIONS': False,  # Disable common extensions
    'DEFAULT_MODEL_RENDERING': 'model',
    'DEFAULT_MODEL_DEPTH': 1,  # Reduce depth to avoid conflicts
    'VALIDATOR_URL': None,
    'PERSIST_AUTH': True,
    'REFETCH_SCHEMA_WITH_AUTH': True,
    'REFETCH_SCHEMA_ON_LOGOUT': True,
}

REDOC_SETTINGS = {
    'LAZY_RENDERING': False,
    'HIDE_HOSTNAME': False,
    'EXPAND_RESPONSES': 'all',
    'PATH_IN_MIDDLE': True,
}

# Appels vocaux WebRTC : serveurs ICE renvoyés aux clients.
# STUN public gratuit par défaut ; TURN (coturn auto-hébergé) activé dès que
# TURN_URL + TURN_SECRET sont définis (voir docker-compose.pi.yml).
STUN_URL = env('STUN_URL', default='stun:stun.l.google.com:19302')
TURN_URL = env('TURN_URL', default='')
TURN_SECRET = env('TURN_SECRET', default='')

# WebSocket / Channels : couche de diffusion partagée entre workers via Redis
# (même instance que le cache, base dédiée pour ne pas mélanger les clés).
CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {
            'hosts': [env('CHANNELS_REDIS_URL', default=env('REDIS_URL', default='redis://localhost:6379/2'))],
        },
    },
}

# Email Configuration (Gmail SMTP - Free)
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = env('EMAIL_HOST', default='smtp.gmail.com')
EMAIL_PORT = env('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = env('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_HOST_USER = env('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = env('EMAIL_HOST_PASSWORD', default='')
DEFAULT_FROM_EMAIL = env('DEFAULT_FROM_EMAIL', default='Mizan <noreply@mizan.tn>')
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# Email Templates Configuration
EMAIL_TEMPLATES_DIR = BASE_DIR / 'templates' / 'emails'

# Notifications push (Firebase Cloud Messaging - gratuit). Chemin du fichier de
# compte de service Firebase (JSON). Vide = push désactivé (aucune erreur).
FCM_CREDENTIALS_FILE = env('FCM_CREDENTIALS_FILE', default='')
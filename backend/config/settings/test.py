from .base import *

# Override settings for testing
DEBUG = True
# Lu par apps.core.checks et apps.core.crypto : autorise la clé de chiffrement
# dérivée de SECRET_KEY, qu'on refuse en production.
TESTING = True
# « 0.0.0.0 » est ici un nom d’hôte accepté, pas une adresse d’écoute.
ALLOWED_HOSTS = ['localhost', '127.0.0.1', '0.0.0.0', 'testserver']  # nosec B104

# Les tests tournent avec EXACTEMENT les permissions de la production.
# Neutraliser cette couche (AllowAny) rendrait la suite aveugle au seul défaut
# dont on ne se relève pas sur un SaaS multi-société : une vue qui ne filtre
# pas par société passerait tous les tests au vert.
#
# Seuls les taux de limitation sont relevés — ils protègent contre l'abus en
# production, pas contre une régression, et 820 tests séquentiels dépassent
# largement 60 requêtes/minute.
REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    'DEFAULT_THROTTLE_RATES': {
        'anon': '1000/min',
        'user': '10000/min',
        'login': '1000/min',
        'portal_write': '1000/min',
        'public_apply': '1000/min',
    },
}

# Dérivé de base.INSTALLED_APPS : une liste recopiée ici oubliait chaque
# nouvelle app (le CRM a tourné sans ses tables en test). Seuls les écarts
# propres aux tests sont listés : ni serveur ASGI ni documentation d'API, et
# django-ratelimit, désactivé en développement, est exercé ici.
INSTALLED_APPS = [
    app for app in INSTALLED_APPS if app not in ('daphne', 'drf_yasg')
] + ['django_ratelimit']

# Couche Channels en mémoire : pas de Redis requis pour les tests.
CHANNEL_LAYERS = {
    'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'},
}

# Cache local : pas de Redis requis, et l'état de présence (chat) démarre
# vierge à chaque session de tests (déterministe).
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
    }
}

# django-ratelimit exige un cache partagé — sans objet en tests (taux illimités).
SILENCED_SYSTEM_CHECKS = ['django_ratelimit.E003', 'django_ratelimit.W001']

# Use SQLite for testing
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'test.sqlite3',
    }
}

# Disable logging for testing
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'root': {
        'handlers': ['console'],
    },
}

"""
Settings for the Raspberry Pi backend deployment.

Production-grade (DEBUG off, real SECRET_KEY) but tuned for a LAN/self-hosted
box: no forced HTTPS redirect, no SSL requirement to the in-cluster Postgres,
and Sentry is optional. Selected with DJANGO_SETTINGS_MODULE=config.settings.pi
"""
from .base import *  # noqa

DEBUG = False

# Obligatoire en production : le démarrage échoue si SECRET_KEY est absent
# (le default 'your-secret-key-here' de base.py ne doit servir qu'en dev).
SECRET_KEY = env('SECRET_KEY')

# Pas de joker en production : listez l'IP du Pi et/ou le domaine du tunnel
# dans .env.pi (ex : ALLOWED_HOSTS=192.168.1.50,erp.example.com).
ALLOWED_HOSTS = env.list('ALLOWED_HOSTS')

# Les fichiers /media/ ne sont plus publics : la vue authentifiée
# /api/v1/media/<chemin> délègue l'envoi à nginx (location interne
# /protected-media/ dans docker/nginx/pi.conf).
MEDIA_USE_X_ACCEL = True

# La doc API (swagger/redoc) reste désactivée en production.
ENABLE_API_DOCS = env.bool('ENABLE_API_DOCS', default=False)

# In-cluster Postgres (no SSL between containers on the same host).
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env('DB_NAME', default='mizan_erp'),
        'USER': env('DB_USER', default='postgres'),
        'PASSWORD': env('DB_PASSWORD', default='postgres'),
        'HOST': env('DB_HOST', default='postgres'),
        'PORT': env('DB_PORT', default='5432'),
        'CONN_MAX_AGE': 0,  # threads WebSocket Daphne : sinon connexions idle accumulées jusqu'à max_connections
        'OPTIONS': {'connect_timeout': 10},
    }
}

# Served over HTTP on the LAN (put a reverse proxy / VPN in front for the
# internet). Set these to True only once TLS is terminated upstream.
SECURE_SSL_REDIRECT = env.bool('SECURE_SSL_REDIRECT', default=False)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SESSION_COOKIE_SECURE = env.bool('SESSION_COOKIE_SECURE', default=False)
CSRF_COOKIE_SECURE = env.bool('CSRF_COOKIE_SECURE', default=False)
# HSTS à activer (ex. 63072000) seulement une fois le TLS terminé en amont.
SECURE_HSTS_SECONDS = env.int('SECURE_HSTS_SECONDS', default=0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

CSRF_TRUSTED_ORIGINS = env.list('CSRF_TRUSTED_ORIGINS', default=[])

# Log to console (captured by Docker) to avoid SD-card writes.
LOGGING['handlers'].pop('file', None)
LOGGING['root']['handlers'] = ['console']
LOGGING['root']['level'] = 'WARNING'

# Sentry is optional on a Pi.
_sentry_dsn = env('SENTRY_DSN', default='')
if _sentry_dsn:
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    sentry_sdk.init(dsn=_sentry_dsn, integrations=[DjangoIntegration()],
                    traces_sample_rate=0.0, send_default_pii=False)

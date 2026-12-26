from .base import *

DEBUG = True

# « 0.0.0.0 » est ici un nom d’hôte accepté, pas une adresse d’écoute.
ALLOWED_HOSTS = ['localhost', '127.0.0.1', '0.0.0.0', 'backend', 'testserver']  # nosec B104

# Debug toolbar disabled for now
# INSTALLED_APPS += ['debug_toolbar']
# MIDDLEWARE += ['debug_toolbar.middleware.DebugToolbarMiddleware']

# Debug toolbar configuration
# INTERNAL_IPS = ['127.0.0.1', '10.0.2.2']

# Database - Use PostgreSQL
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env('DB_NAME', default='mizan_erp'),
        'USER': env('DB_USER', default='postgres'),
        'PASSWORD': env('DB_PASSWORD', default='postgres'),
        'HOST': env('DB_HOST', default='postgres'),
        'PORT': env('DB_PORT', default='5432'),
    }
}

# Email backend for development
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# CORS settings for development
CORS_ALLOW_ALL_ORIGINS = True
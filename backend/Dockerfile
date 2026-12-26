FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV DEBIAN_FRONTEND=noninteractive

WORKDIR /app

# System dependencies. The WeasyPrint stack (Pango/Cairo/GDK-PixBuf) is required
# for invoice/report PDF generation.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql-client \
        gcc \
        gettext \
        curl \
        libpango-1.0-0 \
        libpangoft2-1.0-0 \
        libffi-dev \
        libgdk-pixbuf-2.0-0 \
        shared-mime-info \
        libcairo2 \
        fonts-dejavu-core \
        fonts-liberation \
        fonts-freefont-ttf \
        fonts-crosextra-carlito \
        fonts-crosextra-caladea \
        fonts-lato \
        fonts-open-sans \
        tesseract-ocr \
        tesseract-ocr-fra \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies
COPY requirements/ requirements/
RUN pip install --no-cache-dir -r requirements/production.txt

# Project
COPY . .
RUN mkdir -p logs staticfiles media

# Non-root user
RUN adduser --disabled-password --gecos '' appuser \
    && chown -R appuser:appuser /app
USER appuser

# Collect static files at build time, using the settings the Pi actually runs
# with (pi). pi.py exige SECRET_KEY et ALLOWED_HOSTS sans défaut ; on passe des
# valeurs factices *inline* (elles ne sont pas persistées dans l'image : le
# runtime lit toujours les vraies valeurs de .env.pi). collectstatic n'utilise
# ni la clé ni les hosts, il ne fait qu'importer les settings.
RUN SECRET_KEY=build-only-dummy ALLOWED_HOSTS=localhost \
    python manage.py collectstatic --noinput --settings=config.settings.pi

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=20s --start-period=20s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health/ || exit 1

# Daphne (ASGI) : sert l'API HTTP *et* les WebSockets (/ws/, messagerie temps
# réel). Les vues Django synchrones tournent dans le threadpool asgiref.
CMD daphne -b 0.0.0.0 -p 8000 config.asgi:application

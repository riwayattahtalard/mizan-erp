# backend/apps/core/emailing.py
"""
Envoi d'emails avec configuration PAR SOCIÉTÉ.

Chaque société choisit sa méthode dans ``Company.email_settings`` (JSON) :
  - method='default' : le serveur SMTP global de la plateforme (settings EMAIL_*)
  - method='smtp'    : son propre serveur SMTP (hôte, port, TLS, identifiants)

Rien n'est envoyé automatiquement : les vues appellent ``send_company_email``
uniquement sur action explicite de l'utilisateur (bouton « Envoyer »).
"""
from django.conf import settings
from django.core.mail import EmailMessage, get_connection

EMAIL_DEFAULTS = {
    'method': 'default',          # default | smtp
    'smtp_host': '',
    'smtp_port': 587,
    'smtp_use_tls': True,
    'smtp_user': '',
    'smtp_password': '',
    'from_email': '',             # vide = email de la société, sinon DEFAULT_FROM_EMAIL
    'from_name': '',              # vide = nom de la société
}


class EmailNotConfigured(Exception):
    """La méthode choisie n'est pas utilisable (champs manquants)."""


def get_email_settings(company):
    """Réglages d'envoi complets (défauts + valeurs stockées) pour la société."""
    stored = getattr(company, 'email_settings', None)
    stored = stored if isinstance(stored, dict) else {}
    merged = dict(EMAIL_DEFAULTS)
    merged.update({k: v for k, v in stored.items() if k in EMAIL_DEFAULTS})
    try:
        merged['smtp_port'] = int(merged['smtp_port'] or 587)
    except (TypeError, ValueError):
        merged['smtp_port'] = 587
    merged['smtp_use_tls'] = bool(merged['smtp_use_tls'])
    merged['method'] = merged['method'] if merged['method'] in ('default', 'smtp') else 'default'
    return merged


def _connection_and_sender(company):
    """Connexion SMTP + adresse d'expéditeur selon la config de la société."""
    cfg = get_email_settings(company)

    if cfg['method'] == 'smtp':
        if not cfg['smtp_host']:
            raise EmailNotConfigured(
                "SMTP personnalisé sélectionné mais aucun serveur renseigné "
                "(Mes sociétés → Paramètres d'envoi email).")
        connection = get_connection(
            backend='django.core.mail.backends.smtp.EmailBackend',
            host=cfg['smtp_host'], port=cfg['smtp_port'],
            username=cfg['smtp_user'], password=cfg['smtp_password'],
            use_tls=cfg['smtp_use_tls'], use_ssl=not cfg['smtp_use_tls'] and cfg['smtp_port'] == 465,
            timeout=20,
        )
        default_from = cfg['smtp_user'] or company.email
    else:
        default_backend = getattr(settings, 'EMAIL_BACKEND', '')
        # Le backend SMTP global exige des identifiants ; les backends de dev
        # (console, locmem) fonctionnent sans.
        if 'smtp' in default_backend and not getattr(settings, 'EMAIL_HOST_USER', ''):
            raise EmailNotConfigured(
                "Le serveur d'envoi par défaut n'est pas configuré. "
                "Renseignez un SMTP personnalisé dans Mes sociétés → Paramètres d'envoi email.")
        connection = get_connection(timeout=20)  # backend/settings globaux
        default_from = getattr(settings, 'EMAIL_HOST_USER', '')

    from_email = cfg['from_email'] or default_from or company.email
    if not from_email:
        raise EmailNotConfigured("Aucune adresse d'expéditeur disponible.")
    from_name = cfg['from_name'] or company.legal_name or company.name
    return connection, f'{from_name} <{from_email}>'


def send_company_email(company, to, subject, body, attachments=None, reply_to=None, html=False):
    """Envoie un email au nom de la société (avec pièces jointes éventuelles).

    ``attachments`` : liste de tuples (filename, content_bytes, mimetype).
    ``html=True`` : le corps est du HTML (utilisé par le CRM pour le pixel
    de suivi d'ouverture).
    Lève EmailNotConfigured (config manquante) ou les erreurs SMTP standard.
    """
    connection, sender = _connection_and_sender(company)
    message = EmailMessage(
        subject=subject,
        body=body,
        from_email=sender,
        to=[to] if isinstance(to, str) else list(to),
        reply_to=[reply_to or company.email] if (reply_to or company.email) else None,
        connection=connection,
    )
    if html:
        message.content_subtype = 'html'
    for filename, content, mimetype in (attachments or []):
        message.attach(filename, content, mimetype)
    message.send(fail_silently=False)

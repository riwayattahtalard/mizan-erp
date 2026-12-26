# backend/apps/core/sms.py
"""
Envoi de SMS via une passerelle HTTP générique, configurée PAR SOCIÉTÉ
(``Company.sms_settings``). Couvre la plupart des passerelles tunisiennes
(Orange SMS API, WinSMS, TunisieSMS…) qui exposent un simple GET/POST :

    {
      "enabled": true,
      "method": "GET",                # GET | POST (formulaire)
      "url": "https://api.exemple.tn/send?key=XXX&to={phone}&msg={message}"
    }

Les gabarits ``{phone}`` et ``{message}`` sont substitués (URL-encodés pour
un GET). Aucun envoi automatique : uniquement sur clic de l'utilisateur.
"""
from urllib.parse import quote

import requests

SMS_DEFAULTS = {'enabled': False, 'method': 'GET', 'url': ''}
TIMEOUT = 15


class SmsNotConfigured(Exception):
    """La passerelle SMS n'est pas configurée pour cette société."""


def get_sms_settings(company):
    stored = getattr(company, 'sms_settings', None)
    stored = stored if isinstance(stored, dict) else {}
    merged = dict(SMS_DEFAULTS)
    merged.update({k: v for k, v in stored.items() if k in SMS_DEFAULTS})
    return merged


def is_enabled(company):
    cfg = get_sms_settings(company)
    return bool(cfg['enabled'] and cfg['url'] and '{phone}' in cfg['url'])


def normalize_tn_phone(raw):
    """Numéro au format international 216XXXXXXXX (8 chiffres locaux). None sinon."""
    digits = ''.join(c for c in (raw or '') if c.isdigit())
    if digits.startswith('216') and len(digits) == 11:
        return digits
    if len(digits) == 8:
        return f'216{digits}'
    return digits or None


def send_sms(company, phone, message):
    """Envoie un SMS via la passerelle de la société. Lève SmsNotConfigured ou
    requests.RequestException. Retourne le texte de réponse de la passerelle."""
    cfg = get_sms_settings(company)
    if not is_enabled(company):
        raise SmsNotConfigured("La passerelle SMS n'est pas configurée.")
    phone = normalize_tn_phone(phone)
    if not phone:
        raise SmsNotConfigured('Numéro de téléphone invalide.')

    if (cfg['method'] or 'GET').upper() == 'POST':
        # POST formulaire : placeholders substitués en clair dans l'URL et le corps.
        url = cfg['url'].replace('{phone}', phone).replace('{message}', message)
        r = requests.post(url, data={'phone': phone, 'message': message}, timeout=TIMEOUT)
    else:
        url = cfg['url'].replace('{phone}', quote(phone)).replace('{message}', quote(message))
        r = requests.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    return (r.text or '')[:500]

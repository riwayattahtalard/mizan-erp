# backend/apps/core/crypto.py
"""
Chiffrement applicatif des colonnes sensibles (AES-256-GCM).

Ce que ça protège : un dump ``pg_dump`` volé, la carte SD du Raspberry Pi, un
accès en lecture à la base, les tuples morts et les WAL. Ce que ça ne protège
pas : un serveur applicatif compromis (le processus détient la clé) ni un
utilisateur légitime qui lit par l'API — c'est le rôle des permissions.

Format stocké : ``v<version>:<base64url(nonce ‖ chiffré ‖ tag)>``

* le **préfixe de version** permet de tourner la clé sans interruption : on
  déchiffre avec l'ancienne, on réécrit avec la nouvelle ;
* le **nonce** (12 octets) est tiré au hasard à chaque écriture ;
* l'**AAD** lie le chiffré à sa colonne (``table.colonne``) : un chiffré
  recopié d'une colonne vers une autre ne se déchiffre pas.

Les clés vivent dans l'environnement, jamais en base, jamais dans git :

    DATA_ENCRYPTION_KEYS='{"1":"<32 octets en base64>"}'
    DATA_ENCRYPTION_ACTIVE_VERSION=1
    BLIND_INDEX_PEPPER='<32 octets en base64>'

⚠ Perdre ces clés, c'est perdre les données : elles se sauvegardent hors du
serveur (gestionnaire de mots de passe + copie hors ligne). Voir
``CHIFFREMENT_DONNEES.md``.
"""
import base64
import binascii
import hashlib
import hmac
import json
import logging
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)

KEY_BYTES = 32          # AES-256
NONCE_BYTES = 12        # taille recommandée pour GCM
PREFIX = 'v'
SEPARATOR = ':'

# Valeurs d'exemple qu'un déploiement ne doit jamais garder.
PLACEHOLDERS = {'change-me', 'changeme', 'your-key-here', 'dev', 'test'}


class EncryptionNotConfigured(ImproperlyConfigured):
    """Aucune clé utilisable : refuser de démarrer plutôt que d'écrire en clair."""


class DecryptionError(Exception):
    """Chiffré illisible : mauvaise clé, colonne inattendue, ou donnée altérée.

    Volontairement bruyant. Renvoyer ``None`` silencieusement ferait passer une
    perte de données pour un champ vide, et un backfill effacerait la donnée.
    """


# --------------------------------------------------------------------------
# Clés
# --------------------------------------------------------------------------

def _decode_key(raw, label):
    """Décode une clé base64 de 32 octets."""
    if isinstance(raw, bytes):
        return raw if len(raw) == KEY_BYTES else _fail_length(label, len(raw))
    text = (raw or '').strip()
    if not text or text.lower() in PLACEHOLDERS:
        raise EncryptionNotConfigured(f"{label} : clé absente ou valeur d'exemple.")
    try:
        key = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise EncryptionNotConfigured(f"{label} : base64 invalide ({exc}).") from exc
    if len(key) != KEY_BYTES:
        return _fail_length(label, len(key))
    return key


def _fail_length(label, size):
    raise EncryptionNotConfigured(
        f"{label} : {size} octets au lieu de {KEY_BYTES}. "
        f"Générez-la avec « python -c \"import os,base64;"
        f"print(base64.b64encode(os.urandom(32)).decode())\" ».")


def _dev_key():
    """Clé de repli dérivée de SECRET_KEY, réservée au développement.

    Permet de lancer les tests et un poste local sans configuration. En
    production, ``apps.core.checks`` refuse ce repli : dériver la clé de
    SECRET_KEY rendrait toute la base illisible le jour où on tourne SECRET_KEY.
    """
    return hashlib.sha256(f'mizan-dev-dek:{settings.SECRET_KEY}'.encode()).digest()


def load_keys():
    """``{version: clé}`` déclaré par l'environnement, ou le repli de dev."""
    raw = getattr(settings, 'DATA_ENCRYPTION_KEYS', '') or ''
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise EncryptionNotConfigured(
                f'DATA_ENCRYPTION_KEYS doit être un objet JSON {{"1": "..."}} ({exc}).') from exc
    elif isinstance(raw, dict):
        parsed = raw
    else:
        parsed = {}

    if not parsed:
        if getattr(settings, 'DEBUG', False) or getattr(settings, 'TESTING', False):
            return {1: _dev_key()}
        raise EncryptionNotConfigured(
            'DATA_ENCRYPTION_KEYS est vide : les colonnes sensibles ne peuvent '
            'pas être chiffrées. Voir CHIFFREMENT_DONNEES.md §4.2.')

    keys = {}
    for version, value in parsed.items():
        try:
            number = int(version)
        except (TypeError, ValueError) as exc:
            raise EncryptionNotConfigured(
                f'DATA_ENCRYPTION_KEYS : version « {version} » non numérique.') from exc
        keys[number] = _decode_key(value, f'DATA_ENCRYPTION_KEYS[{number}]')
    return keys


def active_version(keys=None):
    """Version utilisée pour écrire. Par défaut, la plus haute déclarée."""
    keys = keys if keys is not None else load_keys()
    configured = getattr(settings, 'DATA_ENCRYPTION_ACTIVE_VERSION', None)
    if configured:
        version = int(configured)
        if version not in keys:
            raise EncryptionNotConfigured(
                f'DATA_ENCRYPTION_ACTIVE_VERSION={version} sans clé correspondante '
                f'(versions déclarées : {sorted(keys)}).')
        return version
    return max(keys)


def _pepper():
    """Poivre du blind index. Distinct des clés : il ne chiffre rien."""
    raw = getattr(settings, 'BLIND_INDEX_PEPPER', '') or ''
    if not raw:
        if getattr(settings, 'DEBUG', False) or getattr(settings, 'TESTING', False):
            return hashlib.sha256(f'mizan-dev-pepper:{settings.SECRET_KEY}'.encode()).digest()
        raise EncryptionNotConfigured(
            'BLIND_INDEX_PEPPER est vide : la recherche sur colonne chiffrée '
            'serait attaquable par force brute.')
    return _decode_key(raw, 'BLIND_INDEX_PEPPER')


# --------------------------------------------------------------------------
# Chiffrement / déchiffrement
# --------------------------------------------------------------------------

def is_encrypted(value):
    """Vrai si la valeur porte notre enveloppe.

    Sert pendant la bascule : une colonne contient temporairement du clair et
    du chiffré, et le backfill doit être relançable sans double-chiffrer.
    """
    if not isinstance(value, str) or not value.startswith(PREFIX):
        return False
    head, separator, rest = value.partition(SEPARATOR)
    return bool(separator) and head[1:].isdigit() and bool(rest)


def encrypt(plaintext, aad):
    """Chiffre une chaîne. ``aad`` identifie la colonne (« table.colonne »)."""
    if plaintext is None:
        return None
    if not isinstance(plaintext, str):
        plaintext = str(plaintext)
    keys = load_keys()
    version = active_version(keys)
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(keys[version]).encrypt(nonce, plaintext.encode('utf-8'), aad.encode('utf-8'))
    payload = base64.urlsafe_b64encode(nonce + sealed).decode('ascii')
    return f'{PREFIX}{version}{SEPARATOR}{payload}'


def decrypt(token, aad):
    """Déchiffre une valeur produite par ``encrypt``.

    Une valeur en clair (sans enveloppe) est renvoyée telle quelle : c'est ce
    qui rend la migration progressive possible.
    """
    if token is None:
        return None
    if not is_encrypted(token):
        return token

    head, _, payload = token.partition(SEPARATOR)
    version = int(head[1:])
    keys = load_keys()
    if version not in keys:
        raise DecryptionError(
            f'Aucune clé de version {version} (déclarées : {sorted(keys)}). '
            'Une clé retirée trop tôt rend les données illisibles.')
    try:
        raw = base64.urlsafe_b64decode(payload.encode('ascii'))
        nonce, sealed = raw[:NONCE_BYTES], raw[NONCE_BYTES:]
        return AESGCM(keys[version]).decrypt(nonce, sealed, aad.encode('utf-8')).decode('utf-8')
    except InvalidTag as exc:
        # Ni la valeur ni la clé ne doivent apparaître dans les journaux.
        raise DecryptionError(
            f'Déchiffrement refusé pour « {aad} » (clé v{version}) : '
            'mauvaise clé, colonne inattendue, ou donnée altérée.') from exc
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise DecryptionError(f'Chiffré illisible pour « {aad} » : {exc}.') from exc


def needs_rotation(token):
    """Vrai si la valeur est chiffrée avec une clé plus ancienne que l'active."""
    if not is_encrypted(token):
        return True
    head, _, _ = token.partition(SEPARATOR)
    return int(head[1:]) != active_version()


# --------------------------------------------------------------------------
# Blind index
# --------------------------------------------------------------------------

def blind_index(value):
    """Empreinte déterministe permettant la recherche par égalité exacte.

    Normalisée (espaces retirés, casse repliée) pour que « 12345678 » et
    « 12345678 » se retrouvent. Ne permet aucune recherche partielle : c'est le
    prix du chiffrement, et la raison pour laquelle les champs recherchés en
    ``icontains`` ne sont pas chiffrés.
    """
    if value is None:
        return ''
    text = str(value).strip().casefold()
    if not text:
        return ''
    return hmac.new(_pepper(), text.encode('utf-8'), hashlib.sha256).hexdigest()[:32]


def generate_key():
    """Génère une clé prête à coller dans l'environnement."""
    return base64.b64encode(os.urandom(KEY_BYTES)).decode('ascii')

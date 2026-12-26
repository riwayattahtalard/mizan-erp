"""
DigiGo : signature à distance TunTrust (certificat qualifié sur serveur, SCAL 2).

D'après la documentation d'intégration DigiGo (AD/GRC/01 v01.5 du 17/03/2025,
chapitre 3 « Signer électroniquement avec DIGIGO ») :

1. ``credentials/info``  : certificat du porteur et sa chaîne ;
2. ``oauth2/authorize``  : le navigateur de l'utilisateur est envoyé chez
   DigiGo avec l'empreinte à signer ; il s'authentifie (OTP) puis revient sur
   l'URL de retour enregistrée chez TunTrust avec un jeton JWT signé ;
3. ``oauth2/token``      : l'identifiant ``jti`` de ce jeton s'échange, avec
   le secret de l'intégrateur, contre un ``sad`` (Signature Activation Data)
   lié à cette empreinte et à elle seule ;
4. ``signatures/signHash`` : TunTrust renvoie la signature RSA de l'empreinte.

Le service ``signatures/timestamp`` fournit aussi des jetons RFC 3161.

Points à confirmer avec TunTrust lors de l'intégration (documentation
ambiguë) : forme exacte du corps de ``oauth2/token`` (on envoie l'URL de
retour en texte brut, comme dans l'exemple) et certificat de vérification du
JWT en vigueur (celui de la documentation a expiré en 2021).
"""
import base64
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import quote, urlencode

import requests
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from .signers import BaseSigner, SignerError, order_chain

DEFAULT_BASE_URL = 'https://digigo.tuntrust.tn/tunsign-proxy-webapp'


class DigigoError(SignerError):
    pass


def _b64url_decode(part):
    return base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))


def verify_authorization_token(token, client_id, verification_pem=None, now=None):
    """Contrôle le JWT renvoyé par ``oauth2/authorize`` et renvoie ses claims.

    Signature RS256 vérifiée avec le certificat communiqué par TunTrust ; en
    son absence, seuls les claims sont contrôlés (l'échange du code contre un
    ``sad`` exige de toute façon notre secret : un jeton forgé y échouerait).
    """
    try:
        header_b64, payload_b64, signature_b64 = token.split('.')
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(payload_b64))
    except (ValueError, json.JSONDecodeError) as exc:
        raise DigigoError("Jeton d'autorisation DigiGo illisible.") from exc
    if verification_pem:
        if header.get('alg') != 'RS256':
            raise DigigoError(f"Algorithme de jeton inattendu : {header.get('alg')}")
        cert = x509.load_pem_x509_certificate(verification_pem.encode()
                                              if isinstance(verification_pem, str) else verification_pem)
        try:
            cert.public_key().verify(_b64url_decode(signature_b64), f'{header_b64}.{payload_b64}'.encode(),
                                     padding.PKCS1v15(), hashes.SHA256())
        except InvalidSignature as exc:
            raise DigigoError("Signature du jeton d'autorisation DigiGo invalide.") from exc
    now = now or time.time()
    if claims.get('exp') and claims['exp'] < now:
        raise DigigoError("Autorisation DigiGo expirée : recommencez la signature.")
    if claims.get('azp') and claims['azp'] != client_id:
        raise DigigoError("Jeton DigiGo émis pour un autre intégrateur.")
    if not claims.get('jti') or not claims.get('sub'):
        raise DigigoError("Jeton DigiGo incomplet (jti/sub).")
    return claims


class DigigoClient:
    def __init__(self, client_id, client_secret, base_url=DEFAULT_BASE_URL, timeout=30):
        if not (client_id and client_secret):
            raise DigigoError('Identifiants DigiGo (clientId, secret) non configurés.')
        self.client_id = client_id
        self.client_secret = client_secret
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip('/')
        self.timeout = timeout

    def _url(self, *parts):
        return '/'.join([self.base_url, *[quote(str(p), safe='@.-_') for p in parts]])

    def _check(self, response, action):
        if response.status_code >= 400:
            try:
                detail = response.json()
                detail = detail.get('error_description') or detail.get('message') or detail.get('error') or detail
            except ValueError:
                detail = response.text[:300]
            raise DigigoError(f'DigiGo ({action}) : {detail}')
        return response

    def _request(self, method, url, action, **kwargs):
        try:
            return self._check(requests.request(method, url, timeout=self.timeout, **kwargs), action)
        except requests.RequestException as exc:
            raise DigigoError(f'DigiGo injoignable ({action}) : {exc.__class__.__name__}') from exc

    def certificate_chain(self, credential_id):
        response = self._request('GET', self._url('services', 'v1', 'credentials', 'info', self.client_id,
                                                  credential_id, 'chain'), 'credentials/info',
                                 headers={'Accept': 'application/json'})
        data = response.json()
        entries = data.get('certificates') or data.get('cert', {}).get('certificates') or []
        certs = [x509.load_der_x509_certificate(base64.b64decode(
            e['encodedCertificate'] if isinstance(e, dict) else e)) for e in entries]
        if not certs:
            raise DigigoError(f'Aucun certificat DigiGo pour {credential_id}.')
        return certs

    def authorize_url(self, credential_id, redirect_uri, digests):
        query = urlencode({
            'redirectUri': redirect_uri, 'responseType': 'code', 'scope': 'credential',
            'credentialId': credential_id, 'clientId': self.client_id, 'numSignatures': len(digests),
            'hash': ','.join(base64.b64encode(d).decode() for d in digests),
        })
        return f'{self.base_url}/oauth2/authorize?{query}'

    def token(self, code, redirect_uri):
        response = self._request('POST', self._url('services', 'v1', 'oauth2', 'token', self.client_id,
                                                   'authorization_code', self.client_secret, code),
                                 'oauth2/token', data=redirect_uri.encode(),
                                 headers={'Content-Type': 'text/plain'})
        sad = response.json().get('sad')
        if not sad:
            raise DigigoError('DigiGo : aucun jeton d’activation (sad) renvoyé.')
        return sad

    def sign_hash(self, credential_id, sad, digests, hash_algo='SHA256', sign_algo='RSA'):
        response = self._request(
            'POST', self._url('services', 'v1', 'signatures', 'signHash', self.client_id, credential_id, sad,
                              hash_algo, sign_algo), 'signatures/signHash',
            json=[base64.b64encode(d).decode() for d in digests])
        data = response.json()
        items = data if isinstance(data, list) else [data]
        values = []
        for item in items:
            value = item.get('value') if isinstance(item, dict) else item
            values += value if isinstance(value, list) else [value]
        if len(values) != len(digests):
            raise DigigoError('DigiGo : nombre de signatures inattendu.')
        return [base64.b64decode(v) for v in values]

    def timestamp_digest(self, digest, nonce=None):
        from .tsa import parse_token_der
        body = base64.b64encode(digest).decode()
        params = {'nonce': format(nonce, 'x')} if nonce is not None else None
        response = self._request('POST', self._url('services', 'v1', 'signatures', 'timestamp', self.client_id,
                                                   'SHA256'), 'signatures/timestamp', data=body.encode(),
                                 params=params, headers={'Content-Type': 'application/json'})
        token = response.json().get('timestamp')
        if not token:
            raise DigigoError("DigiGo : aucun jeton d'horodatage renvoyé.")
        return parse_token_der(base64.b64decode(token), digest, nonce)


class DigigoTSA:
    """Horodatage via DigiGo : même interface que ``tsa.TSAClient``."""

    def __init__(self, client):
        self.client = client

    def timestamp(self, data):
        import hashlib
        return self.timestamp_digest(hashlib.sha256(data).digest())

    def timestamp_digest(self, digest, nonce=None):
        return self.client.timestamp_digest(digest, nonce if nonce is not None else secrets.randbits(63))


@dataclass
class DigigoCertificate(BaseSigner):
    """Certificat d'un porteur DigiGo : la clé reste chez TunTrust.

    Sert à préparer la signature (SigningCertificateV2, KeyInfo, contrôles de
    validité et de révocation) ; ``sign`` n'existe pas en synchrone.
    """

    certificate: x509.Certificate = None
    chain: list = None

    @classmethod
    def from_chain(cls, certs):
        return cls(certificate=certs[0], chain=order_chain(certs[0], certs[1:]))

    def sign(self, data):
        raise DigigoError('Signature DigiGo : autorisation de l’utilisateur requise (flux à distance).')

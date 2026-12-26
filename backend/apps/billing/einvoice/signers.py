"""
Fournisseurs de signature : d'où vient la clé qui signe la facture.

Le module XAdES n'a besoin que de trois choses : le certificat du signataire,
sa chaîne, et une opération « signe ces octets ». Tout le reste — fichier,
jeton matériel, service distant — se cache derrière ``BaseSigner`` :

* ``Pkcs12Signer`` : fichier .p12 TunTrust déposé par la société, stocké
  chiffré en base (``EInvoiceConfig.pkcs12_data``). Signature sur le serveur,
  sans intervention humaine : c'est le « cachet serveur » du dépôt en lot.
* ``Pkcs11Signer`` : clé dans un HSM ou un jeton PKCS#11 branché sur le serveur.
  La clé privée ne quitte jamais le matériel.
* DIGIGO (signature à distance SCAL 2) : se branche ici sous la forme d'un
  ``BaseSigner`` dont ``sign`` appelle l'API TunTrust. Son contrat n'est remis
  qu'aux Entités d'Intégration homologuées — voir TUNTRUST_TTN.md, Lot B.

La clé privée n'est jamais journalisée, jamais écrite sur disque, jamais
renvoyée par l'API : seules les métadonnées du certificat sortent d'ici.
"""
import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12

SIGNATURE_METHODS = {
    'rsa': 'http://www.w3.org/2001/04/xmldsig-more#rsa-sha256',
    'ec': 'http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256',
}


class SignerError(Exception):
    """Signataire inutilisable (certificat absent, expiré, mot de passe faux…)."""


@dataclass
class CertificateInfo:
    subject: str
    issuer: str
    serial: str
    not_before: datetime
    not_after: datetime
    fingerprint_sha256: str

    def as_dict(self):
        return {
            'subject': self.subject, 'issuer': self.issuer, 'serial': self.serial,
            'not_before': self.not_before.isoformat(), 'not_after': self.not_after.isoformat(),
            'fingerprint_sha256': self.fingerprint_sha256,
        }


def certificate_info(cert):
    return CertificateInfo(
        subject=cert.subject.rfc4514_string(),
        issuer=cert.issuer.rfc4514_string(),
        serial=format(cert.serial_number, 'X'),
        not_before=cert.not_valid_before_utc,
        not_after=cert.not_valid_after_utc,
        fingerprint_sha256=hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest(),
    )


def order_chain(leaf, others):
    """Chaîne ordonnée du signataire vers la racine (celles qu'on possède)."""
    chain, current, pool = [], leaf, list(others)
    while True:
        parent = next((c for c in pool if c.subject == current.issuer and c is not current), None)
        if parent is None or parent.subject == current.subject:
            break
        chain.append(parent)
        pool.remove(parent)
        current = parent
    return chain


class BaseSigner:
    certificate: x509.Certificate
    chain: list

    @property
    def key_type(self):
        key = self.certificate.public_key()
        if isinstance(key, rsa.RSAPublicKey):
            return 'rsa'
        if isinstance(key, ec.EllipticCurvePublicKey):
            return 'ec'
        raise SignerError('Type de clé non pris en charge (RSA ou ECDSA attendu).')

    @property
    def signature_method(self):
        return SIGNATURE_METHODS[self.key_type]

    def sign(self, data):
        raise NotImplementedError

    def check_validity(self, at=None):
        at = at or datetime.now(timezone.utc)
        cert = self.certificate
        if at < cert.not_valid_before_utc:
            raise SignerError(f"Certificat pas encore valide (à partir du {cert.not_valid_before_utc:%d/%m/%Y}).")
        if at > cert.not_valid_after_utc:
            raise SignerError(f"Certificat expiré le {cert.not_valid_after_utc:%d/%m/%Y} : "
                              "renouvelez-le auprès de TunTrust.")
        usage = _key_usage(cert)
        if usage is not None and not (usage.digital_signature or usage.content_commitment):
            raise SignerError("Ce certificat n'est pas un certificat de signature.")

    @property
    def info(self):
        return certificate_info(self.certificate)


def _key_usage(cert):
    try:
        return cert.extensions.get_extension_for_class(x509.KeyUsage).value
    except x509.ExtensionNotFound:
        return None


class Pkcs12Signer(BaseSigner):
    def __init__(self, private_key, certificate, chain):
        if not isinstance(private_key, (rsa.RSAPrivateKey, ec.EllipticCurvePrivateKey)):
            raise SignerError('Clé privée RSA ou ECDSA attendue dans le fichier PKCS#12.')
        self._key = private_key
        self.certificate = certificate
        self.chain = order_chain(certificate, chain)

    @classmethod
    def from_bytes(cls, data, password):
        pwd = password.encode('utf-8') if isinstance(password, str) else password
        try:
            key, cert, extra = pkcs12.load_key_and_certificates(data, pwd or None)
        except ValueError as exc:
            raise SignerError('Fichier PKCS#12 illisible ou mot de passe incorrect.') from exc
        if key is None or cert is None:
            raise SignerError('Le fichier PKCS#12 doit contenir la clé privée et le certificat.')
        return cls(key, cert, extra or [])

    def sign(self, data):
        if isinstance(self._key, rsa.RSAPrivateKey):
            return self._key.sign(data, padding.PKCS1v15(), hashes.SHA256())
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        # XML-DSig attend r||s de taille fixe, pas la structure DER d'ECDSA.
        r, s = decode_dss_signature(self._key.sign(data, ec.ECDSA(hashes.SHA256())))
        size = (self._key.curve.key_size + 7) // 8
        return r.to_bytes(size, 'big') + s.to_bytes(size, 'big')


class Pkcs11Signer(BaseSigner):
    """Clé dans un HSM / jeton PKCS#11 (paquet ``python-pkcs11`` requis)."""

    def __init__(self, library, token_label, pin, key_label=None):
        try:
            import pkcs11
            from pkcs11 import Attribute, Mechanism, ObjectClass
        except ImportError as exc:
            raise SignerError("Module PKCS#11 absent : installez « python-pkcs11 » sur le serveur.") from exc
        self._mechanism = Mechanism.SHA256_RSA_PKCS
        self._object_class = ObjectClass
        try:
            self._token = pkcs11.lib(library).get_token(token_label=token_label)
        except Exception as exc:
            raise SignerError(f"Jeton PKCS#11 « {token_label} » introuvable.") from exc
        self._pin = pin
        self._key_label = key_label
        with self._token.open(user_pin=pin) as session:
            certs = [x509.load_der_x509_certificate(obj[Attribute.VALUE])
                     for obj in session.get_objects({Attribute.CLASS: ObjectClass.CERTIFICATE})]
        if not certs:
            raise SignerError('Aucun certificat sur le jeton PKCS#11.')
        issuers = {c.issuer for c in certs}
        leaf = next((c for c in certs if c.subject not in issuers), certs[0])
        self.certificate = leaf
        self.chain = order_chain(leaf, [c for c in certs if c is not leaf])

    def sign(self, data):
        if self.key_type != 'rsa':
            raise SignerError('Seules les clés RSA sont prises en charge sur PKCS#11.')
        with self._token.open(user_pin=self._pin) as session:
            query = {'object_class': self._object_class.PRIVATE_KEY}
            if self._key_label:
                query['label'] = self._key_label
            key = session.get_key(**query)
            return key.sign(data, mechanism=self._mechanism)


def signer_for(config):
    """Signataire configuré pour une société (``EInvoiceConfig``)."""
    import base64

    if config.signer_type == 'pkcs12':
        if not config.pkcs12_data:
            raise SignerError("Aucun certificat de signature n'est installé pour cette société.")
        return Pkcs12Signer.from_bytes(base64.b64decode(config.pkcs12_data), config.pkcs12_password)
    if config.signer_type == 'pkcs11':
        params = config.pkcs11_params or {}
        if not params.get('library') or not params.get('token_label'):
            raise SignerError('Paramètres PKCS#11 incomplets (bibliothèque et libellé du jeton).')
        return Pkcs11Signer(params['library'], params['token_label'], config.pkcs11_pin,
                            params.get('key_label'))
    if config.signer_type == 'digigo':
        raise SignerError('DigiGo : la signature passe par l’autorisation du signataire (flux à distance).')
    raise SignerError(f'Type de signataire inconnu : {config.signer_type}')

"""
Horodatage qualifié RFC 3161 (Tunstamp chez TunTrust, ou toute autre TSA).

Un jeton d'horodatage prouve qu'une empreinte existait à un instant donné,
attesté par un tiers. Posé sur la valeur de signature (XAdES-T), il permet de
vérifier la signature *à cette date* même après l'expiration du certificat ;
posé sur l'ensemble de la signature (XAdES-LTA), il prolonge cette preuve
au-delà de la vie des certificats de la TSA elle-même.
"""
import hashlib
import secrets
from dataclasses import dataclass

import requests
from asn1crypto import algos, cms, tsp
from asn1crypto import x509 as ax509
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding

HASHES = {'sha256': hashes.SHA256, 'sha384': hashes.SHA384, 'sha512': hashes.SHA512}


class TimestampError(Exception):
    pass


@dataclass
class TimestampToken:
    der: bytes
    gen_time: object
    hash_algorithm: str
    imprint: bytes
    tsa_certificates: list


class TSAClient:
    def __init__(self, url, username='', password='', timeout=20):
        self.url = url
        self.auth = (username, password) if username else None
        self.timeout = timeout

    def timestamp(self, data):
        """Horodate ``data`` (octets) et renvoie le jeton DER vérifié."""
        return self.timestamp_digest(hashlib.sha256(data).digest())

    def timestamp_digest(self, digest, nonce=None):
        """Horodate une empreinte SHA-256 déjà calculée."""
        nonce = nonce if nonce is not None else secrets.randbits(63)
        request = tsp.TimeStampReq({
            'version': 'v1',
            'message_imprint': {
                'hash_algorithm': algos.DigestAlgorithm({'algorithm': 'sha256'}),
                'hashed_message': digest,
            },
            'nonce': nonce,
            'cert_req': True,
        })
        try:
            response = requests.post(
                self.url, data=request.dump(), auth=self.auth, timeout=self.timeout,
                headers={'Content-Type': 'application/timestamp-query'})
        except requests.RequestException as exc:
            raise TimestampError(f"Autorité d'horodatage injoignable : {exc}") from exc
        if response.status_code != 200:
            raise TimestampError(f"Autorité d'horodatage : HTTP {response.status_code}")
        return parse_response(response.content, digest, nonce)


def parse_response(body, expected_digest, nonce=None):
    try:
        resp = tsp.TimeStampResp.load(body)
        status = resp['status']['status'].native
    except Exception as exc:
        raise TimestampError('Réponse d’horodatage illisible.') from exc
    if status not in ('granted', 'granted_with_mods'):
        text = resp['status']['status_string'].native if resp['status']['status_string'] else ''
        raise TimestampError(f"Horodatage refusé ({status}) {text or ''}".strip())
    return parse_token_der(resp['time_stamp_token'].dump(), expected_digest, nonce)


def parse_token_der(token_der, expected_digest, nonce=None):
    """Vérifie un jeton RFC 3161 reçu : signature, empreinte, nonce."""
    token = read_token(token_der)
    if token.imprint != expected_digest:
        raise TimestampError("Le jeton d'horodatage ne porte pas sur l'empreinte demandée.")
    info = _tst_info(cms.ContentInfo.load(token_der))
    if nonce is not None and info['nonce'].native != nonce:
        raise TimestampError("Nonce d'horodatage inattendu (réponse rejouée ?).")
    return token_der


def _tst_info(content_info):
    return content_info['content']['encap_content_info']['content'].parsed


def read_token(token_der):
    """Décode et vérifie cryptographiquement un jeton RFC 3161."""
    content_info = cms.ContentInfo.load(token_der)
    signed_data = content_info['content']
    encap = signed_data['encap_content_info']
    tst_der = encap['content'].contents
    info = _tst_info(content_info)
    certs = [x509.load_der_x509_certificate(c.chosen.dump())
             for c in (signed_data['certificates'] or []) if c.name == 'certificate']

    signer_info = signed_data['signer_infos'][0]
    digest_name = signer_info['digest_algorithm']['algorithm'].native
    if digest_name not in HASHES:
        raise TimestampError(f"Algorithme d'empreinte non pris en charge : {digest_name}")
    signed_attrs = signer_info['signed_attrs']
    message_digest = next(a['values'][0].native for a in signed_attrs if a['type'].native == 'message_digest')
    h = hashes.Hash(HASHES[digest_name]())
    h.update(tst_der)
    if h.finalize() != message_digest:
        raise TimestampError("Jeton d'horodatage altéré (empreinte du contenu).")

    tsa_cert = _find_signer_cert(signer_info['sid'], certs)
    if tsa_cert is None:
        raise TimestampError("Certificat de l'autorité d'horodatage absent du jeton.")
    # Les attributs signés sont signés avec l'étiquette SET, pas l'étiquette [0].
    to_verify = b'\x31' + signed_attrs.dump()[1:]
    signature = signer_info['signature'].native
    try:
        key = tsa_cert.public_key()
        if isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, to_verify, ec.ECDSA(HASHES[digest_name]()))
        else:
            key.verify(signature, to_verify, padding.PKCS1v15(), HASHES[digest_name]())
    except InvalidSignature as exc:
        raise TimestampError("Signature du jeton d'horodatage invalide.") from exc

    imprint = info['message_imprint']
    return TimestampToken(
        der=token_der,
        gen_time=info['gen_time'].native,
        hash_algorithm=imprint['hash_algorithm']['algorithm'].native,
        imprint=imprint['hashed_message'].native,
        tsa_certificates=certs,
    )


def _find_signer_cert(sid, certs):
    if sid.name == 'issuer_and_serial_number':
        serial = sid.chosen['serial_number'].native
        issuer = sid.chosen['issuer']
        for cert in certs:
            if cert.serial_number == serial and \
                    ax509.Name.load(cert.issuer.public_bytes()).dump() == issuer.dump():
                return cert
    else:
        ski = sid.chosen.native
        for cert in certs:
            try:
                value = cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest
            except x509.ExtensionNotFound:
                continue
            if value == ski:
                return cert
    return None


def check_imprint(token, data):
    h = hashes.Hash(HASHES.get(token.hash_algorithm, hashes.SHA256)())
    h.update(data)
    return h.finalize() == token.imprint

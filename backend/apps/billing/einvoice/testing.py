"""
Outils de test de la chaîne e-facture : PKI de test, TSA et répondeur OCSP.

Tout est réel sur le plan cryptographique — vraies clés, vrais certificats,
vrais jetons RFC 3161 et vraies réponses OCSP — seul le réseau est simulé.
Une signature produite avec ces outils se vérifie donc avec xmlsec1 comme une
signature TunTrust, à la racine de confiance près.
"""
import hashlib
from datetime import datetime, timedelta, timezone

from asn1crypto import algos, cms, tsp
from asn1crypto import x509 as ax509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509 import ocsp
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from . import revocation as rev
from .tsa import parse_response


def _name(cn, org='PKI de test Mizan'):
    return x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'TN'),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, org),
                      x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_certificate(subject, key, issuer=None, issuer_key=None, *, ca=False, days=365,
                     not_before=None, eku=None, org='PKI de test Mizan'):
    now = not_before or (datetime.now(timezone.utc) - timedelta(days=1))
    builder = (x509.CertificateBuilder()
               .subject_name(_name(subject, org))
               .issuer_name(issuer.subject if issuer else _name(subject))
               .public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now)
               .not_valid_after(now + timedelta(days=days))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
               .add_extension(x509.KeyUsage(
                   digital_signature=True, content_commitment=not ca, key_encipherment=False,
                   data_encipherment=False, key_agreement=False, key_cert_sign=ca, crl_sign=ca,
                   encipher_only=False, decipher_only=False), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False))
    if eku:
        builder = builder.add_extension(x509.ExtendedKeyUsage(eku), critical=True)
    return builder.sign(issuer_key or key, hashes.SHA256())


class TestPKI:
    """Racine + certificat de signature d'une société + certificat de TSA."""

    def __init__(self, signer_days=365, signer_not_before=None, signer_cn='Societe Test SARL',
                 signer_org='PKI de test Mizan'):
        self.root_key = _key()
        self.root = make_certificate('Racine de test', self.root_key, ca=True, days=3650)
        self.signer_key = _key()
        self.signer = make_certificate(signer_cn, self.signer_key, self.root, self.root_key,
                                       days=signer_days, not_before=signer_not_before, org=signer_org)
        self.tsa_key = _key()
        self.tsa_cert = make_certificate('TSA de test', self.tsa_key, self.root, self.root_key,
                                         days=3650, eku=[ExtendedKeyUsageOID.TIME_STAMPING])

    def pkcs12(self, password='secret'):
        return pkcs12.serialize_key_and_certificates(
            b'signature', self.signer_key, self.signer, [self.root],
            serialization.BestAvailableEncryption(password.encode()))

    def signer_obj(self):
        from .signers import Pkcs12Signer
        return Pkcs12Signer(self.signer_key, self.signer, [self.root])


class FakeTSA:
    """Autorité d'horodatage locale : même interface que ``tsa.TSAClient``."""

    def __init__(self, pki, clock=None):
        self.pki = pki
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.serial = 0
        self.calls = 0

    def timestamp(self, data):
        return self.timestamp_digest(hashlib.sha256(data).digest())

    def timestamp_digest(self, digest, nonce=None):
        self.calls += 1
        return parse_response(self.response(digest, nonce), digest, nonce)

    def response(self, digest, nonce=None):
        self.serial += 1
        cert = ax509.Certificate.load(self.pki.tsa_cert.public_bytes(serialization.Encoding.DER))
        info = {
            'version': 'v1', 'policy': '1.3.6.1.4.1.99999.1', 'serial_number': self.serial,
            'gen_time': self.clock().replace(microsecond=0),
            'message_imprint': {'hash_algorithm': algos.DigestAlgorithm({'algorithm': 'sha256'}),
                                'hashed_message': digest},
        }
        if nonce is not None:
            info['nonce'] = nonce
        tst_der = tsp.TSTInfo(info).dump()
        signed_attrs = cms.CMSAttributes([
            cms.CMSAttribute({'type': 'content_type', 'values': ['tst_info']}),
            cms.CMSAttribute({'type': 'message_digest', 'values': [hashlib.sha256(tst_der).digest()]}),
        ])
        signature = self.pki.tsa_key.sign(signed_attrs.dump(), padding.PKCS1v15(), hashes.SHA256())
        signed_data = cms.SignedData({
            'version': 'v3',
            'digest_algorithms': [algos.DigestAlgorithm({'algorithm': 'sha256'})],
            'encap_content_info': {'content_type': 'tst_info',
                                   'content': cms.ParsableOctetString(tst_der)},
            'certificates': [cert],
            'signer_infos': [cms.SignerInfo({
                'version': 'v1',
                'sid': cms.SignerIdentifier({'issuer_and_serial_number': cms.IssuerAndSerialNumber({
                    'issuer': cert.issuer, 'serial_number': cert.serial_number})}),
                'digest_algorithm': algos.DigestAlgorithm({'algorithm': 'sha256'}),
                'signed_attrs': signed_attrs,
                'signature_algorithm': algos.SignedDigestAlgorithm({'algorithm': 'rsassa_pkcs1v15'}),
                'signature': signature,
            })],
        })
        return tsp.TimeStampResp({
            'status': {'status': 'granted'},
            'time_stamp_token': cms.ContentInfo({'content_type': 'signed_data', 'content': signed_data}),
        }).dump()


class FakeRevocation:
    """Répondeur OCSP local : signe de vraies réponses avec la clé de la racine."""

    def __init__(self, pki, revoked=()):
        self.pki = pki
        self.revoked = {c.serial_number for c in revoked}

    def check(self, cert, issuer):
        evidence = rev.RevocationEvidence()
        if issuer is None:
            return evidence
        now = datetime.now(timezone.utc)
        is_revoked = cert.serial_number in self.revoked
        builder = ocsp.OCSPResponseBuilder().add_response(
            cert=cert, issuer=issuer, algorithm=hashes.SHA1(),
            cert_status=ocsp.OCSPCertStatus.REVOKED if is_revoked else ocsp.OCSPCertStatus.GOOD,
            this_update=now, next_update=now + timedelta(days=1),
            revocation_time=now - timedelta(hours=1) if is_revoked else None,
            revocation_reason=x509.ReasonFlags.key_compromise if is_revoked else None,
        ).responder_id(ocsp.OCSPResponderEncoding.HASH, self.pki.root)
        response = builder.sign(self.pki.root_key, hashes.SHA256())
        evidence.ocsp_responses.append(response.public_bytes(serialization.Encoding.DER))
        evidence.status = rev.REVOKED if is_revoked else rev.GOOD
        return evidence

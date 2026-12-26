"""
État de révocation des certificats (OCSP, repli CRL).

Sert deux fois : avant de signer (on refuse de signer avec un certificat
révoqué) et pour XAdES-LT, où la réponse OCSP est incorporée à la signature
pour qu'elle reste vérifiable quand le répondeur n'existera plus.
"""
from dataclasses import dataclass, field

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509 import ocsp
from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

GOOD, REVOKED, UNKNOWN = 'good', 'revoked', 'unknown'


@dataclass
class RevocationEvidence:
    status: str = UNKNOWN
    ocsp_responses: list = field(default_factory=list)   # DER
    crls: list = field(default_factory=list)             # DER
    detail: str = ''


def _urls(cert, oid_access):
    try:
        aia = cert.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_INFORMATION_ACCESS).value
    except x509.ExtensionNotFound:
        return []
    return [d.access_location.value for d in aia if d.access_method == oid_access]


def _crl_urls(cert):
    try:
        cdp = cert.extensions.get_extension_for_oid(ExtensionOID.CRL_DISTRIBUTION_POINTS).value
    except x509.ExtensionNotFound:
        return []
    return [n.value for point in cdp for n in (point.full_name or []) if isinstance(n, x509.UniformResourceIdentifier)]


class RevocationChecker:
    """Interroge les répondeurs publiés dans le certificat lui-même."""

    def __init__(self, timeout=10):
        self.timeout = timeout

    def fetch_ocsp(self, url, request_der):
        response = requests.post(url, data=request_der, timeout=self.timeout,
                                 headers={'Content-Type': 'application/ocsp-request'})
        response.raise_for_status()
        return response.content

    def fetch_crl(self, url):
        response = requests.get(url, timeout=self.timeout)
        response.raise_for_status()
        return response.content

    def check(self, cert, issuer):
        evidence = RevocationEvidence()
        if issuer is None:
            evidence.detail = 'Émetteur du certificat inconnu.'
            return evidence

        # CertID en SHA-1 : c'est l'identifiant de requête que tous les répondeurs
        # OCSP acceptent (RFC 5019 §2.1.1) ; il ne protège rien cryptographiquement.
        request = ocsp.OCSPRequestBuilder().add_certificate(cert, issuer, hashes.SHA1()).build()  # nosec B303
        for url in _urls(cert, AuthorityInformationAccessOID.OCSP):
            try:
                der = self.fetch_ocsp(url, request.public_bytes(serialization.Encoding.DER))
                resp = ocsp.load_der_ocsp_response(der)
            except Exception as exc:
                evidence.detail = f'OCSP {url} : {exc}'
                continue
            if resp.response_status != ocsp.OCSPResponseStatus.SUCCESSFUL:
                evidence.detail = f'OCSP {url} : {resp.response_status.name}'
                continue
            evidence.ocsp_responses.append(der)
            evidence.status = {ocsp.OCSPCertStatus.GOOD: GOOD,
                               ocsp.OCSPCertStatus.REVOKED: REVOKED}.get(resp.certificate_status, UNKNOWN)
            return evidence

        for url in _crl_urls(cert):
            try:
                der = self.fetch_crl(url)
                crl = x509.load_der_x509_crl(der)
            except Exception as exc:
                evidence.detail = f'CRL {url} : {exc}'
                continue
            if not crl.is_signature_valid(issuer.public_key()):
                evidence.detail = f'CRL {url} : signature invalide'
                continue
            evidence.crls.append(der)
            revoked = crl.get_revoked_certificate_by_serial_number(cert.serial_number)
            evidence.status = REVOKED if revoked is not None else GOOD
            return evidence
        return evidence


def status_from_embedded(cert, ocsp_ders, crl_ders):
    """État de révocation d'après les preuves incorporées à une signature LT."""
    for der in ocsp_ders:
        try:
            resp = ocsp.load_der_ocsp_response(der)
        except ValueError:
            continue
        if resp.response_status == ocsp.OCSPResponseStatus.SUCCESSFUL and resp.serial_number == cert.serial_number:
            if resp.certificate_status == ocsp.OCSPCertStatus.REVOKED:
                return REVOKED
            if resp.certificate_status == ocsp.OCSPCertStatus.GOOD:
                return GOOD
    for der in crl_ders:
        try:
            crl = x509.load_der_x509_crl(der)
        except ValueError:
            continue
        if crl.issuer == cert.issuer:
            return REVOKED if crl.get_revoked_certificate_by_serial_number(cert.serial_number) else GOOD
    return UNKNOWN

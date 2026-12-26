"""
Formats de signature ETSI autres que XAdES : CAdES, ASiC-S et PAdES.

L'homologation ANCE d'une application de création de signature porte sur les
quatre familles (XAdES, CAdES, PAdES, ASiC). La facture TTN n'utilise que
XAdES ; ces formats servent à signer le PDF de la facture (PAdES) et tout
autre document (contrat, bon de commande…) en CAdES détaché ou en conteneur
ASiC-S.

La mécanique CMS et PDF repose sur pyHanko ; la clé, elle, reste celle de nos
fournisseurs (``signers.BaseSigner`` : .p12 chiffré ou HSM PKCS#11) et
l'horodatage passe par nos autorités (Tunstamp RFC 3161 ou DigiGo).

Niveaux pris en charge :

* PAdES : B, T, LT, LTA (DSS + horodatage de document) ;
* CAdES / ASiC-S : B et T (jeton d'horodatage en attribut non signé).
"""
import asyncio
import io
import zipfile
from dataclasses import dataclass, field

from asn1crypto import algos, cms, tsp
from asn1crypto import x509 as ax509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

ASIC_S_MIMETYPE = 'application/vnd.etsi.asic-s+zip'
PADES_LEVELS = ('B', 'T', 'LT', 'LTA')
CADES_LEVELS = ('B', 'T')


class FormatError(Exception):
    pass


def _asn1(cert):
    return ax509.Certificate.load(cert.public_bytes(serialization.Encoding.DER))


def _pyhanko_signer(base):
    """Adaptateur pyHanko autour d'un ``BaseSigner`` (la clé ne change pas de main)."""
    from pyhanko.sign.signers.pdf_cms import Signer
    from pyhanko_certvalidator.registry import SimpleCertificateStore

    is_rsa = base.key_type == 'rsa'
    mechanism = algos.SignedDigestAlgorithm({'algorithm': 'sha256_rsa' if is_rsa else 'sha256_ecdsa'})
    key_bytes = (base.certificate.public_key().key_size + 7) // 8

    class _Adapter(Signer):
        async def async_sign_raw(self, data, digest_algorithm, dry_run=False):
            if digest_algorithm != 'sha256':
                raise FormatError('Seul SHA-256 est pris en charge.')
            if dry_run:
                return bytes(key_bytes if is_rsa else 2 * key_bytes + 8)
            value = base.sign(data)
            if is_rsa:
                return value
            half = len(value) // 2  # r||s (XML-DSig) -> DER (CMS)
            return encode_dss_signature(int.from_bytes(value[:half], 'big'), int.from_bytes(value[half:], 'big'))

    certs = [_asn1(base.certificate), *[_asn1(c) for c in base.chain]]
    return _Adapter(signing_cert=certs[0], cert_registry=SimpleCertificateStore.from_certs(certs),
                    signature_mechanism=mechanism)


def _pyhanko_timestamper(client):
    """Adaptateur pyHanko autour de nos TSA (``timestamp_digest(digest, nonce)``)."""
    from pyhanko.sign.timestamps import TimeStamper

    class _Adapter(TimeStamper):
        async def async_request_tsa_response(self, req):
            imprint = req['message_imprint']
            if imprint['hash_algorithm']['algorithm'].native != 'sha256':
                raise FormatError("Horodatage : seul SHA-256 est pris en charge.")
            nonce = req['nonce'].native if req['nonce'] else None
            token = client.timestamp_digest(imprint['hashed_message'].native, nonce)
            return tsp.TimeStampResp({'status': {'status': 'granted'},
                                      'time_stamp_token': cms.ContentInfo.load(token)})

    return _Adapter()


def validation_context(trusted_roots=None, revocation=None, signer=None, extra_certs=(), fetch=True):
    """Contexte de validation pyHanko.

    En production, pyHanko va chercher OCSP/CRL lui-même (``fetch``). En test
    (ou hors ligne), on lui fournit des réponses OCSP déjà obtenues par notre
    ``revocation`` pour la chaîne du signataire et de la TSA.
    """
    from pyhanko_certvalidator import ValidationContext
    from .xades import load_trusted_roots

    roots = [_asn1(c) for c in (load_trusted_roots() if trusted_roots is None else trusted_roots)]
    ocsps = []
    others = [_asn1(c) for c in extra_certs]
    if revocation is not None and signer is not None:
        pool = [signer.certificate, *signer.chain, *extra_certs]
        for cert in pool:
            issuer = next((i for i in pool + list(trusted_roots or []) if i.subject == cert.issuer
                           and i is not cert), None)
            if cert.subject != cert.issuer and issuer is not None:
                ocsps += revocation.check(cert, issuer).ocsp_responses
    from asn1crypto import ocsp as aocsp
    return ValidationContext(trust_roots=roots, other_certs=others, allow_fetching=fetch and not ocsps,
                             ocsps=[aocsp.OCSPResponse.load(d) for d in ocsps], revocation_mode='soft-fail')


# ---------------------------------------------------------------------------
# CAdES détaché et ASiC-S
# ---------------------------------------------------------------------------

def sign_cades(data, signer, level='B', tsa=None):
    """Signature CAdES détachée (``.p7s``) de ``data``."""
    if level not in CADES_LEVELS:
        raise FormatError(f'CAdES : niveau {level} non pris en charge (B ou T).')
    if level == 'T' and tsa is None:
        raise FormatError("CAdES-T : autorité d'horodatage requise.")
    adapter = _pyhanko_signer(signer)
    content_info = asyncio.run(adapter.async_sign_general_data(
        data, 'sha256', detached=True, use_cades=True,
        timestamper=_pyhanko_timestamper(tsa) if level == 'T' else None))
    return content_info.dump()


def build_asic_s(filename, data, signature_p7s):
    """Conteneur ASiC-S (ETSI EN 319 162-1) : un document + sa signature CAdES."""
    if '/' in filename or filename.startswith('META-INF'):
        raise FormatError('Nom de fichier invalide pour un conteneur ASiC.')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        # « mimetype » en premier et non compressé : c'est ce qui identifie le conteneur.
        archive.writestr(zipfile.ZipInfo('mimetype'), ASIC_S_MIMETYPE, compress_type=zipfile.ZIP_STORED)
        archive.writestr(filename, data, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr('META-INF/signature.p7s', signature_p7s, compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def sign_asic_s(filename, data, signer, level='B', tsa=None):
    return build_asic_s(filename, data, sign_cades(data, signer, level, tsa))


def read_asic_s(container):
    try:
        archive = zipfile.ZipFile(io.BytesIO(container))
    except zipfile.BadZipFile as exc:
        raise FormatError('Conteneur ASiC illisible.') from exc
    names = archive.namelist()
    if not names or names[0] != 'mimetype' or archive.read('mimetype').decode().strip() != ASIC_S_MIMETYPE:
        raise FormatError('Conteneur ASiC-S invalide (mimetype).')
    documents = [n for n in names if n != 'mimetype' and not n.startswith('META-INF/')]
    if len(documents) != 1 or 'META-INF/signature.p7s' not in names:
        raise FormatError('Un conteneur ASiC-S contient exactement un document et META-INF/signature.p7s.')
    return documents[0], archive.read(documents[0]), archive.read('META-INF/signature.p7s')


# ---------------------------------------------------------------------------
# PAdES
# ---------------------------------------------------------------------------

def sign_pades(pdf, signer, level='B', tsa=None, context=None, reason='', location='Tunisie', name=''):
    """Signature PAdES du PDF (révision incrémentale : le PDF d'origine reste intact)."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers as ph_signers

    if level not in PADES_LEVELS:
        raise FormatError(f'PAdES : niveau inconnu {level}.')
    if level != 'B' and tsa is None:
        raise FormatError(f"PAdES-{level} : autorité d'horodatage requise.")
    meta = ph_signers.PdfSignatureMetadata(
        field_name='SignatureMizan', md_algorithm='sha256', subfilter=fields.SigSeedSubFilter.PADES,
        reason=reason or None, location=location or None, name=name or None,
        embed_validation_info=level in ('LT', 'LTA'), use_pades_lta=level == 'LTA',
        validation_context=context if level in ('LT', 'LTA') else None)
    output = io.BytesIO()
    writer = IncrementalPdfFileWriter(io.BytesIO(pdf), strict=False)
    ph_signers.sign_pdf(writer, meta, signer=_pyhanko_signer(signer),
                        timestamper=_pyhanko_timestamper(tsa) if level != 'B' else None, output=output)
    return output.getvalue()


# ---------------------------------------------------------------------------
# Vérification
# ---------------------------------------------------------------------------

@dataclass
class FormatVerification:
    format: str
    valid: bool = False
    intact: bool = False
    trusted: bool = False
    signer: str = ''
    signing_time: object = None
    timestamp_time: object = None
    level: str = ''
    document_name: str = ''
    errors: list = field(default_factory=list)

    def as_dict(self):
        return {
            'format': self.format, 'valid': self.valid, 'intact': self.intact, 'trusted': self.trusted,
            'signer': self.signer, 'level': self.level, 'document_name': self.document_name,
            'signing_time': self.signing_time.isoformat() if self.signing_time else None,
            'timestamp_time': self.timestamp_time.isoformat() if self.timestamp_time else None,
            'errors': self.errors,
        }


def _fill(result, status):
    result.intact = bool(status.intact)
    result.valid = bool(status.intact and status.valid)
    result.trusted = bool(getattr(status, 'trusted', False))
    cert = getattr(status, 'signing_cert', None)
    if cert is not None:
        result.signer = cert.subject.human_friendly
    result.signing_time = getattr(status, 'signer_reported_dt', None)
    ts = getattr(status, 'timestamp_validity', None)
    if ts is not None:
        result.timestamp_time = ts.timestamp
    if not result.intact:
        result.errors.append('Le document a été modifié après signature.')
    elif not status.valid:
        result.errors.append('Valeur de signature invalide.')
    if result.valid and not result.trusted:
        result.errors.append("Chaîne de certification non rattachée à une racine de confiance.")
    result.valid = result.valid and result.trusted


def verify_cades(data, signature_p7s, trusted_roots=None):
    from pyhanko.sign.validation import async_validate_detached_cms

    result = FormatVerification(format='CAdES')
    try:
        content_info = cms.ContentInfo.load(signature_p7s)
        signed_data = content_info['content']
    except ValueError as exc:
        result.errors.append(f'Signature CMS illisible : {exc}')
        return result
    context = validation_context(trusted_roots, fetch=False)
    status = asyncio.run(async_validate_detached_cms(data, signed_data, signer_validation_context=context,
                                                     ts_validation_context=context))
    _fill(result, status)
    result.level = 'T' if result.timestamp_time else 'B'
    return result


def verify_asic_s(container, trusted_roots=None):
    try:
        name, data, signature = read_asic_s(container)
    except FormatError as exc:
        return FormatVerification(format='ASiC-S', errors=[str(exc)])
    result = verify_cades(data, signature, trusted_roots)
    result.format, result.document_name = 'ASiC-S', name
    return result


def verify_pades(pdf, trusted_roots=None):
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import async_validate_pdf_signature

    result = FormatVerification(format='PAdES')
    try:
        reader = PdfFileReader(io.BytesIO(pdf), strict=False)
        signatures = reader.embedded_regular_signatures
    except Exception as exc:  # PDF corrompu : pyHanko lève des types variés
        result.errors.append(f'PDF illisible : {exc}')
        return result
    if not signatures:
        result.errors.append('Aucune signature dans ce PDF.')
        return result
    context = validation_context(trusted_roots, fetch=False)
    status = asyncio.run(async_validate_pdf_signature(signatures[0], signer_validation_context=context,
                                                      ts_validation_context=context))
    _fill(result, status)
    if not status.coverage or status.coverage.name not in ('ENTIRE_FILE', 'ENTIRE_REVISION'):
        result.errors.append('La signature ne couvre pas tout le document.')
        result.valid = False
    dss = reader.root.get('/DSS')
    doc_timestamps = [s for s in reader.embedded_signatures if s.sig_object.get('/Type') == '/DocTimeStamp']
    result.level = 'LTA' if doc_timestamps else 'LT' if dss is not None else 'T' if result.timestamp_time else 'B'
    return result

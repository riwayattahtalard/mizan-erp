"""
Signature XAdES de la facture TEIF — « signature fournisseur » d'El Fatoora.

Structure imposée par TTN (Spécifications techniques de la signature
fournisseur V3.0 §5, et exemple signé publié par TTN) :

* ``ds:Signature`` d'identifiant ``SigFrs``, enveloppée, après ``InvoiceBody``;
* canonicalisation exclusive, RSA-SHA256, empreintes SHA-256 ;
* référence ``r-id-frs`` sur le document entier (URI=""), filtrée par deux
  transformations XPath qui excluent toute signature et le bloc ``RefTtnVal``.
  C'est ce qui permet à TTN d'ajouter sa référence et sa contre-signature sans
  invalider la nôtre ;
* référence sur les propriétés signées XAdES ``#xades-SigFrs`` : heure de
  signature, certificat (SigningCertificateV2), politique de signature de la
  facture électronique (OID 2.16.788.1.2.1), rôle du signataire.

Niveaux ETSI (EN 319 132-1) : **B** est ce que TTN attend au dépôt. ``augment``
ajoute ensuite les propriétés non signées — elles n'invalident pas la signature :

* **T**   : jeton d'horodatage sur la valeur de signature ;
* **LT**  : certificats et preuves de révocation (OCSP/CRL) incorporés ;
* **LTA** : horodatage d'archive sur l'ensemble, renouvelable avant expiration.

``verify`` recalcule tout (empreintes, signature, certificat, horodatages,
chaîne) sans rien demander au réseau : c'est l'outil de restitution d'une
facture archivée, dix ans plus tard.
"""
import base64
import copy
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from asn1crypto import tsp
from asn1crypto import x509 as ax509
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from lxml import etree

from . import revocation as rev
from .tsa import TimestampError, check_imprint, read_token

DS = 'http://www.w3.org/2000/09/xmldsig#'
XADES = 'http://uri.etsi.org/01903/v1.3.2#'
XADES141 = 'http://uri.etsi.org/01903/v1.4.1#'
EXC_C14N = 'http://www.w3.org/2001/10/xml-exc-c14n#'
C14N = 'http://www.w3.org/TR/2001/REC-xml-c14n-20010315'
XPATH_FILTER = 'http://www.w3.org/TR/1999/REC-xpath-19991116'
ENVELOPED = 'http://www.w3.org/2000/09/xmldsig#enveloped-signature'
SIGNED_PROPERTIES_TYPE = 'http://uri.etsi.org/01903#SignedProperties'

DIGESTS = {
    'http://www.w3.org/2001/04/xmlenc#sha256': ('sha256', hashes.SHA256),
    'http://www.w3.org/2001/04/xmldsig-more#sha384': ('sha384', hashes.SHA384),
    'http://www.w3.org/2001/04/xmlenc#sha512': ('sha512', hashes.SHA512),
    'http://www.w3.org/2000/09/xmldsig#sha1': ('sha1', hashes.SHA1),
}
SHA256 = 'http://www.w3.org/2001/04/xmlenc#sha256'
SIGNATURE_ALGOS = {
    'http://www.w3.org/2001/04/xmldsig-more#rsa-sha256': ('rsa', hashes.SHA256),
    'http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256': ('ec', hashes.SHA256),
}

SIGNATURE_ID = 'SigFrs'
DOCUMENT_REF_ID = 'r-id-frs'
PROPERTIES_ID = 'xades-SigFrs'
VALUE_ID = 'value-SigFrs'

# Politique de signature de la facture électronique, telle que référencée par
# l'exemple signé de TTN. L'empreinte est celle du PDF de la politique publié
# par TTN : à revérifier si TTN publie une nouvelle version.
POLICY = {
    'identifier': 'urn:2.16.788.1.2.1',
    'description': 'Politique de signature de la facture electronique',
    'digest': '3J1oMkha+OAlm9hBNCcAS+/nbKokG8Gf9N3XPipP7yg=',
    'uri': 'http://www.tradenet.com.tn/portal/telechargerTelechargement'
           '?lien=Politique_de_Signature_de_la_facture_electronique.pdf',
}

LEVELS = ('B', 'T', 'LT', 'LTA')
TRUST_DIR = Path(__file__).resolve().parent / 'trust'


class XadesError(Exception):
    pass


def _ds(tag):
    return f'{{{DS}}}{tag}'


def _xa(tag):
    return f'{{{XADES}}}{tag}'


def _c14n(node, exclusive=True):
    return etree.tostring(node, method='c14n', exclusive=exclusive, with_comments=False)


def _b64(data):
    return base64.b64encode(data).decode('ascii')


def _der(cert):
    return cert.public_bytes(serialization.Encoding.DER)


def _parse(xml):
    if isinstance(xml, str):
        xml = xml.encode('utf-8')
    parser = etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False)
    return etree.fromstring(xml, parser)


def serialize(root):
    # Jamais de réindentation après signature : SignedInfo est signé octet
    # pour octet après canonicalisation, un espace ajouté l'invaliderait.
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8')


def _sub(parent, tag, text=None, nsmap=None, **attrs):
    el = etree.SubElement(parent, tag, attrs, nsmap=nsmap)
    if text is not None:
        el.text = text
    return el


def _remove_keep_tail(el):
    """Retire un élément en gardant le texte qui le suit.

    Le filtre XPath de la référence retire l'élément et ses descendants, pas
    les nœuds texte voisins : les conserver est indispensable pour obtenir la
    même empreinte que les autres implémentations (DSS, xmlsec).
    """
    parent = el.getparent()
    if el.tail:
        prev = el.getprevious()
        if prev is not None:
            prev.tail = (prev.tail or '') + el.tail
        else:
            parent.text = (parent.text or '') + el.tail
    parent.remove(el)


_ANCESTOR_FILTER = re.compile(r'^\s*not\(\s*ancestor-or-self::([\w.-]+(?::[\w.-]+)?)\s*\)\s*$')


def _reference_octets(root, reference, signature):
    """Octets soumis à l'empreinte d'une ``ds:Reference`` (après transformations)."""
    uri = reference.get('URI')
    transforms = reference.findall(f'{_ds("Transforms")}/{_ds("Transform")}')
    if uri == '':
        node = copy.deepcopy(root)
        position = next(i for i, el in enumerate(root.iter()) if el is signature)
        node_sig = next(el for i, el in enumerate(node.iter()) if i == position)
    elif uri and uri.startswith('#'):
        matches = root.xpath('//*[@Id=$id]', id=uri[1:])
        if len(matches) != 1:
            raise XadesError(f'Référence {uri} introuvable ou ambiguë.')
        node, node_sig = copy.deepcopy(matches[0]), None
    else:
        raise XadesError(f'URI de référence non prise en charge : {uri!r}')

    exclusive = True
    for transform in transforms:
        algorithm = transform.get('Algorithm')
        if algorithm == XPATH_FILTER:
            expr = transform.findtext(_ds('XPath')) or ''
            match = _ANCESTOR_FILTER.match(expr)
            if not match:
                raise XadesError(f'Transformation XPath non prise en charge : {expr}')
            qname = match.group(1)
            if ':' in qname:
                prefix, local = qname.split(':', 1)
                ns = transform.find(_ds('XPath')).nsmap.get(prefix)
                tag = f'{{{ns}}}{local}'
            else:
                tag = qname
            for el in list(node.iter(tag)):
                if el is node:
                    raise XadesError('La transformation XPath exclut tout le document.')
                _remove_keep_tail(el)
        elif algorithm == ENVELOPED:
            if node_sig is None:
                raise XadesError('Transformation « enveloped » hors du document signé.')
            _remove_keep_tail(node_sig)
        elif algorithm == EXC_C14N:
            exclusive = True
        elif algorithm == C14N:
            exclusive = False
        else:
            raise XadesError(f'Transformation non prise en charge : {algorithm}')
    return _c14n(node, exclusive=exclusive)


def _digest(data, method=SHA256):
    if method not in DIGESTS:
        raise XadesError(f"Algorithme d'empreinte non pris en charge : {method}")
    h = hashes.Hash(DIGESTS[method][1]())
    h.update(data)
    return h.finalize()


def _issuer_serial_v2(cert):
    parsed = ax509.Certificate.load(_der(cert))
    value = tsp.IssuerSerial({
        'issuer': [ax509.GeneralName(name='directory_name', value=parsed.issuer)],
        'serial_number': parsed.serial_number,
    })
    return _b64(value.dump())


def _signing_time(dt):
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def sign(xml, signer, *, signing_time=None, claimed_role='', level='B', tsa=None, revocation=None):
    """Signe un TEIF non signé et renvoie les octets du document signé."""
    if level not in LEVELS:
        raise XadesError(f'Niveau de signature inconnu : {level}')
    prepared = prepare(xml, signer, signing_time=signing_time, claimed_role=claimed_role)
    signed = finalize(prepared, signer.sign(signing_input(prepared)))
    if level != 'B':
        signed = augment(signed, level, tsa=tsa, revocation=revocation)
    return signed


def prepare(xml, signer, *, signing_time=None, claimed_role=''):
    """Première moitié de la signature : tout sauf ``SignatureValue``.

    Sert tel quel à la signature à distance (DigiGo) : on calcule ici ce qui
    doit être signé, l'utilisateur l'autorise sur son téléphone, et
    ``finalize`` pose la valeur de signature renvoyée par TunTrust.
    """
    root = _parse(xml)
    if root.find(_ds('Signature')) is not None:
        raise XadesError('Le document est déjà signé.')
    signing_time = signing_time or datetime.now(timezone.utc)
    signer.check_validity(signing_time)
    cert = signer.certificate

    signature = _sub(root, _ds('Signature'), nsmap={'ds': DS}, Id=SIGNATURE_ID)
    signed_info = _sub(signature, _ds('SignedInfo'))
    _sub(signed_info, _ds('CanonicalizationMethod'), Algorithm=EXC_C14N)
    _sub(signed_info, _ds('SignatureMethod'), Algorithm=signer.signature_method)

    doc_ref = _sub(signed_info, _ds('Reference'), Id=DOCUMENT_REF_ID, Type='', URI='')
    transforms = _sub(doc_ref, _ds('Transforms'))
    for expr in ('not(ancestor-or-self::ds:Signature)', 'not(ancestor-or-self::RefTtnVal)'):
        _sub(_sub(transforms, _ds('Transform'), Algorithm=XPATH_FILTER), _ds('XPath'), expr)
    _sub(transforms, _ds('Transform'), Algorithm=EXC_C14N)
    _sub(doc_ref, _ds('DigestMethod'), Algorithm=SHA256)
    doc_digest = _sub(doc_ref, _ds('DigestValue'))

    props_ref = _sub(signed_info, _ds('Reference'), Type=SIGNED_PROPERTIES_TYPE, URI=f'#{PROPERTIES_ID}')
    _sub(_sub(props_ref, _ds('Transforms')), _ds('Transform'), Algorithm=EXC_C14N)
    _sub(props_ref, _ds('DigestMethod'), Algorithm=SHA256)
    props_digest = _sub(props_ref, _ds('DigestValue'))

    signature_value = _sub(signature, _ds('SignatureValue'), Id=VALUE_ID)

    x509_data = _sub(_sub(signature, _ds('KeyInfo')), _ds('X509Data'))
    for c in [cert, *signer.chain]:
        _sub(x509_data, _ds('X509Certificate'), _b64(_der(c)))

    qualifying = _sub(_sub(signature, _ds('Object')), _xa('QualifyingProperties'),
                      nsmap={'xades': XADES}, Target=f'#{SIGNATURE_ID}')
    signed_props = _sub(qualifying, _xa('SignedProperties'), Id=PROPERTIES_ID)
    ssp = _sub(signed_props, _xa('SignedSignatureProperties'))
    _sub(ssp, _xa('SigningTime'), _signing_time(signing_time))
    cert_v2 = _sub(_sub(ssp, _xa('SigningCertificateV2')), _xa('Cert'))
    cert_digest = _sub(cert_v2, _xa('CertDigest'))
    _sub(cert_digest, _ds('DigestMethod'), Algorithm=SHA256)
    _sub(cert_digest, _ds('DigestValue'), _b64(hashlib.sha256(_der(cert)).digest()))
    _sub(cert_v2, _xa('IssuerSerialV2'), _issuer_serial_v2(cert))

    policy = _sub(_sub(ssp, _xa('SignaturePolicyIdentifier')), _xa('SignaturePolicyId'))
    policy_id = _sub(policy, _xa('SigPolicyId'))
    _sub(policy_id, _xa('Identifier'), POLICY['identifier'], Qualifier='OIDasURN')
    _sub(policy_id, _xa('Description'), POLICY['description'])
    policy_hash = _sub(policy, _xa('SigPolicyHash'))
    _sub(policy_hash, _ds('DigestMethod'), Algorithm=SHA256)
    _sub(policy_hash, _ds('DigestValue'), POLICY['digest'])
    _sub(_sub(_sub(policy, _xa('SigPolicyQualifiers')), _xa('SigPolicyQualifier')), _xa('SPURI'), POLICY['uri'])
    if claimed_role:
        _sub(_sub(_sub(ssp, _xa('SignerRoleV2')), _xa('ClaimedRoles')), _xa('ClaimedRole'), claimed_role[:100])

    data_format = _sub(_sub(signed_props, _xa('SignedDataObjectProperties')), _xa('DataObjectFormat'),
                       ObjectReference=f'#{DOCUMENT_REF_ID}')
    _sub(data_format, _xa('MimeType'), 'application/octet-stream')

    doc_digest.text = _b64(_digest(_reference_octets(root, doc_ref, signature)))
    props_digest.text = _b64(_digest(_reference_octets(root, props_ref, signature)))
    return serialize(root)


def signing_input(prepared):
    """Octets à signer : ``SignedInfo`` canonicalisé (exclusif, donc stable au transport)."""
    return _c14n(_supplier_signature(_parse(prepared)).find(_ds('SignedInfo')))


def signing_digest(prepared):
    """Empreinte SHA-256 de ``signing_input`` — ce que signe un service « signHash »."""
    return hashlib.sha256(signing_input(prepared)).digest()


def finalize(prepared, signature_value):
    root = _parse(prepared)
    value = _supplier_signature(root).find(_ds('SignatureValue'))
    if value.text:
        raise XadesError('Signature déjà finalisée.')
    value.text = _b64(signature_value)
    return serialize(root)


# --------------------------------------------------------------------------
# Augmentation T / LT / LTA
# --------------------------------------------------------------------------

def _supplier_signature(root):
    sig = root.find(f'{_ds("Signature")}[@Id="{SIGNATURE_ID}"]')
    if sig is None:
        sig = root.find(_ds('Signature'))
    if sig is None:
        raise XadesError('Document non signé.')
    return sig


def _unsigned_props(signature, create=False):
    qualifying = signature.find(f'{_ds("Object")}/{_xa("QualifyingProperties")}')
    if qualifying is None:
        raise XadesError('Propriétés XAdES absentes.')
    usp = qualifying.find(f'{_xa("UnsignedProperties")}/{_xa("UnsignedSignatureProperties")}')
    if usp is None and create:
        up = qualifying.find(_xa('UnsignedProperties'))
        if up is None:
            up = _sub(qualifying, _xa('UnsignedProperties'))
        usp = _sub(up, _xa('UnsignedSignatureProperties'))
    return usp


def _key_info_certs(signature):
    return [x509.load_der_x509_certificate(base64.b64decode(el.text))
            for el in signature.iter(_ds('X509Certificate'))]


def _archive_octets(root, signature, upto):
    parts = []
    signed_info = signature.find(_ds('SignedInfo'))
    for reference in signed_info.findall(_ds('Reference')):
        parts.append(_reference_octets(root, reference, signature))
    parts.append(_c14n(signed_info))
    parts.append(_c14n(signature.find(_ds('SignatureValue'))))
    key_info = signature.find(_ds('KeyInfo'))
    if key_info is not None:
        parts.append(_c14n(key_info))
    usp = _unsigned_props(signature)
    for child in (usp if usp is not None else []):
        if child is upto:
            break
        parts.append(_c14n(child))
    for obj in signature.findall(_ds('Object')):
        if obj.find(_xa('QualifyingProperties')) is None:
            parts.append(_c14n(obj))
    return b''.join(parts)


def detect_level(xml_or_root):
    root = _parse(xml_or_root) if isinstance(xml_or_root, (bytes, str)) else xml_or_root
    usp = _unsigned_props(_supplier_signature(root))
    if usp is None:
        return 'B'
    if usp.find(f'{{{XADES141}}}ArchiveTimeStamp') is not None:
        return 'LTA'
    if usp.find(_xa('CertificateValues')) is not None and usp.find(_xa('RevocationValues')) is not None:
        return 'LT'
    if usp.find(_xa('SignatureTimeStamp')) is not None:
        return 'T'
    return 'B'


def augment(xml, level, *, tsa=None, revocation=None, renew_archive=False):
    """Élève une signature au niveau T, LT ou LTA (ajoute un horodatage d'archive si ``renew_archive``)."""
    target = LEVELS.index(level)
    root = _parse(xml)
    signature = _supplier_signature(root)
    current = LEVELS.index(detect_level(root))
    if current >= target and not renew_archive:
        return serialize(root)
    if tsa is None:
        raise XadesError(f"Le niveau {level} exige une autorité d'horodatage (TSA).")
    usp = _unsigned_props(signature, create=True)

    tokens = []
    if usp.find(_xa('SignatureTimeStamp')) is None:
        token_der = tsa.timestamp(_c14n(signature.find(_ds('SignatureValue'))))
        stamp = _sub(usp, _xa('SignatureTimeStamp'), Id=f'ts-{SIGNATURE_ID}')
        _sub(stamp, _ds('CanonicalizationMethod'), Algorithm=EXC_C14N)
        _sub(stamp, _xa('EncapsulatedTimeStamp'), _b64(token_der))
        tokens.append(token_der)

    if target >= LEVELS.index('LT') and usp.find(_xa('CertificateValues')) is None:
        checker = revocation or rev.RevocationChecker()
        certs = _key_info_certs(signature)
        for el in usp.iter(_xa('EncapsulatedTimeStamp')):
            tokens.append(base64.b64decode(el.text))
        for token_der in tokens:
            certs += read_token(token_der).tsa_certificates
        unique = {}
        for c in certs:
            unique.setdefault(_der(c), c)
        certs = list(unique.values())

        ocsp_values, crl_values = [], []
        leaf = certs[0]
        for c in certs:
            if c.subject == c.issuer:
                continue
            issuer = next((i for i in certs if i.subject == c.issuer), None)
            evidence = checker.check(c, issuer)
            if c is leaf and evidence.status == rev.REVOKED:
                raise XadesError('Certificat du signataire révoqué : signature non conservable.')
            ocsp_values += evidence.ocsp_responses
            crl_values += evidence.crls

        values = _sub(usp, _xa('CertificateValues'))
        for c in certs:
            _sub(values, _xa('EncapsulatedX509Certificate'), _b64(_der(c)))
        revocation_values = _sub(usp, _xa('RevocationValues'))
        if crl_values:
            crls = _sub(revocation_values, _xa('CRLValues'))
            for der in crl_values:
                _sub(crls, _xa('EncapsulatedCRLValue'), _b64(der))
        if ocsp_values:
            ocsps = _sub(revocation_values, _xa('OCSPValues'))
            for der in ocsp_values:
                _sub(ocsps, _xa('EncapsulatedOCSPValue'), _b64(der))

    if target >= LEVELS.index('LTA') and (renew_archive or usp.find(f'{{{XADES141}}}ArchiveTimeStamp') is None):
        archive = _sub(usp, f'{{{XADES141}}}ArchiveTimeStamp', nsmap={'xades141': XADES141})
        _sub(archive, _ds('CanonicalizationMethod'), Algorithm=EXC_C14N)
        encapsulated = _sub(archive, _xa('EncapsulatedTimeStamp'))
        encapsulated.text = _b64(tsa.timestamp(_archive_octets(root, signature, upto=archive)))

    return serialize(root)


# --------------------------------------------------------------------------
# Vérification
# --------------------------------------------------------------------------

@dataclass
class Verification:
    valid: bool = False
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    level: str = ''
    signer: str = ''
    signer_serial: str = ''
    signing_time: object = None
    timestamp_time: object = None
    archive_timestamps: list = field(default_factory=list)
    revocation: str = rev.UNKNOWN
    chain_trusted: object = None

    def as_dict(self):
        return {
            'valid': self.valid, 'errors': self.errors, 'warnings': self.warnings,
            'level': self.level, 'signer': self.signer, 'signer_serial': self.signer_serial,
            'signing_time': self.signing_time.isoformat() if self.signing_time else None,
            'timestamp_time': self.timestamp_time.isoformat() if self.timestamp_time else None,
            'archive_timestamps': [t.isoformat() for t in self.archive_timestamps],
            'revocation': self.revocation, 'chain_trusted': self.chain_trusted,
        }


def load_trusted_roots(directory=None):
    """Racines de confiance : celles livrées dans ``trust/`` + un dossier optionnel."""
    if directory is None:
        from django.conf import settings
        directory = getattr(settings, 'EINVOICE_TRUSTED_ROOTS_DIR', '') or None
    roots = []
    for folder in filter(None, [TRUST_DIR, Path(directory) if directory else None]):
        if folder.is_dir():
            for path in sorted(folder.glob('*.pem')):
                roots += x509.load_pem_x509_certificates(path.read_bytes())
    return roots


def _verify_signature_value(cert, method, data, value):
    if method not in SIGNATURE_ALGOS:
        raise XadesError(f'Algorithme de signature non pris en charge : {method}')
    kind, algo = SIGNATURE_ALGOS[method]
    key = cert.public_key()
    if kind == 'rsa' and isinstance(key, rsa.RSAPublicKey):
        key.verify(value, data, padding.PKCS1v15(), algo())
    elif kind == 'ec' and isinstance(key, ec.EllipticCurvePublicKey):
        half = len(value) // 2
        der = encode_dss_signature(int.from_bytes(value[:half], 'big'), int.from_bytes(value[half:], 'big'))
        key.verify(der, data, ec.ECDSA(algo()))
    else:
        raise XadesError('Type de clé incompatible avec l’algorithme de signature.')


def _validate_chain(leaf, candidates, trusted, at):
    """Remonte du signataire jusqu'à une racine de confiance. Renvoie les erreurs."""
    trusted_der = {_der(c) for c in trusted}
    pool = candidates + trusted
    path, current, errors = [leaf], leaf, []
    for _ in range(8):
        if _der(current) in trusted_der:
            break
        issuer = next((c for c in pool if c.subject == current.issuer and _der(c) != _der(current)), None)
        if issuer is None:
            if current.subject == current.issuer:
                errors.append('Chaîne rattachée à une racine qui n’est pas de confiance.')
            else:
                errors.append(f'Émetteur introuvable pour « {current.subject.rfc4514_string()} ».')
            break
        try:
            current.verify_directly_issued_by(issuer)
        except (ValueError, TypeError, InvalidSignature):
            errors.append(f'Certificat « {current.subject.rfc4514_string()} » non signé par son émetteur.')
            break
        path.append(issuer)
        current = issuer
    else:
        errors.append('Chaîne de certification trop longue.')
    for c in path:
        if not (c.not_valid_before_utc <= at <= c.not_valid_after_utc):
            errors.append(f'Certificat « {c.subject.rfc4514_string()} » hors validité au {at:%d/%m/%Y %H:%M} UTC.')
    return errors


def verify(xml, *, trusted_roots=None, now=None):
    """Vérifie la signature fournisseur. ``trusted_roots=None`` : racines livrées."""
    result = Verification()
    try:
        root = _parse(xml)
        signature = _supplier_signature(root)
    except (etree.XMLSyntaxError, XadesError) as exc:
        result.errors.append(str(exc))
        return result

    signed_info = signature.find(_ds('SignedInfo'))
    if signed_info is None or signed_info.find(_ds('CanonicalizationMethod')).get('Algorithm') != EXC_C14N:
        result.errors.append('Canonicalisation exclusive attendue.')
        return result

    try:
        references = signed_info.findall(_ds('Reference'))
        if not any(r.get('URI') == '' for r in references):
            result.errors.append('Aucune référence ne couvre la facture.')
        for reference in references:
            method = reference.find(_ds('DigestMethod')).get('Algorithm')
            expected = base64.b64decode(reference.findtext(_ds('DigestValue')) or '')
            actual = _digest(_reference_octets(root, reference, signature), method)
            if actual != expected:
                label = 'facture' if reference.get('URI') == '' else reference.get('URI')
                result.errors.append(f'Empreinte invalide ({label}) : le document a été modifié après signature.')
    except XadesError as exc:
        result.errors.append(str(exc))
        return result

    certs = _key_info_certs(signature)
    if not certs:
        result.errors.append('Certificat du signataire absent.')
        return result
    leaf = certs[0]
    cert_digest = signature.find(f'.//{_xa("SigningCertificateV2")}/{_xa("Cert")}/{_xa("CertDigest")}')
    if cert_digest is not None:
        method = cert_digest.find(_ds('DigestMethod')).get('Algorithm')
        wanted = base64.b64decode(cert_digest.findtext(_ds('DigestValue')) or '')
        leaf = next((c for c in certs if _digest(_der(c), method) == wanted), None)
        if leaf is None:
            result.errors.append('SigningCertificateV2 ne correspond à aucun certificat de KeyInfo.')
            return result
    else:
        result.errors.append('Propriété SigningCertificateV2 absente.')
    result.signer = leaf.subject.rfc4514_string()
    result.signer_serial = format(leaf.serial_number, 'X')

    try:
        _verify_signature_value(leaf, signed_info.find(_ds('SignatureMethod')).get('Algorithm'),
                                _c14n(signed_info),
                                base64.b64decode(signature.findtext(_ds('SignatureValue')) or ''))
    except (InvalidSignature, XadesError) as exc:
        result.errors.append(f'Valeur de signature invalide. {exc}'.strip())

    signing_time = signature.findtext(f'.//{_xa("SigningTime")}')
    if signing_time:
        result.signing_time = datetime.fromisoformat(signing_time.replace('Z', '+00:00'))

    usp = _unsigned_props(signature)
    extra_certs = []
    if usp is not None:
        stamp = usp.find(f'{_xa("SignatureTimeStamp")}/{_xa("EncapsulatedTimeStamp")}')
        if stamp is not None:
            try:
                token = read_token(base64.b64decode(stamp.text))
                if not check_imprint(token, _c14n(signature.find(_ds('SignatureValue')))):
                    result.errors.append("L'horodatage ne porte pas sur cette signature.")
                result.timestamp_time = token.gen_time
                extra_certs += token.tsa_certificates
            except TimestampError as exc:
                result.errors.append(str(exc))
        for archive in usp.iterfind(f'{{{XADES141}}}ArchiveTimeStamp'):
            try:
                token = read_token(base64.b64decode(archive.findtext(_xa('EncapsulatedTimeStamp'))))
                if not check_imprint(token, _archive_octets(root, signature, upto=archive)):
                    result.errors.append("Horodatage d'archive invalide : la signature a été altérée.")
                result.archive_timestamps.append(token.gen_time)
                extra_certs += token.tsa_certificates
            except (TimestampError, TypeError) as exc:
                result.errors.append(str(exc))
        extra_certs += [x509.load_der_x509_certificate(base64.b64decode(e.text))
                        for e in usp.iter(_xa('EncapsulatedX509Certificate'))]
        ocsp_values = [base64.b64decode(e.text) for e in usp.iter(_xa('EncapsulatedOCSPValue'))]
        crl_values = [base64.b64decode(e.text) for e in usp.iter(_xa('EncapsulatedCRLValue'))]
        result.revocation = rev.status_from_embedded(leaf, ocsp_values, crl_values)
        if result.revocation == rev.REVOKED:
            result.errors.append('Le certificat du signataire était révoqué.')

    # La date de référence est la plus ancienne preuve de date *externe* : un
    # horodatage si on en a un, sinon l'heure déclarée par le signataire.
    reference_time = result.timestamp_time or result.signing_time or now or datetime.now(timezone.utc)
    if result.signing_time and result.timestamp_time and result.signing_time > result.timestamp_time:
        result.warnings.append("L'heure de signature déclarée est postérieure à l'horodatage.")
    trusted = load_trusted_roots() if trusted_roots is None else list(trusted_roots)
    if trusted:
        chain_errors = _validate_chain(leaf, certs + extra_certs, trusted, reference_time)
        result.chain_trusted = not chain_errors
        result.errors += chain_errors
    else:
        result.warnings.append('Aucune racine de confiance configurée : chaîne non vérifiée.')

    result.level = detect_level(root)
    result.valid = not result.errors
    return result

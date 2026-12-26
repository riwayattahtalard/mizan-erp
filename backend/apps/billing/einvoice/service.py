"""
Cycle de vie d'une facture électronique : aperçu → signature → dépôt → verdict.

Machine à états (``Invoice.ttn_status``) ::

    not_submitted ──signer──▶ submitting ──saveEfact OK──▶ pending ──consultEfact──▶ validated
          ▲                      │   ▲                          │
          │                      │   └─ erreur réseau : reprise │
          └──── rejected ◀───────┴──────── refus TTN ◀──────────┘

Règles qui empêchent le double dépôt (point D3) :

* la ligne de la facture est verrouillée (``select_for_update``) pendant la
  signature et pendant l'appel à TTN : deux clics, deux onglets ou deux
  workers ne déposent jamais en parallèle ;
* le XML n'est signé qu'une fois : une reprise renvoie les mêmes octets,
  archivés, jamais une nouvelle signature ;
* après une issue inconnue (délai dépassé), on **consulte** TTN avant de
  renvoyer : si le document y est, on l'adopte au lieu de le redéposer.
"""
import base64
import hashlib
import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.billing.teif import TeifError, generate_teif_bytes, teif_filename
from . import revocation as rev
from . import signers, ttn, xades
from .models import EInvoiceConfig, EInvoiceDocument, EInvoiceEvent
from .tsa import TSAClient, TimestampError
from .validation import compare_with_invoice, summarize, validate_teif

logger = logging.getLogger(__name__)

DEMO_MARKER = 'DEMONSTRATION'
IN_FLIGHT_GRACE = timedelta(minutes=2)


class EInvoiceError(Exception):
    """Action impossible, avec un message destiné à l'utilisateur."""


class RemoteAuthorizationRequired(EInvoiceError):
    """Signature DigiGo : l'utilisateur doit l'autoriser chez TunTrust (redirection)."""

    def __init__(self, url):
        super().__init__('Autorisation DigiGo requise.')
        self.url = url


class SigningFailed(EInvoiceError):
    """Échec pendant la signature : journalisé hors de la transaction annulée."""

    def __init__(self, message, cert_serial=''):
        super().__init__(message)
        self.cert_serial = cert_serial


@dataclass
class Prepared:
    xml: bytes
    sha256: str
    summary: dict
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    differences: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors and not self.differences

    def as_dict(self):
        return {'document_hash': self.sha256, 'summary': self.summary, 'ok': self.ok,
                'errors': self.errors, 'warnings': self.warnings, 'differences': self.differences}


# ---------------------------------------------------------------------------
# Configuration et certificats
# ---------------------------------------------------------------------------

def get_config(company, require_enabled=True):
    config = EInvoiceConfig.objects.filter(company=company).first()
    if config is None or (require_enabled and not config.is_enabled):
        raise EInvoiceError("La facture électronique n'est pas activée pour cette société "
                            "(Paramètres › Facture électronique).")
    return config


def _store_certificate(config, signer, data_b64, password):
    info = signer.info
    config.signer_type = 'pkcs12'
    config.pkcs12_data = data_b64
    config.pkcs12_password = password
    config.cert_subject = info.subject[:500]
    config.cert_issuer = info.issuer[:500]
    config.cert_serial = info.serial
    config.cert_not_before = info.not_before
    config.cert_not_after = info.not_after
    config.cert_fingerprint = info.fingerprint_sha256
    config.save()


def install_pkcs12(config, data, password):
    """Installe un certificat .p12 après contrôle. Renvoie les avertissements."""
    signer = signers.Pkcs12Signer.from_bytes(data, password)
    signer.check_validity()
    if DEMO_MARKER in signer.certificate.subject.rfc4514_string():
        raise signers.SignerError('Certificat de démonstration : utilisez « Générer » en mode simulation.')
    warnings = []
    chain_errors = xades._validate_chain(signer.certificate, signer.chain, xades.load_trusted_roots(),
                                         timezone.now())
    if chain_errors:
        message = "Certificat non rattaché à une autorité TunTrust reconnue : TTN le refusera."
        if config.environment == 'production':
            raise signers.SignerError(message)
        warnings.append(message)
    _store_certificate(config, signer, base64.b64encode(data).decode('ascii'), password)
    return warnings


def generate_demo_certificate(config):
    """Certificat auto-signé pour le mode simulation — refusé partout ailleurs."""
    from .testing import TestPKI

    if config.environment != 'simulation':
        raise EInvoiceError('Le certificat de démonstration est réservé au mode simulation.')
    pki = TestPKI(signer_cn=f'{DEMO_MARKER} - NON VALABLE',
                  signer_org=(config.company.legal_name or config.company.name)[:64])
    password = base64.b64encode(hashlib.sha256(pki.signer.signature).digest()).decode()[:24]
    data = pki.pkcs12(password)
    signer = signers.Pkcs12Signer.from_bytes(data, password)
    _store_certificate(config, signer, base64.b64encode(data).decode('ascii'), password)


def remove_certificate(config):
    for name in ('pkcs12_data', 'pkcs12_password', 'pkcs11_pin', 'cert_subject', 'cert_issuer',
                 'cert_serial', 'cert_fingerprint'):
        setattr(config, name, '')
    config.pkcs11_params = {}
    config.cert_not_before = config.cert_not_after = None
    config.save()


def digigo_client_for(config):
    from .digigo import DigigoClient
    return DigigoClient(config.digigo_client_id, config.digigo_client_secret, config.digigo_base_url or None)


def tsa_for(config):
    if config.tsa_provider == 'digigo':
        if not (config.digigo_client_id and config.digigo_client_secret):
            return None
        from .digigo import DigigoTSA
        return DigigoTSA(digigo_client_for(config))
    if not config.tsa_url:
        return None
    return TSAClient(config.tsa_url, config.tsa_username, config.tsa_password)


# ---------------------------------------------------------------------------
# Journal
# ---------------------------------------------------------------------------

def log_event(invoice, kind, message='', user=None, cert_serial='', document=None, company_id=None, **meta):
    try:
        return EInvoiceEvent.objects.create(
            company_id=invoice.company_id if invoice is not None else company_id,
            invoice=invoice, kind=kind, message=message[:4000],
            actor=user if getattr(user, 'is_authenticated', False) else None,
            actor_name=(user.get_full_name() or user.email)[:200]
            if getattr(user, 'is_authenticated', False) else 'Système',
            cert_serial=cert_serial, document=document, meta=meta)
    except Exception:  # pragma: no cover — la traçabilité ne bloque pas le métier
        logger.exception('Journal e-facture impossible (facture %s)', getattr(invoice, 'pk', None))
        return None


# ---------------------------------------------------------------------------
# Aperçu (WYSIWYS) et signature
# ---------------------------------------------------------------------------

def prepare(invoice):
    """XML exact qui sera signé, son empreinte, et son résumé relu depuis le XML."""
    try:
        xml = generate_teif_bytes(invoice)
    except TeifError as exc:
        raise EInvoiceError(str(exc)) from exc
    report = validate_teif(xml, signed=False)
    summary = summarize(xml)
    return Prepared(xml=xml, sha256=hashlib.sha256(xml).hexdigest(), summary=summary,
                    errors=report.errors, warnings=report.warnings,
                    differences=compare_with_invoice(summary, invoice))


def _next_version(invoice, kind):
    last = EInvoiceDocument.objects.filter(invoice=invoice, kind=kind).order_by('-version').first()
    return (last.version + 1) if last else 1


def _checked_preparation(invoice, expected_hash):
    prepared = prepare(invoice)
    if expected_hash and expected_hash != prepared.sha256:
        raise EInvoiceError("La facture a changé depuis l'aperçu : rouvrez l'aperçu et vérifiez-le avant de signer.")
    if prepared.errors:
        raise EInvoiceError('Document non conforme : ' + ' ; '.join(prepared.errors[:5]))
    if prepared.differences:
        raise EInvoiceError('Le XML ne correspond pas à la facture : ' + ' ; '.join(prepared.differences[:5]))
    return prepared


def _checked_signer(config, signer, revocation):
    """Contrôles communs à toute signature : validité, démonstration, révocation."""
    try:
        signer.check_validity()
    except signers.SignerError as exc:
        raise SigningFailed(str(exc)) from exc
    serial = signer.info.serial
    if config.environment != 'simulation' and DEMO_MARKER in signer.certificate.subject.rfc4514_string():
        raise SigningFailed('Certificat de démonstration : installez le certificat TunTrust de la société.', serial)
    checker = revocation
    if checker is None and config.environment != 'simulation' \
            and getattr(settings, 'EINVOICE_CHECK_REVOCATION', True):
        checker = rev.RevocationChecker()
    status = rev.UNKNOWN
    if checker is not None:
        status = checker.check(signer.certificate, signer.chain[0] if signer.chain else None).status
        if status == rev.REVOKED:
            raise SigningFailed('Le certificat de signature est révoqué : signature refusée. '
                                'Contactez TunTrust pour en obtenir un nouveau.', serial)
    return checker, status


def _record_signature(invoice, config, signed, prepared, signer, user, tsa, checker, revocation_status,
                      expected_hash, via=''):
    check = xades.verify(signed, trusted_roots=[])
    if check.errors:
        raise SigningFailed('Auto-contrôle de la signature en échec : ' + ' ; '.join(check.errors))
    info = signer.info
    document = EInvoiceDocument.objects.create(
        company_id=invoice.company_id, invoice=invoice, kind='signed',
        version=_next_version(invoice, 'signed'), content=signed.decode('utf-8'),
        signature_level=check.level, cert_fingerprint=info.fingerprint_sha256, created_by=user)
    log_event(invoice, 'signed', f'Signature XAdES-{check.level}{via}', user, cert_serial=info.serial,
              document=document, document_hash=prepared.sha256, revocation=revocation_status,
              previewed_hash=expected_hash or '')
    if xades.LEVELS.index(config.archive_level) > xades.LEVELS.index(check.level):
        _archive_copy(invoice, document, config.archive_level, tsa, checker, user)
    return document


def sign_invoice(invoice, config, user=None, expected_hash=None, signer=None, tsa=None, revocation=None):
    prepared = _checked_preparation(invoice, expected_hash)
    try:
        signer = signer or signers.signer_for(config)
    except signers.SignerError as exc:
        raise SigningFailed(str(exc)) from exc
    checker, revocation_status = _checked_signer(config, signer, revocation)
    tsa = tsa if tsa is not None else tsa_for(config)
    try:
        signed = xades.sign(prepared.xml, signer, claimed_role=config.signer_role,
                            level=config.signature_level, tsa=tsa, revocation=checker)
    except (xades.XadesError, TimestampError, signers.SignerError) as exc:
        raise SigningFailed(f'Signature impossible : {exc}', signer.info.serial) from exc
    return _record_signature(invoice, config, signed, prepared, signer, user, tsa, checker,
                             revocation_status, expected_hash)


# ---------------------------------------------------------------------------
# Signature à distance DigiGo (deux temps : autorisation, puis finalisation)
# ---------------------------------------------------------------------------

DIGIGO_SESSION_TTL = 10 * 60


def _digigo_key(company_id, credential_id):
    return f'einvoice:digigo:{company_id}:{credential_id.lower()}'


def start_remote_signing(invoice, config, user, expected_hash, client=None, revocation=None):
    """Prépare la signature et renvoie l'URL d'autorisation DigiGo."""
    from django.core.cache import cache
    from .digigo import DigigoCertificate, DigigoError

    if not (config.digigo_credential_id and config.digigo_redirect_uri):
        raise EInvoiceError("DigiGo : e-mail du signataire et URL de retour à configurer.")
    prepared = _checked_preparation(invoice, expected_hash)
    client = client or digigo_client_for(config)
    try:
        signer = DigigoCertificate.from_chain(client.certificate_chain(config.digigo_credential_id))
    except DigigoError as exc:
        raise SigningFailed(str(exc)) from exc
    _, revocation_status = _checked_signer(config, signer, revocation)
    try:
        pending = xades.prepare(prepared.xml, signer, claimed_role=config.signer_role)
    except (xades.XadesError, signers.SignerError) as exc:
        raise SigningFailed(f'Signature impossible : {exc}', signer.info.serial) from exc
    digest = xades.signing_digest(pending)
    cache.set(_digigo_key(invoice.company_id, config.digigo_credential_id), {
        'invoice_id': invoice.pk, 'user_id': getattr(user, 'pk', None), 'pending': pending.decode('utf-8'),
        'digest': base64.b64encode(digest).decode(), 'document_hash': prepared.sha256,
        'revocation': revocation_status,
    }, DIGIGO_SESSION_TTL)
    log_event(invoice, 'previewed', 'Signature DigiGo : autorisation demandée au signataire', user,
              cert_serial=signer.info.serial, document_hash=prepared.sha256)
    return client.authorize_url(config.digigo_credential_id, config.digigo_redirect_uri, [digest])


def complete_remote_signing(company, user, token, client=None, tsa=None, revocation=None, ttn_client=None):
    """Retour de DigiGo : échange du jeton, signature de l'empreinte, dépôt."""
    from django.core.cache import cache
    from .digigo import DigigoCertificate, DigigoError, verify_authorization_token

    config = get_config(company)
    if config.environment == 'production' and not config.digigo_jwt_certificate:
        raise EInvoiceError('DigiGo : certificat de vérification des jetons non configuré.')
    try:
        claims = verify_authorization_token(token, config.digigo_client_id, config.digigo_jwt_certificate or None)
    except DigigoError as exc:
        raise EInvoiceError(str(exc)) from exc
    key = _digigo_key(company.pk, claims['sub'])
    session = cache.get(key)
    if not session:
        raise EInvoiceError('Aucune signature DigiGo en attente (délai de 10 minutes dépassé ?) : recommencez.')
    if session['user_id'] and session['user_id'] != getattr(user, 'pk', None):
        raise EInvoiceError('Cette signature DigiGo a été lancée par un autre utilisateur.')
    cache.delete(key)

    from apps.billing.models import Invoice
    invoice = Invoice.objects.select_related('company', 'contact').get(pk=session['invoice_id'], company=company)
    client = client or digigo_client_for(config)
    pending = session['pending'].encode('utf-8')
    digest = base64.b64decode(session['digest'])
    try:
        sad = client.token(claims['jti'], config.digigo_redirect_uri)
        signature_value = client.sign_hash(config.digigo_credential_id, sad, [digest])[0]
        signed = xades.finalize(pending, signature_value)
    except (DigigoError, xades.XadesError) as exc:
        log_event(invoice, 'sign_failed', str(exc), user)
        raise EInvoiceError(str(exc)) from exc

    signer = DigigoCertificate.from_chain(xades._key_info_certs(xades._supplier_signature(xades._parse(signed))))
    tsa = tsa if tsa is not None else tsa_for(config)
    checker = revocation
    if config.signature_level != 'B':
        try:
            signed = xades.augment(signed, config.signature_level, tsa=tsa, revocation=checker)
        except (xades.XadesError, TimestampError) as exc:
            log_event(invoice, 'sign_failed', str(exc), user, cert_serial=signer.info.serial)
            raise EInvoiceError(f'Horodatage impossible : {exc}') from exc

    with transaction.atomic():
        invoice = _lock(invoice.pk)
        _assert_can_sign(invoice)
        current = prepare(invoice)
        if current.sha256 != session['document_hash']:
            raise EInvoiceError("La facture a changé pendant l'autorisation DigiGo : recommencez.")
        document = _record_signature(invoice, config, signed, current, signer, user, tsa, checker,
                                     session['revocation'], session['document_hash'], via=' (DigiGo)')
        _update(invoice, ttn_status='submitting', ttn_attempts=0, ttn_rejection_reason='',
                teif_xml=document.content, teif_sha256=document.sha256)
    return deliver(invoice.pk, user=user, client=ttn_client)


def _archive_copy(invoice, document, level, tsa, revocation, user=None):
    if tsa is None:
        log_event(invoice, 'archived', f"Copie {level} non produite : aucune autorité d'horodatage configurée.", user)
        return None
    try:
        content = xades.augment(document.content.encode('utf-8'), level, tsa=tsa, revocation=revocation)
    except (xades.XadesError, TimestampError) as exc:
        log_event(invoice, 'archived', f'Copie {level} non produite : {exc}', user)
        return None
    archive = EInvoiceDocument.objects.create(
        company_id=invoice.company_id, invoice=invoice, kind='archive',
        version=_next_version(invoice, 'archive'), content=content.decode('utf-8'),
        signature_level=xades.detect_level(content), cert_fingerprint=document.cert_fingerprint, created_by=user)
    log_event(invoice, 'archived', f'Copie d’archive XAdES-{archive.signature_level}', user, document=archive)
    return archive


# ---------------------------------------------------------------------------
# Dépôt
# ---------------------------------------------------------------------------

def _lock(invoice_id):
    from apps.billing.models import Invoice
    return Invoice.objects.select_for_update().select_related('company', 'contact').get(pk=invoice_id)


def _update(invoice, **fields):
    from apps.billing.models import Invoice
    Invoice.objects.filter(pk=invoice.pk).update(**fields)
    for name, value in fields.items():
        if not hasattr(value, 'resolve_expression'):
            setattr(invoice, name, value)


def latest_document(invoice, kind='signed'):
    return EInvoiceDocument.objects.filter(invoice=invoice, kind=kind).order_by('-version').first()


def submit(invoice_id, user=None, expected_hash=None, client=None, signer=None, tsa=None, revocation=None):
    """Signe (si besoin) puis dépose. Renvoie ``(invoice, issue)``.

    Issues : ``submitted``, ``adopted``, ``rejected``, ``retry`` (réseau, à reprendre).
    """
    try:
        invoice = _sign_for_submission(invoice_id, user, expected_hash, signer, tsa, revocation)
    except SigningFailed as exc:
        from apps.billing.models import Invoice
        log_event(Invoice.objects.get(pk=invoice_id), 'sign_failed', str(exc), user, cert_serial=exc.cert_serial)
        raise
    return deliver(invoice.pk, user=user, client=client)


def _assert_can_sign(invoice):
    if invoice.ttn_status == 'validated':
        raise EInvoiceError(f'Facture déjà validée par TTN (réf. {invoice.ttn_reference}).')
    if invoice.ttn_status == 'pending':
        raise EInvoiceError('Facture déjà déposée : en attente du verdict de TTN.')
    if invoice.ttn_status == 'submitting' and invoice.ttn_last_attempt_at \
            and timezone.now() - invoice.ttn_last_attempt_at < IN_FLIGHT_GRACE:
        raise EInvoiceError('Dépôt déjà en cours pour cette facture.')


def _sign_for_submission(invoice_id, user, expected_hash, signer, tsa, revocation):
    with transaction.atomic():
        invoice = _lock(invoice_id)
        config = get_config(invoice.company)
        _assert_can_sign(invoice)

        # Une reprise redépose le document déjà signé ; un rejet impose une
        # nouvelle signature (les données corrigées changent le XML).
        document = latest_document(invoice) if invoice.ttn_status == 'submitting' else None
        if document is None and config.signer_type == 'digigo' and signer is None:
            raise RemoteAuthorizationRequired(
                start_remote_signing(invoice, config, user, expected_hash, revocation=revocation))
        if document is None:
            document = sign_invoice(invoice, config, user, expected_hash, signer=signer, tsa=tsa,
                                    revocation=revocation)
            _update(invoice, ttn_status='submitting', ttn_attempts=0, ttn_rejection_reason='',
                    teif_xml=document.content, teif_sha256=document.sha256)
    return invoice


def deliver(invoice_id, user=None, client=None):
    with transaction.atomic():
        invoice = _lock(invoice_id)
        if invoice.ttn_status != 'submitting':
            return invoice, 'noop'
        config = get_config(invoice.company, require_enabled=False)
        document = latest_document(invoice)
        if document is None:
            _update(invoice, ttn_status='not_submitted')
            return invoice, 'noop'
        client = client or ttn.client_for(config)
        uncertain = invoice.ttn_attempts > 0
        _update(invoice, ttn_attempts=F('ttn_attempts') + 1, ttn_last_attempt_at=timezone.now())

        if uncertain:
            try:
                items = client.consult_efact(document_number=invoice.invoice_number)
            except ttn.TTNUnavailable as exc:
                log_event(invoice, 'submit_error', f'Consultation avant reprise impossible : {exc}', user)
                return invoice, 'retry'
            except ttn.TTNRejected:
                items = []
            if any(i.document_number in ('', invoice.invoice_number) for i in items):
                _update(invoice, ttn_status='pending', ttn_submitted_at=invoice.ttn_submitted_at or timezone.now())
                log_event(invoice, 'adopted', 'Document déjà reçu par TTN lors d’une tentative précédente : '
                          'pas de nouveau dépôt.', user, document=document)
                _apply_consult(invoice, items, user)
                return invoice, 'adopted'

        try:
            submission_id = client.save_efact(document.content.encode('utf-8'))
        except ttn.TTNRejected as exc:
            _update(invoice, ttn_status='rejected', ttn_rejection_reason=str(exc)[:4000])
            log_event(invoice, 'rejected', str(exc), user, document=document)
            return invoice, 'rejected'
        except (ttn.TTNUnavailable, ttn.TTNError) as exc:
            log_event(invoice, 'submit_error', str(exc), user, document=document)
            return invoice, 'retry'

        _update(invoice, ttn_status='pending', ttn_submitted_at=timezone.now(),
                ttn_submission_id=(submission_id or '')[:100])
        log_event(invoice, 'submitted', f'Dépôt accepté par TTN {submission_id}'.strip(), user,
                  document=document, filename=teif_filename(invoice))
        return invoice, 'submitted'


def _apply_consult(invoice, items, user=None):
    item = next((i for i in items if i.document_number in ('', invoice.invoice_number)), None)
    if item is None:
        return 'pending'
    reference, qr_code = item.ref_ttn
    if item.xml_content and reference:
        document = EInvoiceDocument.objects.create(
            company_id=invoice.company_id, invoice=invoice, kind='ttn',
            version=_next_version(invoice, 'ttn'), content=item.xml_content.decode('utf-8'),
            signature_level=xades.detect_level(item.xml_content))
        _update(invoice, ttn_status='validated', ttn_reference=reference[:100], ttn_qr_code=qr_code,
                ttn_validated_at=timezone.now(), teif_xml=document.content, teif_sha256=document.sha256,
                ttn_submission_id=(item.submission_id or invoice.ttn_submission_id)[:100])
        log_event(invoice, 'validated', f'Référence TTN {reference}', user, document=document)
        return 'validated'
    errors = [f'{a.code} {a.message}'.strip() for a in item.acknowledgments if a.message or a.code]
    if errors and not reference:
        reason = ' ; '.join(errors)
        _update(invoice, ttn_status='rejected', ttn_rejection_reason=reason[:4000])
        log_event(invoice, 'rejected', reason, user)
        return 'rejected'
    return 'pending'


def refresh(invoice_id, user=None, client=None):
    """Interroge TTN sur une facture déposée et applique son verdict."""
    with transaction.atomic():
        invoice = _lock(invoice_id)
        if invoice.ttn_status != 'pending':
            return invoice, invoice.ttn_status
        config = get_config(invoice.company, require_enabled=False)
        client = client or ttn.client_for(config)
        try:
            items = client.consult_efact(document_number=invoice.invoice_number)
        except ttn.TTNError as exc:
            raise EInvoiceError(f'Consultation TTN impossible : {exc}') from exc
        outcome = _apply_consult(invoice, items, user)
        if user is not None and outcome == 'pending':
            log_event(invoice, 'consulted', 'Toujours en attente du verdict TTN.', user)
        return invoice, outcome


# ---------------------------------------------------------------------------
# Restitution et archive
# ---------------------------------------------------------------------------

def _trusted_roots_for(company):
    """Racines de confiance ; en simulation, celle du certificat de démonstration en plus."""
    roots = xades.load_trusted_roots()
    config = EInvoiceConfig.objects.filter(company=company).first()
    if config and config.environment == 'simulation' and config.pkcs12_data:
        try:
            signer = signers.signer_for(config)
            roots += [c for c in [signer.certificate, *signer.chain] if c.subject == c.issuer]
        except signers.SignerError:
            pass
    return roots


def verify_document(document):
    result = xades.verify(document.content.encode('utf-8'), trusted_roots=_trusted_roots_for(document.company))
    data = result.as_dict()
    data['integrity_ok'] = document.integrity_ok
    data['sha256'] = document.sha256
    if not document.integrity_ok:
        data['valid'] = False
        data['errors'] = ['Empreinte d’archive différente : contenu altéré en base.'] + data['errors']
    return data


def renew_archives(older_than_days=None, tsa_by_company=None):
    """Ajoute un horodatage d'archive aux copies LTA anciennes (renouvellement)."""
    older_than_days = older_than_days or getattr(settings, 'EINVOICE_ARCHIVE_RENEW_DAYS', 730)
    cutoff = timezone.now() - timedelta(days=older_than_days)
    renewed = 0
    latest = {}
    for doc in EInvoiceDocument.objects.filter(kind='archive', signature_level='LTA').order_by('invoice_id', '-version'):
        latest.setdefault(doc.invoice_id, doc)
    for doc in latest.values():
        if doc.created_at > cutoff:
            continue
        config = EInvoiceConfig.objects.filter(company_id=doc.company_id).first()
        tsa = (tsa_by_company or {}).get(doc.company_id) or (tsa_for(config) if config else None)
        if tsa is None:
            continue
        try:
            content = xades.augment(doc.content.encode('utf-8'), 'LTA', tsa=tsa, renew_archive=True)
        except (xades.XadesError, TimestampError) as exc:
            logger.warning('Renouvellement d’archive impossible (facture %s) : %s', doc.invoice_id, exc)
            continue
        new = EInvoiceDocument.objects.create(
            company_id=doc.company_id, invoice_id=doc.invoice_id, kind='archive', version=doc.version + 1,
            content=content.decode('utf-8'), signature_level='LTA', cert_fingerprint=doc.cert_fingerprint)
        log_event(new.invoice, 'archived', 'Horodatage d’archive renouvelé', document=new)
        renewed += 1
    return renewed


# ---------------------------------------------------------------------------
# Autres formats : PDF signé (PAdES), documents CAdES / ASiC-S
# ---------------------------------------------------------------------------

MAX_DOCUMENT_SIZE = 20 * 1024 * 1024


def _local_signer(config):
    if config.signer_type == 'digigo':
        raise EInvoiceError('La signature de PDF et de documents exige un certificat installé sur le serveur '
                            '(.p12 ou HSM) : DigiGo ne signe ici que les factures TEIF.')
    try:
        return signers.signer_for(config)
    except signers.SignerError as exc:
        raise EInvoiceError(str(exc)) from exc


def signed_invoice_pdf(invoice, user=None, signer=None, tsa=None, revocation=None, trusted_roots=None):
    """PDF de la facture signé en PAdES, au niveau de signature de la société."""
    from apps.billing.services import InvoiceService
    from . import formats

    config = get_config(invoice.company)
    if invoice.status == 'draft':
        raise EInvoiceError('Une facture brouillon ne se signe pas.')
    signer = signer or _local_signer(config)
    _checked_signer(config, signer, revocation)
    tsa = tsa if tsa is not None else tsa_for(config)
    level = config.signature_level
    pdf, filename = InvoiceService.generate_pdf(invoice)
    # LT/LTA : pyHanko collecte lui-même OCSP/CRL en production ; les tests
    # lui fournissent des réponses déjà obtenues (``revocation``).
    context = formats.validation_context(trusted_roots, revocation=revocation, signer=signer,
                                         fetch=revocation is None) \
        if level in ('LT', 'LTA') else None
    try:
        signed = formats.sign_pades(pdf, signer, level, tsa, context,
                                    reason=f'Facture {invoice.invoice_number}',
                                    name=config.signer_role or signer.certificate.subject.rfc4514_string()[:100])
    except Exception as exc:
        raise EInvoiceError(f'Signature PAdES impossible : {exc}') from exc
    log_event(invoice, 'pdf_signed', f'PAdES-{level}', user, cert_serial=signer.info.serial,
              sha256=hashlib.sha256(signed).hexdigest())
    return signed, filename.replace('.pdf', '_signe.pdf')


def sign_document(company, filename, data, fmt, user=None, signer=None, tsa=None, revocation=None):
    """Signature d'un document quelconque : CAdES détaché (.p7s) ou conteneur ASiC-S."""
    from . import formats

    if len(data) > MAX_DOCUMENT_SIZE:
        raise EInvoiceError('Document trop volumineux (20 Mo au plus).')
    config = get_config(company)
    signer = signer or _local_signer(config)
    _checked_signer(config, signer, revocation)
    level = 'T' if config.signature_level != 'B' else 'B'
    tsa = tsa if tsa is not None else tsa_for(config)
    try:
        if fmt == 'cades':
            output, out_name = formats.sign_cades(data, signer, level, tsa), f'{filename}.p7s'
        elif fmt == 'asic':
            safe = filename.replace('/', '_').replace('\\', '_') or 'document'
            output, out_name = formats.sign_asic_s(safe, data, signer, level, tsa), f'{safe}.asics'
        else:
            raise EInvoiceError('Format inconnu (cades ou asic).')
    except formats.FormatError as exc:
        raise EInvoiceError(str(exc)) from exc
    log_event(None, 'document_signed', f'{fmt.upper()}-{level} : {filename}', user, company_id=company.pk,
              cert_serial=signer.info.serial, sha256=hashlib.sha256(data).hexdigest(), document_name=filename)
    return output, out_name


def verify_any(company, filename, data, signature=None, user=None):
    """Vérifie un document signé, format détecté : PAdES, ASiC-S, XAdES ou CAdES détaché."""
    from . import formats

    if len(data) > MAX_DOCUMENT_SIZE:
        raise EInvoiceError('Document trop volumineux (20 Mo au plus).')
    if signature:
        result = formats.verify_cades(data, signature).as_dict()
    elif data[:5] == b'%PDF-':
        result = formats.verify_pades(data).as_dict()
    elif data[:2] == b'PK':
        result = formats.verify_asic_s(data).as_dict()
    elif data.lstrip()[:1] == b'<':
        result = {'format': 'XAdES', **xades.verify(data).as_dict()}
    else:
        raise EInvoiceError('Format non reconnu : PDF signé, conteneur ASiC, XML signé, '
                            'ou document accompagné de sa signature .p7s.')
    log_event(None, 'document_verified', f"{result['format']} : {filename} — "
              f"{'valide' if result['valid'] else 'INVALIDE'}", user, company_id=company.pk,
              sha256=hashlib.sha256(data).hexdigest(), document_name=filename)
    return result

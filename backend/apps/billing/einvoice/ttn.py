"""
Client du web service El Fatoora de TTN (SOAP 1.1, document/literal).

WSDL : ``EfactServiceService`` — opérations ``saveEfact`` (dépôt du XML signé,
en base64) et ``consultEfact`` (statut, référence TTN, XML contre-signé).
L'enveloppe est construite à la main : trois champs suffisent, et cela évite
une dépendance SOAP complète.

Deux familles d'échec, traitées très différemment par l'appelant :

* ``TTNRejected`` — TTN a répondu non (faute SOAP) : définitif, on affiche le
  motif et on attend une correction ;
* ``TTNUnavailable`` — réseau, délai, HTTP 5xx : on ne sait pas si TTN a reçu
  le document. On ne renvoie donc jamais à l'aveugle : on consulte d'abord.
"""
import base64
import hashlib
import logging
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

import requests
from django.conf import settings
from django.core.cache import cache
from lxml import etree

logger = logging.getLogger(__name__)

SOAP_NS = 'http://schemas.xmlsoap.org/soap/envelope/'
SERVICE_NS = 'http://services.elfatoura.tradenet.com.tn/'


class TTNError(Exception):
    pass


class TTNRejected(TTNError):
    """Refus explicite de TTN (définitif)."""


class TTNUnavailable(TTNError):
    """Issue inconnue : réseau, délai dépassé, erreur serveur."""


@dataclass
class Acknowledgment:
    code: str = ''
    message: str = ''


@dataclass
class ConsultItem:
    document_number: str = ''
    submission_id: str = ''
    generated_ref: str = ''
    date_process: str = ''
    xml_content: bytes = b''
    acknowledgments: list = field(default_factory=list)

    @property
    def ref_ttn(self):
        """(référence TTN, QR code CEV) lus dans le XML contre-signé."""
        if not self.xml_content:
            return self.generated_ref, ''
        try:
            root = etree.fromstring(self.xml_content, etree.XMLParser(resolve_entities=False, no_network=True))
        except etree.XMLSyntaxError:
            return self.generated_ref, ''
        ref = root.find('RefTtnVal')
        if ref is None:
            return self.generated_ref, ''
        return (ref.findtext('ReferenceTTN') or self.generated_ref or '').strip(), \
            (ref.findtext('ReferenceCEV') or '').strip()


def _envelope(operation, body):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<soapenv:Envelope xmlns:soapenv="{SOAP_NS}" xmlns:ser="{SERVICE_NS}">'
        '<soapenv:Header/><soapenv:Body>'
        f'<ser:{operation}>{body}</ser:{operation}>'
        '</soapenv:Body></soapenv:Envelope>'
    ).encode('utf-8')


def _local(el):
    return etree.QName(el).localname


def _children(el, name):
    return [c for c in el.iter() if isinstance(c.tag, str) and _local(c) == name]


def _text(el, name):
    found = next((c for c in el if isinstance(c.tag, str) and _local(c) == name), None)
    return (found.text or '').strip() if found is not None else ''


class SoapTTNClient:
    def __init__(self, endpoint, login, password, matricule, timeout=None):
        if not (endpoint and login and password):
            raise TTNError('Accès TTN incomplet : identifiant, mot de passe et adresse du service requis.')
        self.endpoint = endpoint
        self.login = login
        self.password = password
        self.matricule = matricule
        self.timeout = timeout or getattr(settings, 'EINVOICE_TTN_TIMEOUT', 60)

    def _credentials(self):
        return (f'<login>{escape(self.login)}</login><password>{escape(self.password)}</password>'
                f'<matricule>{escape(self.matricule)}</matricule>')

    def _call(self, operation, body):
        try:
            response = requests.post(
                self.endpoint, data=_envelope(operation, self._credentials() + body), timeout=self.timeout,
                headers={'Content-Type': 'text/xml; charset=utf-8', 'SOAPAction': ''})
        except requests.RequestException as exc:
            raise TTNUnavailable(f'TTN injoignable : {exc.__class__.__name__}') from exc
        try:
            root = etree.fromstring(response.content, etree.XMLParser(resolve_entities=False, no_network=True))
        except etree.XMLSyntaxError:
            root = None
        fault = next(iter(_children(root, 'Fault')), None) if root is not None else None
        if fault is not None:
            # JAX-WS renvoie les refus métier en faute soap:Server + HTTP 500 :
            # toute faute SOAP est donc une réponse de TTN, pas une panne.
            raise TTNRejected(_text(fault, 'faultstring') or 'Refus TTN sans motif.')
        if response.status_code >= 500 or root is None:
            raise TTNUnavailable(f'TTN : réponse HTTP {response.status_code}')
        if response.status_code >= 400:
            raise TTNRejected(f'TTN : HTTP {response.status_code}')
        return root

    def save_efact(self, signed_xml):
        body = f'<documentEfact>{base64.b64encode(signed_xml).decode("ascii")}</documentEfact>'
        root = self._call('saveEfact', body)
        returned = next(iter(_children(root, 'return')), None)
        return (returned.text or '').strip() if returned is not None else ''

    def consult_efact(self, document_number=None, submission_id=None):
        criteria = ''
        if document_number:
            criteria += f'<documentNumber>{escape(document_number)}</documentNumber>'
        if submission_id:
            criteria += f'<idSaveEfact>{escape(str(submission_id))}</idSaveEfact>'
        root = self._call('consultEfact', f'<efactCriteria>{criteria}</efactCriteria>')
        items = []
        nodes = _children(root, 'item') or _children(root, 'efactCriteria')
        for node in nodes:
            raw_xml = _text(node, 'xmlContent')
            try:
                xml_content = base64.b64decode(raw_xml) if raw_xml else b''
            except ValueError:
                xml_content = raw_xml.encode()
            items.append(ConsultItem(
                document_number=_text(node, 'documentNumber'),
                submission_id=_text(node, 'idSaveEfact'),
                generated_ref=_text(node, 'generatedRef'),
                date_process=_text(node, 'dateProcess'),
                xml_content=xml_content,
                acknowledgments=[Acknowledgment(_text(a, 'code'), _text(a, 'message'))
                                 for a in _children(node, 'acknowledgment')],
            ))
        return items


class SimulationTTNClient:
    """TTN simulé : contrôle le document comme TTN (schéma + règles) sans rien envoyer.

    Sert aux démonstrations, à la recette et à la mise au point d'un compte
    avant l'accès à la pré-production. Les références portent « SIMULATION ».
    """

    TIMEOUT = 60 * 60 * 24 * 30

    def __init__(self, matricule):
        self.matricule = matricule

    def _key(self, document_number):
        return f'einvoice:sim:{self.matricule}:{document_number}'

    def save_efact(self, signed_xml):
        from .validation import validate_teif
        from .xades import verify

        root = etree.fromstring(signed_xml, etree.XMLParser(resolve_entities=False, no_network=True))
        number = root.findtext('InvoiceBody/Bgm/DocumentIdentifier')
        if cache.get(self._key(number)):
            raise TTNRejected(f'Document {number} déjà déposé.')
        report = validate_teif(signed_xml, signed=True)
        check = verify(signed_xml, trusted_roots=[])
        problems = report.errors + [e for e in check.errors if 'racine' not in e and 'Émetteur' not in e]
        if problems:
            raise TTNRejected(' ; '.join(problems[:5]))
        submission_id = str(int(hashlib.sha256(f'{self.matricule}:{number}'.encode()).hexdigest()[:8], 16))
        cache.set(self._key(number), {'xml': signed_xml, 'id': submission_id}, self.TIMEOUT)
        return submission_id

    def consult_efact(self, document_number=None, submission_id=None):
        stored = cache.get(self._key(document_number)) if document_number else None
        if not stored:
            return []
        reference = f'SIMULATION-{stored["id"]}'
        root = etree.fromstring(stored['xml'], etree.XMLParser(resolve_entities=False, no_network=True))
        ref = etree.Element('RefTtnVal')
        etree.SubElement(ref, 'ReferenceTTN', refID='I-88').text = reference
        etree.SubElement(ref, 'ReferenceCEV').text = base64.b64encode(
            f'SIMULATION {self.matricule} {document_number}'.encode()).decode()
        date = etree.SubElement(etree.SubElement(ref, 'ReferenceDate'), 'DateText',
                                format='ddMMyyHHmm', functionCode='I-37')
        from django.utils import timezone
        date.text = timezone.now().strftime('%d%m%y%H%M')
        signature = root.find('{http://www.w3.org/2000/09/xmldsig#}Signature')
        signature.addprevious(ref)
        return [ConsultItem(document_number=document_number, submission_id=stored['id'],
                            generated_ref=reference,
                            xml_content=etree.tostring(root, xml_declaration=True, encoding='UTF-8'))]


def client_for(config):
    from apps.billing.teif import supplier_identifier

    matricule = supplier_identifier(config.company)
    if config.environment == 'simulation':
        return SimulationTTNClient(matricule)
    endpoints = getattr(settings, 'EINVOICE_TTN_ENDPOINTS', {})
    endpoint = config.ttn_endpoint or endpoints.get(config.environment, '')
    return SoapTTNClient(endpoint, config.ttn_login, config.ttn_password, matricule)

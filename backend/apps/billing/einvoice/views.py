"""API de la facture électronique (préfixe /api/v1/billing/einvoice/)."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.teif import teif_filename
from apps.core.permissions import BASE_PERMISSIONS, CanViewFinancials, IsCompanyAdmin
from apps.core.tenant import get_request_company_id
from . import service, signers, ttn
from .models import EInvoiceConfig, EInvoiceDocument, EInvoiceEvent

MAX_BATCH = 200
MAX_P12_SIZE = 64 * 1024


def _company(request):
    from apps.companies.models import Company
    return get_object_or_404(Company, pk=get_request_company_id(request))


def _invoice(request, pk):
    from apps.billing.models import Invoice
    return get_object_or_404(Invoice.objects.select_related('company', 'contact'),
                             pk=pk, company_id=get_request_company_id(request))


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({'error': str(message)}, status=code)


def config_payload(config):
    return {
        'is_enabled': config.is_enabled,
        'environment': config.environment,
        'ttn_login': config.ttn_login,
        'ttn_password_set': bool(config.ttn_password),
        'ttn_endpoint': config.ttn_endpoint,
        'signer_type': config.signer_type,
        'signer_role': config.signer_role,
        'signature_level': config.signature_level,
        'archive_level': config.archive_level,
        'tsa_provider': config.tsa_provider,
        'tsa_url': config.tsa_url,
        'tsa_username': config.tsa_username,
        'tsa_password_set': bool(config.tsa_password),
        'pkcs11_params': config.pkcs11_params,
        'digigo_base_url': config.digigo_base_url,
        'digigo_client_id': config.digigo_client_id,
        'digigo_client_secret_set': bool(config.digigo_client_secret),
        'digigo_credential_id': config.digigo_credential_id,
        'digigo_redirect_uri': config.digigo_redirect_uri,
        'digigo_jwt_certificate_set': bool(config.digigo_jwt_certificate),
        'certificate': {
            'installed': config.has_certificate,
            'subject': config.cert_subject,
            'issuer': config.cert_issuer,
            'serial': config.cert_serial,
            'not_before': config.cert_not_before,
            'not_after': config.cert_not_after,
            'fingerprint_sha256': config.cert_fingerprint,
            'is_demo': service.DEMO_MARKER in config.cert_subject,
        },
    }


class EInvoiceBaseView(APIView):
    required_features = ['billing.teif']


class ConfigView(EInvoiceBaseView):
    """Lecture (tout utilisateur facturation) et réglage (administrateur)."""

    WRITABLE = ('is_enabled', 'environment', 'ttn_login', 'ttn_endpoint', 'signer_role',
                'signature_level', 'archive_level', 'tsa_provider', 'tsa_url', 'tsa_username', 'signer_type',
                'digigo_base_url', 'digigo_client_id', 'digigo_credential_id', 'digigo_redirect_uri')
    SECRETS = ('ttn_password', 'tsa_password', 'pkcs11_pin', 'digigo_client_secret', 'digigo_jwt_certificate')

    def get_permissions(self):
        extra = [CanViewFinancials()] if self.request.method == 'GET' else [IsCompanyAdmin()]
        return [p() for p in BASE_PERMISSIONS] + extra

    def get(self, request):
        config, _ = EInvoiceConfig.objects.get_or_create(company=_company(request))
        return Response(config_payload(config))

    def patch(self, request):
        config, _ = EInvoiceConfig.objects.get_or_create(company=_company(request))
        data = request.data
        choices = {
            'environment': dict(EInvoiceConfig.ENVIRONMENTS),
            'signature_level': dict(EInvoiceConfig.LEVELS),
            'archive_level': dict(EInvoiceConfig.LEVELS),
            'signer_type': dict(EInvoiceConfig.SIGNER_TYPES),
            'tsa_provider': dict(EInvoiceConfig.TSA_PROVIDERS),
        }
        for name in self.WRITABLE:
            if name not in data:
                continue
            value = data[name]
            if name == 'is_enabled':
                value = value in (True, 'true', '1', 1)
            elif name in choices and value not in choices[name]:
                return _error(f'Valeur invalide pour {name}.')
            else:
                value = (value or '').strip() if isinstance(value, str) else value
            setattr(config, name, value)
        for name in self.SECRETS:
            if data.get(name):
                setattr(config, name, data[name])
        if isinstance(data.get('pkcs11_params'), dict):
            config.pkcs11_params = {k: str(v)[:500] for k, v in data['pkcs11_params'].items()
                                    if k in ('library', 'token_label', 'key_label')}
        levels = [lvl for lvl, _ in EInvoiceConfig.LEVELS]
        if levels.index(config.archive_level) < levels.index(config.signature_level):
            config.archive_level = config.signature_level
        if data.get('digigo_jwt_certificate'):
            from cryptography import x509
            try:
                x509.load_pem_x509_certificate(data['digigo_jwt_certificate'].encode())
            except ValueError:
                return _error('Certificat DigiGo de vérification des jetons : PEM invalide.')
        if config.signature_level != 'B' or config.archive_level != 'B':
            if not config.has_timestamping:
                return _error("Les niveaux T, LT et LTA exigent une autorité d'horodatage "
                              "(URL TSA, ou identifiants DigiGo).")
        if config.environment == 'production' and service.DEMO_MARKER in config.cert_subject:
            return _error('Le certificat de démonstration ne peut pas servir en production : '
                          'installez le certificat TunTrust de la société.')
        config.save()
        return Response(config_payload(config))


class CertificateView(EInvoiceBaseView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        return [p() for p in BASE_PERMISSIONS] + [IsCompanyAdmin()]

    def post(self, request):
        config, _ = EInvoiceConfig.objects.get_or_create(company=_company(request))
        if request.data.get('demo') in (True, 'true', '1'):
            try:
                service.generate_demo_certificate(config)
            except service.EInvoiceError as exc:
                return _error(exc)
            return Response({**config_payload(config), 'warnings': []})
        upload = request.FILES.get('file')
        if upload is None:
            return _error('Fichier .p12 / .pfx requis.')
        if upload.size > MAX_P12_SIZE:
            return _error('Fichier trop volumineux pour un certificat PKCS#12.')
        try:
            warnings = service.install_pkcs12(config, upload.read(), request.data.get('password', ''))
        except signers.SignerError as exc:
            return _error(exc)
        return Response({**config_payload(config), 'warnings': warnings})

    def delete(self, request):
        config = get_object_or_404(EInvoiceConfig, company=_company(request))
        service.remove_certificate(config)
        return Response(config_payload(config))


class ConnectionTestView(EInvoiceBaseView):
    def get_permissions(self):
        return [p() for p in BASE_PERMISSIONS] + [IsCompanyAdmin()]

    def post(self, request):
        config = get_object_or_404(EInvoiceConfig, company=_company(request))
        try:
            client = ttn.client_for(config)
            client.consult_efact(document_number='MIZAN-TEST-CONNEXION')
        except ttn.TTNUnavailable as exc:
            return _error(f'Service TTN injoignable : {exc}', status.HTTP_502_BAD_GATEWAY)
        except ttn.TTNError as exc:
            return _error(f'TTN a refusé la connexion : {exc}')
        return Response({'ok': True, 'environment': config.environment})


def _document_payload(doc):
    return {'id': doc.id, 'kind': doc.kind, 'kind_label': doc.get_kind_display(), 'version': doc.version,
            'sha256': doc.sha256, 'size': doc.size, 'signature_level': doc.signature_level,
            'created_at': doc.created_at, 'retain_until': doc.retain_until}


def invoice_payload(invoice):
    events = EInvoiceEvent.objects.filter(invoice=invoice).order_by('-created_at', '-id')[:100]
    documents = EInvoiceDocument.objects.filter(invoice=invoice).order_by('-created_at', '-id')
    return {
        'invoice_id': invoice.id,
        'invoice_number': invoice.invoice_number,
        'status': invoice.ttn_status,
        'status_label': invoice.get_ttn_status_display(),
        'reference': invoice.ttn_reference,
        'submission_id': invoice.ttn_submission_id,
        'submitted_at': invoice.ttn_submitted_at,
        'validated_at': invoice.ttn_validated_at,
        'attempts': invoice.ttn_attempts,
        'rejection_reason': invoice.ttn_rejection_reason,
        'has_qr_code': bool(invoice.ttn_qr_code),
        'can_submit': invoice.ttn_status in ('not_submitted', 'rejected', 'submitting')
        and invoice.status != 'draft' and bool(invoice.invoice_number),
        'documents': [_document_payload(d) for d in documents],
        'events': [{'id': e.id, 'kind': e.kind, 'kind_label': e.get_kind_display(), 'message': e.message,
                    'actor_name': e.actor_name, 'cert_serial': e.cert_serial, 'created_at': e.created_at}
                   for e in events],
    }


class InvoiceStatusView(EInvoiceBaseView):
    def get_permissions(self):
        return [p() for p in BASE_PERMISSIONS] + [CanViewFinancials()]

    def get(self, request, pk):
        return Response(invoice_payload(_invoice(request, pk)))


class InvoicePreviewView(InvoiceStatusView):
    """WYSIWYS : ce qui sera signé, relu depuis le XML, et son empreinte."""

    def get(self, request, pk):
        invoice = _invoice(request, pk)
        try:
            prepared = service.prepare(invoice)
        except service.EInvoiceError as exc:
            return _error(exc)
        service.log_event(invoice, 'previewed', '', request.user, document_hash=prepared.sha256)
        return Response(prepared.as_dict())


class InvoiceSubmitView(InvoiceStatusView):
    def post(self, request, pk):
        invoice = _invoice(request, pk)
        document_hash = request.data.get('document_hash')
        if not document_hash and invoice.ttn_status != 'submitting':
            return _error("Confirmez l'aperçu avant de signer (empreinte du document manquante).")
        try:
            invoice, outcome = service.submit(invoice.pk, request.user, expected_hash=document_hash)
        except service.RemoteAuthorizationRequired as exc:
            return Response({'outcome': 'redirect', 'redirect_url': exc.url, **invoice_payload(invoice)})
        except service.EInvoiceError as exc:
            return _error(exc)
        if outcome == 'retry':
            from apps.billing.tasks import einvoice_deliver
            einvoice_deliver.apply_async((invoice.pk,), countdown=60)
        invoice.refresh_from_db()
        return Response({'outcome': outcome, **invoice_payload(invoice)})


class DigigoCompleteView(EInvoiceBaseView):
    """Retour de DigiGo : le front transmet le jeton reçu sur l'URL de retour."""

    def get_permissions(self):
        return [p() for p in BASE_PERMISSIONS] + [CanViewFinancials()]

    def post(self, request):
        token = (request.data.get('token') or '').strip()
        if not token:
            return _error('Jeton DigiGo manquant.')
        try:
            invoice, outcome = service.complete_remote_signing(_company(request), request.user, token)
        except service.EInvoiceError as exc:
            return _error(exc)
        if outcome == 'retry':
            from apps.billing.tasks import einvoice_deliver
            einvoice_deliver.apply_async((invoice.pk,), countdown=60)
        invoice.refresh_from_db()
        return Response({'outcome': outcome, **invoice_payload(invoice)})


class InvoiceRefreshView(InvoiceStatusView):
    def post(self, request, pk):
        invoice = _invoice(request, pk)
        try:
            invoice, outcome = service.refresh(invoice.pk, request.user)
        except service.EInvoiceError as exc:
            return _error(exc, status.HTTP_502_BAD_GATEWAY)
        invoice.refresh_from_db()
        return Response({'outcome': outcome, **invoice_payload(invoice)})


class DocumentDownloadView(InvoiceStatusView):
    def get(self, request, pk, doc_id):
        invoice = _invoice(request, pk)
        doc = get_object_or_404(EInvoiceDocument, pk=doc_id, invoice=invoice)
        service.log_event(invoice, 'downloaded', f'{doc.get_kind_display()} v{doc.version}', request.user,
                          document=doc)
        suffix = {'signed': '_signe', 'ttn': '_TTN', 'archive': f'_archive_v{doc.version}'}[doc.kind]
        response = HttpResponse(doc.content.encode('utf-8'), content_type='application/xml; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{teif_filename(invoice, suffix)}"'
        response['X-Content-SHA256'] = doc.sha256
        return response


class DocumentVerifyView(InvoiceStatusView):
    def get(self, request, pk, doc_id):
        invoice = _invoice(request, pk)
        doc = get_object_or_404(EInvoiceDocument, pk=doc_id, invoice=invoice)
        result = service.verify_document(doc)
        service.log_event(invoice, 'verified', 'Signature valide' if result['valid'] else 'Signature INVALIDE',
                          request.user, document=doc)
        return Response(result)


class BatchSubmitView(EInvoiceBaseView):
    """Dépôt en lot avec le cachet de la société (sans aperçu individuel)."""

    def get_permissions(self):
        return [p() for p in BASE_PERMISSIONS] + [IsCompanyAdmin()]

    def post(self, request):
        from apps.billing.models import Invoice
        from apps.billing.tasks import einvoice_submit

        ids = request.data.get('invoice_ids') or []
        if not isinstance(ids, list) or not ids:
            return _error('Liste de factures requise.')
        if len(ids) > MAX_BATCH:
            return _error(f'{MAX_BATCH} factures au plus par lot.')
        company = _company(request)
        try:
            config = service.get_config(company)
        except service.EInvoiceError as exc:
            return _error(exc)
        if config.signer_type == 'digigo':
            return _error('Le dépôt en lot exige un cachet serveur (.p12 ou HSM) : DigiGo demande '
                          'une autorisation du signataire pour chaque facture.')
        eligible = list(Invoice.objects.filter(
            company=company, pk__in=ids, ttn_status__in=('not_submitted', 'rejected'),
        ).exclude(status__in=('draft', 'cancelled')).exclude(invoice_number=None).values_list('pk', flat=True))
        for invoice_id in eligible:
            einvoice_submit.delay(invoice_id, request.user.pk)
        return Response({'queued': len(eligible), 'skipped': len(set(map(str, ids)) - set(map(str, eligible)))},
                        status=status.HTTP_202_ACCEPTED)


class SignedPdfView(InvoiceStatusView):
    """PDF de la facture signé en PAdES (révision incrémentale du PDF habituel)."""

    def get(self, request, pk):
        invoice = _invoice(request, pk)
        try:
            pdf, filename = service.signed_invoice_pdf(invoice, request.user)
        except service.EInvoiceError as exc:
            return _error(exc)
        response = HttpResponse(pdf, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


class DocumentSignView(EInvoiceBaseView):
    """Signature d'un document quelconque : CAdES détaché (.p7s) ou ASiC-S (.asics)."""

    parser_classes = [MultiPartParser, FormParser]

    def get_permissions(self):
        return [p() for p in BASE_PERMISSIONS] + [CanViewFinancials()]

    def post(self, request):
        upload = request.FILES.get('file')
        if upload is None:
            return _error('Fichier requis.')
        if upload.size > service.MAX_DOCUMENT_SIZE:
            return _error('Document trop volumineux (20 Mo au plus).')
        try:
            content, filename = service.sign_document(_company(request), upload.name, upload.read(),
                                                      request.data.get('format', 'asic'), request.user)
        except service.EInvoiceError as exc:
            return _error(exc)
        content_type = 'application/vnd.etsi.asic-s+zip' if filename.endswith('.asics') \
            else 'application/pkcs7-signature'
        response = HttpResponse(content, content_type=content_type)
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


class DocumentVerifyAnyView(EInvoiceBaseView):
    """Vérification d'un document signé (PAdES, ASiC-S, XAdES, ou CAdES + document)."""

    parser_classes = [MultiPartParser, FormParser]

    def get_permissions(self):
        return [p() for p in BASE_PERMISSIONS] + [CanViewFinancials()]

    def post(self, request):
        upload = request.FILES.get('file')
        if upload is None:
            return _error('Fichier requis.')
        if upload.size > service.MAX_DOCUMENT_SIZE:
            return _error('Document trop volumineux (20 Mo au plus).')
        signature = request.FILES.get('signature')
        try:
            result = service.verify_any(_company(request), upload.name, upload.read(),
                                        signature.read() if signature else None, request.user)
        except service.EInvoiceError as exc:
            return _error(exc)
        return Response(result)

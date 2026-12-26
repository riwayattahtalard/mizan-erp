from django.utils import timezone
from rest_framework import viewsets, status, filters
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from apps.core.permissions import BASE_PERMISSIONS, HasModuleAccess
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend

from apps.core.mixins import CompanyFilterMixin, PeriodLockedDeleteMixin
from apps.approvals import engine as approvals_engine
from apps.approvals.serializers import ApprovalRequestSerializer
from apps.core.tenant import get_request_company_id
from apps.core.utils import ActivityLogger

from .models import (
    ArticleSupplier, PurchaseInvoice, PurchaseInvoiceItem, SupplierPayment,
    PurchaseOrder,
)
from .serializers import (
    ArticleSupplierSerializer, PurchaseInvoiceSerializer, SupplierPaymentSerializer,
    PurchaseOrderSerializer,
)


class ArticleSupplierViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Articles achetables par fournisseur (avec coût)."""
    serializer_class = ArticleSupplierSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['article', 'supplier', 'is_preferred']
    search_fields = ['article__name', 'supplier__name', 'supplier_reference']

    def get_queryset(self):
        qs = ArticleSupplier.objects.select_related('article', 'supplier')
        company_id = get_request_company_id(self.request)
        return qs.filter(company_id=company_id) if company_id else qs.none()


class PurchaseInvoiceViewSet(PeriodLockedDeleteMixin, CompanyFilterMixin, viewsets.ModelViewSet):
    """Factures d'achat fournisseur."""
    serializer_class = PurchaseInvoiceSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['supplier', 'status']
    search_fields = ['invoice_number', 'supplier__name']
    ordering = ['-invoice_date']

    def get_queryset(self):
        qs = PurchaseInvoice.objects.select_related('supplier').prefetch_related('line_items__article', 'payments')
        company_id = get_request_company_id(self.request)
        return qs.filter(company_id=company_id) if company_id else qs.none()

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        invoice = serializer.save(company_id=company_id, created_by=self.request.user)
        ActivityLogger.log_purchase_invoice_created(
            user=self.request.user, company=invoice.company, invoice=invoice, request=self.request,
        )

    @action(detail=True, methods=['post'])
    def record_payment(self, request, pk=None):
        """Enregistre un règlement sur cette facture d'achat."""
        invoice = self.get_object()
        amount = request.data.get('amount')
        if not amount:
            return Response({'error': 'Montant requis.'}, status=status.HTTP_400_BAD_REQUEST)
        payment = SupplierPayment.objects.create(
            company_id=invoice.company_id,
            supplier=invoice.supplier,
            purchase_invoice=invoice,
            amount=amount,
            payment_method=request.data.get('payment_method', 'bank_transfer'),
            payment_date=request.data.get('payment_date') or timezone.now().date(),
            reference=request.data.get('reference', ''),
            notes=request.data.get('notes', ''),
            recorded_by=request.user,
            withholding_rate=request.data.get('withholding_rate') or 0,
            withholding_amount=request.data.get('withholding_amount') or 0,
        )
        invoice.refresh_from_db()
        return Response({
            'payment': SupplierPaymentSerializer(payment).data,
            'invoice': PurchaseInvoiceSerializer(invoice).data,
        })

    @action(detail=True, methods=['get'],
            url_path='payments/(?P<payment_id>[0-9]+)/certificate')
    def withholding_certificate(self, request, pk=None, payment_id=None):
        """
        Certificat de retenue à la source d'un règlement fournisseur : la
        société (payeur) le remet au fournisseur et reverse la retenue au
        Trésor (compte 4362).
        """
        from django.http import HttpResponse
        from apps.fiscal.services import FiscalService

        invoice = self.get_object()
        try:
            payment = invoice.payments.get(pk=payment_id)
        except SupplierPayment.DoesNotExist:
            return Response({'error': 'Règlement introuvable.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            pdf_content, filename = FiscalService.generate_supplier_certificate_pdf(payment)
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        response = HttpResponse(pdf_content, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


class PurchaseOrderViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Bons de commande fournisseur (cycle brouillon → envoyé → reçu → facturé)."""
    serializer_class = PurchaseOrderSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['supplier', 'status']
    search_fields = ['order_number', 'supplier__name']
    ordering = ['-order_date']

    def get_queryset(self):
        qs = PurchaseOrder.objects.select_related('supplier', 'converted_invoice').prefetch_related('line_items__article')
        company_id = get_request_company_id(self.request)
        return qs.filter(company_id=company_id) if company_id else qs.none()

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        order = serializer.save(company_id=company_id, created_by=self.request.user)
        ActivityLogger.log_purchase_order_created(
            user=self.request.user, company=order.company, order=order, request=self.request,
        )

    @action(detail=True, methods=['post'])
    def mark_sent(self, request, pk=None):
        """Envoie la commande au fournisseur — après validation si un circuit l'exige.

        C'est ici, et non à la création du brouillon, qu'est le point de
        contrôle : c'est l'envoi qui engage la société. Sans politique de
        validation configurée, ``submit`` ne renvoie rien et la commande part
        immédiatement, comme avant.
        """
        order = self.get_object()
        if order.status != 'draft':
            return Response(PurchaseOrderSerializer(order).data)

        approval = approvals_engine.submit(order, user=request.user)
        if approval is not None:
            return Response(
                {
                    'order': PurchaseOrderSerializer(order).data,
                    'approval': ApprovalRequestSerializer(
                        approval, context={'request': request}).data,
                },
                status=status.HTTP_202_ACCEPTED,
            )

        order.status = 'sent'
        order.save()
        return Response(PurchaseOrderSerializer(order).data)

    @action(detail=True, methods=['post'])
    def receive(self, request, pk=None):
        """Réceptionne la commande (quantités reçues = commandées par défaut)."""
        order = self.get_object()
        if order.status in ('invoiced', 'cancelled'):
            return Response({'error': 'Commande déjà facturée ou annulée.'}, status=status.HTTP_400_BAD_REQUEST)
        received = {str(r.get('id')): r.get('received_quantity') for r in request.data.get('items', [])}
        for it in order.line_items.all():
            it.received_quantity = received.get(str(it.id), it.quantity) or it.quantity
            it.save()
        order.status = 'received'
        order.received_at = timezone.now()
        order.save()
        order.refresh_from_db()
        return Response(PurchaseOrderSerializer(order).data)

    @action(detail=True, methods=['post'])
    def convert_to_invoice(self, request, pk=None):
        order = self.get_object()
        try:
            invoice = order.convert_to_invoice(user=request.user)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        order.refresh_from_db()
        return Response({
            'order': PurchaseOrderSerializer(order).data,
            'invoice_id': invoice.id, 'invoice_number': invoice.invoice_number,
        })

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        order = self.get_object()
        if order.status != 'invoiced':
            order.status = 'cancelled'
            order.save()
            # Une validation laissée ouverte sur une commande annulée
            # encombrerait la file des approbateurs d'une décision sans objet.
            approvals_engine.cancel_for(order, request.user)
        return Response(PurchaseOrderSerializer(order).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def supplier_unpaid(request):
    """Impayés fournisseurs : factures d'achat avec un reste dû, groupées par fournisseur."""
    from apps.core.money import to_millime
    from decimal import Decimal
    ZERO = Decimal('0.000')

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

    inv = PurchaseInvoice.objects.filter(
        company_id=company_id, remaining_amount__gt=0,
    ).exclude(status='cancelled').select_related('supplier').order_by('supplier__name', 'invoice_date')

    if request.query_params.get('supplier'):
        inv = inv.filter(supplier_id=request.query_params['supplier'])

    today = timezone.now().date()
    groups, grand_total, grand_count = {}, ZERO, 0
    for i in inv:
        remaining = to_millime(i.remaining_amount)
        overdue = (today - i.due_date).days if i.due_date else 0
        g = groups.setdefault(i.supplier_id, {
            'supplier_id': i.supplier_id, 'supplier': i.supplier.name if i.supplier else '—',
            'invoices': [], 'total': ZERO, 'count': 0,
        })
        g['invoices'].append({
            'id': i.id, 'invoice_number': i.invoice_number, 'invoice_date': i.invoice_date,
            'due_date': i.due_date, 'total': to_millime(i.total_amount), 'paid': to_millime(i.paid_amount),
            'remaining': remaining, 'status': i.status, 'overdue_days': overdue if overdue > 0 else 0,
        })
        g['total'] = to_millime(g['total'] + remaining)
        g['count'] += 1
        grand_total = to_millime(grand_total + remaining)
        grand_count += 1

    rows = sorted(groups.values(), key=lambda r: -r['total'])
    return Response({
        'rows': rows, 'as_of': today,
        'totals': {'count': grand_count, 'remaining': grand_total},
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def ocr_extract(request):
    """
    Extraction d'une facture fournisseur (PDF ou photo) — 100 % local.

    Body : multipart avec ``file``. Retourne les champs détectés (n°, date,
    matricule fiscal, HT/TVA/timbre/TTC, taux déduit), le fournisseur
    rapproché (matricule ou nom) et la méthode utilisée
    (``pdf-text`` | ``ocr`` | ``none``).
    """
    from .ocr import extract_text, match_supplier, parse_invoice_text, tesseract_available

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

    upload = request.FILES.get('file')
    if not upload:
        return Response({'error': 'Aucun fichier reçu.'}, status=status.HTTP_400_BAD_REQUEST)
    if upload.size > 15 * 1024 * 1024:
        return Response({'error': 'Fichier trop volumineux (max 15 Mo).'},
                        status=status.HTTP_400_BAD_REQUEST)

    try:
        text, method = extract_text(upload.read(), upload.name)
    except Exception:
        return Response({'error': "Fichier illisible (PDF ou image attendu)."},
                        status=status.HTTP_400_BAD_REQUEST)

    if method == 'none' or not text.strip():
        # Scan/photo sans OCR disponible : message actionnable.
        return Response({
            'error': ("Aucun texte détecté. Ce document semble scanné et l'OCR "
                      "n'est pas installé sur le serveur (paquets tesseract-ocr "
                      "et tesseract-ocr-fra)."),
            'tesseract_available': tesseract_available(),
        }, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

    fields = parse_invoice_text(text)
    supplier = match_supplier(text, fields.get('tax_id'), company_id)
    return Response({
        'method': method,
        'fields': fields,
        'supplier': {'id': supplier.id, 'name': supplier.name} if supplier else None,
        'text_excerpt': text[:1200],
    })

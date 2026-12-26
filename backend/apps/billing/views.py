# backend/apps/billing/views.py
from django.db.models import Q, Sum, Count
from django.utils import timezone
from django.http import HttpResponse
from rest_framework import filters, viewsets, status
from rest_framework.decorators import action, api_view, permission_classes
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from decimal import Decimal

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, CanViewFinancials, HasModuleAccess
from apps.core.tenant import get_request_company_id
from apps.core.utils import ActivityLogger
from .models import (
    Invoice, InvoiceItem, Payment, SalesOrder, SalesOrderItem, RecurringInvoice,
    _to_decimal, signed_amount,
)
from apps.fiscal.models import TaxRate
from .serializers import (
    InvoiceListSerializer, InvoiceDetailSerializer, InvoiceCreateUpdateSerializer,
    InvoiceItemSerializer, PaymentSerializer, PaymentCreateSerializer,
    TaxRateSerializer, InvoiceStatsSerializer,
    SalesOrderListSerializer, SalesOrderDetailSerializer, SalesOrderCreateUpdateSerializer,
    SalesOrderConvertSerializer, RecurringInvoiceSerializer
)
from .services import InvoiceService, SalesOrderService
from apps.fiscal.services import FiscalService

import logging

logger = logging.getLogger(__name__)


class InvoiceViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """ViewSet for managing invoices"""
    
    permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
    filterset_fields = ['status', 'contact', 'invoice_date', 'due_date']
    search_fields = ['invoice_number', 'contact__name', 'contact__company_name', 'notes']
    ordering_fields = ['invoice_number', 'invoice_date', 'due_date', 'total_amount', 'status', 'contact__name', 'created_at']
    ordering = ['-invoice_date', '-created_at']
    
    def get_queryset(self):
        """Filter invoices by company"""
        company_id = get_request_company_id(self.request)
        queryset = Invoice.objects.filter(company_id=company_id)
        
        # Add filters
        status_filter = self.request.query_params.get('status')
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        
        # Date filters
        date_from = self.request.query_params.get('date_from')
        date_to = self.request.query_params.get('date_to')
        if date_from:
            queryset = queryset.filter(invoice_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(invoice_date__lte=date_to)
        
        # Overdue filter
        if self.request.query_params.get('overdue') == 'true':
            today = timezone.now().date()
            queryset = queryset.filter(
                due_date__lt=today,
                status__in=['open', 'partially_paid']
            )

        # Factures générées par l'app uniquement (numérotation séquentielle
        # NN/NNNNNN). Exclut les factures importées d'Odoo (ex. ACME-CUST.IN/...,
        # dates orphelines 1999) — utilisé par la facturation des passages pour
        # ne proposer que des factures "saines" auxquelles ajouter des passages.
        if self.request.query_params.get('app_numbering') == 'true':
            queryset = queryset.filter(
                is_archived=False, invoice_number__regex=r'^[0-9]{2}/[0-9]{6}$',
            )

        return queryset.select_related('contact', 'currency', 'assigned_user').prefetch_related('line_items', 'payments')
    
    def get_serializer_class(self):
        """Return appropriate serializer based on action"""
        if self.action == 'list':
            return InvoiceListSerializer
        elif self.action in ['create', 'update', 'partial_update']:
            return InvoiceCreateUpdateSerializer
        else:
            return InvoiceDetailSerializer
    
    def perform_create(self, serializer):
        """Set company when creating invoice"""
        company_id = get_request_company_id(self.request)
        invoice = serializer.save(company_id=company_id)
        ActivityLogger.log_invoice_created(
            user=self.request.user, company=invoice.company, invoice=invoice, request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        """Seuls les brouillons (sans numéro légal) peuvent être supprimés."""
        invoice = self.get_object()
        if invoice.invoice_number:
            return Response({
                'error': "Une facture validée ne peut pas être supprimée "
                         "(continuité de la numérotation légale). "
                         "Annulez-la ou créez un avoir."
            }, status=status.HTTP_400_BAD_REQUEST)
        company = invoice.company
        label = invoice.invoice_number or f'draft #{invoice.pk}'
        response = super().destroy(request, *args, **kwargs)
        ActivityLogger.log_invoice_deleted(
            user=request.user, company=company, label=label, request=request,
        )
        return response

    @action(detail=True, methods=['post'])
    def create_credit_note(self, request, pk=None):
        """
        Émet un avoir (note de crédit) sur la facture — la seule façon légale de
        corriger ou d'annuler une facture émise.

        Corps optionnel :

        - ``items`` : ``[{"item": <id de ligne>, "quantity": "2.000"}, …]`` pour
          un avoir **partiel** (retour de marchandise, remise accordée après
          coup, erreur sur une ligne). Absent ⇒ avoir **total**.
        - ``reason`` : motif, repris dans les notes de l'avoir.

        L'avoir ne porte jamais le droit de timbre (non restituable) et le
        cumul des avoirs ne peut pas dépasser le total TTC hors timbre.
        """
        from django.db import transaction
        from rest_framework.exceptions import ValidationError as DRFValidationError

        invoice = self.get_object()
        if invoice.document_type != 'invoice':
            return Response({'error': "Un avoir ne peut pas être créé depuis un autre avoir."},
                            status=status.HTTP_400_BAD_REQUEST)
        if invoice.status == 'draft':
            return Response({'error': "Un brouillon se corrige directement : il n'a pas "
                                      "encore de numéro légal, donc rien à contrepasser."},
                            status=status.HTTP_400_BAD_REQUEST)
        if invoice.status == 'cancelled':
            return Response({'error': "Cette facture est déjà annulée."},
                            status=status.HTTP_400_BAD_REQUEST)

        source_lines = {line.id: line for line in invoice.line_items.all()}
        if not source_lines:
            return Response({'error': "Facture sans ligne : rien à avoirer."},
                            status=status.HTTP_400_BAD_REQUEST)

        raw_items = request.data.get('items') or []
        if raw_items:
            selected = []
            for entry in raw_items:
                try:
                    line = source_lines[int(entry.get('item'))]
                except (TypeError, ValueError, KeyError):
                    return Response({'error': "Ligne inconnue sur cette facture."},
                                    status=status.HTTP_400_BAD_REQUEST)
                quantity = _to_decimal(entry.get('quantity', line.quantity))
                if quantity <= 0:
                    continue
                if quantity > line.quantity:
                    return Response({'error': f"Quantité avoirée ({quantity}) supérieure à la "
                                              f"ligne d'origine ({line.quantity})."},
                                    status=status.HTTP_400_BAD_REQUEST)
                selected.append((line, quantity))
            if not selected:
                return Response({'error': "Aucune ligne à avoirer."},
                                status=status.HTTP_400_BAD_REQUEST)
        else:
            selected = [(line, line.quantity) for line in source_lines.values()]

        reason = (request.data.get('reason') or '').strip()
        note = f"Avoir sur facture {invoice.invoice_number}"
        if reason:
            note = f"{note} — {reason}"

        today = timezone.now().date()
        with transaction.atomic():
            credit_note = Invoice.objects.create(
                company=invoice.company,
                contact=invoice.contact,
                document_type='credit_note',
                reversed_invoice=invoice,
                status='open',
                invoice_date=today,
                due_date=today,
                currency=invoice.currency,
                stamp_duty=Decimal('0.000'),  # pas de timbre fiscal sur un avoir
                sales_team=invoice.sales_team,
                assigned_user=invoice.assigned_user,
                project=invoice.project,      # l'avoir diminue aussi le CA du chantier
                notes=note,
            )
            for line, quantity in selected:
                InvoiceItem.objects.create(
                    invoice=credit_note,
                    article=line.article,
                    description=line.description,
                    quantity=quantity,
                    unit_price=line.unit_price,
                    discount_percent=line.discount_percent,
                    tax_rate=line.tax_rate,
                    fodec_rate=line.fodec_rate,
                    apply_fodec=line.apply_fodec,
                    sequence=line.sequence,
                )
            credit_note.refresh_from_db()
            invoice.refresh_from_db()

            # Garde-fou : on ne rembourse pas plus que ce qui a été facturé.
            # L'exception annule la transaction, avoir compris.
            overflow = invoice.credited_amount - invoice.creditable_base()
            if overflow > Decimal('0.001'):
                raise DRFValidationError({
                    'error': f"Le cumul des avoirs dépasserait la facture de {overflow:.3f} DT. "
                             f"Restant avoirable : "
                             f"{invoice.creditable_base() - (invoice.credited_amount - credit_note.total_amount):.3f} DT."
                })

        ActivityLogger.log_invoice_credit_note(
            user=request.user, company=invoice.company,
            invoice=invoice, credit_note=credit_note, request=request,
        )
        return Response(InvoiceDetailSerializer(credit_note, context={'request': request}).data,
                        status=status.HTTP_201_CREATED)

    def _email_invoice(self, invoice):
        """Envoie la facture (PDF joint) au client. Retourne (ok, message)."""
        from apps.core.emailing import send_company_email, EmailNotConfigured

        to = (invoice.contact.email or '').strip() if invoice.contact_id else ''
        if not to:
            return False, "Le client n'a pas d'adresse email."

        pdf_content, filename = InvoiceService.generate_pdf(invoice)
        if not pdf_content:
            return False, "Échec de la génération du PDF."

        company_name = invoice.company.legal_name or invoice.company.name
        subject = f"Facture {invoice.invoice_number} — {company_name}"
        body = (
            f"Bonjour,\n\n"
            f"Veuillez trouver ci-joint la facture {invoice.invoice_number} "
            f"du {invoice.invoice_date.strftime('%d/%m/%Y')} "
            f"d'un montant de {invoice.total_amount} DT.\n\n"
            f"Cordialement,\n{company_name}"
        )
        try:
            send_company_email(invoice.company, to, subject, body,
                               attachments=[(filename, pdf_content, 'application/pdf')])
        except EmailNotConfigured as exc:
            return False, str(exc)
        except Exception as exc:
            return False, f"Envoi impossible : {exc}"
        return True, f"Facture envoyée à {to}."

    @action(detail=True, methods=['post'])
    def send(self, request, pk=None):
        """Valide la facture (numéro légal) puis l'envoie par email au client."""
        invoice = self.get_object()

        if invoice.status != 'draft':
            return Response({
                'error': 'Invoice can only be sent when in draft status'
            }, status=status.HTTP_400_BAD_REQUEST)

        invoice.status = 'open'
        invoice.sent_at = timezone.now()
        invoice.save()

        # Le passage draft -> open déclenche l'attribution du numéro légal :
        # c'est la validation de la facture.
        ActivityLogger.log_invoice_validated(
            user=request.user, company=invoice.company, invoice=invoice, request=request,
        )

        # Envoi email — uniquement sur ce clic explicite, jamais automatique.
        emailed, email_message = self._email_invoice(invoice)

        return Response({
            'message': 'Invoice sent successfully',
            'sent_at': invoice.sent_at,
            'emailed': emailed,
            'email_message': email_message,
        })

    @action(detail=True, methods=['post'])
    def validate(self, request, pk=None):
        """Valide la facture (brouillon -> ouverte) SANS envoi email.

        Le passage draft -> open déclenche l'attribution du numéro légal :
        c'est la confirmation de la facture. L'envoi email reste une action
        séparée et manuelle (action `email`).
        """
        invoice = self.get_object()

        if invoice.status != 'draft':
            return Response({
                'error': 'Seule une facture en brouillon peut être confirmée.'
            }, status=status.HTTP_400_BAD_REQUEST)

        invoice.status = 'open'
        invoice.save()

        ActivityLogger.log_invoice_validated(
            user=request.user, company=invoice.company, invoice=invoice, request=request,
        )

        return Response({
            'message': 'Facture confirmée',
            'invoice_number': invoice.invoice_number,
        })

    @action(detail=True, methods=['post'], url_path='email')
    def email(self, request, pk=None):
        """(Ré)envoie par email une facture déjà validée (PDF joint)."""
        invoice = self.get_object()
        if invoice.status == 'draft':
            return Response({'error': "Validez d'abord la facture (bouton Envoyer)."},
                            status=status.HTTP_400_BAD_REQUEST)
        emailed, email_message = self._email_invoice(invoice)
        if not emailed:
            return Response({'error': email_message}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'message': email_message, 'emailed': True})

    @action(detail=True, methods=['get'])
    def teif(self, request, pk=None):
        """XML TEIF v1.8.8 (non signé) de la facture — conformité El Fatoora.

        Utilisé pour vérifier la conversion et, à terme, pour les tests de
        pré-production TTN. ?validate=false pour ignorer le contrôle des
        matricules (aperçu pendant la mise en conformité des données).
        """
        from apps.billing.teif import generate_teif_xml, teif_filename, TeifError

        invoice = self.get_object()
        validate_ids = request.query_params.get('validate') != 'false'
        try:
            xml = generate_teif_xml(invoice, validate_ids=validate_ids)
        except TeifError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        response = HttpResponse(xml, content_type='application/xml; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{teif_filename(invoice)}"'
        return response

    MONTH_FIELDS = ['january', 'february', 'march', 'april', 'may', 'june', 'july',
                    'august', 'september', 'october', 'november', 'december']
    MONTH_NAMES_FR = ['JANVIER', 'FÉVRIER', 'MARS', 'AVRIL', 'MAI', 'JUIN', 'JUILLET',
                      'AOÛT', 'SEPTEMBRE', 'OCTOBRE', 'NOVEMBRE', 'DÉCEMBRE']

    @action(detail=False, methods=['post'], url_path='generate-monthly')
    def generate_monthly(self, request):
        """Facturation mensuelle des conventions : un brouillon par client.

        Body : {year, month, dry_run?, tax_rate?}. Pour chaque client ayant une
        convention active avec des passages ce mois-là, crée UNE facture
        brouillon (une ligne par convention : passages × prix de l'article).
        Idempotent via un marqueur [CONV AAAA-MM] dans les notes.
        """
        import calendar
        from datetime import date as ddate, timedelta
        from apps.contacts.models import Convention
        from apps.core.money import get_tnd_currency
        from apps.core.tenant import get_request_company_id

        try:
            year = int(request.data.get('year'))
            month = int(request.data.get('month'))
            assert 1 <= month <= 12 and 2000 <= year <= 2100
        except (TypeError, ValueError, AssertionError):
            return Response({'error': 'Période invalide (year, month requis).'},
                            status=status.HTTP_400_BAD_REQUEST)
        dry_run = bool(request.data.get('dry_run'))
        try:
            tax_rate = Decimal(str(request.data.get('tax_rate', '0.19')))
        except Exception:
            tax_rate = Decimal('0.19')

        company_id = get_request_company_id(request)
        month_field = self.MONTH_FIELDS[month - 1]
        month_label = f"{self.MONTH_NAMES_FR[month - 1]} {year}"
        marker = f"[CONV {year}-{month:02d}]"
        month_start = ddate(year, month, 1)
        month_end = ddate(year, month, calendar.monthrange(year, month)[1])

        conventions = (Convention.objects
                       .filter(company_id=company_id, **{f'{month_field}__gt': 0})
                       .filter(Q(date_start__isnull=True) | Q(date_start__lte=month_end))
                       .filter(Q(date_end__isnull=True) | Q(date_end__gte=month_start))
                       .select_related('contact', 'article'))

        by_contact = {}
        for conv in conventions:
            by_contact.setdefault(conv.contact, []).append(conv)

        already = set(Invoice.objects.filter(
            company_id=company_id, notes__contains=marker).values_list('contact_id', flat=True))
        # Clients dont des passages du mois sont déjà facturés un par un
        # (Passages à facturer) : la convention les facturerait une seconde fois.
        from apps.scheduling.models import Appointment
        passages_factures = set(Appointment.objects.filter(
            company_id=company_id, date__range=(month_start, month_end),
            invoice__isnull=False,
        ).exclude(invoice__status='cancelled').values_list('client_id', flat=True))

        currency = get_tnd_currency()
        preview, skipped_existing, skipped_no_price = [], 0, []
        skipped_passages_invoiced = []
        created_ids = []

        for contact, convs in by_contact.items():
            if contact.id in already:
                skipped_existing += 1
                continue
            if contact.id in passages_factures:
                skipped_passages_invoiced.append(contact.name)
                continue
            lines = []
            for conv in convs:
                qty = getattr(conv, month_field) or 0
                if qty <= 0:
                    continue
                if not conv.article or not conv.article.sale_price:
                    skipped_no_price.append(contact.name)
                    continue
                unit = conv.article.sale_price
                lines.append({
                    'article': conv.article, 'quantity': Decimal(qty),
                    'unit_price': unit, 'total_ht': (Decimal(qty) * unit).quantize(Decimal('0.001')),
                    'description': f"{conv.article.name} — {month_label}",
                })
            if not lines:
                continue
            total_ht = sum(l['total_ht'] for l in lines)
            preview.append({
                'contact_id': contact.id, 'contact': contact.name,
                'lines': [{'description': l['description'], 'quantity': str(l['quantity']),
                           'unit_price': str(l['unit_price']), 'total_ht': str(l['total_ht'])} for l in lines],
                'total_ht': str(total_ht),
            })

            if not dry_run:
                invoice = Invoice.objects.create(
                    company_id=company_id, contact=contact, currency=currency,
                    status='draft', invoice_date=month_end,
                    due_date=month_end + timedelta(days=30),
                    notes=f"Facturation convention {month_label} {marker}",
                )
                for seq, l in enumerate(lines, 1):
                    InvoiceItem.objects.create(
                        invoice=invoice, article=l['article'], description=l['description'],
                        quantity=l['quantity'], unit_price=l['unit_price'],
                        tax_rate=tax_rate, sequence=seq,
                    )
                created_ids.append(invoice.id)

        return Response({
            'period': f'{year}-{month:02d}',
            'dry_run': dry_run,
            'to_invoice': preview,
            'created_count': len(created_ids),
            'created_ids': created_ids,
            'skipped_existing': skipped_existing,
            'skipped_no_price': sorted(set(skipped_no_price)),
            'skipped_passages_invoiced': sorted(skipped_passages_invoiced),
        })

    @action(detail=False, methods=['get'], url_path='convention-lines')
    def convention_lines(self, request):
        """Lignes proposées par défaut pour une facture manuelle d'un client
        sous convention, comme on les saisissait dans Odoo : une ligne par
        site actif du client, « <article> Mois de <mois> <site> », quantité du
        mois dans la convention (le formulaire préfixe l'article), prix = prix
        par passage du site, plus les dates des passages du mois sur ce site.
        Comme Odoo, une convention sans article donne quand même ses lignes
        (article à choisir) et un site sans prix donne 0, jamais le catalogue.
        Sans aucun site, une seule ligne au prix de la grille ou du catalogue.
        Query : contact, date (défaut aujourd'hui).
        """
        import calendar
        from datetime import date as ddate
        from apps.contacts.models import Convention
        from apps.pricing import engine
        from apps.scheduling.models import Appointment
        from apps.sites.models import Site

        company_id = get_request_company_id(request)
        try:
            contact_id = int(request.query_params.get('contact'))
        except (TypeError, ValueError):
            return Response({'error': 'contact requis.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            day = ddate.fromisoformat(request.query_params.get('date') or '')
        except ValueError:
            day = timezone.localdate()

        month_field = self.MONTH_FIELDS[day.month - 1]
        month_name = self.MONTH_NAMES_FR[day.month - 1].lower()
        month_start = day.replace(day=1)
        month_end = day.replace(day=calendar.monthrange(day.year, day.month)[1])

        conventions = (Convention.objects
                       .filter(company_id=company_id, contact_id=contact_id)
                       .filter(Q(date_start__isnull=True) | Q(date_start__lte=month_end))
                       .filter(Q(date_end__isnull=True) | Q(date_end__gte=month_start))
                       .select_related('contact', 'article'))

        sites = list(Site.objects.filter(company_id=company_id, contacts__id=contact_id,
                                         status='active').distinct().order_by('code', 'id'))

        dates_by_site = {}
        for site_id, d in (Appointment.objects
                           .filter(company_id=company_id, client_id=contact_id,
                                   date__range=(month_start, month_end))
                           .exclude(status='cancelled')
                           .order_by('date').values_list('site_id', 'date')):
            dates_by_site.setdefault(site_id, [])
            if d not in dates_by_site[site_id]:
                dates_by_site[site_id].append(d)

        def passages(site_id):
            dates = dates_by_site.get(site_id) or []
            return f" — passages : {', '.join(d.strftime('%d/%m') for d in dates)}" if dates else ''

        lines = []
        for conv in conventions:
            qty = getattr(conv, month_field) or 0
            if qty <= 0:
                continue
            # Le formulaire préfixe déjà la ligne par le nom de l'article.
            label = f"Mois de {month_name}"
            for site in sites or [None]:
                if site:
                    price = site.unit_price_per_passage_per_month or Decimal('0')
                    source = 'Prix du site'
                elif conv.article:
                    fallback = engine.resolve(company_id, conv.article, conv.contact, Decimal(qty), on=day)
                    price, source = fallback.unit_price, fallback.label
                else:
                    price, source = Decimal('0'), ''
                lines.append({
                    'article': conv.article.id if conv.article else None,
                    'article_name': conv.article.name if conv.article else '',
                    'quantity': qty,
                    'unit_price': str(price),
                    'price_source': source,
                    'description': (f"{label} {site.designation.strip()}" if site else label)
                                   + passages(site.id if site else None),
                })

        return Response({'month': f"{month_name} {day.year}", 'lines': lines})

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """
        Annule un brouillon.

        Une facture qui porte un numéro légal ne s'annule jamais d'un trait de
        plume : elle a été remise au client et sa TVA déclarée. On l'annule en
        émettant un avoir, qui laisse une trace des deux côtés.
        """
        invoice = self.get_object()

        if invoice.invoice_number:
            return Response({
                'error': "Une facture validée ne peut pas être annulée directement "
                         "(elle porte un numéro légal et sa TVA a été déclarée). "
                         "Émettez un avoir pour l'annuler."
            }, status=status.HTTP_400_BAD_REQUEST)

        if invoice.status != 'draft':
            return Response({
                'error': "Seul un brouillon peut être annulé directement."
            }, status=status.HTTP_400_BAD_REQUEST)

        invoice.status = 'cancelled'
        invoice.save()
        return Response({'message': 'Brouillon annulé.'})
    
    @action(detail=True, methods=['get'])
    def pdf(self, request, pk=None):
        """Generate PDF for invoice"""
        invoice = self.get_object()
        try:
            pdf_content, filename = InvoiceService.generate_pdf(invoice)
            if not pdf_content:
                from apps.core.utils.pdf import PDFGenerator
                # Dépendance absente ≠ panne : 503, pas 500.
                if not PDFGenerator.is_available():
                    return Response({'error': PDFGenerator.unavailable_message()},
                                    status=status.HTTP_503_SERVICE_UNAVAILABLE)
                return Response({'error': 'Failed to generate PDF'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            
            response = HttpResponse(pdf_content, content_type='application/pdf')
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            return response
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    @action(detail=True, methods=['get'])
    def whatsapp(self, request, pk=None):
        """Lien wa.me pré-rempli pour relancer le client par WhatsApp (gratuit).

        Ne fait aucun envoi : renvoie une URL que le front ouvre, l'utilisateur
        envoie depuis son propre WhatsApp.
        """
        from apps.billing.reminders import whatsapp_reminder_link
        invoice = self.get_object()
        if invoice.status == 'draft':
            return Response({'error': "Validez d'abord la facture."},
                            status=status.HTTP_400_BAD_REQUEST)
        result = whatsapp_reminder_link(invoice.company, invoice)
        # Trace la relance dans la timeline CRM du client (log WhatsApp).
        if result.get('url'):
            try:
                from apps.crm.models import Activity
                Activity.objects.create(
                    company=invoice.company, contact=invoice.contact, kind='whatsapp',
                    summary=f"Relance WhatsApp — facture {invoice.invoice_number or ''} "
                            f"({invoice.remaining_amount} DT dus)",
                    created_by=request.user,
                )
            except Exception:
                pass  # la relance ne doit jamais échouer à cause du log
        return Response(result)

    @action(detail=True, methods=['post'])
    def sms(self, request, pk=None):
        """Relance SMS via la passerelle HTTP configurée de la société.

        Envoi immédiat (sur clic uniquement), tracé dans la timeline CRM.
        """
        from apps.core.sms import SmsNotConfigured, send_sms
        invoice = self.get_object()
        if invoice.status == 'draft':
            return Response({'error': "Validez d'abord la facture."},
                            status=status.HTTP_400_BAD_REQUEST)
        contact = invoice.contact
        phone = contact.mobile or contact.phone
        if not phone:
            return Response({'error': "Ce client n'a pas de numéro de téléphone."},
                            status=status.HTTP_400_BAD_REQUEST)
        company = invoice.company
        message = (f"{company.legal_name or company.name} : rappel facture "
                   f"{invoice.invoice_number} — {invoice.remaining_amount} TND à régler"
                   + (f" (échéance {invoice.due_date.strftime('%d/%m/%Y')})." if invoice.due_date else "."))
        try:
            send_sms(company, phone, message)
        except SmsNotConfigured as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            return Response({'error': 'La passerelle SMS a refusé l\'envoi.'},
                            status=status.HTTP_502_BAD_GATEWAY)
        # Trace la relance dans la timeline CRM du client.
        try:
            from apps.crm.models import Activity
            Activity.objects.create(
                company=company, contact=contact, kind='note',
                summary=f'Relance SMS — facture {invoice.invoice_number or ""} '
                        f'({invoice.remaining_amount} DT dus)',
                created_by=request.user,
            )
        except Exception:
            # Le SMS est parti : on ne le rejoue pas parce que sa trace CRM a
            # échoué. Mais on veut savoir que l'historique client est incomplet.
            logger.exception(
                "SMS de relance envoyé sans trace CRM (facture %s)", invoice.pk)
        return Response({'message': f'SMS envoyé au {phone}.'})

    @action(detail=False, methods=['get'])
    def stats(self, request):
        """Get invoice statistics"""
        from apps.companies.models import Company
        company_id = get_request_company_id(request)
        if not company_id:
            return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
        company = Company.objects.get(id=company_id)
        currency = company.default_currency
        today = timezone.now().date()
        
        # Base queryset
        invoices = Invoice.objects.filter(company_id=company_id)
        
        # Calculate statistics
        # Le chiffre d'affaires se somme avoirs déduits ; l'encours ignore les
        # avoirs, qui ne sont pas des créances (ils ont déjà réduit le reste dû
        # de la facture qu'ils corrigent).
        stats = invoices.aggregate(
            total_invoices=Count('id'),
            total_amount=signed_amount('total_amount'),
            paid_amount=Sum('paid_amount'),
            outstanding_amount=Sum('remaining_amount',
                                   filter=Q(document_type='invoice')),
        )
        
        # Status counts
        status_counts = invoices.values('status').annotate(count=Count('id'))
        status_dict = {item['status']: item['count'] for item in status_counts}
        
        # Overdue statistics
        overdue_invoices = invoices.filter(
            due_date__lt=today,
            status__in=['open', 'partially_paid']
        ).aggregate(
            overdue_count=Count('id'),
            overdue_amount=Sum('remaining_amount')
        )
        
        # Combine all stats
        combined_stats = {
            **stats,
            **overdue_invoices,
            'draft_count': status_dict.get('draft', 0),
            'open_count': status_dict.get('open', 0),
            'paid_count': status_dict.get('paid', 0),
            'currency': currency.code if currency else 'TND'
        }
        
        # Convert None values to 0
        for key, value in combined_stats.items():
            if value is None:
                combined_stats[key] = 0 if 'amount' in key else 0
        
        serializer = InvoiceStatsSerializer(combined_stats)
        return Response(serializer.data)


class InvoiceItemViewSet(CompanyFilterMixin, viewsets.ReadOnlyModelViewSet):
    """Lignes de facture en lecture seule : elles s'écrivent via la facture,
    qui seule applique le verrou des factures émises (inaltérabilité)."""
    
    serializer_class = InvoiceItemSerializer
    permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
    
    def get_queryset(self):
        """Filter invoice items by company through invoice"""
        company_id = get_request_company_id(self.request)
        return InvoiceItem.objects.filter(
            invoice__company_id=company_id
        ).select_related('invoice', 'article')


class PaymentViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """ViewSet for managing payments"""
    
    permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
    filterset_fields = ['status', 'payment_method', 'invoice']
    search_fields = ['payment_number', 'reference', 'invoice__invoice_number']
    ordering_fields = ['id', 'payment_number', 'payment_date', 'amount', 'payment_method', 'status', 'created_at']
    ordering = ['-payment_date', '-created_at']

    def get_queryset(self):
        """Filter payments by company"""
        company_id = get_request_company_id(self.request)
        queryset = Payment.objects.filter(company_id=company_id)

        # Date filters: jour exact (?date=) ou intervalle (?date_from=&date_to=).
        date = self.request.query_params.get('date')
        if date:
            queryset = queryset.filter(payment_date=date)
        date_from = self.request.query_params.get('date_from')
        date_to = self.request.query_params.get('date_to')
        if date_from:
            queryset = queryset.filter(payment_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(payment_date__lte=date_to)

        return queryset.select_related('invoice', 'contact', 'currency', 'recorded_by')
    
    def get_serializer_class(self):
        """Return appropriate serializer based on action"""
        if self.action in ['create']:
            return PaymentCreateSerializer
        else:
            return PaymentSerializer

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """
        Totaux agrégés sur l'ensemble des paiements filtrés (toutes pages) :
        nombre, montant total et montant du mois courant. Utilisé par les cartes
        de synthèse de la liste des paiements.
        """
        qs = self.filter_queryset(self.get_queryset())
        today = timezone.now().date()
        month_start = today.replace(day=1)
        agg = qs.aggregate(count=Count('id'), total_amount=Sum('amount'))
        month_total = qs.filter(
            payment_date__gte=month_start, payment_date__lte=today,
        ).aggregate(total=Sum('amount'))['total']
        return Response({
            'count': agg['count'] or 0,
            'total_amount': agg['total_amount'] or 0,
            'this_month_amount': month_total or 0,
        })

    @action(detail=True, methods=['get'])
    def download_certificate(self, request, pk=None):
        """Certificat de retenue à la source (pré-rempli pour le client payeur)."""
        payment = self.get_object()
        try:
            pdf_content, filename = FiscalService.generate_certificate_pdf(payment)
            if not pdf_content:
                from apps.core.utils.pdf import PDFGenerator
                # Dépendance absente ≠ panne : 503, pas 500.
                if not PDFGenerator.is_available():
                    return Response({'error': PDFGenerator.unavailable_message()},
                                    status=status.HTTP_503_SERVICE_UNAVAILABLE)
                return Response({'error': 'Failed to generate PDF'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            response = HttpResponse(pdf_content, content_type='application/pdf')
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            return response
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class TaxRateViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """ViewSet for managing tax rates"""
    
    serializer_class = TaxRateSerializer
    permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
    filterset_fields = ['tax_type', 'is_active']
    search_fields = ['name', 'description']
    ordering_fields = ['name', 'rate', 'effective_from']
    ordering = ['tax_type', 'name']
    
    def get_queryset(self):
        """Filter tax rates by company"""
        company_id = get_request_company_id(self.request)
        queryset = TaxRate.objects.filter(company_id=company_id)
        
        # Filter by currently valid rates if requested
        if self.request.query_params.get('current_only') == 'true':
            today = timezone.now().date()
            queryset = queryset.filter(
                effective_from__lte=today,
                is_active=True
            ).filter(
                Q(effective_to__isnull=True) | Q(effective_to__gte=today)
            )
        
        return queryset
    
    def perform_create(self, serializer):
        """Set company when creating tax rate"""
        company_id = get_request_company_id(self.request)
        serializer.save(company_id=company_id)
    
    @action(detail=False, methods=['get'])
    def default_rates(self, request):
        """Get default tax rates for Tunisia"""
        default_rates = [
            {
                'name': 'TVA Standard',
                'rate': 0.19,
                'rate_percentage': 19,
                'tax_type': 'vat',
                'description': 'Taux standard de TVA en Tunisie',
                'legal_reference': 'Code de la TVA tunisien'
            },
            {
                'name': 'TVA Réduit',
                'rate': 0.13,
                'rate_percentage': 13,
                'tax_type': 'vat',
                'description': 'Taux réduit de TVA',
                'legal_reference': 'Code de la TVA tunisien'
            },
            {
                'name': 'TVA Produits de base',
                'rate': 0.07,
                'rate_percentage': 7,
                'tax_type': 'vat',
                'description': 'TVA sur produits de première nécessité',
                'legal_reference': 'Code de la TVA tunisien'
            },
        ]
        
        return Response(default_rates)


class SalesOrderViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """ViewSet for managing sales orders (quotes)"""
    
    permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
    filterset_fields = ['status', 'contact', 'order_date', 'validity_date']
    search_fields = ['order_number', 'contact__name', 'contact__company_name', 'notes']
    ordering_fields = ['order_number', 'order_date', 'validity_date', 'total_amount', 'status', 'contact__name', 'created_at']
    ordering = ['-order_date', '-created_at']
    
    def get_queryset(self):
        """Filter sales orders by company"""
        company_id = get_request_company_id(self.request)
        queryset = SalesOrder.objects.filter(company_id=company_id)
        
        # Add filters
        status_filter = self.request.query_params.get('status')
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        
        # Date filters
        date_from = self.request.query_params.get('date_from')
        date_to = self.request.query_params.get('date_to')
        if date_from:
            queryset = queryset.filter(order_date__date__gte=date_from)
        if date_to:
            queryset = queryset.filter(order_date__date__lte=date_to)
        
        # Expired filter
        if self.request.query_params.get('expired') == 'true':
            today = timezone.now().date()
            queryset = queryset.filter(
                validity_date__lt=today,
                status__in=['draft', 'sent']
            )
        
        # Convertible filter (can be converted to invoice)
        if self.request.query_params.get('convertible') == 'true':
            queryset = queryset.filter(
                status='confirmed',
                converted_invoice__isnull=True
            )
        
        return queryset.select_related('contact', 'company', 'currency', 'vendor')
    
    def get_serializer_class(self):
        """Return appropriate serializer based on action"""
        if self.action == 'list':
            return SalesOrderListSerializer
        elif self.action in ['create', 'update', 'partial_update']:
            return SalesOrderCreateUpdateSerializer
        elif self.action == 'convert_to_invoice':
            return SalesOrderConvertSerializer
        return SalesOrderDetailSerializer
    
    def perform_create(self, serializer):
        """Set company when creating sales order"""
        company_id = get_request_company_id(self.request)
        order = serializer.save(company_id=company_id)
        ActivityLogger.log_sales_order_created(
            user=self.request.user, company=order.company, order=order, request=self.request,
        )
    
    @action(detail=True, methods=['get'])
    def pdf(self, request, pk=None):
        """Generate the PDF (devis) for a sales order."""
        order = self.get_object()
        try:
            pdf_content, filename = SalesOrderService.generate_pdf(order)
            if not pdf_content:
                from apps.core.utils.pdf import PDFGenerator
                # Dépendance absente ≠ panne : 503, pas 500.
                if not PDFGenerator.is_available():
                    return Response({'error': PDFGenerator.unavailable_message()},
                                    status=status.HTTP_503_SERVICE_UNAVAILABLE)
                return Response({'error': 'Failed to generate PDF'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            response = HttpResponse(pdf_content, content_type='application/pdf')
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            return response
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['post'], url_path='signature-link')
    def signature_link(self, request, pk=None):
        """Crée (ou fait tourner) le lien de signature propre à ce devis.

        ``?rotate=1`` invalide l'ancien lien — le geste à faire quand un devis
        est parti au mauvais destinataire.
        """
        from django.conf import settings

        from apps.billing.signing import esign_enabled, record_event

        order = self.get_object()
        if not esign_enabled(order.company_id):
            return Response(
                {'error': "Votre abonnement n'inclut pas la signature électronique."},
                status=status.HTTP_403_FORBIDDEN)

        if request.data.get('rotate'):
            order.signature_token = ''
        token = order.ensure_signature_token()
        order.signature_link_sent_at = timezone.now()
        order.save(update_fields=['signature_link_sent_at'])
        record_event(order, 'link_sent', request, source='app',
                     actor_name=request.user.get_full_name() or request.user.username)

        base = (getattr(settings, 'PUBLIC_FRONTEND_URL', '') or '').rstrip('/')
        return Response({
            'token': token,
            'url': f'{base}/signature/{token}' if base else f'/signature/{token}',
        })

    @action(detail=True, methods=['get'], url_path='events')
    def events(self, request, pk=None):
        """Journal de vie du devis : envoyé, ouvert, téléchargé, signé, refusé."""
        from apps.billing.signing import tracking_enabled

        order = self.get_object()
        if not tracking_enabled(order.company_id):
            return Response(
                {'error': "Votre abonnement n'inclut pas le suivi des devis."},
                status=status.HTTP_403_FORBIDDEN)

        return Response({
            'premiere_ouverture': order.first_viewed_at,
            'derniere_ouverture': order.last_viewed_at,
            'nombre_ouvertures': order.view_count,
            'journal': [{
                'quand': event.created_at,
                'code': event.kind,
                'evenement': event.get_kind_display(),
                'ip': event.ip,
                'navigateur': event.user_agent,
                'canal': event.source,
                'par': event.actor_name,
            } for event in order.events.all().order_by('-created_at')],
        })

    @action(detail=True, methods=['get'], url_path='signature-proof')
    def signature_proof_view(self, request, pk=None):
        """Attestation de signature : identité, horodatage, IP, empreinte, journal."""
        from apps.billing.signing import esign_enabled, signature_proof

        order = self.get_object()
        if not esign_enabled(order.company_id):
            return Response(
                {'error': "Votre abonnement n'inclut pas la signature électronique."},
                status=status.HTTP_403_FORBIDDEN)
        if not order.signed_at:
            return Response({'error': "Ce devis n'est pas signé."},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response(signature_proof(order))

    @action(detail=True, methods=['get'], url_path='signature-proof/pdf')
    def signature_proof_pdf(self, request, pk=None):
        """Attestation de signature au format PDF, remettable à un tiers."""
        from apps.billing.signing import esign_enabled, signature_proof
        from apps.core.utils.pdf import PDFGenerator

        order = self.get_object()
        if not esign_enabled(order.company_id):
            return Response(
                {'error': "Votre abonnement n'inclut pas la signature électronique."},
                status=status.HTTP_403_FORBIDDEN)
        if not order.signed_at:
            return Response({'error': "Ce devis n'est pas signé."},
                            status=status.HTTP_400_BAD_REQUEST)

        pdf_content = PDFGenerator.generate('billing/signature_proof_pdf.html', {
            'preuve': signature_proof(order),
            'order': order,
            'company': order.company,
        })
        if not pdf_content:
            return Response({'error': "Génération impossible."},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        safe = (order.order_number or str(order.pk)).replace('/', '-')
        response = HttpResponse(pdf_content, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="attestation_{safe}.pdf"'
        return response

    @action(detail=True, methods=['post'])
    def convert_to_invoice(self, request, pk=None):
        """Convert sales order to invoice"""
        sales_order = self.get_object()
        serializer = SalesOrderConvertSerializer(instance=sales_order, data=request.data)
        
        if serializer.is_valid():
            try:
                invoice = sales_order.convert_to_invoice(user=request.user)
                # La facture est un brouillon : elle n'a pas encore de numéro
                # légal, et le message ne doit pas laisser croire le contraire.
                return Response({
                    'success': True,
                    'message': (
                        f'Devis {sales_order.order_number} converti en facture '
                        f'brouillon — à confirmer pour lui attribuer son numéro.'
                    ),
                    'invoice_id': invoice.id,
                    'invoice_number': invoice.invoice_number,
                    'status': invoice.status,
                })
            except Exception as e:
                return Response({
                    'success': False,
                    'error': str(e)
                }, status=status.HTTP_400_BAD_REQUEST)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=True, methods=['post'])
    def send_by_email(self, request, pk=None):
        """Envoie le devis par email (PDF joint) et le marque comme envoyé."""
        from apps.core.emailing import send_company_email, EmailNotConfigured

        sales_order = self.get_object()
        to = (sales_order.contact.email or '').strip() if sales_order.contact_id else ''

        emailed, email_message = False, "Le client n'a pas d'adresse email."
        if to:
            pdf_content, filename = SalesOrderService.generate_pdf(sales_order)
            if not pdf_content:
                email_message = "Échec de la génération du PDF."
            else:
                company_name = sales_order.company.legal_name or sales_order.company.name
                subject = f"Devis {sales_order.order_number} — {company_name}"
                body = (
                    f"Bonjour,\n\n"
                    f"Veuillez trouver ci-joint le devis {sales_order.order_number} "
                    f"du {sales_order.order_date.strftime('%d/%m/%Y')} "
                    f"d'un montant de {sales_order.total_amount} DT.\n\n"
                    f"Cordialement,\n{company_name}"
                )
                try:
                    send_company_email(sales_order.company, to, subject, body,
                                       attachments=[(filename, pdf_content, 'application/pdf')])
                    emailed, email_message = True, f"Devis envoyé à {to}."
                except EmailNotConfigured as exc:
                    email_message = str(exc)
                except Exception as exc:
                    email_message = f"Envoi impossible : {exc}"

        sales_order.status = 'sent'
        sales_order.sent_at = timezone.now()
        sales_order.save()

        return Response({
            'success': True,
            'message': f'Sales order {sales_order.order_number} sent',
            'emailed': emailed,
            'email_message': email_message,
        })
    
    @action(detail=True, methods=['post'])
    def confirm(self, request, pk=None):
        """Confirm sales order"""
        sales_order = self.get_object()
        
        if sales_order.status not in ['draft', 'sent']:
            return Response({
                'success': False,
                'error': 'Only draft or sent sales orders can be confirmed'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        sales_order.status = 'confirmed'
        sales_order.confirmed_at = timezone.now()
        sales_order.save()
        
        return Response({
            'success': True,
            'message': f'Sales order {sales_order.order_number} confirmed'
        })
    
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """Cancel sales order"""
        sales_order = self.get_object()
        
        if sales_order.status in ['converted']:
            return Response({
                'success': False,
                'error': 'Cannot cancel a sales order that has been converted to invoice'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        sales_order.status = 'cancelled'
        sales_order.save()
        
        return Response({
            'success': True,
            'message': f'Sales order {sales_order.order_number} cancelled'
        })
    
    @action(detail=False, methods=['get'])
    def statistics(self, request):
        """Get sales order statistics"""
        from apps.companies.models import Company
        company_id = get_request_company_id(request)
        if not company_id:
            return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
        company = Company.objects.get(id=company_id)
        
        # Base queryset for this company
        queryset = SalesOrder.objects.filter(company_id=company_id)
        
        # Calculate statistics
        stats = queryset.aggregate(
            total_orders=Count('id'),
            total_amount=Sum('total_amount'),
            draft_count=Count('id', filter=Q(status='draft')),
            sent_count=Count('id', filter=Q(status='sent')),
            confirmed_count=Count('id', filter=Q(status='confirmed')),
            converted_count=Count('id', filter=Q(status='converted')),
            expired_count=Count('id', filter=Q(validity_date__lt=timezone.now().date(), status__in=['draft', 'sent']))
        )
        
        # Add currency info
        stats['currency'] = company.default_currency.code if company.default_currency else 'TND'
        
        # Set default values for None results
        for key, value in stats.items():
            if value is None:
                stats[key] = 0 if 'count' in key else Decimal('0.00')
        
        return Response(stats)
    
    @action(detail=False, methods=['get'])
    def default_settings(self, request):
        """Get default settings for new sales orders"""
        from apps.companies.models import Company
        company_id = get_request_company_id(request)
        if not company_id:
            return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
        company = Company.objects.get(id=company_id)
        
        default_settings = {
            'payment_terms': '30 jours',
            'delivery_policy': 'Livraison standard',
            'deliver_on_availability': True,
            'tax_regime': 'normal',
            'currency': company.default_currency.id if company.default_currency else None,
            'validity_days': 30,  # Default validity period
        }
        
        return Response(default_settings)


class RecurringInvoiceViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Modèles de factures récurrentes (abonnements)."""
    serializer_class = RecurringInvoiceSerializer
    permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
    ordering = ['next_run']

    def get_queryset(self):
        company_id = get_request_company_id(self.request)
        return (RecurringInvoice.objects
                .filter(company_id=company_id)
                .select_related('contact', 'currency')
                .prefetch_related('line_items')
                .order_by('next_run'))

    @action(detail=True, methods=['post'], url_path='generate-now')
    def generate_now(self, request, pk=None):
        """Génère immédiatement une facture depuis ce modèle (sans toucher la planification)."""
        from apps.billing.recurring import generate_one
        rec = self.get_object()
        invoice = generate_one(rec, force=True)
        if not invoice:
            return Response({'error': 'Génération impossible (aucune ligne ?).'},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'status': invoice.status,
            'message': ("Brouillon de facture généré." if invoice.status == 'draft'
                        else f"Facture {invoice.invoice_number} générée et envoyée."),
        })


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def mobile_dashboard(request):
    """
    Indicateurs du tableau de bord de l'application mobile Admin.

    Volontairement servi en UN seul appel : sur un Raspberry Pi derrière une
    connexion mobile, trois allers-retours (stats + paiements + factures) se
    voient à l'usage. Les montants sortent en chaînes (Decimal) pour ne pas
    perdre les millimes en JSON.
    """
    from apps.companies.models import Company

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'No company specified'}, status=status.HTTP_400_BAD_REQUEST)

    today = timezone.now().date()
    month_start = today.replace(day=1)
    prev_month_start = (month_start - timezone.timedelta(days=1)).replace(day=1)

    invoices = Invoice.objects.filter(company_id=company_id).exclude(status='cancelled')
    payments = Payment.objects.filter(company_id=company_id)

    def invoiced_between(start, end):
        return invoices.filter(
            invoice_date__gte=start, invoice_date__lt=end,
        ).exclude(status='draft').aggregate(
            total=signed_amount('total_amount'))['total'] or Decimal('0')

    revenue_month = invoiced_between(month_start, today + timezone.timedelta(days=1))
    revenue_prev_month = invoiced_between(prev_month_start, month_start)
    growth = None
    if revenue_prev_month > 0:
        growth = round(float((revenue_month - revenue_prev_month) / revenue_prev_month * 100), 1)

    # Impayés : échéance dépassée et solde restant, quel que soit le libellé de
    # statut (le passage à 'overdue' dépend d'une tâche planifiée).
    overdue = invoices.filter(
        due_date__lt=today, remaining_amount__gt=0,
    ).exclude(status__in=['draft', 'paid']).aggregate(
        count=Count('id'), amount=Sum('remaining_amount'),
    )

    collected_month = payments.filter(
        payment_date__gte=month_start, payment_date__lte=today,
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

    company = Company.objects.filter(id=company_id).select_related('default_currency').first()
    currency = getattr(company.default_currency, 'code', 'TND') if company else 'TND'

    return Response({
        'currency': currency,
        'period': {'month_start': month_start, 'today': today},
        'revenue_month': str(revenue_month),
        'revenue_prev_month': str(revenue_prev_month),
        'revenue_growth': growth,          # null si le mois précédent est vide
        'collected_month': str(collected_month),
        'outstanding_amount': str(overdue['amount'] or Decimal('0')),
        'outstanding_count': overdue['count'] or 0,
        'to_validate_count': invoices.filter(status='draft').count(),
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def billing_stats(request):
    """Get billing statistics for the dashboard"""
    from apps.companies.models import Company
    
    company_id = get_request_company_id(request)

    if not company_id:
        return Response({'error': 'No company specified'}, status=status.HTTP_400_BAD_REQUEST)
    
    try:
        company = Company.objects.get(id=company_id)
    except Company.DoesNotExist:
        return Response({'error': 'Company not found'}, status=status.HTTP_404_NOT_FOUND)
    
    currency = company.default_currency
    today = timezone.now().date()
    
    # Base queryset
    invoices = Invoice.objects.filter(company_id=company_id)
    payments = Payment.objects.filter(company_id=company_id)
    
    # Calculate invoice statistics
    invoice_stats = invoices.aggregate(
        total_revenue=signed_amount('total_amount'),
        outstanding_amount=Sum('remaining_amount',
                               filter=Q(document_type='invoice')),
        total_invoices=Count('id'),
    )
    
    # Status counts
    status_counts = invoices.values('status').annotate(count=Count('id'))
    status_dict = {item['status']: item['count'] for item in status_counts}
    
    # Overdue statistics
    overdue_invoices = invoices.filter(
        due_date__lt=today,
        document_type='invoice',
        status__in=['open', 'partially_paid', 'sent']
    ).aggregate(
        overdue_count=Count('id'),
        overdue_amount=Sum('remaining_amount')
    )
    
    # Growth calculation (basic - could be enhanced)
    current_month_start = today.replace(day=1)
    previous_month_start = (current_month_start - timezone.timedelta(days=1)).replace(day=1)
    
    current_month_revenue = invoices.filter(
        invoice_date__gte=current_month_start,
        invoice_date__lt=today
    ).aggregate(total=signed_amount('total_amount'))['total'] or 0
    
    previous_month_revenue = invoices.filter(
        invoice_date__gte=previous_month_start,
        invoice_date__lt=current_month_start
    ).aggregate(total=signed_amount('total_amount'))['total'] or 0
    
    revenue_growth = 0
    if previous_month_revenue > 0:
        revenue_growth = ((current_month_revenue - previous_month_revenue) / previous_month_revenue) * 100
    
    # Combine all stats
    stats = {
        'total_revenue': invoice_stats['total_revenue'] or 0,
        'outstanding_amount': invoice_stats['outstanding_amount'] or 0,
        'pending_invoices': status_dict.get('sent', 0) + status_dict.get('open', 0),
        'overdue_invoices': overdue_invoices['overdue_count'] or 0,
        'paid_invoices': status_dict.get('paid', 0),
        'revenue_growth': round(revenue_growth, 2),
        'average_payment_time': 0,  # Could be calculated based on payment history
        'currency': currency.code if currency else 'TND'
    }
    
    return Response(stats)

@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS + [CanViewFinancials])
def reminders_preview(request):
    """Relances qui partiraient maintenant (selon la config de la société)."""
    from apps.companies.models import Company
    from apps.billing.reminders import pending_reminders, get_reminder_settings

    company = Company.objects.get(id=get_request_company_id(request))
    settings_ = get_reminder_settings(company)
    items = pending_reminders(company)
    return Response({
        'enabled': settings_['enabled'],
        'settings': settings_,
        'count': len(items),
        'items': [{
            'invoice_id': i['invoice'].id,
            'invoice_number': i['invoice'].invoice_number,
            'contact': i['invoice'].contact.name,
            'email': i['email'],
            'due_date': i['invoice'].due_date,
            'overdue_days': i['overdue_days'],
            'level': i['level'],
            'remaining': str(i['invoice'].remaining_amount),
        } for i in items],
    })


@api_view(['POST'])
@permission_classes(BASE_PERMISSIONS + [CanViewFinancials])
def reminders_send_now(request):
    """Envoi immédiat des relances dues (déclenchement manuel)."""
    from apps.companies.models import Company
    from apps.billing.reminders import send_company_reminders, get_reminder_settings

    company = Company.objects.get(id=get_request_company_id(request))
    if not get_reminder_settings(company)['enabled']:
        return Response({'error': "Les relances ne sont pas activées pour cette société "
                                  "(Mes sociétés → Relances d'impayés)."},
                        status=status.HTTP_400_BAD_REQUEST)
    sent, failed = send_company_reminders(company)
    return Response({'sent': sent, 'failed': failed,
                     'message': f'{sent} relance(s) envoyée(s)' + (f', {failed} échec(s)' if failed else '') + '.'})


@api_view(['GET'])
@permission_classes([IsAuthenticated, CanViewFinancials, HasModuleAccess])
def client_statement(request, contact_id):
    """Relevé de compte d'un client (PDF) : factures, avoirs, règlements, solde.

    Filtrable par période via ?from=YYYY-MM-DD&to=YYYY-MM-DD.
    """
    from django.utils.dateparse import parse_date
    from apps.companies.models import Company
    from apps.contacts.models import Contact
    from .services import ClientStatementService

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        contact = Contact.objects.get(id=contact_id, company_id=company_id)
    except Contact.DoesNotExist:
        return Response({'error': 'Contact not found'}, status=status.HTTP_404_NOT_FOUND)

    date_from = parse_date(request.query_params.get('from') or '')
    date_to = parse_date(request.query_params.get('to') or '')
    company = Company.objects.get(id=company_id)
    from apps.core.utils.pdf import PDFGenerator

    # Dépendance absente ≠ panne : 503, pas 500.
    if not PDFGenerator.is_available():
        return Response({'error': PDFGenerator.unavailable_message()},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)

    pdf_content, filename = ClientStatementService.generate_pdf(company, contact, date_from, date_to)
    if not pdf_content:
        return Response({'error': 'Failed to generate PDF'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    response = HttpResponse(pdf_content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


class DeliveryNoteViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """Bons de livraison : CRUD + génération depuis une facture + PDF."""
    queryset = None  # défini via get_queryset (import local pour éviter les cycles)
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['contact', 'invoice']
    search_fields = ['number', 'contact__name']
    ordering = ['-delivery_date', '-id']

    def get_serializer_class(self):
        from .serializers import DeliveryNoteSerializer
        return DeliveryNoteSerializer

    def get_queryset(self):
        from .models import DeliveryNote
        qs = DeliveryNote.objects.select_related('contact', 'invoice').prefetch_related('items')
        company_id = get_request_company_id(self.request)
        return qs.filter(company_id=company_id) if company_id else qs.none()

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id, created_by=self.request.user)

    @action(detail=False, methods=['post'])
    def from_invoice(self, request):
        """Crée un BL depuis une facture : reprend client et lignes (désignation
        + quantité). Body : {invoice: <id>, delivery_date?: YYYY-MM-DD}."""
        from .models import DeliveryNote, DeliveryNoteItem
        company_id = get_request_company_id(request, raise_exception=True)
        invoice = Invoice.objects.filter(company_id=company_id,
                                         pk=request.data.get('invoice')).first()
        if not invoice:
            return Response({'error': 'Facture introuvable.'}, status=status.HTTP_404_NOT_FOUND)
        delivery_date = _parse_date_or_today(request.data.get('delivery_date'))
        note = DeliveryNote.objects.create(
            company_id=company_id, contact=invoice.contact, invoice=invoice,
            delivery_date=delivery_date, created_by=request.user,
        )
        for line in invoice.line_items.all():
            DeliveryNoteItem.objects.create(
                delivery_note=note, description=line.description or '—',
                quantity=line.quantity,
            )
        from .serializers import DeliveryNoteSerializer
        return Response(DeliveryNoteSerializer(note).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def pdf(self, request, pk=None):
        """PDF du bon de livraison (avec blocs signatures livreur/client)."""
        from apps.core.utils.pdf import PDFGenerator
        from .services import company_logo_data_uri
        note = self.get_object()
        pdf = PDFGenerator.generate('billing/delivery_note_pdf.html', {
            'note': note, 'company': note.company,
            'company_logo': company_logo_data_uri(note.company),
        })
        if not pdf:
            return Response({'error': 'Échec de génération du PDF.'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        resp = HttpResponse(pdf, content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="{note.number.replace("/", "-")}.pdf"'
        return resp


def _parse_date_or_today(value):
    from datetime import datetime as _dt
    try:
        return _dt.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return timezone.now().date()

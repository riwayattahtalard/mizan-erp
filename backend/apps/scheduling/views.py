from django.db.models import Q
from django.utils import timezone
from rest_framework import viewsets, filters, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from apps.core.permissions import BASE_PERMISSIONS, HasModuleAccess, module_access
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend

from apps.core.mixins import CompanyFilterMixin
from apps.core.tenant import get_request_company_id
from apps.billing.services import company_logo_data_uri
from apps.core.utils import parse_iso_date as _parse_date
from apps.core.utils import ActivityLogger
from apps.users.models import User, UserCompanyRole

from .models import Appointment, AppointmentProduct, PassageRequest
from .serializers import AppointmentSerializer, AgentSerializer, PassageRequestSerializer


def _user_role(request, company_id):
    return UserCompanyRole.objects.filter(
        user=request.user, company_id=company_id, is_active=True,
    ).values_list('role', flat=True).first()


AUTO_CANCEL_NOTE = 'Auto-annulé : date dépassée (à reprogrammer).'


def overdue_cancel_update():
    """Champs d'un ``update()`` d'annulation automatique.

    La mention s'ajoute aux notes au lieu de les remplacer : la consigne
    saisie au planning (code d'accès, contact sur place…) ne doit pas
    disparaître parce que le passage n'a pas été pointé.
    """
    from django.db.models import Case, CharField, Value, When
    from django.db.models.functions import Concat

    return {
        'status': 'cancelled',
        'notes': Case(
            When(notes='', then=Value(AUTO_CANCEL_NOTE)),
            default=Concat('notes', Value('\n' + AUTO_CANCEL_NOTE)),
            output_field=CharField(),
        ),
    }


def cancel_overdue_appointments(company_id):
    """
    Annule automatiquement les passages dont la date est dépassée et qui n'ont
    pas été pointés (encore 'planned'). Idempotent et peu coûteux (indexé).
    Sans effet pour une société qui a désactivé l'annulation automatique.
    """
    from apps.companies.models import Company

    if not Company.objects.filter(id=company_id, auto_cancel_overdue_passages=True).exists():
        return
    today = timezone.now().date()
    Appointment.objects.filter(
        company_id=company_id, status='planned', date__lt=today,
        check_in_at__isnull=True,
    ).update(**overdue_cancel_update())


# Libellés (FR) des notifications push envoyées à l'équipe quand son planning change.
_PUSH_TITLES = {
    'new': 'Nouveau passage',
    'confirmed': 'Passage confirmé',
    'cancelled': 'Passage annulé',
    'rescheduled': 'Planning mis à jour',
    'removed': 'Passage retiré',
}


def notify_agent_appointment(appointment, change):
    """
    Envoie une notification push (avec son) à l'équipe concernée lorsque son
    planning change : nouveau passage, confirmation, annulation, reprogrammation
    ou retrait. Le corps contient le nom du client et la date/heure.

    Tolérant aux pannes : un échec d'envoi ne doit jamais interrompre
    l'enregistrement du rendez-vous.
    """
    try:
        from apps.notifications.models import PushDevice, NotificationType, NotificationPriority
        from apps.notifications.push import send_push
        from apps.notifications.services import NotificationService

        agent = appointment.agent
        if not agent:
            return

        client = appointment.client.name if appointment.client_id else 'Client'
        when = appointment.date.strftime('%d/%m/%Y') if appointment.date else ''
        hhmm = appointment.start_time.strftime('%H:%M') if appointment.start_time else ''
        site = f" · {appointment.site.designation}" if appointment.site_id and appointment.site else ''

        title = _PUSH_TITLES.get(change, 'Planning mis à jour')
        if change in ('cancelled', 'removed'):
            body = f"{client}{site} — {when}".strip(' —')
        else:
            body = f"{client}{site} — {when} à {hhmm}".strip(' —')

        data = {'type': 'appointment', 'appointment_id': appointment.id, 'change': change}

        # 1) Historique côté web : enregistre la notification (cloche) + live WebSocket.
        ntype = {
            'new': NotificationType.APPOINTMENT_ASSIGNED,
            'confirmed': NotificationType.APPOINTMENT_UPDATED,
            'rescheduled': NotificationType.APPOINTMENT_UPDATED,
            'cancelled': NotificationType.APPOINTMENT_CANCELLED,
            'removed': NotificationType.APPOINTMENT_CANCELLED,
        }.get(change, NotificationType.APPOINTMENT_UPDATED)
        priority = NotificationPriority.HIGH if change in ('cancelled', 'removed') else NotificationPriority.MEDIUM
        if appointment.company_id:
            NotificationService.create_notification(
                recipient=agent, company=appointment.company,
                title=title, message=body,
                notification_type=ntype, priority=priority,
                data=data, auto_send=False,
            )

        # 2) Notification push (avec son) sur le téléphone de l'équipe.
        if getattr(agent, 'push_notifications', True):
            tokens = list(
                PushDevice.objects.filter(user=agent, is_active=True).values_list('token', flat=True)
            )
            if tokens:
                send_push(tokens, title, body, data=data)
    except Exception:  # noqa: BLE001 — ne jamais propager une erreur de notification
        import logging
        logging.getLogger(__name__).warning('Notification planning équipe échouée', exc_info=True)


def _add_passage_lines_to_invoice(invoice, appts):
    """
    Ajoute à ``invoice`` une ligne « prestation » (convention) par site : quand
    les passages sont rattachés à des sites, chaque site donne une ligne dédiée
    (désignation du site dans le libellé, quantité = nombre de passages du site).
    Les produits utilisés ne sont pas facturés ici. Lie ensuite les passages.
    """
    from apps.contacts.models import Convention
    from apps.billing.models import InvoiceItem

    client = appts[0].client
    conv = Convention.objects.filter(
        company_id=invoice.company_id, contact=client, article__isnull=False,
    ).first()
    article = conv.article if conv else None
    unit_price = article.sale_price if (article and article.sale_price) else 0
    base_desc = article.name if article else 'Prestation - passages convention'

    # Regroupe les passages par site (None = siège), ordre de la sélection.
    by_site = {}
    for a in appts:
        grp = by_site.get(a.site_id)
        if grp is None:
            grp = by_site[a.site_id] = {'site': a.site if a.site_id else None, 'count': 0}
        grp['count'] += 1

    for grp in by_site.values():
        site = grp['site']
        description = f"{base_desc} - {site.designation}" if site else base_desc
        InvoiceItem.objects.create(
            invoice=invoice, article=article,
            description=description,
            quantity=grp['count'], unit_price=unit_price,
            tax_rate=0.19, fodec_rate=0, apply_fodec=False,
        )

    Appointment.objects.filter(id__in=[a.id for a in appts]).update(invoice=invoice)


class AppointmentViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """
    Planning des visites agent -> client.

    Filtres: ``?agent=<id>``, ``?client=<id>``, ``?status=``, and a date window
    ``?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD`` (used by the calendar).
    """
    serializer_class = AppointmentSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['agent', 'client', 'status', 'date']
    ordering = ['date', 'start_time']

    # La facturation des passages vit dans la section Facturation : le
    # comptable y liste les passages réalisés et les porte sur une facture.
    # Il n'a pas à planifier, déplacer ni pointer — ces actions restent au
    # terrain.
    BILLING_ACTIONS = frozenset({'list', 'retrieve', 'invoice_passages', 'add_to_invoice'})

    @property
    def required_modules(self):
        terrain = {'planning', 'passages', 'scan'}
        if getattr(self, 'action', None) in self.BILLING_ACTIONS:
            return terrain | {'billing'}
        return terrain

    def get_queryset(self):
        qs = Appointment.objects.select_related('agent', 'client').prefetch_related('products_used__article')
        company_id = get_request_company_id(self.request)
        if not company_id:
            return qs.none()
        qs = qs.filter(company_id=company_id)

        # Un agent ne voit que ses propres rendez-vous (sécurité mobile).
        role = UserCompanyRole.objects.filter(
            user=self.request.user, company_id=company_id, is_active=True,
        ).values_list('role', flat=True).first()
        if role == 'agent':
            qs = qs.filter(agent=self.request.user)

        params = self.request.query_params
        date_from = _parse_date(params.get('date_from'))
        date_to = _parse_date(params.get('date_to'))
        if date_from:
            qs = qs.filter(date__gte=date_from)
        if date_to:
            qs = qs.filter(date__lte=date_to)
        # Filtre facturé / non facturé.
        invoiced = params.get('invoiced')
        if invoiced in ('true', '1'):
            qs = qs.filter(invoice__isnull=False)
        elif invoiced in ('false', '0'):
            qs = qs.filter(invoice__isnull=True)
        return qs.select_related('site', 'invoice')

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        appointment = serializer.save(company_id=company_id, created_by=self.request.user)
        ActivityLogger.log_appointment_created(
            user=self.request.user, company=appointment.company, appointment=appointment, request=self.request,
        )
        # Prévient l'équipe : un nouveau passage a été ajouté à son planning.
        if appointment.status != 'cancelled':
            notify_agent_appointment(appointment, 'new')

    def update(self, request, *args, **kwargs):
        # Capture l'état avant modification pour détecter le type de changement.
        instance = self.get_object()
        before = {
            'status': instance.status, 'agent_id': instance.agent_id,
            'date': instance.date, 'start_time': instance.start_time,
        }
        response = super().update(request, *args, **kwargs)
        appointment = self.get_object()
        change = self._detect_change(before, appointment)
        if change:
            notify_agent_appointment(appointment, change)
            # Passage annulé -> ré-optimise automatiquement la tournée restante
            # de l'équipe ce jour-là (créneaux réaffectés dans le meilleur ordre).
            # notify=False : le push d'annulation déclenche déjà le rechargement
            # du mobile, qui verra le nouvel ordre.
            if change == 'cancelled' and appointment.agent_id:
                reoptimize_agent_day(appointment.company_id, appointment.agent_id,
                                     appointment.date, notify=False)
            # Si l'équipe a changé, l'ancienne équipe perd le passage.
            if appointment.agent_id != before['agent_id'] and before['agent_id']:
                old = Appointment.objects.filter(pk=appointment.pk).first()
                if old:
                    old.agent_id = before['agent_id']
                    notify_agent_appointment(old, 'removed')
        return response

    @staticmethod
    def _detect_change(before, appt):
        """Détermine le type de changement pertinent pour l'équipe (ou None)."""
        if appt.status == 'cancelled' and before['status'] != 'cancelled':
            return 'cancelled'
        if appt.agent_id != before['agent_id']:
            return 'new'  # réassigné à une nouvelle équipe
        if appt.status == 'planned' and before['status'] == 'cancelled':
            return 'confirmed'  # reprogrammé
        if appt.date != before['date'] or appt.start_time != before['start_time']:
            return 'rescheduled'
        return None

    def perform_destroy(self, instance):
        notify_agent_appointment(instance, 'removed')
        company = instance.company
        label = f'{instance.client.name} ({instance.date})'
        instance.delete()
        ActivityLogger.log_appointment_deleted(
            user=self.request.user, company=company, label=label, request=self.request,
        )

    def list(self, request, *args, **kwargs):
        # Auto-annule les passages dépassés avant d'afficher le planning.
        company_id = get_request_company_id(request)
        if company_id:
            cancel_overdue_appointments(company_id)
        return super().list(request, *args, **kwargs)

    def _billable_appts(self, request):
        """Passages de la sélection, facturables (non encore facturés), même client."""
        company_id = get_request_company_id(request)
        if not company_id:
            return None, None, Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)
        ids = request.data.get('appointment_ids') or []
        appts = list(Appointment.objects.filter(
            company_id=company_id, id__in=ids, invoice__isnull=True,
        ).select_related('client', 'site').prefetch_related('products_used__article'))
        if not appts:
            return None, None, Response({'error': 'Aucun passage facturable dans la sélection.'}, status=status.HTTP_400_BAD_REQUEST)
        if len({a.client_id for a in appts}) > 1:
            return None, None, Response({'error': 'Sélectionnez des passages d\'un seul client.'}, status=status.HTTP_400_BAD_REQUEST)
        # Un mois déjà facturé au forfait de la convention ne se refacture pas
        # passage par passage sans le vouloir. Facturer un dépassement de quota
        # reste possible : le client confirme (``allow_convention_overlap``).
        if not request.data.get('allow_convention_overlap'):
            from apps.billing.models import Invoice
            mois = sorted({(a.date.year, a.date.month) for a in appts})
            deja = [f'{m:02d}/{y}' for y, m in mois if Invoice.objects.filter(
                company_id=company_id, contact_id=appts[0].client_id,
                notes__contains=f'[CONV {y}-{m:02d}]',
            ).exclude(status='cancelled').exists()]
            if deja:
                return None, None, Response({
                    'error': (f"{appts[0].client.name} a déjà sa facture de convention pour "
                              f"{', '.join(deja)}. Facturer ces passages en plus ?"),
                    'code': 'convention_overlap',
                }, status=status.HTTP_409_CONFLICT)
        return company_id, appts, None

    @action(detail=False, methods=['post'])
    def invoice_passages(self, request):
        """
        Crée UNE facture pour une sélection de passages (même client) et lie
        chaque passage à cette facture. Payload: ``{ "appointment_ids": [id, ...] }``
        """
        from datetime import timedelta
        from apps.companies.models import Company
        from apps.billing.models import Invoice

        company_id, appts, err = self._billable_appts(request)
        if err:
            return err

        company = Company.objects.get(id=company_id)
        today = timezone.now().date()
        invoice = Invoice.objects.create(
            company=company, contact=appts[0].client, status='open',
            invoice_date=today, due_date=today + timedelta(days=30),
            currency=company.default_currency,
        )
        _add_passage_lines_to_invoice(invoice, appts)
        return Response({
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'count': len(appts),
        }, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'])
    def add_to_invoice(self, request):
        """
        Ajoute une sélection de passages (même client) à une facture existante
        de ce client. Payload: ``{ "appointment_ids": [...], "invoice": <id> }``
        """
        from apps.billing.models import Invoice

        company_id, appts, err = self._billable_appts(request)
        if err:
            return err

        invoice = Invoice.objects.filter(
            id=request.data.get('invoice'), company_id=company_id,
        ).first()
        if not invoice:
            return Response({'error': 'Facture introuvable.'}, status=status.HTTP_404_NOT_FOUND)
        if invoice.contact_id != appts[0].client_id:
            return Response({'error': 'Cette facture appartient à un autre client.'}, status=status.HTTP_400_BAD_REQUEST)
        if invoice.status in ('paid', 'cancelled'):
            return Response({'error': 'Facture payée ou annulée : ajout impossible.'}, status=status.HTTP_400_BAD_REQUEST)
        # Refuse d'ajouter à une facture importée (Odoo) : numérotation non
        # séquentielle (ex. ACME-CUST.IN/...) et dates orphelines (1999).
        import re
        if invoice.is_archived or not re.match(r'^[0-9]{2}/[0-9]{6}$', invoice.invoice_number or ''):
            return Response(
                {'error': "Facture importée : impossible d'y ajouter des passages. Créez une nouvelle facture."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        _add_passage_lines_to_invoice(invoice, appts)
        return Response({
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'count': len(appts),
        }, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'])
    def finalize(self, request, pk=None):
        """
        Clôture une intervention : enregistre les produits utilisés, pose la
        sortie (check_out) si absente et passe le statut à 'done'.
        Payload: ``{ "products": [{"article": id, "article_name": "...", "quantity": n}] }``
        """
        appt = self.get_object()
        products = request.data.get('products', []) or []

        appt.products_used.all().delete()
        for p in products:
            AppointmentProduct.objects.create(
                appointment=appt,
                article_id=p.get('article') or None,
                article_name=(p.get('article_name') or '').strip(),
                quantity=p.get('quantity') or 1,
            )

        if not appt.check_out_at:
            appt.check_out_at = timezone.now()
        appt.status = 'done'
        appt.save()
        ActivityLogger.log_appointment_completed(
            user=request.user, company=appt.company, appointment=appt, request=request,
        )
        return Response(AppointmentSerializer(appt).data)

    @staticmethod
    def _admin_complete(request, appt, t_in=None, t_out=None):
        """Clôture d'un passage par un responsable, sans scan QR.

        Heures par défaut : heures prévues (fin = début + 1 h si non
        renseignée). Lève ValueError si la sortie précède l'entrée.
        """
        from datetime import datetime, timedelta

        # Passage commencé (entrée scannée) : on garde l'heure réelle d'entrée.
        real_in = timezone.localtime(appt.check_in_at).time() if appt.check_in_at else None
        t_in = t_in or real_in or appt.start_time
        t_out = t_out or appt.end_time or (datetime.combine(appt.date, t_in) + timedelta(hours=1)).time()
        tz = timezone.get_current_timezone()
        check_in = timezone.make_aware(datetime.combine(appt.date, t_in), tz)
        check_out = timezone.make_aware(datetime.combine(appt.date, t_out), tz)
        if check_out < check_in:
            raise ValueError("L'heure de sortie précède l'heure d'entrée.")

        appt.check_in_at = check_in
        appt.check_out_at = check_out
        appt.status = 'done'
        who = request.user.get_full_name() or request.user.username
        mention = f"Validé manuellement par {who} le {timezone.localtime():%d/%m/%Y %H:%M}."
        appt.notes = f"{appt.notes}\n{mention}".strip()
        appt.save()
        ActivityLogger.log_appointment_completed(
            user=request.user, company=appt.company, appointment=appt, request=request,
        )

    @action(detail=True, methods=['post'])
    def admin_validate(self, request, pk=None):
        """
        Validation d'un passage par un responsable, sans scan QR (agent sans
        téléphone, équipes sans application, oubli de pointage, passage annulé
        automatiquement à tort).
        Payload: ``{ "check_in": "HH:MM", "check_out": "HH:MM", "products": [...] }``
        — par défaut les heures prévues (fin = début + 1 h si non renseignée).
        ``products`` (optionnel, même format que ``set_products``) remplace les
        produits utilisés.
        """
        from datetime import datetime

        appt = self.get_object()
        if _user_role(request, appt.company_id) == 'agent':
            return Response({'error': 'Action réservée à un responsable.'}, status=status.HTTP_403_FORBIDDEN)
        if appt.status == 'done':
            return Response({'error': 'Passage déjà terminé.'}, status=status.HTTP_400_BAD_REQUEST)

        def _time(key):
            raw = (request.data.get(key) or '').strip()
            return datetime.strptime(raw[:5], '%H:%M').time() if raw else None

        try:
            t_in, t_out = _time('check_in'), _time('check_out')
        except ValueError:
            return Response({'error': 'Heure invalide (format HH:MM).'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            self._admin_complete(request, appt, t_in, t_out)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if 'products' in request.data:
            self._replace_products(appt, request.data.get('products') or [])
        return Response(AppointmentSerializer(appt).data)

    @action(detail=False, methods=['post'])
    def admin_validate_bulk(self, request):
        """
        Clôture en lot aux heures prévues : ``{ "ids": [..] }``. Pour une
        société qui travaille sans l'application mobile des équipes. Les
        passages déjà terminés sont ignorés, ceux d'une autre société
        introuvables (queryset filtré par société).
        """
        company_id = get_request_company_id(request)
        if _user_role(request, company_id) == 'agent':
            return Response({'error': 'Action réservée à un responsable.'}, status=status.HTTP_403_FORBIDDEN)
        try:
            ids = [int(i) for i in (request.data.get('ids') or [])]
        except (TypeError, ValueError):
            return Response({'error': 'Passages invalides.'}, status=status.HTTP_400_BAD_REQUEST)
        if not ids:
            return Response({'error': 'Aucun passage sélectionné.'}, status=status.HTTP_400_BAD_REQUEST)

        done = skipped = 0
        errors = []
        for appt in self.get_queryset().filter(id__in=ids).select_related('client', 'company'):
            if appt.status == 'done':
                skipped += 1
                continue
            try:
                self._admin_complete(request, appt)
                done += 1
            except ValueError as exc:
                errors.append({'id': appt.id, 'error': str(exc)})
        return Response({'done': done, 'skipped': skipped, 'errors': errors})

    @staticmethod
    def _replace_products(appt, products):
        appt.products_used.all().delete()
        for p in products:
            AppointmentProduct.objects.create(
                appointment=appt,
                article_id=p.get('article') or None,
                article_name=(p.get('article_name') or '').strip(),
                quantity=p.get('quantity') or 1,
            )

    @action(detail=True, methods=['post'])
    def set_products(self, request, pk=None):
        """
        Met à jour uniquement les produits/quantités d'un passage, sans toucher
        au pointage (check_in/check_out) ni au statut. Utile quand la visite a
        été clôturée (ex: validation manuelle tardive) sans saisie des produits.
        Payload: ``{ "products": [{"article": id, "article_name": "...", "quantity": n}] }``
        """
        appt = self.get_object()
        self._replace_products(appt, request.data.get('products', []) or [])
        return Response(AppointmentSerializer(appt).data)


class PassageRequestViewSet(viewsets.ModelViewSet):
    """
    Demandes de validation manuelle d'un pointage (responsable absent).

    - L'agent crée une demande (``POST {client}``) puis interroge son statut
      (``GET /<id>/``) jusqu'à acceptation/refus côté web.
    - Un responsable liste les demandes en attente (``GET ?status=pending``)
      et les valide (``POST /<id>/approve/``) ou refuse (``POST /<id>/reject/``).
    """
    serializer_class = PassageRequestSerializer
    permission_classes = BASE_PERMISSIONS
    filterset_fields = ['status', 'agent']
    http_method_names = ['get', 'post']

    def get_queryset(self):
        qs = PassageRequest.objects.select_related('appointment__client', 'appointment__site', 'agent')
        company_id = get_request_company_id(self.request)
        if not company_id:
            return qs.none()
        qs = qs.filter(company_id=company_id)
        # Un agent ne voit que ses propres demandes.
        if _user_role(self.request, company_id) == 'agent':
            qs = qs.filter(agent=self.request.user)
        status_param = self.request.query_params.get('status')
        if status_param:
            qs = qs.filter(status=status_param)
        return qs

    def create(self, request, *args, **kwargs):
        company_id = get_request_company_id(request)
        if not company_id:
            return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

        from apps.contacts.models import Contact
        client = Contact.objects.filter(id=request.data.get('client'), company_id=company_id).first()
        if not client:
            return Response({'error': 'Client introuvable.'}, status=status.HTTP_404_NOT_FOUND)

        today = timezone.now().date()
        appt = Appointment.objects.filter(
            company_id=company_id, agent=request.user, client=client, date=today,
        ).exclude(status='cancelled').order_by('check_in_at', 'start_time').first()
        if not appt:
            appt = Appointment.objects.create(
                company_id=company_id, agent=request.user, client=client, date=today,
                start_time=timezone.now().time().replace(microsecond=0),
                status='planned', created_by=request.user,
            )

        if not appt.check_in_at:
            kind = 'check_in'
        elif not appt.check_out_at:
            kind = 'check_out'
        else:
            return Response({'error': 'Visite déjà clôturée.'}, status=status.HTTP_400_BAD_REQUEST)

        # Idempotence : une demande en attente pour ce pointage existe déjà.
        existing = PassageRequest.objects.filter(
            appointment=appt, kind=kind, status='pending',
        ).first()
        req = existing or PassageRequest.objects.create(
            company_id=company_id, appointment=appt, agent=request.user, kind=kind,
        )
        return Response(PassageRequestSerializer(req).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._resolve(request, approve=True)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._resolve(request, approve=False)

    def _resolve(self, request, approve):
        company_id = get_request_company_id(request)
        if _user_role(request, company_id) == 'agent':
            return Response({'error': 'Action réservée à un responsable.'}, status=status.HTTP_403_FORBIDDEN)

        req = self.get_object()
        if req.status != 'pending':
            return Response({'error': 'Demande déjà traitée.'}, status=status.HTTP_400_BAD_REQUEST)

        if approve:
            appt = req.appointment
            stamp = req.created_at  # l'agent était sur place au moment de la demande
            if req.kind == 'check_in':
                # Annule toute autre visite en cours du même agent (parité avec le scan).
                Appointment.objects.filter(
                    company_id=company_id, agent=req.agent, date=appt.date,
                    check_in_at__isnull=False, check_out_at__isnull=True,
                ).exclude(id=appt.id).exclude(status='cancelled').update(status='cancelled')
                appt.check_in_at = stamp
                appt.status = 'in_progress'
            else:
                appt.check_out_at = stamp
                appt.status = 'done'
            appt.save()

        req.status = 'approved' if approve else 'rejected'
        req.resolved_at = timezone.now()
        req.resolved_by = request.user
        req.save()
        return Response(PassageRequestSerializer(req).data)


def _resolve_client(company_id, identifier):
    """Find the client matching a scanned QR identifier (reverse of the QR build)."""
    from apps.contacts.models import Contact
    from apps.fiscal.models import FiscalData

    identifier = (identifier or '').strip()
    if not identifier:
        return None

    # Fallback identifier of the form CLI-<id>.
    if identifier.upper().startswith('CLI-'):
        try:
            cid = int(identifier.split('-', 1)[1])
            return Contact.objects.filter(id=cid, company_id=company_id).first()
        except (ValueError, IndexError):
            pass

    fd = FiscalData.objects.filter(company_id=company_id).filter(
        Q(unique_identifier=identifier) | Q(vat_number=identifier) | Q(fiscal_registration=identifier)
    ).select_related('contact').first()
    if fd and fd.contact:
        return fd.contact

    return Contact.objects.filter(company_id=company_id, customer_code=identifier).first()


def _resolve_site(company_id, identifier):
    """Find the site matching a scanned QR identifier of the form ``SITE-<id>``."""
    from apps.sites.models import Site

    identifier = (identifier or '').strip()
    if not identifier.upper().startswith('SITE-'):
        return None
    try:
        sid = int(identifier.split('-', 1)[1])
    except (ValueError, IndexError):
        return None
    return Site.objects.filter(id=sid, company_id=company_id).first()


def _capture_geo(obj, request):
    """Renseigne les coordonnées précises d'un point d'intervention (site OU
    siège du client) depuis le GPS du téléphone au pointage (piste B). Le GPS
    fait autorité : il remplit un point sans position et met à niveau un
    géocodage région, mais ne réécrit pas un GPS déjà posé.
    """
    if obj is None:
        return
    try:
        lat = float(request.data.get('latitude'))
        lng = float(request.data.get('longitude'))
    except (TypeError, ValueError):
        return
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        return
    if obj.geo_source == 'gps':
        return  # déjà géolocalisé précisément
    obj.latitude = round(lat, 8)
    obj.longitude = round(lng, 8)
    obj.geo_source = 'gps'
    obj.geo_updated_at = timezone.now()
    obj.save(update_fields=['latitude', 'longitude', 'geo_source', 'geo_updated_at'])


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def scan(request):
    """
    Field check-in / check-out via QR scan.

    The agent scans the client's QR code at entry then exit. The first scan of the
    day stamps ``check_in_at`` (visit en cours), the second stamps ``check_out_at``
    (visite terminée) and yields the real duration. If no visit was planned for the
    day, one is created on the fly.
    """
    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

    identifier = request.data.get('identifier', '')

    # QR site (« SITE-<id> ») : on pointe sur le site, le client en découle.
    site = _resolve_site(company_id, identifier)
    if site:
        client = site.contacts.first()
        if not client:
            return Response(
                {'error': f"Le site « {site.designation} » n'a aucun client associé."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    else:
        client = _resolve_client(company_id, identifier)
        if not client:
            return Response(
                {'error': f"Client introuvable pour l'identifiant « {identifier} »."},
                status=status.HTTP_404_NOT_FOUND,
            )

    # Piste B : relève la position GPS au pointage si l'app l'a envoyée — sur le
    # site scanné, ou sur le siège du client si le pointage est au siège.
    _capture_geo(site or client, request)

    now = timezone.now()
    today = now.date()
    # Le passage du jour : rattaché au site scanné le cas échéant, sinon au client.
    appt_qs = Appointment.objects.filter(
        company_id=company_id, agent=request.user, date=today,
    ).exclude(status='cancelled')
    appt_qs = appt_qs.filter(site=site) if site else appt_qs.filter(client=client)
    appt = appt_qs.order_by('check_in_at', 'start_time').first()

    # Un passage planifié sur ce site peut viser un autre client que le 1er lié.
    if appt and appt.client:
        client = appt.client

    created = False
    if not appt:
        appt = Appointment.objects.create(
            company_id=company_id, agent=request.user, client=client, site=site, date=today,
            start_time=now.time().replace(microsecond=0), status='planned', created_by=request.user,
        )
        created = True

    force = bool(request.data.get('force'))

    if not appt.check_in_at:
        # On démarre une nouvelle visite : y a-t-il déjà une visite en cours
        # (autre client, entrée pointée mais pas de sortie) ?
        in_progress = Appointment.objects.filter(
            company_id=company_id, agent=request.user, date=today,
            check_in_at__isnull=False, check_out_at__isnull=True,
        ).exclude(id=appt.id).exclude(status='cancelled').select_related('client').first()

        if in_progress and not force:
            # On informe le mobile : confirmer annulera la visite en cours.
            return Response({
                'conflict': True,
                'in_progress_client': in_progress.client.name if in_progress.client else '—',
                'in_progress_id': in_progress.id,
                'client_name': client.name,
            })

        if in_progress and force:
            in_progress.status = 'cancelled'
            in_progress.save()

        appt.check_in_at = now
        appt.status = 'in_progress'
        action = 'check_in'
    elif not appt.check_out_at:
        appt.check_out_at = now
        appt.status = 'done'
        action = 'check_out'
    else:
        return Response({
            'action': 'already_done',
            'client_name': client.name,
            'appointment': AppointmentSerializer(appt).data,
        })

    appt.save()
    return Response({
        'action': action,
        'created': created,
        'client_name': client.name,
        'duration_minutes': appt.actual_duration_minutes,
        'appointment': AppointmentSerializer(appt).data,
    })


# Lu aussi par la facturation des passages (quotas des conventions).
@module_access('planning', 'passages', 'scan', 'billing')
@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def stats(request):
    """
    Statistiques des passages (visites) sur une période.

    Période par défaut: mois courant. Filtres: ``date_from``, ``date_to``,
    ``agent``, ``client``, ``status``. Renvoie totaux, répartition par statut,
    par agent (temps passé), par client, et produits/quantités utilisés.
    """
    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)
    cancel_overdue_appointments(company_id)

    today = timezone.now().date()
    date_from = _parse_date(request.query_params.get('date_from')) or today.replace(day=1)
    date_to = _parse_date(request.query_params.get('date_to')) or today

    qs = Appointment.objects.filter(company_id=company_id, date__gte=date_from, date__lte=date_to)
    if request.query_params.get('agent'):
        qs = qs.filter(agent_id=request.query_params['agent'])
    if request.query_params.get('client'):
        qs = qs.filter(client_id=request.query_params['client'])
    if request.query_params.get('status'):
        qs = qs.filter(status=request.query_params['status'])

    # Un agent ne voit que ses propres passages.
    role = UserCompanyRole.objects.filter(
        user=request.user, company_id=company_id, is_active=True,
    ).values_list('role', flat=True).first()
    if role == 'agent':
        qs = qs.filter(agent=request.user)

    appts = list(qs.select_related('agent', 'client').prefetch_related('products_used__article'))
    data = _compute_stats(appts, today)
    data['period'] = {'start': date_from, 'end': date_to}
    _enrich_convention_quota(data['by_client'], company_id, date_from, date_to)
    return Response(data)


# Noms des champs mensuels de la convention, indexés par numéro de mois (1-12).
_MONTH_FIELDS = [
    'january', 'february', 'march', 'april', 'may', 'june',
    'july', 'august', 'september', 'october', 'november', 'december',
]


def _months_in_range(date_from, date_to):
    """Liste des (année, mois) couverts par la période."""
    months = []
    y, m = date_from.year, date_from.month
    while (y, m) <= (date_to.year, date_to.month):
        months.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def _enrich_convention_quota(by_client, company_id, date_from, date_to):
    """
    Ajoute à chaque client le quota de passages prévu par sa convention sur la
    période (somme des valeurs mensuelles) et le statut d'atteinte.
    """
    from apps.contacts.models import Convention

    month_nums = {m for (_, m) in _months_in_range(date_from, date_to)}
    fields = [_MONTH_FIELDS[m - 1] for m in sorted(month_nums)]

    client_ids = [c['client_id'] for c in by_client]
    quotas = {}
    if client_ids and fields:
        for conv in Convention.objects.filter(company_id=company_id, contact_id__in=client_ids):
            q = sum(getattr(conv, f, 0) or 0 for f in fields)
            quotas[conv.contact_id] = quotas.get(conv.contact_id, 0) + q

    for c in by_client:
        quota = quotas.get(c['client_id'], 0)
        c['quota'] = quota
        c['quota_reached'] = bool(quota) and c['visits'] >= quota


def _compute_stats(appts, today):
    """Aggregate a list of appointments into the stats dict."""
    def dur(a):
        return a.actual_duration_minutes or 0

    total = len(appts)
    completed = sum(1 for a in appts if a.check_out_at)
    not_pointed = sum(1 for a in appts if not a.check_in_at and a.status != 'cancelled' and a.date < today)
    total_minutes = sum(dur(a) for a in appts)
    # Taux de complétion : basé sur les passages échus (date <= aujourd'hui, non
    # annulés). Sinon les passages planifiés à venir feraient chuter le taux.
    due = sum(1 for a in appts if a.status != 'cancelled' and a.date <= today)

    by_status, by_agent, by_client, products = {}, {}, {}, {}
    for a in appts:
        by_status[a.status] = by_status.get(a.status, 0) + 1

        ag = by_agent.setdefault(a.agent_id, {
            'agent_id': a.agent_id,
            'agent_name': (a.agent.get_full_name() or a.agent.username) if a.agent else '—',
            'visits': 0, 'completed': 0, 'total_minutes': 0,
        })
        ag['visits'] += 1
        if a.check_out_at:
            ag['completed'] += 1
        ag['total_minutes'] += dur(a)

        cl = by_client.setdefault(a.client_id, {
            'client_id': a.client_id, 'client_name': a.client.name if a.client else '—',
            'visits': 0, 'total_minutes': 0,
        })
        cl['visits'] += 1
        cl['total_minutes'] += dur(a)

        for p in a.products_used.all():
            key = p.article_id if p.article_id else f'free:{p.article_name}'
            pr = products.setdefault(key, {
                'article_id': p.article_id,
                'article_name': p.article_name or (p.article.name if p.article else 'Produit'),
                'total_quantity': 0.0, 'occurrences': 0,
            })
            pr['total_quantity'] += float(p.quantity or 0)
            pr['occurrences'] += 1

    for ag in by_agent.values():
        ag['avg_minutes'] = round(ag['total_minutes'] / ag['completed']) if ag['completed'] else 0

    return {
        'totals': {
            'visits': total,
            'completed': completed,
            'not_pointed': not_pointed,
            'completion_rate': round(100 * completed / due) if due else 0,
            'total_minutes': total_minutes,
            'avg_minutes': round(total_minutes / completed) if completed else 0,
        },
        'by_status': by_status,
        'by_agent': sorted(by_agent.values(), key=lambda x: -x['total_minutes']),
        'by_client': sorted(by_client.values(), key=lambda x: -x['visits']),
        'products': sorted(products.values(), key=lambda x: -x['total_quantity']),
    }


def _fmt_minutes(m):
    m = int(m or 0)
    h, mn = m // 60, m % 60
    return f"{h}h {mn:02d}min" if h else f"{mn} min"


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def agent_report(request):
    """Fiche agent au format PDF (synthèse + clients + produits + passages)."""
    from django.http import HttpResponse
    from django.template.loader import render_to_string
    from apps.companies.models import Company

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)
    agent_id = request.query_params.get('agent')
    if not agent_id:
        return Response({'error': 'Agent requis.'}, status=status.HTTP_400_BAD_REQUEST)

    today = timezone.now().date()
    date_from = _parse_date(request.query_params.get('date_from')) or today.replace(day=1)
    date_to = _parse_date(request.query_params.get('date_to')) or today

    qs = Appointment.objects.filter(
        company_id=company_id, agent_id=agent_id, date__gte=date_from, date__lte=date_to,
    ).select_related('agent', 'client', 'site').prefetch_related('products_used__article')
    appts = sorted(qs, key=lambda a: (a.date, a.start_time))
    data = _compute_stats(appts, today)

    # Restreint à un agent de la société (évite de divulguer le nom d'un
    # utilisateur d'une autre société via un id arbitraire).
    agent = User.objects.filter(id=agent_id, companies__id=company_id).first()
    company = Company.objects.filter(id=company_id).first()

    passages = [{
        'date': a.date, 'start_time': a.start_time.strftime('%H:%M') if a.start_time else '',
        'client': a.client.name if a.client else '—',
        'site': a.site.designation if a.site else 'Siège',
        'duration': _fmt_minutes(a.actual_duration_minutes) if a.actual_duration_minutes is not None else '—',
        'status': a.get_status_display(),
        'products': ', '.join(f"{p.article_name or 'Produit'} x{p.quantity:g}" for p in a.products_used.all()),
    } for a in appts]

    html = render_to_string('scheduling/agent_report.html', {
        'company': company,
        'company_logo': company_logo_data_uri(company),
        'agent_name': (agent.get_full_name() or agent.username) if agent else '—',
        'agent_email': agent.email if agent else '',
        'period': {'start': date_from, 'end': date_to},
        'totals': data['totals'],
        'totals_time': _fmt_minutes(data['totals']['total_minutes']),
        'totals_avg': _fmt_minutes(data['totals']['avg_minutes']),
        'by_client': [{**c, 'time': _fmt_minutes(c['total_minutes'])} for c in data['by_client']],
        'products': data['products'],
        'passages': passages,
        'generated_at': timezone.now(),
    })

    try:
        from weasyprint import HTML
    except Exception:
        return Response({'error': 'PDF indisponible (WeasyPrint manquant).'}, status=500)

    pdf = HTML(string=html).write_pdf()
    resp = HttpResponse(pdf, content_type='application/pdf')
    safe = (data['by_agent'][0]['agent_name'] if data['by_agent'] else 'agent').replace(' ', '_')
    resp['Content-Disposition'] = f'attachment; filename="fiche_{safe}_{date_from}_{date_to}.pdf"'
    return resp


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def team_month_planning(request):
    """Planning mensuel d'une équipe : PDF (calendrier lun→dim) ou Excel (?output=xlsx).

    Le paramètre s'appelle ``output`` et non ``format`` : DRF réserve
    ``?format=`` à la négociation de contenu et répondrait 404.
    """
    import calendar
    from django.http import HttpResponse
    from django.template.loader import render_to_string
    from apps.companies.models import Company
    from .client_planning import month_label, month_last_day, parse_month

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)
    agent = User.objects.filter(id=request.query_params.get('agent') or 0, companies__id=company_id).first()
    if not agent:
        return Response({'error': 'Équipe requise.'}, status=status.HTTP_400_BAD_REQUEST)
    first = parse_month(request.query_params.get('month'), timezone.now().date().replace(day=1))
    last = month_last_day(first)

    appts = list(Appointment.objects
                 .filter(company_id=company_id, agent=agent, date__gte=first, date__lte=last)
                 .exclude(status='cancelled')
                 .select_related('client', 'site')
                 .order_by('date', 'start_time'))
    by_day = {}
    for a in appts:
        by_day.setdefault(a.date, []).append({
            'time': a.start_time.strftime('%H:%M') if a.start_time else '',
            'client': a.client.name if a.client else '—',
            'site': a.site.designation if a.site else '',
            'status': a.status,
        })

    weeks = [[{'day': d, 'in_month': d.month == first.month, 'visits': by_day.get(d, [])} for d in week]
             for week in calendar.Calendar(firstweekday=0).monthdatescalendar(first.year, first.month)]
    weekdays = ['Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche']
    agent_name = agent.get_full_name() or agent.username
    company = Company.objects.filter(id=company_id).first()
    filename = f'planning_{agent_name.replace(" ", "_")}_{first:%Y-%m}'

    if request.query_params.get('output') == 'xlsx':
        content = _team_month_xlsx(company, agent_name, first, appts, weeks, weekdays)
        resp = HttpResponse(
            content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resp['Content-Disposition'] = f'attachment; filename="{filename}.xlsx"'
        return resp

    html = render_to_string('scheduling/team_month_planning.html', {
        'company': company,
        'company_logo': company_logo_data_uri(company),
        'agent_name': agent_name,
        'month_label': month_label(first),
        'weekdays': weekdays,
        'weeks': weeks,
        'total': len(appts),
        'generated_at': timezone.now(),
    })

    try:
        from weasyprint import HTML
    except Exception:
        return Response({'error': 'PDF indisponible (WeasyPrint manquant).'}, status=500)

    resp = HttpResponse(HTML(string=html).write_pdf(), content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="{filename}.pdf"'
    return resp


def _team_month_xlsx(company, agent_name, first, appts, weeks, weekdays):
    """Classeur Excel du planning d'une équipe : liste détaillée + calendrier."""
    import io
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from .client_planning import WEEKDAYS_FR, month_label

    header_fill = PatternFill('solid', fgColor='2563EB')
    header_font = Font(bold=True, color='FFFFFF')
    thin = Side(style='thin', color='D1D5DB')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    status_labels = dict(Appointment.STATUS_CHOICES)
    title = f"Planning {month_label(first)} — Équipe : {agent_name}"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Passages'
    ws['A1'] = title
    ws['A1'].font = Font(bold=True, size=13)
    ws['A2'] = f"{company.name if company else ''} · {len(appts)} passage(s)"
    ws['A2'].font = Font(color='6B7280')
    headers = ['Date', 'Jour', 'Arrivée', 'Départ', 'Client', 'Site', 'Statut', 'Notes']
    for col, label in enumerate(headers, 1):
        cell = ws.cell(row=4, column=col, value=label)
        cell.fill, cell.font, cell.border = header_fill, header_font, border
    for row, a in enumerate(appts, 5):
        values = [
            a.date, WEEKDAYS_FR[a.date.weekday()],
            a.start_time.strftime('%H:%M') if a.start_time else '',
            a.end_time.strftime('%H:%M') if a.end_time else '',
            a.client.name if a.client else '—',
            a.site.designation if a.site else 'Siège',
            status_labels.get(a.status, a.status), a.notes or '',
        ]
        for col, value in enumerate(values, 1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.border = border
        ws.cell(row=row, column=1).number_format = 'DD/MM/YYYY'
    for col, width in enumerate([12, 11, 9, 9, 32, 28, 12, 40], 1):
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = 'A5'
    if appts:
        ws.auto_filter.ref = f"A4:H{4 + len(appts)}"

    cal = wb.create_sheet('Calendrier')
    cal['A1'] = title
    cal['A1'].font = Font(bold=True, size=13)
    for col, label in enumerate(weekdays, 1):
        cell = cal.cell(row=3, column=col, value=label)
        cell.fill, cell.font, cell.border = header_fill, header_font, border
        cell.alignment = Alignment(horizontal='center')
        cal.column_dimensions[get_column_letter(col)].width = 28
    out_fill = PatternFill('solid', fgColor='F3F4F6')
    for r, week in enumerate(weeks, 4):
        lines_max = 1
        for c, cell_data in enumerate(week, 1):
            lines = [str(cell_data['day'].day)]
            if cell_data['in_month']:
                lines += [f"{v['time']} {v['client']}" + (f" · {v['site']}" if v['site'] else '')
                          for v in cell_data['visits']]
            cell = cal.cell(row=r, column=c, value='\n'.join(lines))
            cell.alignment = Alignment(wrap_text=True, vertical='top')
            cell.border = border
            if not cell_data['in_month']:
                cell.fill = out_fill
                cell.font = Font(color='9CA3AF')
            lines_max = max(lines_max, len(lines))
        cal.row_dimensions[r].height = max(45, 15 * lines_max)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@module_access('planning', 'passages')
@api_view(['GET', 'PUT'])
@permission_classes(BASE_PERMISSIONS)
def scheduling_settings(request):
    """Réglages du planning de la société.

    ``auto_cancel_overdue`` : annuler chaque nuit les passages dépassés non
    pointés. À désactiver quand les passages sont clôturés depuis le web.
    """
    company, error = _manager_guard(request)
    if error:
        return error
    if request.method == 'PUT' and 'auto_cancel_overdue' in request.data:
        company.auto_cancel_overdue_passages = bool(request.data.get('auto_cancel_overdue'))
        company.save(update_fields=['auto_cancel_overdue_passages'])
        ActivityLogger.log_activity(
            user=request.user, company=company, activity_type='company_updated',
            description=('Annulation automatique des passages non pointés '
                         + ('activée' if company.auto_cancel_overdue_passages else 'désactivée')),
            related_object=company, request=request)
    return Response({'auto_cancel_overdue': company.auto_cancel_overdue_passages})


@module_access('planning')
@api_view(['POST'])
@permission_classes(BASE_PERMISSIONS)
def copy_planning(request):
    """Copie le planning d'un mois vers les mois suivants.

    Corps : {source_month: 'YYYY-MM', to_month: 'YYYY-MM' (inclus, défaut =
    mois suivant), mode: 'weekday'|'date', agent: id (option), dry_run: bool}.
    Les mois cibles vont du mois qui suit la source jusqu'à ``to_month``.
    ``dry_run`` renvoie l'aperçu (passages à créer / déjà présents par mois).
    """
    from .client_planning import next_month, parse_month
    from .planning_copy import MODES, copy_planning as do_copy, months_between

    company, error = _manager_guard(request)
    if error:
        return error
    source = parse_month(request.data.get('source_month'))
    if not source:
        return Response({'error': 'Mois source requis (AAAA-MM).'}, status=status.HTTP_400_BAD_REQUEST)
    first_target = next_month(source)
    until = parse_month(request.data.get('to_month'), first_target)
    if until < first_target:
        return Response({'error': 'Le mois de fin doit suivre le mois copié.'},
                        status=status.HTTP_400_BAD_REQUEST)
    targets = months_between(first_target, until)
    if len(targets) > 24:
        return Response({'error': 'Copie limitée à 24 mois.'}, status=status.HTTP_400_BAD_REQUEST)
    mode = request.data.get('mode') or 'weekday'
    if mode not in MODES:
        return Response({'error': 'Mode inconnu.'}, status=status.HTTP_400_BAD_REQUEST)
    agent_id = request.data.get('agent') or None
    if agent_id and not UserCompanyRole.objects.filter(
            company=company, user_id=agent_id, is_active=True).exists():
        return Response({'error': 'Équipe inconnue.'}, status=status.HTTP_400_BAD_REQUEST)

    dry_run = bool(request.data.get('dry_run'))
    result = do_copy(company.id, source, targets, mode=mode, agent_id=agent_id,
                     user=request.user, dry_run=dry_run)
    if not dry_run and result['created']:
        ActivityLogger.log_activity(
            user=request.user, company=company, activity_type='appointment_created',
            description=(f"Planning {source:%m/%Y} copié sur {len(targets)} mois "
                         f"({targets[0]:%m/%Y} → {targets[-1]:%m/%Y}) : "
                         f"{result['created']} passage(s) créé(s)"),
            related_object=company, request=request)
    return Response({**result, 'dry_run': dry_run})


def _manager_guard(request):
    """(société, None) ou (None, Response d'erreur). Réservé aux responsables."""
    from apps.companies.models import Company

    company_id = get_request_company_id(request)
    company = Company.objects.filter(id=company_id).first() if company_id else None
    if not company:
        return None, Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)
    if _user_role(request, company.id) == 'agent':
        return None, Response({'error': 'Action réservée à un responsable.'}, status=status.HTTP_403_FORBIDDEN)
    return company, None


@module_access('planning')
@api_view(['GET', 'PUT'])
@permission_classes(BASE_PERMISSIONS)
def client_planning_mail(request):
    """Envoi du planning aux clients : réglages (GET/PUT) et clients du mois (GET).

    GET ?month=YYYY-MM → réglages, variables disponibles et clients ayant des
    passages ce mois-là (email, nombre de passages, dernière mise à jour,
    dernier envoi). PUT → enregistre objet, texte, envoi auto et jour d'envoi.
    """
    from .client_planning import (
        DEFAULT_BODY, DEFAULT_SUBJECT, PLACEHOLDERS, auto_send_day, clean_planning_mail_settings,
        client_email, client_month_plannings, get_planning_mail_settings, next_month, parse_month,
    )
    from .models import PlanningMailLog

    company, error = _manager_guard(request)
    if error:
        return error

    if request.method == 'PUT':
        company.planning_mail_settings = clean_planning_mail_settings(request.data or {})
        company.save(update_fields=['planning_mail_settings'])
        cfg = company.planning_mail_settings
        ActivityLogger.log_activity(
            user=request.user, company=company, activity_type='company_updated',
            description=("Envoi du planning aux clients : "
                         + (f"automatique le {cfg['day']} du mois" if cfg['enabled'] else 'automatique désactivé')),
            related_object=company, request=request)

    today = timezone.localdate()
    first = parse_month(request.query_params.get('month'), next_month(today))
    settings_ = get_planning_mail_settings(company)

    last_sent = {}
    for client_id, created_at in (PlanningMailLog.objects
                                  .filter(company=company, month=first, success=True)
                                  .order_by('created_at')
                                  .values_list('client_id', 'created_at')):
        last_sent[client_id] = created_at

    clients = [{
        'id': item['client'].id,
        'name': item['client'].name,
        'email': client_email(item['client']),
        'passages': len(item['appointments']),
        'updated_at': item['updated_at'],
        'last_sent_at': last_sent.get(item['client'].id),
    } for item in client_month_plannings(company.id, first)]

    # Prochain envoi automatique (indicatif, pour l'interface).
    run_month = today if today.day <= auto_send_day(settings_['day'], today) else next_month(today)
    next_run = run_month.replace(day=auto_send_day(settings_['day'], run_month))

    return Response({
        'settings': settings_,
        'defaults': {'subject': DEFAULT_SUBJECT, 'body': DEFAULT_BODY},
        'placeholders': PLACEHOLDERS,
        'month': f'{first:%Y-%m}',
        'clients': clients,
        'next_auto_run': next_run if settings_['enabled'] else None,
        'next_auto_month': f'{next_month(next_run):%Y-%m}',
    })


@module_access('planning')
@api_view(['POST'])
@permission_classes(BASE_PERMISSIONS)
def client_planning_mail_send(request):
    """Envoie maintenant le planning du mois aux clients choisis.

    Corps : {month: 'YYYY-MM', client_ids: [..] (vide = tous), subject, body}.
    L'objet et le texte saisis ne s'appliquent qu'à cet envoi ; ils ne
    deviennent les modèles par défaut que s'ils sont enregistrés (PUT).
    """
    from .client_planning import parse_month, send_client_plannings

    company, error = _manager_guard(request)
    if error:
        return error
    first = parse_month(request.data.get('month'))
    if not first:
        return Response({'error': 'Mois requis (AAAA-MM).'}, status=status.HTTP_400_BAD_REQUEST)
    raw_ids = request.data.get('client_ids') or None
    try:
        client_ids = [int(c) for c in raw_ids] if raw_ids else None
    except (TypeError, ValueError):
        return Response({'error': 'Clients invalides.'}, status=status.HTTP_400_BAD_REQUEST)

    result = send_client_plannings(
        company, first, client_ids=client_ids,
        subject=request.data.get('subject'), body=request.data.get('body'),
        trigger='manual', user=request.user,
    )
    # Chaque envoi est tracé dans PlanningMailLog (client, adresse, succès).
    return Response(result)


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def agents_list(request):
    """List the company's field agents (users with the 'agent' role)."""
    company_id = get_request_company_id(request)
    if not company_id:
        return Response([])
    agent_ids = UserCompanyRole.objects.filter(
        company_id=company_id, role='agent', is_active=True,
    ).values_list('user_id', flat=True)
    agents = User.objects.filter(id__in=list(agent_ids), is_active=True).order_by('first_name', 'last_name')
    return Response(AgentSerializer(agents, many=True, context={'request': request}).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def optimize_route(request):
    """Optimise une tournée sur des **points d'intervention** (sites OU sièges
    des clients), pour un ou plusieurs agents.

    Body (au choix) :
      - ``points: [{type:'site'|'contact', id}]``
      - ``site_ids: [...]`` et/ou ``contact_ids: [...]``
      - ``agent: <id>`` + ``date: YYYY-MM-DD`` (construit depuis les passages du jour)
    Plus ``num_agents`` (défaut 1) pour répartir entre plusieurs agents (VRP).
    Ne garde que les points géolocalisés. Distances routières via OSRM si
    configuré, sinon vol d'oiseau.
    """
    from apps.sites.models import Site
    from apps.contacts.models import Contact
    from apps.scheduling.routing import optimize_multi

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

    # Spécification ordonnée des points : liste de (type, id).
    agent_id = request.data.get('agent')
    day = _parse_date(request.data.get('date'))
    spec = []
    if agent_id and day:
        appts = (Appointment.objects
                 .filter(company_id=company_id, agent_id=agent_id, date=day)
                 .exclude(status='cancelled').order_by('start_time'))
        seen = set()
        for a in appts:
            # Passage sur un site précis, sinon au siège du client.
            key = ('site', a.site_id) if a.site_id else (('contact', a.client_id) if a.client_id else None)
            if key and key not in seen:
                seen.add(key)
                spec.append(key)
    elif request.data.get('points'):
        for p in request.data['points']:
            t, i = p.get('type'), p.get('id')
            if t in ('site', 'contact') and i:
                spec.append((t, int(i)))
    else:
        for i in (request.data.get('site_ids') or []):
            spec.append(('site', i))
        for i in (request.data.get('contact_ids') or []):
            spec.append(('contact', i))

    site_ids = [i for (t, i) in spec if t == 'site']
    contact_ids = [i for (t, i) in spec if t == 'contact']
    sites = {s.id: s for s in Site.objects.filter(
        company_id=company_id, id__in=site_ids,
        latitude__isnull=False, longitude__isnull=False)}
    contacts = {c.id: c for c in Contact.objects.filter(
        company_id=company_id, id__in=contact_ids,
        latitude__isnull=False, longitude__isnull=False)}

    ordered, skipped = [], []
    for (t, i) in spec:
        obj = sites.get(i) if t == 'site' else contacts.get(i)
        if obj:
            ordered.append((t, obj))
        else:
            skipped.append({'type': t, 'id': i})

    # Libellés des points ignorés (non géolocalisés) pour un retour clair côté UI.
    if skipped:
        sk_sites = dict(Site.objects.filter(
            company_id=company_id, id__in=[s['id'] for s in skipped if s['type'] == 'site']
        ).values_list('id', 'designation'))
        sk_contacts = dict(Contact.objects.filter(
            company_id=company_id, id__in=[s['id'] for s in skipped if s['type'] == 'contact']
        ).values_list('id', 'name'))
        for s in skipped:
            s['label'] = (sk_sites.get(s['id']) if s['type'] == 'site'
                          else sk_contacts.get(s['id'])) or f"#{s['id']}"

    if len(ordered) < 2:
        return Response({'error': "Au moins 2 points géolocalisés sont nécessaires.",
                         'skipped': skipped}, status=status.HTTP_400_BAD_REQUEST)

    points = [(float(o.latitude), float(o.longitude)) for (t, o) in ordered]
    try:
        num_agents = max(1, min(int(request.data.get('num_agents') or 1), len(ordered)))
    except (TypeError, ValueError):
        num_agents = 1

    routes, total_km, base_km, source = optimize_multi(points, num_agents)
    speed = 30.0  # km/h urbain (estimation temps de trajet)

    def _pack_stop(seq, item):
        t, o = item
        if t == 'site':
            client = o.contacts.first()
            label, client_name = (o.designation or o.code), (client.name if client else None)
        else:
            label, client_name = o.name, o.name
        return {'sequence': seq, 'type': t, 'id': o.id, 'label': label, 'client': client_name,
                'lat': float(o.latitude), 'lng': float(o.longitude)}

    out_routes = [{
        'vehicle': v + 1,
        'km': round(r['km'], 2),
        'minutes': round(r['km'] / speed * 60),
        'stops': [_pack_stop(i + 1, ordered[idx]) for i, idx in enumerate(r['order'])],
    } for v, r in enumerate(routes)]

    saved = base_km - total_km
    return Response({
        'count': len(ordered),
        'agents': len(out_routes),
        'skipped': skipped,
        'distance_source': source,       # 'osrm' (routier réel) ou 'haversine'
        'optimized_km': round(total_km, 2),
        'baseline_km': round(base_km, 2),
        'saved_km': round(saved, 2),
        'saved_pct': round(saved / base_km * 100, 1) if base_km > 0 else 0,
        'optimized_minutes': round(total_km / speed * 60),
        'routes': out_routes,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def geo_points(request):
    """Points d'intervention géolocalisés (sites + sièges des clients) + couverture.
    Base commune de la carte et de l'optimisation de tournées."""
    from django.db.models import Count
    from apps.sites.models import Site
    from apps.contacts.models import Contact

    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)

    sites = Site.objects.filter(company_id=company_id)
    contacts = Contact.objects.filter(company_id=company_id, is_customer=True)
    sloc = sites.filter(latitude__isnull=False, longitude__isnull=False)
    cloc = contacts.filter(latitude__isnull=False, longitude__isnull=False)

    by_source = {}
    for qs in (sloc, cloc):
        for r in qs.values('geo_source').annotate(n=Count('id')):
            k = r['geo_source'] or 'unknown'
            by_source[k] = by_source.get(k, 0) + r['n']

    points = []
    for s in sloc.prefetch_related('contacts').only('id', 'code', 'designation', 'latitude', 'longitude', 'geo_source'):
        client = s.contacts.first()
        points.append({'type': 'site', 'id': s.id, 'label': s.designation or s.code,
                       'client': client.name if client else None,
                       'lat': float(s.latitude), 'lng': float(s.longitude), 'geo_source': s.geo_source})
    for c in cloc.only('id', 'name', 'latitude', 'longitude', 'geo_source'):
        points.append({'type': 'contact', 'id': c.id, 'label': c.name, 'client': c.name,
                       'lat': float(c.latitude), 'lng': float(c.longitude), 'geo_source': c.geo_source})

    return Response({
        'sites': {'total': sites.count(), 'located': sloc.count()},
        'contacts': {'total': contacts.count(), 'located': cloc.count()},
        'total': sites.count() + contacts.count(),
        'located': len(points),
        'unlocated': (sites.count() + contacts.count()) - len(points),
        'by_source': by_source,
        'points': points,
    })


def reoptimize_agent_day(company_id, agent_id, day, notify=True):
    """Ré-optimise l'ordre des passages géolocalisés d'une équipe pour une date,
    et réaffecte les créneaux horaires EXISTANTS dans le nouvel ordre (on garde
    les mêmes heures, on change juste quel arrêt est fait à quelle heure).

    Retourne {applied, optimized_km, baseline_km, saved_km}. Émet un push
    « planning mis à jour » à l'équipe si notify et si des créneaux ont bougé.
    """
    from apps.scheduling.routing import optimize_multi

    if not (company_id and agent_id and day):
        return {'applied': 0}
    appts = list(Appointment.objects
                 .filter(company_id=company_id, agent_id=agent_id, date=day)
                 .exclude(status='cancelled').select_related('site', 'client')
                 .order_by('start_time', 'id'))
    items = []
    for a in appts:
        o = a.site or (a.client if a.client_id else None)
        if o and o.latitude is not None and o.longitude is not None:
            items.append((a, (float(o.latitude), float(o.longitude))))
    if len(items) < 2:
        return {'applied': 0}

    points = [p for (_, p) in items]
    routes, total, base, _ = optimize_multi(points, 1)
    order = routes[0]['order']
    slots = sorted([a.start_time for (a, _) in items])

    changed = []
    for slot_i, idx in enumerate(order):
        a = items[idx][0]
        if a.start_time != slots[slot_i]:
            a.start_time = slots[slot_i]
            changed.append(a)
    if changed:
        Appointment.objects.bulk_update(changed, ['start_time'])
        if notify:
            notify_agent_appointment(items[0][0], 'rescheduled')
    return {'applied': len(changed), 'optimized_km': round(total, 2),
            'baseline_km': round(base, 2), 'saved_km': round(base - total, 2)}


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasModuleAccess])
def apply_route(request):
    """Applique l'ordre optimisé au planning : réordonne les créneaux de la
    journée d'une équipe. Body : {agent, date}."""
    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'Aucune société sélectionnée.'}, status=status.HTTP_400_BAD_REQUEST)
    agent_id = request.data.get('agent')
    day = _parse_date(request.data.get('date'))
    if not (agent_id and day):
        return Response({'error': "Choisissez une équipe et une date."}, status=status.HTTP_400_BAD_REQUEST)
    res = reoptimize_agent_day(company_id, agent_id, day, notify=True)
    if not res['applied']:
        return Response({'error': "Rien à appliquer (moins de 2 passages géolocalisés ce jour-là).",
                         **res}, status=status.HTTP_400_BAD_REQUEST)
    return Response({'message': f"{res['applied']} passage(s) réordonné(s) dans le planning.", **res})

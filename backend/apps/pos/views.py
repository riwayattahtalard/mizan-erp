"""
API du point de vente.

Les vues ne touchent pas à l'argent : toute opération qui crée un règlement,
une clôture ou un remboursement passe par ``apps.pos.services``.
"""
from decimal import Decimal, InvalidOperation

from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.tenant import get_request_company_id
from apps.pos import services
from apps.pos.models import (
    CashMovement, Floor, Order, OrderLine, Register, RegisterSession, Table,
)
from apps.pos.serializers import (
    CashMovementSerializer, FloorSerializer, OrderListSerializer, OrderSerializer,
    RegisterSerializer, RegisterSessionSerializer, TableSerializer,
)


def _refus(exc):
    return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


def _decimal(valeur, defaut=Decimal('0')):
    try:
        return Decimal(str(valeur))
    except (TypeError, InvalidOperation):
        return defaut


class RegisterViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = RegisterSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['pos.core']
    queryset = Register.objects.select_related('warehouse', 'default_contact')
    filterset_fields = ['mode', 'is_active']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]

    @action(detail=True, methods=['post'], url_path='open-session')
    def open_session(self, request, pk=None):
        try:
            session = services.open_session(
                self.get_object(), request.user,
                _decimal(request.data.get('opening_float')),
            )
        except services.PosError as exc:
            return _refus(exc)
        return Response(RegisterSessionSerializer(session).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def floor(self, request, pk=None):
        """Plan de salle : tables et tickets en cours."""
        return Response(services.floor_state(self.get_object()))


class RegisterSessionViewSet(CompanyFilterMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = RegisterSessionSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['pos.core']
    queryset = RegisterSession.objects.select_related('register', 'opened_by', 'closed_by')
    filterset_fields = ['register', 'status']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]

    @action(detail=True, methods=['get'])
    def z(self, request, pk=None):
        """Récapitulatif de la session : le rapport Z."""
        return Response(services.session_totals(self.get_object()))

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        try:
            session = services.close_session(
                self.get_object(), request.user,
                _decimal(request.data.get('counted_cash')),
                note=request.data.get('note', ''),
            )
        except services.PosError as exc:
            return _refus(exc)
        return Response(services.session_totals(session))

    @action(detail=True, methods=['get', 'post'], url_path='cash-movements')
    def cash_movements(self, request, pk=None):
        session = self.get_object()
        if request.method == 'GET':
            return Response(
                CashMovementSerializer(session.cash_movements.all(), many=True).data,
            )
        try:
            mouvement = services.cash_movement(
                session,
                request.data.get('kind', 'out'),
                _decimal(request.data.get('amount')),
                request.data.get('reason', ''),
                request.user,
            )
        except services.PosError as exc:
            return _refus(exc)
        compte = request.data.get('counterpart_account')
        if compte:
            CashMovement.objects.filter(pk=mouvement.pk).update(counterpart_account_id=compte)
            mouvement.refresh_from_db()
        return Response(CashMovementSerializer(mouvement).data,
                        status=status.HTTP_201_CREATED)


class OrderViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    permission_classes = BASE_PERMISSIONS
    required_features = ['pos.core']
    queryset = Order.objects.select_related('contact', 'table', 'session', 'invoice')
    filterset_fields = ['session', 'status', 'table', 'is_refund']
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['number', 'contact__name']

    def get_serializer_class(self):
        return OrderListSerializer if self.action == 'list' else OrderSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != 'list':
            qs = qs.prefetch_related('lines', 'payments')
        return qs

    def create(self, request, *args, **kwargs):
        """Ouvre un ticket sur une session (et non un enregistrement libre)."""
        session = self._session(request.data.get('session'))
        if session is None:
            return Response({'error': 'Session de caisse introuvable.'},
                            status=status.HTTP_400_BAD_REQUEST)
        table = self._objet(Table, request.data.get('table'))
        contact = self._contact(request.data.get('contact'))
        try:
            commande = services.open_order(
                session, request.user, table=table,
                covers=int(request.data.get('covers') or 0),
                contact=contact,
                client_uid=request.data.get('client_uid', ''),
            )
        except services.PosError as exc:
            return _refus(exc)
        return Response(OrderSerializer(commande).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='lines')
    def add_line(self, request, pk=None):
        from apps.articles.models import Article
        commande = self.get_object()
        article = self._objet(Article, request.data.get('article'))
        try:
            services.add_line(
                commande,
                article=article,
                label=request.data.get('label', ''),
                quantity=_decimal(request.data.get('quantity', 1), Decimal('1')),
                unit_price_ttc=(
                    _decimal(request.data['unit_price_ttc'])
                    if request.data.get('unit_price_ttc') is not None else None
                ),
                discount_percent=_decimal(request.data.get('discount_percent')),
                tax_rate=(
                    _decimal(request.data['tax_rate'])
                    if request.data.get('tax_rate') is not None else None
                ),
                course=request.data.get('course', ''),
                note=request.data.get('note', ''),
            )
        except services.PosError as exc:
            return _refus(exc)
        commande.refresh_from_db()
        return Response(OrderSerializer(commande).data)

    @action(detail=True, methods=['delete'], url_path=r'lines/(?P<line_id>\d+)')
    def remove_line(self, request, pk=None, line_id=None):
        commande = self.get_object()
        ligne = OrderLine.objects.filter(order=commande, pk=line_id).first()
        if ligne is None:
            return Response({'error': 'Ligne introuvable.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            services.remove_line(ligne)
        except services.PosError as exc:
            return _refus(exc)
        commande.refresh_from_db()
        return Response(OrderSerializer(commande).data)

    @action(detail=True, methods=['post'])
    def pay(self, request, pk=None):
        reglements = request.data.get('payments') or []
        if not isinstance(reglements, list) or not reglements:
            return Response({'error': 'Indiquez au moins un règlement.'},
                            status=status.HTTP_400_BAD_REQUEST)
        commande = self.get_object()
        try:
            services.pay_order(commande, reglements, request.user)
        except services.PosError as exc:
            return _refus(exc)
        commande.refresh_from_db()
        return Response(OrderSerializer(commande).data)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        try:
            commande = services.cancel_order(self.get_object(), request.user)
        except services.PosError as exc:
            return _refus(exc)
        return Response(OrderSerializer(commande).data)

    @action(detail=True, methods=['post'])
    def refund(self, request, pk=None):
        commande = self.get_object()
        session = self._session(request.data.get('session')) or commande.session
        try:
            ticket = services.refund_order(
                commande, session, request.user,
                line_quantities=request.data.get('line_quantities'),
                method=request.data.get('method', 'cash'),
            )
        except services.PosError as exc:
            return _refus(exc)
        return Response(OrderSerializer(ticket).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='invoice')
    def make_invoice(self, request, pk=None):
        commande = self.get_object()
        contact = self._contact(request.data.get('contact'))
        try:
            facture = services.invoice_order(commande, contact=contact, user=request.user)
        except services.PosError as exc:
            return _refus(exc)
        return Response({
            'invoice_id': facture.id,
            'invoice_number': facture.invoice_number,
            'total_amount': facture.total_amount,
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='send-to-kitchen')
    def send_to_kitchen(self, request, pk=None):
        commande = self.get_object()
        try:
            lignes = services.send_to_kitchen(commande, request.data.get('course', ''))
        except services.PosError as exc:
            return _refus(exc)
        return Response({
            'sent': [{'id': l.id, 'label': l.label, 'quantity': l.quantity,
                      'note': l.note, 'course': l.course} for l in lignes],
        })

    @action(detail=True, methods=['post'], url_path='move-table')
    def move_table(self, request, pk=None):
        table = self._objet(Table, request.data.get('table'))
        if table is None:
            return Response({'error': 'Table introuvable.'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            commande = services.move_table(self.get_object(), table)
        except services.PosError as exc:
            return _refus(exc)
        return Response(OrderSerializer(commande).data)

    @action(detail=True, methods=['post'])
    def split(self, request, pk=None):
        try:
            ticket = services.split_order(
                self.get_object(), request.data.get('line_ids') or [], request.user,
            )
        except services.PosError as exc:
            return _refus(exc)
        return Response(OrderSerializer(ticket).data, status=status.HTTP_201_CREATED)

    # -- résolution d'objets, toujours bornée à la société courante ---------

    def _objet(self, modele, pk):
        if not pk:
            return None
        return modele.objects.filter(
            pk=pk, company_id=get_request_company_id(self.request),
        ).first()

    def _session(self, pk):
        return self._objet(RegisterSession, pk)

    def _contact(self, pk):
        from apps.contacts.models import Contact
        return self._objet(Contact, pk)


class FloorViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = FloorSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['pos.restaurant']
    queryset = Floor.objects.select_related('register')
    filterset_fields = ['register']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]


class TableViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = TableSerializer
    permission_classes = BASE_PERMISSIONS
    required_features = ['pos.restaurant']
    queryset = Table.objects.select_related('floor')
    filterset_fields = ['floor', 'is_active']
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]


@api_view(['GET'])
@permission_classes(BASE_PERMISSIONS)
def pos_catalog(request):
    """
    Catalogue de vente : articles vendables, prix TTC prêts à afficher.

    La caisse a besoin du prix que le client paie, pas d'une base hors taxe
    qu'il faudrait recalculer à chaque touche.
    """
    from apps.articles.models import Article

    articles = Article.objects.filter(
        company_id=get_request_company_id(request), is_active=True, can_be_sold=True,
    ).select_related('category').order_by('category__name', 'name')[:2000]

    resultat = []
    for article in articles:
        prix, taux = services._prix_ttc(article)
        resultat.append({
            'id': article.id,
            'name': article.name,
            'code': article.code,
            'barcode': article.barcode,
            'category_id': article.category_id,
            'category': article.category.name if article.category else '',
            'price_ttc': str(prix),
            'tax_rate': str(taux),
            'stockable': article.article_type == 'stockable_product',
        })
    return Response(resultat)

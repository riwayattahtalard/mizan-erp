"""Jeux de données du point de vente pour les rapports paramétrables."""
from apps.reporting import registry
from apps.reporting.registry import BOOLEAN, CHOICE, DATE, NUMBER, Column


def _tickets(company_id):
    from apps.pos.models import Order

    return Order.objects.filter(company_id=company_id).select_related(
        'session__register', 'contact', 'table', 'invoice', 'created_by')


def _lignes(company_id):
    from apps.pos.models import OrderLine

    return OrderLine.objects.filter(order__company_id=company_id).select_related(
        'order__session__register', 'article__category')


registry.register(
    key='pos.orders',
    label='Tickets de caisse',
    module='pos',
    queryset=_tickets,
    date_field='created_at',
    default_columns=('number', 'created_at', 'register', 'total_ttc'),
    columns=[
        Column('number', 'Ticket'),
        Column('created_at', 'Date', kind=DATE),
        Column('status', 'Statut', kind=CHOICE, choices=('open', 'paid', 'cancelled')),
        Column('register', 'Caisse', path='session__register__name'),
        Column('session_number', 'Session', path='session__number', kind=NUMBER),
        Column('table', 'Table', path='table__name'),
        Column('covers', 'Couverts', kind=NUMBER, aggregatable=True),
        Column('contact_name', 'Client', path='contact__name'),
        Column('cashier', 'Caissier', path='created_by__first_name'),
        Column('is_refund', 'Remboursement', kind=BOOLEAN),
        Column('total_ht', 'Total HT', kind=NUMBER, aggregatable=True),
        Column('total_tax', 'TVA', kind=NUMBER, aggregatable=True),
        Column('total_ttc', 'Total TTC', kind=NUMBER, aggregatable=True),
        Column('total_discount', 'Remise', kind=NUMBER, aggregatable=True),
        Column('invoice_number', 'Facture', path='invoice__invoice_number'),
    ],
)

registry.register(
    key='pos.lines',
    label='Ventes par article (caisse)',
    module='pos',
    queryset=_lignes,
    date_field='order__created_at',
    default_columns=('label', 'quantity', 'line_ttc'),
    columns=[
        Column('label', 'Article'),
        Column('code', 'Code', path='article__code'),
        Column('category', 'Catégorie', path='article__category__name'),
        Column('date', 'Date', path='order__created_at', kind=DATE),
        Column('register', 'Caisse', path='order__session__register__name'),
        Column('course', 'Service', kind=CHOICE,
               choices=('starter', 'main', 'dessert', 'drink')),
        Column('quantity', 'Quantité', kind=NUMBER, aggregatable=True),
        Column('line_ht', 'Total HT', kind=NUMBER, aggregatable=True),
        Column('line_ttc', 'Total TTC', kind=NUMBER, aggregatable=True),
        Column('discount_amount', 'Remise', kind=NUMBER, aggregatable=True),
    ],
)

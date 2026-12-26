"""Jeux de données de la facturation, interrogeables par les rapports."""
from apps.reporting import registry
from apps.reporting.registry import CHOICE, DATE, NUMBER, TEXT, Column


def _factures(company_id):
    from apps.billing.models import Invoice

    return (Invoice.objects
            .filter(company_id=company_id, is_archived=False)
            .exclude(status='draft')
            .select_related('contact'))


registry.register(
    key='billing.invoices',
    label='Factures clients',
    module='billing',
    queryset=_factures,
    date_field='invoice_date',
    columns=[
        Column('invoice_number', 'N° de facture'),
        Column('invoice_date', 'Date', kind=DATE),
        Column('due_date', "Échéance", kind=DATE),
        Column('contact_name', 'Client', path='contact__name'),
        Column('document_type', 'Type', kind=CHOICE, choices=('invoice', 'credit_note')),
        Column('status', 'Statut', kind=CHOICE,
               choices=('sent', 'partial', 'paid', 'overdue', 'cancelled')),
        Column('subtotal_ht', 'Montant HT', kind=NUMBER, aggregatable=True),
        Column('total_tax', 'TVA', kind=NUMBER, aggregatable=True),
        Column('total_amount', 'Montant TTC', kind=NUMBER, aggregatable=True),
        Column('paid_amount', 'Payé', kind=NUMBER, aggregatable=True),
        Column('remaining_amount', 'Reste dû', kind=NUMBER, aggregatable=True),
        Column('notes', 'Notes', kind=TEXT),
    ],
    default_columns=('invoice_number', 'invoice_date', 'contact_name',
                     'status', 'total_amount', 'remaining_amount'),
)


def _devis(company_id):
    from apps.billing.models import SalesOrder

    return SalesOrder.objects.filter(company_id=company_id).select_related('contact')


registry.register(
    key='billing.quotes',
    label='Devis et commandes',
    module='billing',
    queryset=_devis,
    date_field='order_date',
    columns=[
        Column('order_number', 'N°'),
        Column('order_date', 'Date', kind=DATE),
        Column('contact_name', 'Client', path='contact__name'),
        Column('status', 'Statut', kind=CHOICE,
               choices=('draft', 'sent', 'confirmed', 'converted', 'cancelled')),
        Column('subtotal_ht', 'Montant HT', kind=NUMBER, aggregatable=True),
        Column('total_amount', 'Montant TTC', kind=NUMBER, aggregatable=True),
    ],
    default_columns=('order_number', 'order_date', 'contact_name', 'status',
                     'total_amount'),
)

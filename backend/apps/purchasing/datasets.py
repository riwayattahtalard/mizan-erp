"""Jeux de données des achats."""
from apps.reporting import registry
from apps.reporting.registry import CHOICE, DATE, NUMBER, Column


def _factures_achat(company_id):
    from apps.purchasing.models import PurchaseInvoice

    return PurchaseInvoice.objects.filter(
        company_id=company_id).select_related('supplier')


registry.register(
    key='purchasing.invoices',
    label="Factures fournisseurs",
    module='purchasing',
    queryset=_factures_achat,
    date_field='invoice_date',
    columns=[
        Column('invoice_number', 'N° de facture'),
        Column('invoice_date', 'Date', kind=DATE),
        Column('due_date', 'Échéance', kind=DATE),
        Column('supplier_name', 'Fournisseur', path='supplier__name'),
        Column('status', 'Statut', kind=CHOICE),
        Column('subtotal_ht', 'Montant HT', kind=NUMBER, aggregatable=True),
        Column('total_amount', 'Montant TTC', kind=NUMBER, aggregatable=True),
        Column('remaining_amount', 'Reste dû', kind=NUMBER, aggregatable=True),
    ],
    default_columns=('invoice_number', 'invoice_date', 'supplier_name',
                     'status', 'total_amount', 'remaining_amount'),
)

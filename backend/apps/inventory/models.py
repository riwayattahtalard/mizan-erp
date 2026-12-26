# backend/apps/inventory/models.py
"""
Gestion de stock avancée : multi-dépôts, lots avec péremption, valorisation.

Les niveaux de stock ne sont pas stockés mais calculés depuis les mouvements
(somme des entrées − sorties), ce qui rend l'historique incorruptible.
"""
from decimal import Decimal

from django.db import models

from apps.core.models import TimeStampedModel


class Warehouse(TimeStampedModel):
    """Dépôt / entrepôt de stockage."""
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='warehouses')
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=20, blank=True)
    address = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(
        default=False,
        help_text="Dépôt mouvementé par les factures d'achat et de vente")

    class Meta:
        db_table = 'warehouses'
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['company', 'name'], name='uniq_warehouse_name'),
        ]

    def __str__(self):
        return self.name

    @classmethod
    def default_for(cls, company):
        """
        Dépôt que mouvementent les factures, ou ``None``.

        Le dépôt marqué par défaut l'emporte ; à défaut on prend le plus ancien
        dépôt actif, ce qui donne le bon résultat sans rien paramétrer dans le
        cas courant d'une société à un seul dépôt. ``None`` quand la société ne
        tient pas de dépôt : elle ne suit alors pas de stock, et ses factures
        ne doivent pas en inventer un.
        """
        qs = cls.objects.filter(company=company, is_active=True)
        return qs.filter(is_default=True).first() or qs.order_by('id').first()


class StockLot(TimeStampedModel):
    """Lot d'un article (n° de lot fournisseur + date de péremption)."""
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)
    article = models.ForeignKey('articles.Article', on_delete=models.CASCADE,
                                related_name='lots')
    lot_number = models.CharField(max_length=100)
    expiry_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = 'stock_lots'
        ordering = ['expiry_date', 'lot_number']
        constraints = [
            models.UniqueConstraint(fields=['company', 'article', 'lot_number'],
                                    name='uniq_lot_per_article'),
        ]
        indexes = [models.Index(fields=['company', 'expiry_date'])]

    def __str__(self):
        return f"{self.lot_number} ({self.article.name})"


class StockMove(TimeStampedModel):
    """Mouvement de stock : entrée, sortie, ajustement ou transfert.

    Quantités toujours positives sauf pour 'adjust' (delta signé). Un transfert
    est un seul mouvement avec dépôt source (warehouse) et destination
    (warehouse_dest).
    """
    MOVE_TYPES = [
        ('in', 'Entrée'),
        ('out', 'Sortie'),
        ('adjust', 'Ajustement'),
        ('transfer', 'Transfert'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='stock_moves')
    article = models.ForeignKey('articles.Article', on_delete=models.PROTECT,
                                related_name='stock_moves')
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT,
                                  related_name='moves')
    warehouse_dest = models.ForeignKey(Warehouse, on_delete=models.PROTECT,
                                       null=True, blank=True, related_name='moves_in',
                                       help_text="Dépôt destination (transferts uniquement)")
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, null=True, blank=True,
                            related_name='moves')
    move_type = models.CharField(max_length=10, choices=MOVE_TYPES)
    quantity = models.DecimalField(max_digits=15, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True,
                                    help_text="Coût unitaire (entrées) pour la valorisation CUMP")
    date = models.DateField()

    # Document d'origine. Un mouvement qui en porte un est *généré* : il se
    # régénère depuis sa facture et ne se saisit pas à la main (voir
    # apps.inventory.documents). Sans ces liens, une facture corrigée laissait
    # son ancien mouvement en place et le stock dérivait à chaque retouche.
    source_invoice = models.ForeignKey(
        'billing.Invoice', on_delete=models.CASCADE, null=True, blank=True,
        related_name='stock_moves')
    source_purchase_invoice = models.ForeignKey(
        'purchasing.PurchaseInvoice', on_delete=models.CASCADE, null=True, blank=True,
        related_name='stock_moves')
    reference = models.CharField(max_length=200, blank=True,
                                 help_text="BL, facture d'achat, inventaire…")
    notes = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        db_table = 'stock_moves'
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['company', 'article']),
            models.Index(fields=['company', 'warehouse']),
            models.Index(fields=['company', 'date']),
        ]

    def __str__(self):
        return f"{self.get_move_type_display()} {self.article.name} x{self.quantity}"

    @property
    def signed_quantity(self):
        """Effet du mouvement sur le dépôt principal (warehouse)."""
        if self.move_type == 'in':
            return self.quantity
        if self.move_type in ('out', 'transfer'):
            return -abs(self.quantity)
        return self.quantity  # adjust : delta signé tel que saisi


# Inventaires physiques : modèles séparés pour la lisibilité, réexportés ici
# pour que ``inventory.models`` reste le point d'entrée du module.
from apps.inventory.counts import StockCount, StockCountLine   # noqa: E402,F401

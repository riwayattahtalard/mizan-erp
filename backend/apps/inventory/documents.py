# backend/apps/inventory/documents.py
"""
Mouvements de stock produits par les factures.

**Le problème que ce module règle.** Le stock n'était mouvementé que par la
caisse et par les inventaires saisis à la main : ni une facture d'achat ni une
facture de vente ne le touchaient. Une société qui achète et revend sur facture
voyait donc un stock qui ne bougeait jamais — et, par ricochet, une
valorisation CUMP sans matière, une écriture de variation 37/603 calculée sur
du vide, et un bilan où les stocks restaient à zéro. Comme l'application tient
un inventaire *intermittent* (les achats partent directement en charge en 607,
et c'est la variation de clôture qui rétablit la vérité), ce trou faussait
aussi le résultat de tout ce qui avait été acheté sans être vendu.

**Principes.**

1. **Le mouvement appartient à son document.** Il porte le lien vers sa
   facture, se régénère quand celle-ci change et disparaît quand elle est
   annulée. Aucun cumul d'anciens mouvements ne subsiste après une correction.
2. **Seuls les articles stockables bougent.** Un service ou un consommable non
   suivi n'a jamais eu de stock ; lui en créer un produirait un négatif
   permanent.
3. **Un avoir remet en stock.** Une marchandise reprise revient au dépôt : sans
   ça, l'annulation d'une vente laisserait la sortie derrière elle.
4. **Pas de dépôt, pas de mouvement.** Une société qui ne tient pas de dépôt ne
   suit pas de stock ; ses factures ne doivent pas en inventer un.
"""
import logging
from decimal import Decimal

from django.db import transaction

from apps.inventory.models import StockMove, Warehouse

ZERO = Decimal('0.000')
logger = logging.getLogger(__name__)

# Même interrupteur d'esprit que la comptabilisation : les imports en masse
# reprennent l'historique tel quel et n'ont pas à le rejouer.
AUTO_MOVE_ENABLED = True


class StockDocumentError(Exception):
    """Refus métier sur la génération des mouvements d'un document."""


def _stockable(article):
    return article is not None and article.article_type == 'stockable_product'


@transaction.atomic
def sync_sales_invoice(invoice, user=None):
    """
    (Re)génère les sorties de stock d'une facture de vente.

    Un avoir produit l'inverse : une entrée, la marchandise revenant au dépôt.
    Les brouillons et les factures annulées n'en produisent aucune.
    """
    StockMove.objects.filter(source_invoice=invoice).delete()
    # Même règle d'existence qu'en comptabilité : une facture soldée par un
    # avoir garde sa sortie de stock, c'est l'avoir qui produit la reprise.
    if not invoice.exists_in_accounting or invoice.is_archived:
        return []

    depot = Warehouse.default_for(invoice.company)
    if depot is None:
        return []

    est_avoir = getattr(invoice, 'document_type', 'invoice') == 'credit_note'
    sens = 'in' if est_avoir else 'out'
    libelle = 'Avoir' if est_avoir else 'Facture'
    reference = f"{libelle} {invoice.invoice_number or invoice.pk}"

    mouvements = []
    for ligne in invoice.line_items.select_related('article'):
        if not _stockable(ligne.article):
            continue
        quantite = Decimal(ligne.quantity or 0)
        if quantite <= ZERO:
            continue
        mouvements.append(StockMove(
            company=invoice.company, article=ligne.article, warehouse=depot,
            move_type=sens, quantity=quantite,
            # Une reprise rentre à son prix d'achat, pas au prix de vente : le
            # CUMP se calcule sur des coûts, jamais sur du chiffre d'affaires.
            unit_cost=Decimal(ligne.article.cost or 0) if est_avoir else None,
            date=invoice.invoice_date, reference=reference,
            source_invoice=invoice, created_by=user,
        ))
    StockMove.objects.bulk_create(mouvements)
    return mouvements


@transaction.atomic
def sync_purchase_invoice(invoice, user=None):
    """
    (Re)génère les entrées de stock d'une facture d'achat.

    Le coût unitaire porté sur l'entrée est le prix d'achat HT de la ligne :
    c'est lui qui alimente le coût unitaire moyen pondéré, et donc la
    valorisation du stock au bilan.
    """
    StockMove.objects.filter(source_purchase_invoice=invoice).delete()
    if invoice.status == 'cancelled':
        return []

    depot = Warehouse.default_for(invoice.company)
    if depot is None:
        return []

    reference = f"Facture d'achat {invoice.invoice_number or invoice.pk}"
    mouvements = []
    for ligne in invoice.line_items.select_related('article'):
        if not _stockable(ligne.article):
            continue
        quantite = Decimal(ligne.quantity or 0)
        if quantite <= ZERO:
            continue
        mouvements.append(StockMove(
            company=invoice.company, article=ligne.article, warehouse=depot,
            move_type='in', quantity=quantite,
            unit_cost=Decimal(ligne.unit_cost or 0),
            date=invoice.invoice_date, reference=reference,
            source_purchase_invoice=invoice, created_by=user,
        ))
    StockMove.objects.bulk_create(mouvements)
    return mouvements


def resync_company(company):
    """
    Rejoue les mouvements de tous les documents d'une société.

    Sert au rattrapage : les factures antérieures à ce module n'ont jamais
    produit de mouvement, et leur stock est donc à reconstituer une fois.
    Renvoie le compte de documents traités.
    """
    from apps.billing.models import Invoice
    from apps.purchasing.models import PurchaseInvoice

    ventes = achats = 0
    for invoice in Invoice.objects.filter(company=company).exclude(
            status__in=('draft', 'cancelled')):
        sync_sales_invoice(invoice)
        ventes += 1
    for invoice in PurchaseInvoice.objects.filter(company=company).exclude(
            status='cancelled'):
        sync_purchase_invoice(invoice)
        achats += 1
    return {'ventes': ventes, 'achats': achats}

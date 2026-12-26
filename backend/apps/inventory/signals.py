# backend/apps/inventory/signals.py
"""
Branche les factures sur le stock.

Même contrat que la comptabilisation automatique (voir
``apps.accounting.signals``), pour les mêmes raisons :

1. **Un échec de mouvement ne fait jamais échouer la facture.** Le document de
   gestion prime ; l'incident est journalisé et se rattrape avec
   ``documents.resync_company``. Sous ``TESTING`` en revanche, une erreur
   inattendue est relancée — un filet silencieux en test transforme un bug en
   suite verte.
2. **Les imports en masse court-circuitent le mécanisme** via
   ``documents.AUTO_MOVE_ENABLED`` : ils reprennent l'historique tel quel.

Les lignes déclenchent la resynchronisation de leur facture, et non un
mouvement isolé : ajouter une ligne doit refaire le mouvement du document
entier, sinon le stock reste sur l'état d'avant.
"""
import logging

from django.conf import settings
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.inventory import documents

logger = logging.getLogger(__name__)


def _safe_sync(fn, document, label):
    if not documents.AUTO_MOVE_ENABLED:
        return
    try:
        fn(document)
    except Exception:
        logger.exception("Mouvement de stock impossible (%s #%s)", label, document.pk)
        if getattr(settings, 'TESTING', False):
            raise


def register():
    """Branche les récepteurs. Appelé depuis ``InventoryConfig.ready()``."""
    from apps.billing.models import Invoice, InvoiceItem
    from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem

    _connect(Invoice, documents.sync_sales_invoice, 'facture')
    _connect(PurchaseInvoice, documents.sync_purchase_invoice, "facture d'achat")

    _connect_child(InvoiceItem, lambda o: o.invoice,
                   documents.sync_sales_invoice, 'ligne de facture')
    _connect_child(PurchaseInvoiceItem, lambda o: o.purchase_invoice,
                   documents.sync_purchase_invoice, "ligne de facture d'achat")


def _connect(model, fn, label):
    uid = f'inventory_autostock_{model._meta.label_lower}'

    @receiver(post_save, sender=model, weak=False, dispatch_uid=uid)
    def _on_save(sender, instance, raw=False, **kwargs):
        if raw:                       # chargement de fixtures : pas de stock
            return
        _safe_sync(fn, instance, label)


def _connect_child(model, parent_of, fn, label):
    uid = f'inventory_autostock_child_{model._meta.label_lower}'

    def resync(instance):
        try:
            parent = parent_of(instance)
        except Exception:             # parent déjà supprimé (cascade)
            return
        if parent is not None:
            _safe_sync(fn, parent, label)

    @receiver(post_save, sender=model, weak=False, dispatch_uid=uid)
    def _on_save(sender, instance, raw=False, **kwargs):
        if not raw:
            resync(instance)

    @receiver(post_delete, sender=model, weak=False, dispatch_uid=f'{uid}_del')
    def _on_delete(sender, instance, **kwargs):
        resync(instance)

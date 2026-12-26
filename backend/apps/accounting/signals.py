# backend/apps/accounting/signals.py
"""
Comptabilisation automatique des documents de gestion.

Chaque document (facture, règlement, facture d'achat, paie, note de frais)
produit son écriture dès qu'il est enregistré, sans qu'on ait à lancer une
synchronisation. Le grand livre suit donc l'activité au lieu d'être en retard
d'un clic.

Deux principes :

1. **Une erreur de comptabilisation ne bloque jamais l'opération métier.** Si
   le plan comptable n'est pas semé ou si la période est verrouillée, on
   journalise l'incident et la facture est quand même enregistrée. Le
   diagnostic ``/accounting/journal-status/`` liste ensuite ce qui n'est pas
   passé, et ``/accounting/sync/`` rattrape.

   **Sauf en test.** Ce filet est indispensable en production et désastreux en
   test : il transforme un bug de comptabilisation en silence, et la suite
   passe au vert sur une écriture qui n'a jamais été écrite. C'est exactement
   ce qui est arrivé aux factures d'achat, dont la comptabilisation échouait
   sur chaque test sans que rien ne le signale. Sous ``TESTING``, une erreur
   inattendue est donc relancée.
2. **Les imports en masse court-circuitent le mécanisme** via
   ``posting.AUTO_POST_ENABLED`` : l'import Odoo écrit ses propres écritures.
"""
import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models.signals import post_save, post_delete, pre_delete
from django.dispatch import receiver

from apps.accounting.services import posting

logger = logging.getLogger(__name__)

# Champ de ``JournalEntry`` qui pointe vers chaque type de document.
_SOURCE_FIELDS = {
    'billing.invoice': 'source_invoice',
    'billing.payment': 'source_payment',
    'purchasing.purchaseinvoice': 'source_purchase_invoice',
    'purchasing.supplierpayment': 'source_supplier_payment',
    'hr.payrollperiod': 'source_payroll_period',
    'projects.expense': 'source_expense',
}


def safe_post(fn, instance, label):
    """
    Même filet, pour les documents comptabilisés sur action explicite plutôt
    que sur enregistrement — la clôture d'une caisse, par exemple : le
    comptage du tiroir ne doit pas être perdu parce que le plan comptable
    n'est pas semé.
    """
    return _safe_post(fn, instance, label)


def _safe_post(fn, instance, label):
    """Comptabilise sans jamais faire échouer l'enregistrement du document."""
    if not posting.AUTO_POST_ENABLED:
        return
    # Grand livre tenu ailleurs : l'application n'a pas à écrire par-dessus.
    if getattr(instance, 'company', None) and instance.company.external_ledger:
        return
    try:
        _refresh_totals(instance)
        fn(instance, repost=True)
    except posting.PostingError as exc:
        # Cas métier prévu (plan comptable absent, période verrouillée) : il a sa
        # place dans le diagnostic, pas dans une pile d'appels.
        logger.warning("Comptabilisation impossible (%s #%s) : %s", label, instance.pk, exc)
    except Exception:
        logger.exception("Erreur inattendue à la comptabilisation de %s #%s", label, instance.pk)
        # En production on continue : le document métier prime sur son écriture,
        # qui sera rattrapée par /accounting/sync/. En test, on veut savoir.
        if getattr(settings, 'TESTING', False):
            raise


def _refresh_totals(document):
    """
    Recalcule les montants du document avant de le comptabiliser.

    ``post_save`` est émis par ``super().save()``, donc **avant** que les
    modèles n'appellent leur propre ``update_amounts()`` : sans ce rafraîchis-
    sement, on comptabiliserait les totaux d'avant la modification (voire zéro
    pour une facture qui vient de recevoir sa première ligne).
    """
    update = getattr(document, 'update_amounts', None)
    if callable(update):
        update()


def register():
    """Branche les récepteurs. Appelé depuis ``AccountingConfig.ready()``."""
    from apps.billing.models import Invoice, InvoiceItem, Payment
    from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem, SupplierPayment
    from apps.hr.models import PayrollPeriod, Payslip
    from apps.projects.models import Expense

    documents = [
        (Invoice, posting.post_invoice, 'facture'),
        (Payment, posting.post_payment, 'règlement'),
        (PurchaseInvoice, posting.post_purchase_invoice, "facture d'achat"),
        (SupplierPayment, posting.post_supplier_payment, 'règlement fournisseur'),
        (PayrollPeriod, posting.post_payroll_period, 'paie'),
        (Expense, posting.post_expense, 'note de frais'),
    ]
    for model, fn, label in documents:
        _connect(model, fn, label)

    # Les lignes ne se comptabilisent pas seules : elles font resortir
    # l'écriture de leur document. Sans ça, ajouter une ligne à une facture
    # laisserait l'écriture figée sur les montants d'avant.
    children = [
        (InvoiceItem, lambda o: o.invoice, posting.post_invoice, 'ligne de facture'),
        (PurchaseInvoiceItem, lambda o: o.purchase_invoice, posting.post_purchase_invoice,
         "ligne de facture d'achat"),
        (Payslip, lambda o: o.period, posting.post_payroll_period, 'bulletin de paie'),
    ]
    for model, parent_of, fn, label in children:
        _connect_child(model, parent_of, fn, label)


def _connect(model, fn, label):
    uid = f'accounting_autopost_{model._meta.label_lower}'
    source_field = _SOURCE_FIELDS.get(model._meta.label_lower)

    @receiver(post_save, sender=model, weak=False, dispatch_uid=uid)
    def _on_save(sender, instance, raw=False, **kwargs):
        if raw:                       # chargement de fixtures : pas de compta
            return
        _safe_post(fn, instance, label)

    @receiver(pre_delete, sender=model, weak=False, dispatch_uid=f'{uid}_predel')
    def _on_pre_delete(sender, instance, **kwargs):
        """
        Un document dont l'écriture est dans une période figée ne se supprime pas.

        Les liens du cycle achats/paie/frais sont en CASCADE : sans ce garde-fou,
        supprimer la facture d'achat effacerait son écriture en base sans
        repasser par le verrou, et le mois déclaré changerait en silence.
        """
        from apps.accounting.models import JournalEntry

        if not source_field:
            return
        lock = getattr(instance.company, 'accounting_lock_date', None) if instance.company_id else None
        if not lock:
            return
        locked = JournalEntry.objects.filter(
            **{source_field: instance}, date__lte=lock).exists()
        if locked:
            raise ValidationError(
                f"Période comptable verrouillée jusqu'au {lock.strftime('%d/%m/%Y')} : "
                f"ce document y est comptabilisé et ne peut plus être supprimé."
            )

    @receiver(post_delete, sender=model, weak=False, dispatch_uid=f'{uid}_del')
    def _on_delete(sender, instance, **kwargs):
        # Les nouveaux liens (achats, paie, frais) pendent en CASCADE côté base ;
        # les factures et règlements de vente utilisent SET_NULL et doivent être
        # nettoyés explicitement pour ne pas laisser d'écriture orpheline.
        from apps.accounting.models import JournalEntry

        if model._meta.label_lower in ('billing.invoice', 'billing.payment'):
            JournalEntry.objects.filter(**{source_field: instance}).delete()


def _connect_child(model, parent_of, fn, label):
    uid = f'accounting_autopost_child_{model._meta.label_lower}'

    def repost(instance):
        parent = None
        try:
            parent = parent_of(instance)
        except Exception:             # parent déjà supprimé (cascade)
            return
        if parent is not None:
            _safe_post(fn, parent, label)

    @receiver(post_save, sender=model, weak=False, dispatch_uid=uid)
    def _on_save(sender, instance, raw=False, **kwargs):
        if not raw:
            repost(instance)

    @receiver(post_delete, sender=model, weak=False, dispatch_uid=f'{uid}_del')
    def _on_delete(sender, instance, **kwargs):
        repost(instance)

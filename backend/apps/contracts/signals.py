# backend/apps/contracts/signals.py
from decimal import Decimal

from django.db.models import Sum
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import Contract, ContractLine


@receiver([post_save, post_delete], sender=ContractLine)
def update_contract_total(sender, instance, raw=False, **kwargs):
    """Recalcule le total du contrat quand une ligne change.

    Agrégat en base, et non ``contract.lines.all()`` : un contrat chargé avec
    ``prefetch_related('lines')`` (cas de l'API) relirait son cache et
    réécrirait l'ancien total.
    """
    if raw:
        return
    total = (ContractLine.objects.filter(contract_id=instance.contract_id)
             .aggregate(total=Sum('line_total'))['total']) or Decimal('0')
    Contract.objects.filter(pk=instance.contract_id).update(total_value=total)
    # Le contrat déjà chargé (celui que l'appelant sérialisera) suit la base.
    # Pas d'accès à ``instance.contract`` : en suppression en cascade, il
    # déclencherait une requête sur un contrat en cours de suppression.
    cached = instance._state.fields_cache.get('contract')
    if cached is not None:
        cached.total_value = total

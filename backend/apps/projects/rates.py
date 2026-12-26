# backend/apps/projects/rates.py
"""
Résolution des taux horaires de main-d'œuvre.

Ordre de priorité, du plus précis au plus général :

1. le taux propre à l'agent, en vigueur à la date concernée ;
2. le taux par défaut de la société, en vigueur à cette date ;
3. zéro — une société qui n'a pas encore saisi de taux voit une marge sans
   coût de main-d'œuvre, ce qui est faux mais visible, plutôt qu'une erreur
   qui bloquerait la saisie du temps.

Le troisième cas est signalé à l'utilisateur par ``missing_rates`` dans le
calcul de rentabilité : une marge trop belle a une cause, autant la nommer.
"""
from decimal import Decimal

ZERO = Decimal('0.000')


def resolve_rates(company_id, user_id, on_date):
    """Couple ``(coût horaire, prix horaire)`` applicable à cette date."""
    from .models import LabourRate

    if not company_id:
        return ZERO, ZERO

    rows = list(
        LabourRate.objects
        .filter(company_id=company_id, effective_from__lte=on_date)
        .filter(user_id__in=[user_id, None] if user_id else [None])
        .order_by('-effective_from', '-id')
        .values('user_id', 'hourly_cost', 'hourly_price')
    )
    if not rows:
        return ZERO, ZERO

    specific = next((r for r in rows if r['user_id'] == user_id and user_id), None)
    chosen = specific or next((r for r in rows if r['user_id'] is None), None)
    if not chosen:
        return ZERO, ZERO
    return chosen['hourly_cost'], chosen['hourly_price']


def has_any_rate(company_id):
    """La société a-t-elle configuré au moins un taux ?

    Sert à afficher une invitation à les renseigner plutôt qu'un tableau de
    marges à 100 %.
    """
    from .models import LabourRate
    return LabourRate.objects.filter(company_id=company_id).exists()

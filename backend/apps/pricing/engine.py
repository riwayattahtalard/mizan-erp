"""
Résolution d'un prix : quel tarif pour cet article, ce client, cette quantité.

L'appelant obtient toujours un prix — le catalogue sert de repli — et surtout
**la raison** de ce prix. Sans cette raison, un commercial qui voit 42,500 DT
au lieu de 50,000 ne peut ni la justifier au client, ni savoir quelle grille
corriger si le chiffre est faux.
"""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from django.db.models import Q
from django.utils import timezone

from apps.pricing.models import PriceList, PriceRule

CENT = Decimal('100')
MILLIME = Decimal('0.001')


def _arrondi(montant):
    """Au millime, comme partout ailleurs dans l'application."""
    return Decimal(montant).quantize(MILLIME, rounding=ROUND_HALF_UP)


@dataclass
class Resolution:
    """Le prix retenu et la trace de la décision."""

    unit_price: Decimal
    source: str                      # 'catalog' | 'pricelist'
    label: str                       # explication lisible, affichée à la saisie
    price_list_id: Optional[int] = None
    rule_id: Optional[int] = None
    catalog_price: Decimal = Decimal('0')
    # Renseigné quand le plancher de marge a relevé le prix : c'est un refus
    # silencieux si on ne le dit pas, et le commercial croit avoir accordé une
    # remise qu'il n'a pas accordée.
    floored: bool = False

    @property
    def discount_percent(self):
        if not self.catalog_price:
            return Decimal('0')
        ecart = (self.catalog_price - self.unit_price) / self.catalog_price * CENT
        return _arrondi(max(ecart, Decimal('0')))


def _grilles_candidates(company_id, contact, day):
    """Grilles applicables à ce client, de la plus prioritaire à la moins.

    Une grille sans portée (ni catégorie, ni client désigné) est générale et
    s'applique à tout le monde — c'est le cas d'usage « tarif revendeur par
    défaut » sur lequel on greffe ensuite des exceptions nominatives.
    """
    qs = PriceList.objects.filter(company_id=company_id, is_active=True)
    qs = qs.filter(
        Q(valid_from__isnull=True) | Q(valid_from__lte=day),
    ).filter(
        Q(valid_to__isnull=True) | Q(valid_to__gte=day),
    )

    generale = Q(categories__isnull=True, contacts__isnull=True)
    if contact is not None:
        portee = generale | Q(contacts=contact)
        if getattr(contact, 'category_id', None):
            portee = portee | Q(categories=contact.category_id)
        qs = qs.filter(portee)
    else:
        qs = qs.filter(generale)

    return qs.distinct().order_by('-priority', 'id')


def _meilleure_regle(price_list, article, quantity):
    """Règle la plus spécifique de cette grille pour cet article.

    « Le plus spécifique gagne » se lit ici : un article nommé bat sa catégorie,
    qui bat la règle générale ; à spécificité égale, la tranche de quantité la
    plus haute atteinte l'emporte.
    """
    candidates = price_list.rules.filter(min_quantity__lte=quantity).filter(
        Q(article=article)
        | Q(category_id=getattr(article, 'category_id', None), article__isnull=True)
        | Q(article__isnull=True, category__isnull=True)
    )
    meilleure = None
    for regle in candidates:
        if regle.category_id and regle.category_id != getattr(article, 'category_id', None):
            continue
        cle = (regle.specificity, regle.min_quantity)
        if meilleure is None or cle > (meilleure.specificity, meilleure.min_quantity):
            meilleure = regle
    return meilleure


def _prix_depuis_regle(regle, article):
    catalogue = Decimal(article.sale_price or 0)
    if regle.mode == 'fixed':
        return _arrondi(regle.value)
    if regle.mode == 'discount':
        return _arrondi(catalogue * (CENT - regle.value) / CENT)
    # margin : le prix suit le coût d'achat, réflexe du négoce.
    cout = Decimal(getattr(article, 'cost', 0) or 0)
    return _arrondi(cout * (CENT + regle.value) / CENT)


def resolve(company_id, article, contact=None, quantity=Decimal('1'), on=None):
    """Prix unitaire applicable, avec sa justification.

    Renvoie toujours une ``Resolution`` : sans grille applicable, c'est le prix
    catalogue. Une fonction qui renverrait ``None`` obligerait chaque appelant à
    réimplémenter le repli, donc à l'oublier une fois sur deux.
    """
    day = on or timezone.localdate()
    quantity = Decimal(quantity or 1)
    catalogue = _arrondi(article.sale_price or 0)

    for price_list in _grilles_candidates(company_id, contact, day).prefetch_related('rules'):
        regle = _meilleure_regle(price_list, article, quantity)
        if regle is None:
            continue

        prix = _prix_depuis_regle(regle, article)
        plancher, releve = _appliquer_plancher(price_list, article, prix)
        return Resolution(
            unit_price=plancher, source='pricelist',
            label=f'{price_list.name} — {regle.get_mode_display()}',
            price_list_id=price_list.pk, rule_id=regle.pk,
            catalog_price=catalogue, floored=releve)

    return Resolution(
        unit_price=catalogue, source='catalog', label='Prix catalogue',
        catalog_price=catalogue)


def _appliquer_plancher(price_list, article, prix):
    """Relève le prix si la grille impose une marge minimale.

    On relève plutôt qu'on ne refuse : bloquer la saisie sur une grille mal
    réglée empêcherait de facturer, ce qui est un dégât bien pire qu'une remise
    rabotée. Le fait que le plancher ait joué est signalé à l'appelant.
    """
    if price_list.min_margin_percent is None:
        return prix, False

    cout = Decimal(getattr(article, 'cost', 0) or 0)
    if cout <= 0:
        # Sans coût d'achat connu, la marge n'est pas calculable : appliquer un
        # plancher à partir d'un coût nul donnerait un plancher nul, c'est-à-dire
        # aucun contrôle — autant le dire clairement en ne faisant rien.
        return prix, False

    minimum = _arrondi(cout * (CENT + price_list.min_margin_percent) / CENT)
    return (minimum, True) if prix < minimum else (prix, False)

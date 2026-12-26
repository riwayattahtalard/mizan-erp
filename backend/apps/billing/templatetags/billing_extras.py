from decimal import Decimal

from django import template

from apps.core.money import format_tnd

register = template.Library()


@register.filter
def tnd(value):
    """Format an amount as Tunisian Dinars with symbol: ``165,000 DT``."""
    return format_tnd(value, with_symbol=True)


@register.filter
def tnd_plain(value):
    """Format an amount as Tunisian Dinars without symbol: ``165,000``."""
    return format_tnd(value, with_symbol=False)


@register.filter
def tax_pct(value):
    """Render a tax rate stored as a fraction (0.19) as a percentage (``19.0``)."""
    if value is None:
        return '0.0'
    rate = value if isinstance(value, Decimal) else Decimal(str(value))
    return f'{rate * 100:.1f}'


@register.filter
def tax_pct_short(value):
    """Taux de taxe en pourcentage sans décimale inutile : 0.19 -> ``19%``."""
    if value is None:
        return ''
    rate = value if isinstance(value, Decimal) else Decimal(str(value))
    pct = (rate * 100).normalize()
    text = f'{pct:f}'
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return f'{text}%'

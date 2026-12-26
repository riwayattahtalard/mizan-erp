# backend/apps/core/money.py
"""
Tunisian Dinar (TND) money helpers.

The dinar is divided into 1000 millimes, so all monetary amounts are handled
with **3 decimal places** (the "millime"). These helpers centralise rounding and
formatting so every report and posting uses the same convention.
"""
from decimal import Decimal, ROUND_HALF_UP

TND_CODE = 'TND'
TND_NAME = 'Tunisian Dinar'
TND_SYMBOL = 'DT'

# Quantum for monetary rounding: 3 decimals (millime).
MILLIME = Decimal('0.001')

# Legal Tunisian rates / fixed amounts (defaults; companies may override).
VAT_RATES = (Decimal('0.19'), Decimal('0.13'), Decimal('0.07'), Decimal('0'))
FODEC_RATE = Decimal('0.01')          # Fonds de Développement de la Compétitivité
# Droit de timbre on invoices (Loi de finances). 1.000 DT per invoice historically,
# updated over time; kept configurable per company settings where available.
STAMP_DUTY = Decimal('1.000')


def to_millime(amount):
    """Quantize any number/Decimal to 3 decimals using half-up rounding."""
    if amount is None:
        return Decimal('0.000')
    if not isinstance(amount, Decimal):
        amount = Decimal(str(amount))
    return amount.quantize(MILLIME, rounding=ROUND_HALF_UP)


def format_tnd(amount, with_symbol=True):
    """
    Format an amount as Tunisian Dinars: ``1 234,567 DT``.

    Uses a non-breaking space as thousands separator and a comma as decimal
    separator, matching Tunisian/French convention.
    """
    q = to_millime(amount)
    sign = '-' if q < 0 else ''
    q = abs(q)
    integer, _, frac = f'{q:.3f}'.partition('.')
    # Group integer part in thousands.
    groups = []
    while len(integer) > 3:
        groups.insert(0, integer[-3:])
        integer = integer[:-3]
    groups.insert(0, integer)
    formatted = ' '.join(groups) + ',' + frac
    if with_symbol:
        return f'{sign}{formatted} {TND_SYMBOL}'
    return f'{sign}{formatted}'


# --- French amount-in-words (used on invoice PDFs) ---------------------------

_FR_UNITS = [
    'zéro', 'un', 'deux', 'trois', 'quatre', 'cinq', 'six', 'sept', 'huit', 'neuf',
    'dix', 'onze', 'douze', 'treize', 'quatorze', 'quinze', 'seize',
    'dix-sept', 'dix-huit', 'dix-neuf',
]


def _fr_below_hundred(n):
    if n < 20:
        return _FR_UNITS[n]
    tens, unit = divmod(n, 10)
    if tens in (7, 9):
        # 70-79 build on "soixante", 90-99 on "quatre-vingt", both with 10..19.
        base = 'soixante' if tens == 7 else 'quatre-vingt'
        if tens == 7 and unit == 1:
            return 'soixante-et-onze'
        return f'{base}-{_FR_UNITS[10 + unit]}'
    base = {2: 'vingt', 3: 'trente', 4: 'quarante', 5: 'cinquante', 6: 'soixante', 8: 'quatre-vingt'}[tens]
    if unit == 0:
        return 'quatre-vingts' if tens == 8 else base
    if unit == 1 and tens in (2, 3, 4, 5, 6):
        return f'{base}-et-un'
    return f'{base}-{_FR_UNITS[unit]}'


def _fr_below_thousand(n):
    if n == 0:
        return ''
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds == 1:
        parts.append('cent')
    elif hundreds > 1:
        parts.append(f'{_FR_UNITS[hundreds]} cent' + ('s' if rest == 0 else ''))
    if rest:
        parts.append(_fr_below_hundred(rest))
    return ' '.join(parts)


def _fr_integer(n):
    if n == 0:
        return 'zéro'
    millions, rest = divmod(n, 1_000_000)
    thousands, units = divmod(rest, 1000)
    parts = []
    if millions == 1:
        parts.append('un million')
    elif millions > 1:
        parts.append(f'{_fr_below_thousand(millions)} millions')
    if thousands == 1:
        parts.append('mille')
    elif thousands > 1:
        parts.append(f'{_fr_below_thousand(thousands)} mille')
    if units:
        parts.append(_fr_below_thousand(units))
    return ' '.join(parts)


def amount_to_french_words(amount):
    """Render a TND amount in French words, e.g. ``239.000`` -> ``Deux Cent Trente-Neuf Dinar``.

    Millimes (the 3 decimals) are appended when present.
    """
    q = abs(to_millime(amount))
    dinars = int(q)
    millimes = int((q - dinars) * 1000)
    words = _fr_integer(dinars).title()
    result = f'{words} Dinar'
    if millimes:
        result += f' et {_fr_integer(millimes).title()} Millimes'
    return result


def get_tnd_currency():
    """Return (creating if needed) the TND Currency row."""
    from apps.core.models import Currency
    currency, _ = Currency.objects.get_or_create(
        code=TND_CODE,
        defaults={'name': TND_NAME, 'symbol': TND_SYMBOL, 'is_active': True},
    )
    return currency

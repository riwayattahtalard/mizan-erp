# backend/apps/inventory/services.py
"""Calcul des niveaux de stock, valorisation CUMP et péremptions."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum, F, Case, When, DecimalField, Value

from apps.inventory.models import StockMove, StockLot

ZERO = Decimal('0')


def _signed_sum_by(company_id, group_fields, warehouse_id=None):
    """Somme signée des mouvements groupés par ``group_fields``.

    Retourne dict {clé: quantité}. Les transferts comptent négatif sur le dépôt
    source et positif sur le dépôt destination.
    """
    totals = defaultdict(lambda: ZERO)
    signed = Case(
        When(move_type='in', then=F('quantity')),
        When(move_type='adjust', then=F('quantity')),
        When(move_type='out', then=-F('quantity')),
        When(move_type='transfer', then=-F('quantity')),
        default=Value(0), output_field=DecimalField(max_digits=15, decimal_places=3),
    )
    qs = StockMove.objects.filter(company_id=company_id)
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
    for row in qs.values(*group_fields).annotate(total=Sum(signed)):
        totals[tuple(row[f] for f in group_fields)] += row['total'] or ZERO

    # Côté destination des transferts (+qty sur warehouse_dest).
    dest_fields = ['warehouse_dest' if f == 'warehouse' else f for f in group_fields]
    qs_t = StockMove.objects.filter(company_id=company_id, move_type='transfer',
                                    warehouse_dest__isnull=False)
    if warehouse_id:
        qs_t = qs_t.filter(warehouse_dest_id=warehouse_id)
    for row in qs_t.values(*dest_fields).annotate(total=Sum('quantity')):
        totals[tuple(row[f] for f in dest_fields)] += row['total'] or ZERO
    return totals


def stock_levels(company_id, warehouse_id=None):
    """Niveaux par article (et par dépôt) + valorisation CUMP.

    Retourne une liste de dicts triée par article : quantité totale, détail par
    dépôt, coût moyen pondéré et valeur du stock.
    """
    per_article = _signed_sum_by(company_id, ['article'], warehouse_id)
    per_wh = _signed_sum_by(company_id, ['article', 'warehouse'], warehouse_id)

    # CUMP : moyenne pondérée des coûts d'entrée (par article, toutes zones).
    costs = {}
    for row in (StockMove.objects
                .filter(company_id=company_id, move_type='in', unit_cost__isnull=False)
                .values('article')
                .annotate(v=Sum(F('quantity') * F('unit_cost')), q=Sum('quantity'))):
        if row['q']:
            costs[row['article']] = (row['v'] / row['q']).quantize(Decimal('0.001'))

    from apps.articles.models import Article
    article_ids = [k[0] for k in per_article.keys()]
    articles = {a.id: a for a in Article.objects.filter(id__in=article_ids)}

    out = []
    for (aid,), qty in sorted(per_article.items(), key=lambda kv: (articles.get(kv[0][0]).name if articles.get(kv[0][0]) else '')):
        art = articles.get(aid)
        if art is None:
            continue
        avg_cost = costs.get(aid)
        min_level = getattr(art, 'min_stock_level', None) or ZERO
        out.append({
            'article_id': aid,
            'article': art.name,
            'barcode': art.barcode,
            'quantity': qty,
            'avg_cost': avg_cost,
            'stock_value': (qty * avg_cost).quantize(Decimal('0.001')) if avg_cost is not None and qty > 0 else None,
            'min_stock_level': min_level,
            'low_stock': bool(min_level and qty < min_level),
            'by_warehouse': [
                {'warehouse_id': wid, 'quantity': q}
                for (a2, wid), q in per_wh.items() if a2 == aid and q != 0
            ],
        })
    return out


def lot_levels(company_id, within_days=None, include_expired=True):
    """Quantité restante par lot, avec focus péremption.

    ``within_days`` : ne retourne que les lots expirant dans N jours (ou déjà
    expirés si ``include_expired``).
    """
    per_lot = _signed_sum_by(company_id, ['article', 'lot'])
    lot_ids = [k[1] for k in per_lot.keys() if k[1] is not None]
    lots = {l.id: l for l in StockLot.objects.filter(id__in=lot_ids).select_related('article')}

    today = date.today()
    horizon = today + timedelta(days=within_days) if within_days else None
    out = []
    for (aid, lid), qty in per_lot.items():
        if lid is None or qty <= 0:
            continue
        lot = lots.get(lid)
        if lot is None:
            continue
        if horizon and lot.expiry_date:
            expired = lot.expiry_date < today
            if lot.expiry_date > horizon or (expired and not include_expired):
                continue
        elif horizon and not lot.expiry_date:
            continue
        out.append({
            'lot_id': lid, 'lot_number': lot.lot_number,
            'article_id': aid, 'article': lot.article.name,
            'expiry_date': lot.expiry_date,
            'expired': bool(lot.expiry_date and lot.expiry_date < today),
            'days_left': (lot.expiry_date - today).days if lot.expiry_date else None,
            'quantity': qty,
        })
    out.sort(key=lambda r: (r['expiry_date'] is None, r['expiry_date'] or date.max))
    return out

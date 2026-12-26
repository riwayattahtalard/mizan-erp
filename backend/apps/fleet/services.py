"""
Coût d'un véhicule, et alertes du parc.

Le chiffre qui manque partout, c'est le **coût kilométrique complet** : ce que
revient un kilomètre une fois additionnés le carburant, l'entretien, les taxes
et l'amortissement. Sans lui, on refacture au barème administratif ou au
jugement, et on découvre en fin d'exercice qu'un véhicule a coûté le double d'un
autre pour le même service.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum

from apps.core.money import to_millime
from apps.fleet.models import ALERTE_JOURS, Vehicle, VehicleEvent

ZERO = Decimal('0.000')

# Natures qui relèvent de l'usage courant, par opposition aux taxes et amendes.
# La distinction compte : un coût d'usage se compare d'un véhicule à l'autre,
# une amende dit quelque chose du conducteur, pas de la voiture.
USAGE = ('fuel', 'maintenance', 'repair')


def vehicle_cost(vehicle, date_from=None, date_to=None):
    """Coût d'un véhicule sur une période, et coût au kilomètre.

    L'amortissement est repris de l'immobilisation liée quand elle existe.
    Le recalculer ici donnerait un second chiffre, qui divergerait du premier
    dès qu'un comptable ajusterait la durée ou la valeur résiduelle.
    """
    evenements = VehicleEvent.objects.filter(vehicle=vehicle)
    if date_from:
        evenements = evenements.filter(date__gte=date_from)
    if date_to:
        evenements = evenements.filter(date__lte=date_to)

    par_nature = {
        row['kind']: to_millime(row['total'] or 0)
        for row in evenements.values('kind').annotate(total=Sum('amount'))
    }
    total = sum(par_nature.values(), ZERO)
    usage = sum((par_nature.get(k, ZERO) for k in USAGE), ZERO)

    # Distance parcourue sur la période : écart entre le premier et le dernier
    # relevé. Deux relevés au minimum, sinon la distance est inconnue — et une
    # distance inconnue ne se remplace pas par zéro, qui donnerait un coût
    # kilométrique infini.
    releves = (evenements.filter(odometer__isnull=False)
               .order_by('date', 'id').values_list('odometer', flat=True))
    releves = list(releves)
    distance = (releves[-1] - releves[0]) if len(releves) >= 2 else None

    carburant = evenements.filter(kind='fuel').aggregate(
        litres=Sum('liters'), montant=Sum('amount'))
    litres = Decimal(str(carburant['litres'] or 0))

    amortissement = ZERO
    if vehicle.fixed_asset_id:
        lignes = vehicle.fixed_asset.depreciation_lines.all()
        if date_from:
            lignes = lignes.filter(year__gte=date_from.year)
        if date_to:
            lignes = lignes.filter(year__lte=date_to.year)
        amortissement = to_millime(
            lignes.aggregate(t=Sum('amount'))['t'] or 0)

    complet = total + amortissement

    return {
        'vehicle_id': vehicle.id,
        'vehicle_label': vehicle.label,
        'by_kind': {k: str(v) for k, v in par_nature.items()},
        'total_events': str(to_millime(total)),
        'usage_cost': str(to_millime(usage)),
        'depreciation': str(amortissement),
        'total_cost': str(to_millime(complet)),
        'distance_km': distance,
        # Le chiffre qui manque partout. Nul quand la distance est inconnue :
        # un coût kilométrique inventé serait pire que pas de coût du tout.
        'cost_per_km': (str(to_millime(complet / Decimal(distance)))
                        if distance else None),
        'liters': str(litres) if litres else None,
        'consumption_per_100km': (
            str(round(litres / Decimal(distance) * 100, 2))
            if distance and litres else None),
        'events': evenements.count(),
    }


def fleet_summary(company_id, date_from=None, date_to=None):
    """Vue d'ensemble du parc : coûts, alertes, véhicules sans conducteur."""
    vehicules = (Vehicle.objects
                 .filter(company_id=company_id)
                 .exclude(status__in=('sold', 'scrapped'))
                 .select_related('assigned_to', 'fixed_asset'))

    lignes = [vehicle_cost(v, date_from, date_to) for v in vehicules]
    alertes = []
    for vehicule in vehicules:
        for echeance in vehicule.expiries():
            if echeance['status'] in ('expired', 'soon'):
                alertes.append({
                    'vehicle_id': vehicule.id,
                    'vehicle_label': vehicule.label,
                    'label': echeance['label'],
                    'date': echeance['date'],
                    'status': echeance['status'],
                    'days_left': echeance['days_left'],
                })
    alertes.sort(key=lambda a: a['days_left'] if a['days_left'] is not None else 0)

    total = sum((Decimal(l['total_cost']) for l in lignes), ZERO)

    return {
        'vehicles': len(lignes),
        'rows': sorted(lignes, key=lambda l: Decimal(l['total_cost']), reverse=True),
        'total_cost': str(to_millime(total)),
        'alerts': alertes,
        # Un véhicule sans conducteur désigné est un véhicule dont personne ne
        # signale la panne : c'est une anomalie d'organisation, pas de données.
        'unassigned': vehicules.filter(assigned_to__isnull=True).count(),
    }


def expiring(company_id, within_days=ALERTE_JOURS, as_of=None):
    """Échéances réglementaires à traiter, tous véhicules confondus."""
    jour = as_of or date.today()
    limite = jour + timedelta(days=within_days)

    vehicules = (Vehicle.objects
                 .filter(company_id=company_id)
                 .exclude(status__in=('sold', 'scrapped'))
                 .filter(Q(insurance_expiry__lte=limite)
                         | Q(inspection_expiry__lte=limite)
                         | Q(vignette_expiry__lte=limite)))

    sortie = []
    for vehicule in vehicules:
        for echeance in vehicule.expiries(jour):
            if echeance['status'] in ('expired', 'soon'):
                sortie.append({
                    'vehicle_id': vehicule.id,
                    'vehicle_label': vehicule.label,
                    'assigned_to': (vehicule.assigned_to.get_full_name()
                                    if vehicule.assigned_to_id else ''),
                    **echeance,
                })
    return sorted(sortie, key=lambda e: e['days_left'])

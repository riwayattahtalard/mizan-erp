# backend/apps/scheduling/routing.py
"""
Optimisation de tournées.

- Matrice de distances : **routes réelles via OSRM** (auto-hébergé) si `OSRM_URL`
  est configuré, sinon repli **haversine** (vol d'oiseau, 100 % autonome).
- Un agent : plus proche voisin + amélioration **2-opt** (chemin ouvert).
- Plusieurs agents : **VRP** via **OR-Tools** (répartit + séquence la journée entre
  agents) ; repli heuristique si OR-Tools indisponible.

Tout fonctionne sans service externe (haversine + 2-opt). OSRM et OR-Tools sont
des améliorations activables.
"""
import math
import os

EARTH_KM = 6371.0088


def haversine_km(a, b):
    lat1, lng1 = a
    lat2, lng2 = b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(h))


def _haversine_matrix(points):
    n = len(points)
    d = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            v = haversine_km(points[i], points[j])
            d[i][j] = d[j][i] = v
    return d


def _osrm_url():
    try:
        from django.conf import settings
        return getattr(settings, 'OSRM_URL', None) or os.environ.get('OSRM_URL')
    except Exception:
        return os.environ.get('OSRM_URL')


def _osrm_matrix(points):
    """Matrice de distances routières (km) via le service `table` d'OSRM.
    Retourne None en cas d'indisponibilité (→ repli haversine)."""
    base = _osrm_url()
    if not base:
        return None
    try:
        import json
        import urllib.request
        # OSRM attend lng,lat ; annotations=distance (mètres).
        coords = ';'.join(f"{lng},{lat}" for lat, lng in points)
        url = f"{base.rstrip('/')}/table/v1/driving/{coords}?annotations=distance"
        # Schéma contrôlé : urlopen accepterait aussi file:// ou ftp://.
        if not url.startswith(('http://', 'https://')):
            return None
        with urllib.request.urlopen(url, timeout=15) as resp:  # nosec B310
            data = json.loads(resp.read().decode('utf-8'))
        if data.get('code') != 'Ok' or 'distances' not in data:
            return None
        return [[(v or 0.0) / 1000.0 for v in row] for row in data['distances']]
    except Exception:
        return None


def build_matrix(points):
    """(matrice_km, source) — 'osrm' si dispo, sinon 'haversine'."""
    m = _osrm_matrix(points)
    if m is not None:
        return m, 'osrm'
    return _haversine_matrix(points), 'haversine'


def _path_length(order, d):
    return sum(d[order[i]][order[i + 1]] for i in range(len(order) - 1))


def _nearest_neighbor(d, start=0):
    n = len(d)
    unvisited = set(range(n))
    unvisited.discard(start)
    order, cur = [start], start
    while unvisited:
        nxt = min(unvisited, key=lambda j: d[cur][j])
        order.append(nxt)
        unvisited.discard(nxt)
        cur = nxt
    return order


def _two_opt(order, d, fix_start=True):
    best = order[:]
    best_len = _path_length(best, d)
    lo = 1 if fix_start else 0
    improved = True
    while improved:
        improved = False
        for i in range(lo, len(best) - 1):
            for k in range(i + 1, len(best)):
                cand = best[:i] + best[i:k + 1][::-1] + best[k + 1:]
                cand_len = _path_length(cand, d)
                if cand_len + 1e-9 < best_len:
                    best, best_len = cand, cand_len
                    improved = True
    return best, best_len


def optimize_path(points, start_fixed=True, matrix=None):
    """Ordonne les points pour minimiser la distance du chemin.
    Retourne (ordre, distance_optimisée_km, distance_baseline_km, source)."""
    n = len(points)
    if n <= 1:
        return list(range(n)), 0.0, 0.0, 'none'
    if matrix is None:
        d, source = build_matrix(points)
    else:
        d, source = matrix, 'given'
    baseline = _path_length(list(range(n)), d)
    if n == 2:
        return [0, 1], d[0][1], baseline, source
    nn = _nearest_neighbor(d, start=0)
    order, length = _two_opt(nn, d, fix_start=start_fixed)
    return order, length, baseline, source


# --------------------------------------------------------------------------- #
# Multi-agents (VRP)
# --------------------------------------------------------------------------- #
def _vrp_ortools(d, num_vehicles):
    """Répartit les points (indices 0..n-1) entre `num_vehicles` agents en
    minimisant la distance totale (routes ouvertes via dépôt virtuel à coût nul).
    Retourne la liste des routes (indices de points) ou None si OR-Tools absent."""
    try:
        from ortools.constraint_solver import pywrapcp, routing_enums_pb2
    except Exception:
        return None

    n = len(d)
    depot = n  # dépôt virtuel : distance 0 vers/depuis tous les points (routes ouvertes)
    size = n + 1

    def dist(a, b):
        if a == depot or b == depot:
            return 0
        return int(round(d[a][b] * 1000))  # mètres entiers

    manager = pywrapcp.RoutingIndexManager(size, num_vehicles, depot)
    routing = pywrapcp.RoutingModel(manager)
    cb = routing.RegisterTransitCallback(lambda a, b: dist(manager.IndexToNode(a), manager.IndexToNode(b)))
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    # Équilibre les tournées entre agents.
    routing.AddDimension(cb, 0, 10 ** 9, True, 'Distance')
    routing.GetDimensionOrDie('Distance').SetGlobalSpanCostCoefficient(100)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromSeconds(3)

    sol = routing.SolveWithParameters(params)
    if not sol:
        return None
    routes = []
    for v in range(num_vehicles):
        idx = routing.Start(v)
        r = []
        while not routing.IsEnd(idx):
            node = manager.IndexToNode(idx)
            if node != depot:
                r.append(node)
            idx = sol.Value(routing.NextVar(idx))
        if r:
            routes.append(r)
    return routes


def _vrp_fallback(points, d, num_vehicles):
    """Repli sans OR-Tools : plus proche voisin round-robin puis 2-opt par agent."""
    n = len(points)
    unvisited = set(range(n))
    heads = list(range(min(num_vehicles, n)))  # graines
    buckets = [[h] for h in heads]
    for h in heads:
        unvisited.discard(h)
    v = 0
    while unvisited:
        cur = buckets[v][-1]
        nxt = min(unvisited, key=lambda j: d[cur][j])
        buckets[v].append(nxt)
        unvisited.discard(nxt)
        v = (v + 1) % len(buckets)
    routes = []
    for b in buckets:
        if not b:
            continue
        order, _ = _two_opt(b, d, fix_start=False)
        routes.append(order)
    return routes


def optimize_multi(points, num_vehicles):
    """Répartit et séquence les points entre `num_vehicles` agents.

    Retourne (routes, total_km, baseline_km, source) où chaque route est un dict
    {'order': [indices de points], 'km': float}. La baseline est la distance de
    l'ordre d'entrée parcouru par un seul agent.
    """
    n = len(points)
    d, source = build_matrix(points)
    baseline = _path_length(list(range(n)), d)
    num_vehicles = max(1, min(num_vehicles, n))
    if num_vehicles == 1:
        order, length = _two_opt(_nearest_neighbor(d, 0), d, fix_start=False)
        return [{'order': order, 'km': length}], length, baseline, source
    raw = _vrp_ortools(d, num_vehicles) or _vrp_fallback(points, d, num_vehicles)
    routes = [{'order': r, 'km': _path_length(r, d)} for r in raw if r]
    total = sum(r['km'] for r in routes)
    return routes, total, baseline, source

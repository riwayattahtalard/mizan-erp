# backend/apps/sites/management/commands/geocode_sites.py
"""
Géocode (piste A) les sites sans coordonnées à partir de leur texte d'adresse
(ville / zone / gouvernorat) via Nominatim (OpenStreetMap, gratuit, auto-hébergeable).

Précision « région » : les adresses ACME sont souvent des noms de zone (« Ariana »,
« Ben Arous ») → on obtient un centroïde, pas une rue. Le GPS terrain (piste B,
relevé au pointage) reste prioritaire et n'est jamais écrasé ici.

Politique Nominatim : User-Agent obligatoire + max 1 requête/seconde. Un cache par
texte normalisé évite de réinterroger la même zone (des dizaines de sites « Ariana »
= une seule requête).

    python manage.py geocode_sites --company 47 [--limit N] [--sleep 1.1]
"""
import json
import time
import urllib.parse
import urllib.request

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.sites.models import Site

NOMINATIM = "https://nominatim.openstreetmap.org/search"
UA = "Mizan/1.0 (site geocoding; contact: contact@mizan.tn)"


class Command(BaseCommand):
    help = "Géocode les sites sans coordonnées via Nominatim (précision région)."

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, default=None, help="Limiter à une société.")
        parser.add_argument('--limit', type=int, default=None, help="Nombre max d'objets à traiter.")
        parser.add_argument('--sleep', type=float, default=1.1, help="Pause entre requêtes (s).")
        parser.add_argument('--only', default='', choices=['', 'sites', 'contacts'],
                            help="Restreindre aux sites ou aux clients (défaut : les deux).")
        parser.add_argument('--country', default='Tunisie')
        parser.add_argument('--country-code', default='tn')
        parser.add_argument('--dry-run', action='store_true')

    def _query_text(self, obj):
        # 1) Adresse (précision meilleure). 2) À défaut, le nom de l'entreprise /
        # la désignation du site (Nominatim peut résoudre un lieu/commerce connu).
        for attr in ('city', 'address', 'street', 'street2', 'zip_code',
                     'company_name', 'name', 'designation'):
            v = (getattr(obj, attr, '') or '').strip()
            if v:
                return v
        return ''

    def _geocode(self, text, country, ccode):
        params = urllib.parse.urlencode({
            'q': f"{text}, {country}", 'format': 'json', 'limit': 1, 'countrycodes': ccode,
        })
        req = urllib.request.Request(f"{NOMINATIM}?{params}", headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=20) as resp:  # nosec B310
            data = json.loads(resp.read().decode('utf-8'))
        if not data:
            return None
        return float(data[0]['lat']), float(data[0]['lon'])

    def _process(self, qs, opts, cache):
        done = skipped = failed = 0
        for obj in qs:
            text = self._query_text(obj)
            if not text:
                skipped += 1
                continue
            key = text.lower()
            if key not in cache:
                try:
                    cache[key] = self._geocode(text, opts['country'], opts['country_code'])
                except Exception as exc:
                    cache[key] = None
                    self.stderr.write(f"  échec géocodage « {text} » : {exc}")
                time.sleep(opts['sleep'])   # respecte la politique Nominatim
            coords = cache[key]
            if not coords:
                failed += 1
                continue
            if opts['dry_run']:
                self.stdout.write(f"  [dry] {obj.__class__.__name__} {obj.id} « {text} » -> {coords}")
                done += 1
                continue
            obj.latitude = round(coords[0], 8)
            obj.longitude = round(coords[1], 8)
            obj.geo_source = 'region'
            obj.geo_updated_at = timezone.now()
            obj.save(update_fields=['latitude', 'longitude', 'geo_source', 'geo_updated_at'])
            done += 1
        return done, skipped, failed

    def handle(self, *args, **opts):
        from apps.contacts.models import Contact

        cache = {}   # texte normalisé -> (lat, lng) | None — partagé sites/clients
        only = opts['only']
        totals = {'sites': (0, 0, 0), 'contacts': (0, 0, 0)}

        if only in ('', 'sites'):
            sites = Site.objects.filter(latitude__isnull=True).exclude(geo_source='gps')
            if opts['company']:
                sites = sites.filter(company_id=opts['company'])
            sites = sites.order_by('id')
            if opts['limit']:
                sites = sites[:opts['limit']]
            totals['sites'] = self._process(sites, opts, cache)

        if only in ('', 'contacts'):
            # Sièges des clients (entreprises facturables).
            contacts = Contact.objects.filter(
                latitude__isnull=True, is_customer=True).exclude(geo_source='gps')
            if opts['company']:
                contacts = contacts.filter(company_id=opts['company'])
            contacts = contacts.order_by('id')
            if opts['limit']:
                contacts = contacts[:opts['limit']]
            totals['contacts'] = self._process(contacts, opts, cache)

        s, c = totals['sites'], totals['contacts']
        self.stdout.write(self.style.SUCCESS(
            f"Géocodage terminé (région). "
            f"Sites : {s[0]} géolocalisés, {s[1]} sans adresse, {s[2]} introuvables. "
            f"Clients : {c[0]} géolocalisés, {c[1]} sans adresse, {c[2]} introuvables. "
            f"{len(cache)} requête(s) Nominatim ({sum(1 for v in cache.values() if v)} résolues)."))

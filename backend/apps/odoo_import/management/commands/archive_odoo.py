# backend/apps/odoo_import/management/commands/archive_odoo.py
"""
Archive brute d'Odoo avant son arrêt : chaque modèle métier non vide, tous ses
champs stockés (hors binaires — les PDF de factures vont dans la GED via
``import_odoo_complements --parts attachments``), un fichier JSON Lines
compressé par modèle et un manifeste (nombre d'enregistrements par modèle).

Filet de sécurité : ce que l'import n'a pas repris reste consultable après
l'arrêt d'Odoo. Lecture seule côté Odoo (hors bascule de société).

    python manage.py archive_odoo --out /tmp/odoo-archive --url ... --db ... \\
        --user ... --password ... [--odoo-company 3]
"""
import gzip
import json
import os
from datetime import datetime

from django.core.management.base import BaseCommand

from apps.odoo_import.client import OdooClient

# Modèles techniques, de configuration ou de cache : sans valeur d'archive.
SKIP_PREFIXES = ('ir.', 'base', 'res.lang', 'res.country', 'res.currency', 'web', 'bus.', 'report.',
                 'res.groups', 'res.users.log', 'digest', 'iap.', 'auth_', 'decimal.precision', 'barcode',
                 'portal.', 'change.password', 'base_import', 'publisher_warranty', 'mail.alias',
                 'mail.tracking.value', 'mail.followers', 'payment.icon', 'account.account.template',
                 'account.tax.template', 'account.fiscal.position.tax.template', 'account.chart.template',
                 'account.fiscal.position.template', 'account.invoice.report', 'sale.report')
BATCH = 1000


class Command(BaseCommand):
    help = "Exporte toutes les données métier d'Odoo en JSON (archive avant arrêt)."

    def add_arguments(self, parser):
        parser.add_argument('--out', required=True)
        for k in ('url', 'db', 'user', 'password'):
            parser.add_argument(f'--{k}', required=True)
        parser.add_argument('--odoo-company', type=int, default=None)

    def handle(self, *args, **o):
        c = OdooClient(o['url'], o['db'], o['user'], o['password'])
        c.authenticate()
        os.makedirs(o['out'], exist_ok=True)
        prev = None
        if o['odoo_company'] is not None:
            rows = c.execute('res.users', 'read', [c.uid], fields=['company_id'])
            prev = rows[0]['company_id'][0] if rows and rows[0].get('company_id') else None
            c.execute('res.users', 'write', [c.uid], {'company_id': o['odoo_company']})
        manifest = {'source': o['url'], 'db': o['db'], 'odoo_company': o['odoo_company'],
                    'exported_at': datetime.now().isoformat(timespec='seconds'), 'models': {}}
        try:
            for m in c.search_read('ir.model', [('transient', '=', False)], ['model', 'name']):
                model = m['model']
                if model.startswith(SKIP_PREFIXES) and model != 'ir.attachment':
                    continue
                try:
                    total = c.count(model, [])
                except Exception:
                    continue
                if not total:
                    continue
                fields = [f for f, d in c.execute(model, 'fields_get', [], attributes=['type', 'store']).items()
                          if d.get('store') and d['type'] not in ('binary',)]
                path = os.path.join(o['out'], f'{model}.jsonl.gz')
                n, offset = 0, 0
                with gzip.open(path, 'wt', encoding='utf-8') as fh:
                    while True:
                        rows = c.search_read(model, [], fields, limit=BATCH, offset=offset, order='id')
                        if not rows:
                            break
                        for r in rows:
                            fh.write(json.dumps(r, ensure_ascii=False, default=str) + '\n')
                        n += len(rows)
                        offset += len(rows)
                manifest['models'][model] = {'name': m['name'], 'records': n, 'fields': len(fields)}
                self.stdout.write(f"  {model:40} {n:>8}")
        finally:
            if prev is not None:
                c.execute('res.users', 'write', [c.uid], {'company_id': prev})
        with open(os.path.join(o['out'], 'MANIFEST.json'), 'w', encoding='utf-8') as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)
        self.stdout.write(self.style.SUCCESS(
            f"Archive : {len(manifest['models'])} modèles, "
            f"{sum(v['records'] for v in manifest['models'].values())} enregistrements -> {o['out']}"))

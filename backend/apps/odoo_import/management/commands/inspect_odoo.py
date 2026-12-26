# backend/apps/odoo_import/management/commands/inspect_odoo.py
"""
Introspect a custom Odoo instance to discover the field/model names used for
fiscal data, conventions and sites (which are custom in the ACME Services module).

Reads one known partner (default: TELECOM, id 1748) and dumps its non-empty
fields and relations, then samples the related models so we know exactly how to
map them on import.

    python manage.py inspect_odoo --url ... --db ... --user ... --password ... [--partner 1748]
"""
from django.core.management.base import BaseCommand

from apps.odoo_import.client import OdooClient

# Standard res.partner fields we don't need to print (keeps the dump focused on custom ones).
BASE_PARTNER_FIELDS = {
    'id', 'name', 'display_name', 'is_company', 'customer', 'supplier', 'email', 'phone',
    'mobile', 'street', 'street2', 'city', 'zip', 'country_id', 'state_id', 'vat', 'ref',
    'lang', 'active', 'company_type', 'parent_id', 'child_ids', 'category_id', 'website',
    'comment', 'create_date', 'write_date', 'function', 'title', 'user_id', 'company_id',
    'tz', 'credit_limit', 'image', 'image_medium', 'image_small', '__last_update',
    'commercial_partner_id', 'self', 'color', 'customer_rank', 'supplier_rank',
}


class Command(BaseCommand):
    help = "Introspect custom Odoo fields/models for fiscal data, conventions and sites."

    def add_arguments(self, parser):
        parser.add_argument('--url', required=True)
        parser.add_argument('--db', required=True)
        parser.add_argument('--user', required=True)
        parser.add_argument('--password', required=True)
        parser.add_argument('--partner', type=int, default=1748, help="Odoo partner id to inspect")
        parser.add_argument('--models', default='', help="Comma-separated models to dump fields/samples")
        parser.add_argument('--verify-ssl', action='store_true', default=False)

    def handle(self, *args, **opts):
        client = OdooClient(opts['url'], opts['db'], opts['user'], opts['password'],
                            verify_ssl=opts['verify_ssl'])
        client.authenticate()
        self.stdout.write(self.style.SUCCESS(f"Connecté à Odoo {client.version().get('server_version')}\n"))

        if opts['models']:
            for model in [m.strip() for m in opts['models'].split(',') if m.strip()]:
                self._dump_model(client, model)
            return

        fields_meta = client.execute('res.partner', 'fields_get', [], {'attributes': ['string', 'type', 'relation']})
        partner = client.execute('res.partner', 'read', [opts['partner']], {})
        partner = partner[0] if partner else {}

        # 1) Custom / non-empty scalar fields on the partner ----------------------
        self.stdout.write(self.style.MIGRATE_HEADING("=== CHAMPS PERSONNALISÉS (res.partner) avec valeur ==="))
        relations = []
        for fname, meta in sorted(fields_meta.items()):
            ftype = meta.get('type') or '?'
            if ftype in ('one2many', 'many2many'):
                relations.append((fname, meta))
                continue
            if fname in BASE_PARTNER_FIELDS:
                continue
            val = partner.get(fname)
            if val in (False, None, '', [], 0):
                continue
            label = str(meta.get('string') or '')
            self.stdout.write(f"  {str(fname):35} | {str(ftype):10} | {label:30} = {self._short(val)}")

        # 2) Relational fields (one2many/many2many) on the partner ---------------
        self.stdout.write(self.style.MIGRATE_HEADING("\n=== RELATIONS (one2many/many2many) sur res.partner ==="))
        for fname, meta in relations:
            if fname in BASE_PARTNER_FIELDS:
                continue
            rel = meta.get('relation')
            val = partner.get(fname)
            count = len(val) if isinstance(val, list) else 0
            label = str(meta.get('string') or '')
            marker = '  <<<' if count else ''
            self.stdout.write(f"  {str(fname):30} -> {str(rel):28} | {label:28} | {count} enreg.{marker}")
            if count and rel:
                self._sample_model(client, rel, val[:3])

        # 3) Models that look like conventions / sites ---------------------------
        self.stdout.write(self.style.MIGRATE_HEADING("\n=== MODÈLES contenant convention / site / passage ==="))
        models = client.search_read('ir.model', ['|', '|', ('model', 'ilike', 'convention'),
                                                  ('model', 'ilike', 'site'), ('model', 'ilike', 'passage')],
                                     ['model', 'name'])
        for m in models:
            self.stdout.write(f"  {m['model']:35} | {m['name']}")

    def _dump_model(self, client, model):
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n===== MODÈLE {model} : CHAMPS ====="))
        try:
            meta = client.execute(model, 'fields_get', [], {'attributes': ['string', 'type', 'relation']})
        except Exception as e:
            self.stdout.write(f"  (fields_get impossible: {e})")
            return
        for fname in sorted(meta):
            m = meta[fname]
            rel = m.get('relation')
            rel_s = f" -> {rel}" if rel else ""
            self.stdout.write(f"  {str(fname):28} | {str(m.get('type') or '?'):10} | "
                              f"{str(m.get('string') or '')}{rel_s}")
        self.stdout.write(self.style.MIGRATE_HEADING(f"--- {model} : 3 EXEMPLES (champs non vides) ---"))
        try:
            recs = client.search_read(model, [], [], limit=3, order='id')
        except Exception as e:
            self.stdout.write(f"  (lecture impossible: {e})")
            return
        for rec in recs:
            self.stdout.write(f"  • id={rec.get('id')}")
            for k, v in sorted(rec.items()):
                if v not in (False, None, '', [], 0) and k not in ('__last_update', 'display_name'):
                    self.stdout.write(f"      {str(k):28} = {self._short(v)}")

    def _sample_model(self, client, model, ids):
        try:
            recs = client.execute(model, 'read', ids, {})
        except Exception as e:
            self.stdout.write(f"      (lecture {model} impossible: {e})")
            return
        for rec in recs[:1]:
            self.stdout.write(f"      Exemple {model}: champs non vides ->")
            for k, v in sorted(rec.items()):
                if v not in (False, None, '', [], 0) and k not in ('__last_update', 'display_name'):
                    self.stdout.write(f"          {k:30} = {self._short(v)}")

    @staticmethod
    def _short(val):
        s = str(val)
        return s if len(s) <= 80 else s[:77] + '…'

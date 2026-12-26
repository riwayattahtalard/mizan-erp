# backend/apps/odoo_import/management/commands/sync_archived.py
"""
Re-read Odoo's ``active`` flag and mark the matching local records as archived,
so accounting reports can exclude them (matching Odoo's on-screen totals) while
the data itself is preserved.

    python manage.py sync_archived --url ... --db ... --user ... --password ... --company 39
"""
from django.core.management.base import BaseCommand, CommandError

from apps.companies.models import Company
from apps.billing.models import Invoice
from apps.contacts.models import Contact
from apps.odoo_import.client import OdooClient
from apps.odoo_import.models import OdooRef

BATCH = 2000


class Command(BaseCommand):
    help = "Mark local invoices/contacts as archived from Odoo's active flag."

    def add_arguments(self, parser):
        parser.add_argument('--url', required=True)
        parser.add_argument('--db', required=True)
        parser.add_argument('--user', required=True)
        parser.add_argument('--password', required=True)
        parser.add_argument('--company', type=int, required=True)
        parser.add_argument('--verify-ssl', action='store_true', default=False)

    def handle(self, *args, **opts):
        try:
            company = Company.objects.get(id=opts['company'])
        except Company.DoesNotExist:
            raise CommandError(f"Société id={opts['company']} introuvable.")

        self.client = OdooClient(opts['url'], opts['db'], opts['user'], opts['password'],
                                 verify_ssl=opts['verify_ssl'])
        self.client.authenticate()
        self.stdout.write(self.style.SUCCESS(f"Connecté à Odoo {self.client.version().get('server_version')}."))

        # Invoices: is_archived = (Odoo active is False)
        self._sync('account.invoice', [('type', 'in', ['out_invoice', 'out_refund'])],
                   Invoice, company, set_field='is_archived', archived_value=True, active_value=False)
        # Contacts: active mirrors Odoo active
        self._sync('res.partner', ['|', ('customer', '=', True), ('supplier', '=', True)],
                   Contact, company, set_field='active', archived_value=False, active_value=True)

    def _read_active_map(self, odoo_model, domain):
        """Return {odoo_id: is_active} for all (including archived) records."""
        result = {}
        offset = 0
        while True:
            rows = self.client.search_read(odoo_model, domain, ['id', 'active'],
                                           limit=BATCH, offset=offset, order='id')
            if not rows:
                break
            for r in rows:
                result[r['id']] = bool(r.get('active', True))
            offset += len(rows)
        return result

    def _sync(self, odoo_model, domain, LocalModel, company, set_field, archived_value, active_value):
        ref = dict(OdooRef.objects.filter(company=company, odoo_model=odoo_model)
                   .values_list('odoo_id', 'target_id'))
        active_map = self._read_active_map(odoo_model, domain)

        archived_ids, active_ids = [], []
        for odoo_id, is_active in active_map.items():
            local_id = ref.get(odoo_id)
            if not local_id:
                continue
            (active_ids if is_active else archived_ids).append(local_id)

        if archived_ids:
            LocalModel.objects.filter(id__in=archived_ids).update(**{set_field: archived_value})
        if active_ids:
            LocalModel.objects.filter(id__in=active_ids).update(**{set_field: active_value})

        self.stdout.write(self.style.SUCCESS(
            f"  {odoo_model} -> {LocalModel.__name__}: {len(archived_ids)} archivés, "
            f"{len(active_ids)} actifs (champ '{set_field}')."))

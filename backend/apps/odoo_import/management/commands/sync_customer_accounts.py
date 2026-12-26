# backend/apps/odoo_import/management/commands/sync_customer_accounts.py
"""
Reprend d'Odoo le compte client auxiliaire de chaque partenaire (411101096…)
dans le « Code client » (``Contact.customer_code``) des contacts importés.

C'est la colonne « Compte Client » du rapport mensuel d'Odoo, que le comptable
recoupe ligne à ligne. Incrémental et sans risque : seuls les codes VIDES sont
remplis (une saisie faite dans Mizan n'est jamais écrasée) ; les comptes
partagé entre une société et ses contacts rattachés revient à la société
(seul partenaire sans parent) ; partagé autrement (compte racine 411100), il
est ignoré, le code client étant unique par société.

    python manage.py sync_customer_accounts --url ... --db ... --user ... \\
        --password ... --company 58 [--odoo-company 1] [--dry-run]
"""
from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.odoo_import.client import OdooClient
from apps.odoo_import.models import OdooRef

BATCH = 2000


def account_code(m2o):
    """« 411101096 STE X » (many2one Odoo) -> « 411101096 »."""
    if not m2o:
        return ''
    return str(m2o[1]).split(' ')[0].strip()


class Command(BaseCommand):
    help = "Remplit le code client des contacts avec leur compte auxiliaire Odoo (411…)."

    def add_arguments(self, parser):
        parser.add_argument('--url', required=True)
        parser.add_argument('--db', required=True)
        parser.add_argument('--user', required=True)
        parser.add_argument('--password', required=True)
        parser.add_argument('--company', type=int, required=True, help="Société locale")
        parser.add_argument('--odoo-company', type=int, default=None,
                            help="Société Odoo à lire (bascule temporaire de l'utilisateur)")
        parser.add_argument('--verify-ssl', action='store_true', default=False)
        parser.add_argument('--dry-run', action='store_true', default=False)

    def handle(self, *args, **opts):
        try:
            company = Company.objects.get(id=opts['company'])
        except Company.DoesNotExist:
            raise CommandError(f"Société id={opts['company']} introuvable.")

        self.client = OdooClient(opts['url'], opts['db'], opts['user'], opts['password'],
                                 verify_ssl=opts['verify_ssl'])
        self.client.authenticate()

        prev = None
        if opts['odoo_company'] is not None:
            rows = self.client.execute('res.users', 'read', [self.client.uid], fields=['company_id'])
            prev = rows[0]['company_id'][0] if rows and rows[0].get('company_id') else None
            self.client.execute('res.users', 'write', [self.client.uid],
                                {'company_id': opts['odoo_company']})
        try:
            codes = self._read_codes()
        finally:
            if prev is not None:
                self.client.execute('res.users', 'write', [self.client.uid], {'company_id': prev})

        self._apply(company, codes, opts['dry_run'])

    def _read_codes(self):
        """{odoo_partner_id: code} pour les clients d'Odoo (archivés compris)."""
        result, offset = {}, 0
        while True:
            rows = self.client.search_read(
                'res.partner', [('customer', '=', True)],
                ['id', 'parent_id', 'property_account_receivable_id'],
                limit=BATCH, offset=offset, order='id')
            if not rows:
                break
            for r in rows:
                result[r['id']] = (account_code(r.get('property_account_receivable_id')),
                                   bool(r.get('parent_id')))
            offset += len(rows)
        return self._resolve_shared(result)

    @staticmethod
    def _resolve_shared(rows):
        """{odoo_id: code}. Un compte partagé par une société et ses contacts
        rattachés revient à la société seule ; partagé autrement, il est vidé."""
        holders = {}
        for odoo_id, (code, _) in rows.items():
            if code:
                holders.setdefault(code, []).append(odoo_id)
        result = {}
        for code, ids in holders.items():
            if len(ids) == 1:
                result[ids[0]] = code
                continue
            roots = [i for i in ids if not rows[i][1]]
            if len(roots) == 1:
                result[roots[0]] = code
        return result

    def _apply(self, company, codes, dry_run):
        shared = {c for c, n in Counter(v for v in codes.values() if v).items() if n > 1}  # garde-fou
        refs = dict(OdooRef.objects.filter(
            company=company, odoo_model='res.partner', odoo_id__in=list(codes),
        ).values_list('odoo_id', 'target_id'))
        used = set(Contact.objects.filter(company=company).exclude(customer_code='')
                   .values_list('customer_code', flat=True))

        updated = skipped_shared = skipped_filled = unmatched = 0
        for odoo_id, code in codes.items():
            if not code:
                continue
            if code in shared:
                skipped_shared += 1
                continue
            contact_id = refs.get(odoo_id)
            if not contact_id:
                unmatched += 1
                continue
            if code in used:
                skipped_filled += 1
                continue
            n = 0 if dry_run else Contact.objects.filter(
                id=contact_id, company=company, customer_code='').update(customer_code=code)
            if dry_run or n:
                updated += 1
                used.add(code)
            else:
                skipped_filled += 1

        verb = "à remplir" if dry_run else "remplis"
        self.stdout.write(self.style.SUCCESS(
            f"Codes client {verb} : {updated} | déjà renseignés : {skipped_filled} | "
            f"comptes partagés ignorés : {skipped_shared} | partenaires non importés : {unmatched}"))

# backend/apps/odoo_import/management/commands/reset_database.py
"""
Wipe all business data and users, keeping only one admin user, then recreate a
clean company ready for a fresh Odoo import.

Destructive. Requires --confirm. Core reference data (currencies, countries) is
preserved. Run before a clean re-import:

    python manage.py reset_database --confirm
"""
from django.core.management.base import BaseCommand, CommandError
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.db import transaction

from apps.companies.models import Company
from apps.users.models import UserCompanyRole
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.core.money import get_tnd_currency

User = get_user_model()


class Command(BaseCommand):
    help = "Wipe all data, keep only the admin user, and recreate a clean company."

    def add_arguments(self, parser):
        parser.add_argument('--confirm', action='store_true', help="Required to actually run (destructive).")
        parser.add_argument('--keep-user', default='admin@exemple.tn')
        parser.add_argument('--keep-all-users', action='store_true',
                            help="Keep every user (not just the admin) and recreate their role/modules on the new company.")
        parser.add_argument('--company-name', default='ACME Services')

    def handle(self, *args, **opts):
        if not opts['confirm']:
            raise CommandError("Opération destructive. Ajoutez --confirm pour l'exécuter.")

        keep = opts['keep_user']
        admin = User.objects.filter(username=keep).first() or User.objects.filter(email=keep).first()
        if not admin:
            raise CommandError(f"Utilisateur à conserver '{keep}' introuvable. Abandon (rien supprimé).")

        # Une facture électronique signée ou déposée à TTN est une pièce légale
        # conservée dix ans : l'archive est en ajout seul (déclencheurs PG) et
        # rend toute remise à zéro impossible. On le dit avant de toucher à quoi
        # que ce soit, plutôt que d'échouer au milieu sur une erreur de la base.
        # Les documents du mode simulation n'ont aucune valeur légale : ils sont
        # purgés avec le reste.
        from apps.billing.models import EInvoiceDocument
        legal = EInvoiceDocument._base_manager.exclude(environment='simulation').count()
        if legal:
            raise CommandError(
                f"{legal} document(s) de facture électronique archivé(s) : conservation légale de 10 ans, "
                "remise à zéro refusée. Utilisez une base neuve pour un réimport (voir MIGRATION_ODOO.md).")

        keep_all = opts['keep_all_users']

        # Coupe les signaux de notifications pendant le wipe. Sinon un signal
        # post_save (recréation des rôles, etc.) recrée une notification
        # référençant une société supprimée -> IntegrityError FK au commit
        # (contrainte différée). Pas de reconnexion : la commande se termine ensuite.
        from django.db.models.signals import post_save
        try:
            from apps.notifications import signals as _ns
            for _name, _sender in [
                ('user_role_notification_handler', 'users.UserCompanyRole'),
                ('contact_notification_handler', 'contacts.Contact'),
                ('site_notification_handler', 'sites.Site'),
                ('contract_notification_handler', 'contracts.Contract'),
                ('invoice_notification_handler', 'billing.Invoice'),
                ('passage_request_notification_handler', 'scheduling.PassageRequest'),
            ]:
                _fn = getattr(_ns, _name, None)
                if _fn:
                    post_save.disconnect(_fn, sender=_sender)
        except Exception:
            pass

        # Snapshot each user's (role, allowed_modules, is_active) so it can be
        # recreated on the fresh company. Companies are dropped below, which
        # cascades UserCompanyRole, so we capture it first. One role per user
        # (the most recent active one) is enough for this single-company reset.
        role_snapshot = {}
        if keep_all:
            for r in UserCompanyRole.objects.filter(is_active=True).order_by('id'):
                role_snapshot[r.user_id] = {
                    'role': r.role,
                    'allowed_modules': getattr(r, 'allowed_modules', None),
                }

        if keep_all:
            self.stdout.write(self.style.WARNING(
                "Suppression de toutes les données ; conservation de TOUS les utilisateurs…"))
        else:
            self.stdout.write(self.style.WARNING(
                f"Suppression de toutes les données ; conservation de l'utilisateur '{admin.username}'…"))

        with transaction.atomic():
            self._purge_simulated_einvoices()
            # Modules ajoutés après la migration Odoo : leurs FK PROTECT bloquent
            # soit la cascade depuis Company, soit la suppression du plan
            # comptable ci-dessous. On les vide d'abord, dans l'ordre inverse
            # des dépendances.
            #  - RH : Payslip.employee et LeaveRequest.leave_type sont PROTECT,
            #    ce qui empêche la cascade Company -> Employee / LeaveType.
            from apps.hr.models import Payslip, LeaveRequest
            Payslip.objects.all().delete()
            LeaveRequest.objects.all().delete()

            #  - Immobilisations : FixedAsset pointe (PROTECT) trois comptes du
            #    plan comptable, supprimé plus bas.
            from apps.accounting.models import FixedAsset, DepreciationLine
            DepreciationLine.objects.all().delete()
            FixedAsset.objects.all().delete()

            #  - Projets : Expense.category et Project.contact sont PROTECT
            #    (ExpenseCategory et Contact étant, eux, en cascade société).
            from apps.projects.models import Expense, ExpenseCategory, Project, LabourRate
            Expense.objects.all().delete()
            ExpenseCategory.objects.all().delete()
            Project.objects.all().delete()
            LabourRate.objects.all().delete()

            #  - Avoirs : Invoice.reversed_invoice est une auto-référence PROTECT ;
            #    on coupe le lien avant que la cascade société ne supprime les deux.
            from apps.billing.models import Invoice
            Invoice.objects.filter(reversed_invoice__isnull=False).update(reversed_invoice=None)

            # Accounting first (JournalEntryLine.account is PROTECT).
            JournalEntryLine.objects.all().delete()
            JournalEntry.objects.all().delete()
            LedgerAccount.objects.all().delete()

            # Inventaire & articles avant les sociétés : StockMove protège
            # (PROTECT) article/warehouse/lot, et Article.company est PROTECT —
            # sinon la suppression des sociétés lève ProtectedError.
            from apps.inventory.models import StockMove, StockLot, Warehouse
            from apps.articles.models import Article
            StockMove.objects.all().delete()
            StockLot.objects.all().delete()
            Warehouse.objects.all().delete()
            Article.objects.all().delete()

            # Notifications d'abord (ceinture + bretelles avec la coupure des
            # signaux) : évite toute FK notifications -> société au commit.
            try:
                from apps.notifications.models import Notification
                Notification.objects.all().delete()
            except Exception:
                pass

            # Deleting companies cascades all company-scoped data
            # (contacts, fiscal, sites, conventions, invoices, payments, articles,
            #  odoo refs, activity logs, user-company roles, settings…).
            n_companies = Company.objects.count()
            Company.objects.all().delete()

            # Detach and (unless keeping all) remove every other user.
            UserCompanyRole.objects.all().delete()
            if keep_all:
                n_users = 0
            else:
                n_users = User.objects.exclude(pk=admin.pk).count()
                User.objects.exclude(pk=admin.pk).delete()

            # Reset company pointers for the users we keep (companies are gone).
            kept_users = User.objects.all() if keep_all else User.objects.filter(pk=admin.pk)
            for u in kept_users:
                u.default_company = None
                u.last_login_company = None
                u.save(update_fields=['default_company', 'last_login_company'])

            # Kept admin is always a superuser/staff/active.
            admin.default_company = None
            admin.last_login_company = None
            admin.is_superuser = True
            admin.is_staff = True
            admin.is_active = True
            admin.save()

        self.stdout.write(self.style.SUCCESS(
            f"Supprimé : {n_companies} sociétés (et toutes leurs données), {n_users} utilisateurs."))

        # Recreate a clean company for the import.
        tnd = get_tnd_currency()
        company = Company.objects.create(
            name=opts['company_name'], legal_name=opts['company_name'],
            registration_number='ACME-TN-RC', tax_id='ACME-TN-MF', default_currency=tnd,
        )
        admin.default_company = company
        admin.save()
        UserCompanyRole.objects.create(user=admin, company=company, role='super_admin', is_active=True)

        # Recreate roles for the other kept users from the snapshot.
        if keep_all:
            for u in User.objects.exclude(pk=admin.pk):
                snap = role_snapshot.get(u.id, {'role': 'agent', 'allowed_modules': None})
                UserCompanyRole.objects.create(
                    user=u, company=company, role=snap['role'], is_active=True,
                    allowed_modules=snap['allowed_modules'])
                u.default_company = company
                u.save(update_fields=['default_company'])
                self.stdout.write(self.style.SUCCESS(
                    f"  Rôle recréé pour {u.username} : {snap['role']} (modules={snap['allowed_modules']})"))

        call_command('seed_tunisian_accounts', company=company.id)

        self.stdout.write(self.style.SUCCESS(
            f"\nBase réinitialisée. Société '{company.name}' créée (id={company.id}), "
            f"plan comptable installé, accès admin accordé."))
        self.stdout.write(self.style.MIGRATE_HEADING(
            f">>> Utilisez --company {company.id} pour l'import Odoo. <<<"))

    def _purge_simulated_einvoices(self):
        """Supprime archive et journal e-facture du mode simulation (aucune valeur légale).

        Les déclencheurs « ajout seul » sont levés le temps de la transaction ;
        la garde de ``handle`` a vérifié qu'aucun document réel n'existe.
        """
        from django.db import connection

        postgres = connection.vendor == 'postgresql'
        with connection.cursor() as cursor:
            if postgres:
                cursor.execute('ALTER TABLE einvoice_events DISABLE TRIGGER einvoice_events_append_only')
                cursor.execute('ALTER TABLE einvoice_documents DISABLE TRIGGER einvoice_documents_append_only')
            cursor.execute('DELETE FROM einvoice_events')
            cursor.execute("DELETE FROM einvoice_documents WHERE environment = 'simulation'")
            if postgres:
                cursor.execute('ALTER TABLE einvoice_documents ENABLE TRIGGER einvoice_documents_append_only')
                cursor.execute('ALTER TABLE einvoice_events ENABLE TRIGGER einvoice_events_append_only')

# backend/apps/accounting/management/commands/seed_tunisian_accounts.py
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.companies.models import Company
from apps.accounting.models import LedgerAccount
from apps.accounting.chart_of_accounts import TUNISIAN_CHART, class_of, is_reconcile


class Command(BaseCommand):
    help = "Seed the Tunisian chart of accounts (Plan Comptable SCE) for companies."

    def add_arguments(self, parser):
        parser.add_argument(
            '--company', type=int, default=None,
            help="Company id to seed. Omit to seed every company.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        company_id = options['company']
        companies = (
            Company.objects.filter(id=company_id) if company_id else Company.objects.all()
        )

        if not companies:
            self.stdout.write(self.style.WARNING("No company found to seed."))
            return

        total_created = 0
        for company in companies:
            created = 0
            for code, name, statement in TUNISIAN_CHART:
                account, was_created = LedgerAccount.objects.get_or_create(
                    company=company,
                    code=code,
                    defaults={
                        'name': name,
                        'statement': statement,
                        'account_class': class_of(code),
                        'reconcile': is_reconcile(code),
                    },
                )
                # Rattrapage des plans déjà semés : sans ce drapeau, le livre des
                # tiers et la balance âgée restent vides.
                if not was_created and is_reconcile(code) and not account.reconcile:
                    account.reconcile = True
                    account.save(update_fields=['reconcile'])
                created += int(was_created)
            total_created += created
            self.stdout.write(
                self.style.SUCCESS(f"{company.name}: {created} comptes créés "
                                   f"({len(TUNISIAN_CHART)} au plan).")
            )

        self.stdout.write(self.style.SUCCESS(f"Terminé. {total_created} comptes créés au total."))

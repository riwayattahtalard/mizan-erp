# backend/apps/hr/management/commands/seed_hr.py
"""Initialise le module RH d'une société : congés, cotisations, barème IRPP.

    python manage.py seed_hr --company 45
"""
from django.core.management.base import BaseCommand, CommandError

from apps.companies.models import Company
from apps.hr.defaults import seed_payroll_defaults
from apps.hr.leave import seed_leave_types
from apps.hr.models import WorkSchedule


class Command(BaseCommand):
    help = "Sème le paramétrage RH par défaut (congés, cotisations, barème IRPP)."

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, required=True)
        parser.add_argument('--weekly-hours', type=str, default='48',
                            help='Régime horaire par défaut : 40 ou 48')
        parser.add_argument('--force-brackets', action='store_true',
                            help='Réécrit le barème IRPP de la date d’effet')

    def handle(self, *args, **opts):
        from decimal import Decimal

        try:
            company = Company.objects.get(id=opts['company'])
        except Company.DoesNotExist:
            raise CommandError(f"Société id={opts['company']} introuvable.")

        heures = Decimal(opts['weekly_hours'])
        schedule, cree = WorkSchedule.objects.get_or_create(
            company=company, is_default=True,
            defaults={'name': f'Régime {heures} h', 'weekly_hours': heures,
                      'days_per_week': 6 if heures >= 48 else 5},
        )
        if cree:
            self.stdout.write(f'Régime créé : {schedule}')

        types = seed_leave_types(company)
        self.stdout.write(f'Types de congé créés : {len(types)}')

        compte = seed_payroll_defaults(company, force=opts['force_brackets'])
        self.stdout.write(
            f"Cotisations : {compte['contributions']} | "
            f"Tranches IRPP : {compte['brackets']} | "
            f"Paramètres : {'créés' if compte['settings'] else 'existants'}")

        self.stdout.write('')
        self.stdout.write(self.style.WARNING(
            "⚠️  Les taux et le barème semés sont des valeurs par défaut.\n"
            "    Faites-les valider par votre comptable AVANT la première paie :\n"
            "    le taux d'accident du travail dépend de votre activité, la TFP\n"
            "    est réduite pour les industries manufacturières, et le barème\n"
            "    IRPP change à chaque loi de finances."))
        self.stdout.write(self.style.SUCCESS(f'RH initialisé pour {company.name}.'))

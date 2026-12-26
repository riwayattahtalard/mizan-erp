"""Passe les règles à déclencheur de date. À exécuter une fois par jour.

Les autres déclencheurs partent d'une sauvegarde ; celui-ci n'a pas d'événement
à écouter — une date qui arrive ne provoque aucune écriture. Il faut donc venir
la chercher, et c'est le seul déclencheur dont l'oubli se traduit par un silence
plutôt que par une erreur.

À planifier dans Celery beat (voir config/celery.py) ou dans cron :
    python manage.py run_date_automations
"""
from django.core.management.base import BaseCommand

from apps.automations import engine


class Command(BaseCommand):
    help = "Déclenche les règles d'automatisation basées sur une date"

    def add_arguments(self, parser):
        parser.add_argument(
            '--company', type=int, default=None,
            help='Limiter à une société (par défaut : toutes)')

    def handle(self, *args, **options):
        joues = engine.executer_regles_de_date(company_id=options['company'])
        self.stdout.write(self.style.SUCCESS(
            f'{joues} déclenchement(s) de règle de date.'))

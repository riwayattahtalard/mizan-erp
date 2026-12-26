# backend/apps/core/management/commands/generate_encryption_key.py
"""Génère les clés à coller dans l'environnement du serveur."""
from django.core.management.base import BaseCommand

from apps.core import crypto


class Command(BaseCommand):
    help = ("Génère une clé de chiffrement AES-256 (et un poivre de blind index) "
            "prête à coller dans le fichier .env du serveur.")

    def add_arguments(self, parser):
        parser.add_argument('--version', type=int, default=1,
                            help='Numéro de version de la clé (défaut : 1).')

    def handle(self, *args, **options):
        version = options['version']
        self.stdout.write(self.style.WARNING(
            "Ces clés ne sont affichées qu'une fois. Copiez-les dans le .env du "
            "serveur ET dans un coffre hors ligne : les perdre rend les colonnes "
            "chiffrées définitivement illisibles.\n"))
        self.stdout.write(f'DATA_ENCRYPTION_KEYS=\'{{"{version}": "{crypto.generate_key()}"}}\'')
        self.stdout.write(f'DATA_ENCRYPTION_ACTIVE_VERSION={version}')
        self.stdout.write(f'BLIND_INDEX_PEPPER={crypto.generate_key()}')
        self.stdout.write(self.style.NOTICE(
            "\nPour une rotation, ajoutez la nouvelle version à l'objet JSON en "
            "gardant l'ancienne, puis lancez « manage.py rotate_encryption_key »."))

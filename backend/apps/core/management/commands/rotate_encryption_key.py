# backend/apps/core/management/commands/rotate_encryption_key.py
"""Réécrit toutes les colonnes chiffrées avec la version de clé active."""
from django.core.management.base import BaseCommand, CommandError

from apps.core import crypto
from apps.core.crypto_ops import models_with_encrypted_fields, rewrite_model


class Command(BaseCommand):
    help = ("Rotation de clé : réécrit toutes les colonnes chiffrées avec la "
            "version active. L'ancienne clé doit rester déclarée dans "
            "DATA_ENCRYPTION_KEYS le temps de l'opération, sinon les données "
            "déjà écrites deviennent illisibles.")

    def add_arguments(self, parser):
        parser.add_argument('--batch', type=int, default=500)

    def handle(self, *args, **options):
        try:
            keys = crypto.load_keys()
            version = crypto.active_version(keys)
        except crypto.EncryptionNotConfigured as exc:
            raise CommandError(str(exc))

        if len(keys) < 2:
            self.stdout.write(self.style.WARNING(
                'Une seule version de clé est déclarée : il n\'y a rien à faire '
                'tant que la nouvelle clé n\'a pas été ajoutée à côté de l\'ancienne.'))

        self.stdout.write(f'Versions déclarées : {sorted(keys)} — écriture en v{version}.')

        total = 0
        for model in models_with_encrypted_fields():
            total += rewrite_model(model, batch_size=options['batch'], stdout=self.stdout)

        self.stdout.write(self.style.SUCCESS(f'{total} lignes réécrites en v{version}.'))
        self.stdout.write(self.style.WARNING(
            'Vérifiez l\'application, puis retirez les anciennes versions de '
            'DATA_ENCRYPTION_KEYS et lancez un VACUUM FULL.'))

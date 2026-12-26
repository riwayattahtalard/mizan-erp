# backend/apps/core/management/commands/encrypt_backfill.py
"""Chiffre les lignes existantes après l'ajout d'un champ chiffré."""
from django.apps import apps as django_apps
from django.core.management.base import BaseCommand, CommandError

from apps.core.crypto_ops import (
    encrypted_fields, models_with_encrypted_fields, rewrite_model,
)


class Command(BaseCommand):
    help = ("Chiffre en place les valeurs encore en clair des colonnes sensibles. "
            "Relançable sans risque : une valeur déjà chiffrée est simplement "
            "réécrite avec la clé active.")

    def add_arguments(self, parser):
        parser.add_argument('--model', action='append', dest='models', default=None,
                            help="Modèle à traiter, ex. « hr.Employee ». Répétable. "
                                 "Sans cette option, tous les modèles concernés.")
        parser.add_argument('--batch', type=int, default=500,
                            help='Taille des lots (défaut : 500).')
        parser.add_argument('--dry-run', action='store_true',
                            help='Affiche ce qui serait traité, sans rien écrire.')

    def handle(self, *args, **options):
        if options['models']:
            models = []
            for label in options['models']:
                try:
                    models.append(django_apps.get_model(label))
                except (LookupError, ValueError) as exc:
                    raise CommandError(f'Modèle « {label} » introuvable : {exc}')
        else:
            models = models_with_encrypted_fields()

        if not models:
            self.stdout.write('Aucun modèle ne déclare de champ chiffré.')
            return

        total = 0
        for model in models:
            columns = ', '.join(f.name for f in encrypted_fields(model)) or '—'
            count = model._default_manager.count()
            self.stdout.write(f'{model._meta.label} ({columns}) : {count} lignes')
            if options['dry_run']:
                continue
            total += rewrite_model(model, batch_size=options['batch'], stdout=self.stdout)

        if options['dry_run']:
            self.stdout.write(self.style.NOTICE('Simulation : rien n\'a été écrit.'))
            return

        self.stdout.write(self.style.SUCCESS(f'{total} lignes chiffrées.'))
        self.stdout.write(self.style.WARNING(
            "Lancez maintenant un VACUUM FULL sur les tables traitées : sans lui, "
            "les anciennes valeurs en clair restent physiquement dans le fichier "
            "de données (tuples morts) et se relisent sur un disque volé."))

"""
Reconstitue les mouvements de stock à partir des factures.

Les factures antérieures à la mise en place du lien documents → stock n'ont
jamais produit de mouvement : le stock d'une société qui achète et revend sur
facture démarre donc à zéro, et l'écriture de variation de clôture porte sur
une matière incomplète. Cette commande rejoue une fois l'historique.

Elle est idempotente : chaque document réécrit ses propres mouvements, jamais
ceux d'un autre, et un second passage donne le même résultat.
"""
from django.core.management.base import BaseCommand

from apps.companies.models import Company
from apps.inventory import documents


class Command(BaseCommand):
    help = "Régénère les mouvements de stock depuis les factures d'achat et de vente."

    def add_arguments(self, parser):
        parser.add_argument(
            '--company', type=int,
            help="Identifiant de la société ; toutes les sociétés à défaut.")

    def handle(self, *args, **options):
        societes = Company.objects.all()
        if options.get('company'):
            societes = societes.filter(pk=options['company'])
        if not societes.exists():
            self.stderr.write(self.style.ERROR('Aucune société correspondante.'))
            return

        for company in societes:
            compte = documents.resync_company(company)
            self.stdout.write(
                f"{company.name} : {compte['achats']} facture(s) d'achat et "
                f"{compte['ventes']} facture(s) de vente rejouées.")
        self.stdout.write(self.style.SUCCESS('Mouvements de stock reconstitués.'))
